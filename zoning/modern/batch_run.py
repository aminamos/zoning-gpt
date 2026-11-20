"""Batch runner: validation set -> ts_text_probe (dry-run default, --live spends).

Resolves each ground-truth min_lot_size row to a real PDF page: gt lot page
when it exists and mentions the district, else ts_text_probe.find_row_pages.
Skips rows no local PDF can serve (logged as miss, zero spend).
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

import fitz

sys.path.insert(0, str(Path(__file__).parent))
from ts_text_probe import ask, candidates, find_row_pages, page_text
from mistral_ocr import ocr_page

HERE = Path(__file__).parent
PDF_MAP = {
    "andover": ["andover.pdf"],
    "ansonia": ["ansonia.pdf"],
    "barkhamsted": ["barkhamsted.pdf"],
    "bridgewater": ["bridgewater.pdf"],
    "burlington": ["burlington.pdf"],
    "bolton": ["bolton.pdf"],
    "clinton": ["clinton_26.pdf", "clinton_2612.pdf", "clinton_toc.pdf"],
    "east-hartford": ["east-hartford.pdf"],
    "norwalk": ["norwalk.pdf", "norwalk_bulk.pdf"],
    "simsbury": ["simsbury.pdf"],
}
def row_label(town: str, abb: str, district: str) -> str:
    if (town, abb) == ("andover", "AL"):
        return "Andover Lake (Year Round)"  # exact table label, proven
    # Schedule tables abbreviate ("AA", "B-1"): lead with the code.
    return f"{abb} ({district})"


ROW_LABEL = {}  # reserved for proven exact-label overrides
TOKEN_CAP = 40000  # stop before this many new tokens (stays inside $1)


def gt_rows() -> list[dict]:
    with open(HERE.parents[1] / "data" / "ground_truth.csv", newline="") as f:
        return [r for r in csv.DictReader(f)
                if r["town"] in PDF_MAP and (r["min_lot_size_gt"] or r["min_lot_size_gt_orig"])]


def row_words(town: str, abb: str, district: str) -> list[str]:
    import re
    label = row_label(town, abb, district)
    return [w.lower() for w in re.findall(r"[A-Za-z]+", label.split("(")[0]) if len(w) > 2]


def resolve(town: str, abb: str, district: str, lotpage: str) -> tuple[str, int, str]:
    """-> (pdf, page, how). Raises LookupError when no PDF serves the row."""
    label = row_label(town, abb, district)
    for pdf in PDF_MAP[town]:
        full = str(HERE.parents[1] / "data" / "pdfs" / pdf)
        doc = fitz.open(full)
        first = (lotpage or "").split(",")[0].strip()
        if first.isdigit() and 1 <= int(first) <= len(doc):
            t = doc[int(first) - 1].get_text()
            cands, _ = candidates(t)
            # Tables abbreviate names ("I", "B-1"), so trust table signal
            # (2+ lot-size-like values) over full-name matching.
            if len(cands) >= 2:
                return pdf, int(first), "gt-page-hit"
        found = find_row_pages(full, label, abb=abb, top=2)
        if found:
            return pdf, found[0], "finder-fallback"
    raise LookupError(f"no servable page for {town}/{abb}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true", help="spend API calls (default: dry-run)")
    ap.add_argument("--max-calls", type=int, default=14)
    args = ap.parse_args()
    plan, misses = [], []
    for r in gt_rows():
        try:
            label = row_label(r["town"], r["district_abb"], r["district"])
            pdf, page, how = resolve(r["town"], r["district_abb"], r["district"],
                                     r["min_lot_size_page_gt"] or r["district_page"].split(",")[0])
            cands, _ = candidates(page_text(str(HERE.parents[1] / "data" / "pdfs" / pdf), page))
            plan.append((r["town"], r["district_abb"], label, pdf, page, how, len(cands)))
        except LookupError as e:
            misses.append(str(e))
    print(f"rows={len(plan)} misses={len(misses)}")
    for m in misses:
        print("  MISS:", m)
    for town, abb, label, pdf, page, how, n in plan:
        print(f"  {town}/{abb} {pdf} p{page} ({how}, {n} cands) label={label!r}")
    if not args.live:
        print("dry-run: no API calls. Re-run with --live to spend.")
        return
    spent = 0
    for i, (town, abb, label, pdf, page, how, n) in enumerate(plan):
        if i >= args.max_calls:
            break
        if spent > TOKEN_CAP:
            print("token cap reached, stopping")
            break
        full = str(HERE.parents[1] / "data" / "pdfs" / pdf)
        md = ocr_page(full, page)  # cached: repeat runs are free
        out = ask(full, page, label, town, text=md, abb=abb)
        u = (out.get("response") or {}).get("usage", {})
        spent += u.get("input_tokens", 0) + u.get("output_tokens", 0)
    print(f"new tokens this batch: ~{spent}")


if __name__ == "__main__":
    main()
