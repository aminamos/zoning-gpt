"""Lightweight PyMuPDF navigation and page slicing (replaces Textract + Elasticsearch)."""

from __future__ import annotations

from pathlib import Path
import re
import fitz


def build_section_index(pdf_path: str | Path, keywords: list[str]) -> list[dict]:
    """Scan a PDF for pages matching section headers or keywords without external OCR."""
    doc = fitz.open(pdf_path)
    hits: list[dict] = []
    kw_upper = [k.upper() for k in keywords]
    for idx, page in enumerate(doc):
        lines = [ln.strip() for ln in page.get_text().splitlines() if ln.strip()]
        matched = [
            ln for ln in lines if any(k in ln.upper() for k in kw_upper)
        ]
        if matched:
            hits.append({"page": idx + 1, "matches": matched[:8]})
    return hits


def find_cross_references(pdf_path: str | Path, pages: list[int]) -> list[str]:
    """Extract 'See Section X.Y' or 'Schedule A' cross-references from candidate pages."""
    doc = fitz.open(pdf_path)
    refs: set[str] = set()
    pattern = re.compile(r"\b(?:Section|Schedule|Table)\s+[0-9A-Za-z]+(?:\.[0-9A-Za-z]+)*", re.I)
    for p in pages:
        if 1 <= p <= len(doc):
            for m in pattern.findall(doc[p - 1].get_text()):
                refs.add(m.strip())
    return sorted(refs)


def slice_pages(pdf_path: str | Path, pages: list[int], out_path: str | Path) -> Path:
    """Write a compact PDF slice containing only the requested 1-indexed pages for multimodal reading."""
    src = fitz.open(pdf_path)
    dst = fitz.open()
    for p in sorted(set(pages)):
        if 1 <= p <= len(src):
            dst.insert_pdf(src, from_page=p - 1, to_page=p - 1)
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    dst.save(out)
    return out
