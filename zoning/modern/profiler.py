"""Doc profiles: deterministic per-PDF facts, built WITHOUT ground-truth values.

A profile records how a municipality writes its code so probes can ask better
questions: district code<->name aliases as printed, lot-size unit convention,
and which pages hold each district's schedule row. Built only from document
text plus the district roster (codes + names, never lot values), so profiles
generalize to new docs and cannot overfit answers. Stored in logs/profiles/.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import fitz

HERE = Path(__file__).parent
PROFILES = HERE / "logs" / "profiles"
PROFILES.mkdir(parents=True, exist_ok=True)


def abb_hits(text: str, abb: str) -> int:
    return len(re.findall(r"(?<![A-Za-z0-9])" + re.escape(abb.lower()) +
                          r"(?![A-Za-z0-9])", text.lower()))


def number_signals(text: str) -> int:
    u = re.sub(r"(?<=\d),(?=\d)", "", text)
    n = sum(1 for x in re.findall(r"\b\d+\b", u) if len(x) >= 4)
    return n + len(re.findall(r"\(?\d+(?:\.\d+)?\)?\s*acres?\b", text, re.I))


def alias_variants(full_text: str, abb: str, district: str) -> list[str]:
    """Name forms the doc itself uses for a district (code first)."""
    out = [abb]
    if district not in out:
        out.append(district)
    zoned = f"{district} Zone"
    if zoned not in out:
        out.append(zoned)
    # Expansions the doc prints, e.g. "AA (AA Residence)" or "AA Residence (AA)".
    for m in re.finditer(re.escape(abb) + r"\s*\(([^)]{2,60})\)", full_text):
        cand = m.group(1).strip()
        if cand and cand not in out:
            out.append(cand)
    for m in re.finditer(r"\(([^)]{2,10})\)\s*" + re.escape(district), full_text):
        cand = m.group(1).strip()
        if cand and cand not in out:
            out.append(cand)
    return out


def unit_convention(full_text: str) -> dict:
    acres = len(re.findall(r"\(?\d+(?:\.\d+)?\)?\s*acres?\b", full_text, re.I))
    u = re.sub(r"(?<=\d),(?=\d)", "", full_text)
    sqft = len(re.findall(r"\b\d{4,}\b\s*(?:sq\.?\s*ft\.?|square feet|SF\b)", u, re.I))
    conv = "mixed"
    if acres and not sqft:
        conv = "acres"
    elif sqft and not acres:
        conv = "sqft"
    return {"convention": conv, "acre_mentions": acres, "sqft_mentions": sqft}


def build_profile(pdf: str, town: str, roster: list[dict]) -> dict:
    """roster: [{abb, district}] — names only, never lot values."""
    doc = fitz.open(pdf)
    pages = [p.get_text() for p in doc]
    full = "\n".join(pages)
    districts = {}
    for r in roster:
        abb, district = r["abb"], r["district"]
        tp = [i + 1 for i, t in enumerate(pages)
              if abb_hits(t, abb) and number_signals(t) >= 2]
        districts[abb] = {"aliases": alias_variants(full, abb, district),
                           "table_pages": tp}
    prof = {"town": town, "pdf": Path(pdf).name, "pages": len(doc),
            "units": unit_convention(full), "districts": districts}
    out = PROFILES / f"{town}.json"
    out.write_text(json.dumps(prof, indent=2))
    return prof


def load_profile(town: str) -> dict | None:
    f = PROFILES / f"{town}.json"
    return json.loads(f.read_text()) if f.exists() else None
