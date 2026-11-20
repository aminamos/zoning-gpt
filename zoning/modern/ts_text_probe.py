"""Text-only probe: code does OCR, Jev does judgments (no images).

Pattern: "select instead of generate". PyMuPDF supplies the page text +
numeric candidates; Jev picks which candidate answers the question.
No image assets, no Danger-Zone header -> cheaper and matches System One role.

Usage:
  python3 ts_text_probe.py <pdf> <page> <district_row> [town_override]
"""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.request
from pathlib import Path

import fitz

API = "https://api.typesafe.ai/v1/systemone"
MODEL = "jev-1.14.0"
YEAR_MIN, YEAR_MAX = 1900, 2100
SQFT_PER_ACRE = 43560


def load_key() -> str:
    if os.environ.get("TYPESAFE_API_KEY"):
        return os.environ["TYPESAFE_API_KEY"]
    for line in (Path(__file__).resolve().parents[2] / ".env").read_text().splitlines():
        if line.startswith("TYPESAFE_API_KEY="):
            return line.split("=", 1)[1].strip()
    raise SystemExit("TYPESAFE_API_KEY not set")


def page_text(pdf: str, page_no: int) -> str:
    doc = fitz.open(pdf)
    if not 1 <= page_no <= len(doc):
        raise SystemExit(f"page {page_no} out of range (doc has {len(doc)} pages)")
    return doc[page_no - 1].get_text()


def candidates(text: str) -> tuple[list[str], dict[str, str]]:
    """Numeric lot-size candidates from raw page text.

    Normalizes thousands commas, drops year-like numbers, keeps decimals,
    and converts 'N acre(s)' phrases to sqft. Returns (sorted_values,
    {value: display_label}).
    """
    t = re.sub(r"(?<=\d),(?=\d)", "", text)  # 15,000 -> 15000
    labels: dict[str, str] = {}
    for n in re.findall(r"\b\d+(?:\.\d+)?\b", t):
        if "." in n:
            continue  # section numbers (155.042), dimensions (37.5): never lot areas
        if len(n) == 4 and YEAR_MIN <= int(n) <= YEAR_MAX:
            continue  # almost certainly a year, not a lot size
        if len(n) < 4:
            continue  # setbacks/frontages, not lot areas (all true answers are 4+ digits)
        if n not in labels:
            labels[n] = f"{n} square feet"
    for m in re.finditer(r"\(?(\d+(?:\.\d+)?)\)?\s*acres?\b", t, re.I):
        sqft = float(m.group(1)) * SQFT_PER_ACRE
        v = str(int(sqft)) if sqft.is_integer() else str(sqft)
        labels.setdefault(v, f"{v} square feet (from '{m.group(0)}')")
    return sorted(labels, key=float), labels


def table_signals(t: str) -> int:
    """Count of lot-size-like values: 4+ digit numbers (excl. years) + acre phrases."""
    u = re.sub(r"(?<=\d),(?=\d)", "", t)
    n = sum(1 for x in re.findall(r"\b\d+\b", u)
            if len(x) >= 4 and not (len(x) == 4 and YEAR_MIN <= int(x) <= YEAR_MAX))
    return n + len(re.findall(r"\(?\d+(?:\.\d+)?\)?\s*acres?\b", t, re.I))


def find_row_pages(pdf: str, district_row: str, abb: str = "", top: int = 3) -> list[int]:
    """Find pages most likely to hold a district's table row (printed-vs-PDF fix).

    Ranks by (district signal, table signal): the abb (e.g. 'B-1') counts most
    since schedule tables abbreviate names; table signal = lot-size-like values.
    """
    base = district_row.split("(")[0].strip()
    words = [w.lower() for w in re.findall(r"[A-Za-z]+", base) if len(w) > 2]
    doc = fitz.open(pdf)
    scored = []
    for i, page in enumerate(doc):
        t = page.get_text()
        tl = t.lower()
        hits = sum(1 for w in words if w in tl)
        if abb:
            hits += 3 * len(re.findall(r"(?<![A-Za-z0-9])" + re.escape(abb.lower()) + r"(?![A-Za-z0-9])", tl))
        sig = table_signals(t)
        if hits and sig:
            scored.append((hits, sig, i + 1))
    scored.sort(key=lambda s: (s[0], s[1]), reverse=True)
    return [p for _, _, p in scored[:top]]


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-") or "row"


def row_context(md: str, abb: str) -> tuple[str, str]:
    """(header, row) of the OCR pipe-table row for a district code.

    Returns ('', '') when the code has no table row (narrative pages).
    Header = nearest preceding pipe line mentioning lot/area/district.
    """
    lines = md.splitlines()
    pat = re.compile(r"(?<![A-Za-z0-9])" + re.escape(abb) + r"(?![A-Za-z0-9])", re.I)
    for i, ln in enumerate(lines):
        s = ln.strip()
        if not (s.startswith("|") and pat.search(s)):
            continue
        hdr = ""
        for j in range(i - 1, max(-1, i - 8), -1):
            h = lines[j].strip()
            if h.startswith("|") and "---" not in h and re.search(r"lot|area|district|minimum", h, re.I):
                hdr = h
                break
        return hdr, s
    return "", ""


def ask(pdf: str, page_no: int, district_row: str, town: str | None = None,
        text: str | None = None, abb: str = "") -> dict:
    text = text if text is not None else page_text(pdf, page_no)
    hdr, row = row_context(text, abb) if abb else ("", "")
    if row:
        cands, labels = candidates(row)
        scope, scope_note = "row", f"row_text={row!r} header={hdr!r}"
    else:
        cands, labels = candidates(text)
        scope, scope_note = "page", "no table row for code; page-wide fallback"
    town = town or Path(pdf).stem
    logdir = Path(__file__).parent / "logs"
    logdir.mkdir(exist_ok=True)
    logfile = logdir / f"text_probe_{slug(town)}_p{page_no}_{slug(district_row)[:40]}.json"
    if not cands:
        # No spend: record the miss for failure analysis instead of a doomed 422.
        out = {"status": "no-candidates", "town": town, "pdf": pdf,
               "page": page_no, "district_row": district_row,
               "candidates": [], "request": None, "response": None}
        logfile.write_text(json.dumps(out, indent=2))
        print(json.dumps({"status": "no-candidates", "logged_to": str(logfile),
                          "hint": "lots likely worded in acres/decimals or wrong page"}))
        return out
    state: dict = {"district_row": district_row,
                     "page_text": text[:8000], "candidates": cands}
    if row:
        state["row_header"] = hdr
        state["row_text"] = row
        row_q = (f"Does `row_text` describe the district \"{district_row}\"? "
                 f"Answer by the row's leading label.")
        choice_q = (f"Which candidate is the minimum lot area in square feet "
                    f"for the district in `row_text`, reading `row_header` "
                    f"for the column meaning?")
    else:
        row_q = (f"Does `page_text` contain a table row for \"{district_row}\"? "
                 f"Schedule tables often abbreviate the district to its code "
                 f"(a row labeled \"AA\" is the row for \"AA (AA Residence)\").")
        choice_q = (f"Which candidate is the minimum lot area in square feet "
                    f"for \"{district_row}\" in `page_text`? "
                    f"Footnote digits glued to a number (e.g. 600001) "
                    f"mean the base number plus a footnote mark.")
    body = {
        "model": MODEL,
        "state": state,
        "questions": {
            "row_present": {"type": "noul", "instructions": row_q},
            "min_lot_area": {
                "type": "choice",
                "instructions": choice_q,
                "criteria": {f"v{c}": labels[c] for c in cands},
            },
        },
    }
    req = urllib.request.Request(
        API,
        data=json.dumps(body).encode(),
        headers={
            "Authorization": f"Bearer {load_key()}",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            resp = json.loads(r.read())
    except urllib.error.HTTPError as e:
        print(json.dumps({"status": "http-error", "code": e.code,
                          "logged_to": None,
                          "hint": "payload NOT logged with key; rerun with fixed candidates"}))
        raise SystemExit(f"API HTTP {e.code} (no log written, no retry)") from e
    out = {"status": "ok", "town": town, "candidates": cands, "scope": scope,
           "scope_note": scope_note, "request": body, "response": resp}
    logfile.write_text(json.dumps(out, indent=2))
    print(json.dumps(resp, indent=2))
    print(f"logged to {logfile}")
    return out


if __name__ == "__main__":
    pdf, page, row = sys.argv[1], int(sys.argv[2]), sys.argv[3]
    ask(pdf, page, row, sys.argv[4] if len(sys.argv) > 4 else None)
