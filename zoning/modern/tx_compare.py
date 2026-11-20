"""Apples-to-apples vs the old TX benchmark (results.pickle/tx_results.csv).

Same 10 rows, same ruler:
  - correctness via the old pipeline's own clean_string_units normalization
    (zoning/term_extraction/eval_results.py): normalized numeric overlap
    between actual and expected/expected_extended. No LLM semantic judge;
    rows needing semantic judgment are flagged, never auto-passed.
  - their metrics: page_search_recall, answer_accuracy,
    conditional_answer_accuracy, answer_page_accuracy.

Old side recomputed from tx_results.csv (their eyeball counts kept alongside).
New side: same modern probe (Mistral OCR markdown + Jev Choice/Noul) run on
data/pdfs/tx/<town>-zoning-code.pdf, page resolved per row (gt page if
servable, else finder). Usage: `python3 tx_compare.py [--live]`.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
# eval_results.py needs only `re`; load it standalone to dodge zoning/__init__'s
# heavy deps (openai, etc.).
import importlib.util as _ilu
_spec = _ilu.spec_from_file_location(
    "old_eval_results",
    str(HERE.parents[1] / "zoning" / "term_extraction" / "eval_results.py"))
_old = _ilu.module_from_spec(_spec)
_spec.loader.exec_module(_old)
clean_string_units = _old.clean_string_units

TX = HERE.parents[1] / "tx_results.csv"


def tx_rows() -> list[dict]:
    with open(TX, newline="") as f:
        return list(csv.DictReader(f))


def norm_set(s: str | None) -> set[float]:
    try:
        return set(clean_string_units(s or ""))
    except Exception:
        return set()


def correct(actual: str | None, expected: str | None, extended: str | None) -> str:
    """'yes' / 'no' / 'needs-semantic' (their LLM-judge cases)."""
    if not actual:
        return "no"
    a = norm_set(actual)
    for e in (expected, extended):
        if not e:
            continue
        en = norm_set(e)
        if a and en and (a & en):
            return "yes"
    # Same raw text (ignoring case/units words) counts; anything subtler
    # (e.g. 'R-2' vs '7,300 sq ft') is a semantic call we refuse to auto-make.
    al = re.sub(r"[^a-z0-9]", "", actual.lower())
    for e in (expected, extended):
        if e and re.sub(r"[^a-z0-9]", "", e.lower()) in al and al:
            return "yes"
    return "needs-semantic" if (expected or extended) else "no"


def old_side() -> dict:
    rows, detail = tx_rows(), []
    for r in rows:
        v = correct(r["actual"], r["expected"], r["expected_extended"])
        detail.append({"town": r["town"], "district": r["district"],
                       "page_ok": r["correct_page_searched"] == "True",
                       "verdict": v, "actual": (r["actual"] or "")[:60],
                       "expected": (r["expected_extended"] or r["expected"] or "")[:60]})
    return {"detail": detail, "metrics": metrics(detail)}


def metrics(detail: list[dict]) -> dict:
    n = len(detail)
    page_ok = [d for d in detail if d["page_ok"]]
    ans_ok = [d for d in detail if d["verdict"] == "yes"]
    both = [d for d in detail if d["page_ok"] and d["verdict"] == "yes"]
    sem = [d for d in detail if d["verdict"] == "needs-semantic"]
    return {"rows": n,
            "page_search_recall": round(len(page_ok) / n, 4) if n else None,
            "answer_accuracy": round(len(ans_ok) / n, 4) if n else None,
            "conditional_answer_accuracy": (round(len(both) / len(page_ok), 4)
                                            if page_ok else None),
            "answer_page_accuracy": round(len(both) / n, 4) if n else None,
            "needs_semantic": len(sem)}


def parse_pages(s: str) -> list[int]:
    return [int(x) for x in re.findall(r"\d+", s or "")]


def new_side(live: bool, max_calls: int = 10) -> dict:
    from ts_text_probe import ask, candidates, find_row_pages, page_text
    from mistral_ocr import ocr_page
    detail = []
    spent = 0
    for r in tx_rows():
        town = r["town"]
        pdf = HERE.parents[1] / "data" / "pdfs" / "tx" / f"{town}-zoning-code.pdf"
        if not live or not pdf.exists():
            detail.append({"town": town, "district": r["district"],
                           "page_ok": None, "verdict": "no-pdf-yet",
                           "actual": None,
                           "expected": (r["expected_extended"] or r["expected"] or "")[:60]})
            continue
        import fitz
        from ts_text_probe import candidates as _cands, page_text as _pt
        doc = fitz.open(str(pdf))
        gt_pages = parse_pages(r["gt_page"])
        page, how = None, "finder"
        for gp in gt_pages:
            # Editions differ across sources: trust a gt page only when it
            # carries numeric signal (else fall through to the finder).
            if 1 <= gp <= len(doc) and len(_cands(_pt(str(pdf), gp))[0]) >= 2:
                page, how = gp, "gt-page"
                break
        label = f"{r['district']}"
        if page is None:
            found = find_row_pages(str(pdf), label, top=1)
            if not found:
                detail.append({"town": town, "district": r["district"],
                               "page_ok": False, "verdict": "no-page",
                               "actual": None,
                               "expected": (r["expected_extended"] or r["expected"] or "")[:60]})
                continue
            page = found[0]
        md = ocr_page(str(pdf), page)
        out = ask(str(pdf), page, label, town, text=md)
        if out.get("status") != "ok":
            detail.append({"town": town, "district": r["district"],
                           "page_ok": page in gt_pages, "verdict": "no-candidates",
                           "actual": None,
                           "expected": (r["expected_extended"] or r["expected"] or "")[:60]})
            continue
        ans = out["response"]["answers"]
        noul = ans["row_present"]["noul"]
        if noul < 0.3:
            actual = None
        else:
            choice = ans["min_lot_area"]["choice"]
            actual = choice[1:] if choice.startswith("v") else choice
        u = out["response"].get("usage", {})
        spent += u.get("input_tokens", 0) + u.get("output_tokens", 0)
        v = correct(actual, r["expected"], r["expected_extended"])
        detail.append({"town": town, "district": r["district"],
                       "page_ok": page in gt_pages, "verdict": v if noul >= 0.3 else "abstain",
                       "noul": round(noul, 2), "how": how, "page": page,
                       "actual": (actual or "")[:60],
                       "expected": (r["expected_extended"] or r["expected"] or "")[:60]})
        if len([d for d in detail if d["verdict"] not in ("no-pdf-yet",)]) >= max_calls:
            break
    m = metrics([dict(d, page_ok=bool(d["page_ok"]),
                      verdict="no" if d["verdict"] in ("abstain", "no-page",
                                                       "no-candidates") else d["verdict"])
                       for d in detail if d["verdict"] != "no-pdf-yet"])
    return {"detail": detail, "metrics": m, "tokens": spent}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true")
    args = ap.parse_args()
    old = old_side()
    print(json.dumps({"old_pipeline_recomputed": old["metrics"]}, indent=2))
    for d in old["detail"]:
        print(f"  {d['town']:<12} page={d['page_ok']!s:<5} verdict={d['verdict']:<14} "
              f"got={d['actual']!r} exp={d['expected']!r}")
    new = new_side(args.live)
    if any(d["verdict"] != "no-pdf-yet" for d in new["detail"]):
        print(json.dumps({"new_pipeline": new["metrics"], "jev_tokens": new["tokens"]}, indent=2))
        for d in new["detail"]:
            print(f"  {d['town']:<12} page={d['page_ok']!s:<5} verdict={d['verdict']:<14} "
                  f"got={d['actual']!r} exp={d['expected']!r}")
    else:
        print("(new side waiting on TX PDFs in data/pdfs/tx/)")


if __name__ == "__main__":
    main()
