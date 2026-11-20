"""Mistral OCR page helper with disk cache (never re-pay for a page). Key from .env."""

from __future__ import annotations

import base64
import io
import json
import os
import urllib.request
from pathlib import Path

import fitz

HERE = Path(__file__).parent
CACHE = HERE / "logs" / "ocr_cache"
CACHE.mkdir(parents=True, exist_ok=True)
API = "https://api.mistral.ai/v1/ocr"


def load_key() -> str:
    if os.environ.get("MISTRAL_API_KEY"):
        return os.environ["MISTRAL_API_KEY"]
    for line in (HERE.parents[1] / ".env").read_text().splitlines():
        if line.startswith("MISTRAL_API_KEY="):
            return line.split("=", 1)[1].strip()
    raise SystemExit("MISTRAL_API_KEY not set")


def ocr_page(pdf: str, page_no: int) -> str:
    """Markdown for one 1-indexed page, cached at logs/ocr_cache/<stem>_p<N>.md."""
    out = CACHE / f"{Path(pdf).stem}_p{page_no}.md"
    if out.exists():
        return out.read_text()
    src = fitz.open(pdf)
    if not 1 <= page_no <= len(src):
        raise SystemExit(f"page {page_no} out of range ({len(src)} pages)")
    buf = io.BytesIO()
    dst = fitz.open()
    dst.insert_pdf(src, from_page=page_no - 1, to_page=page_no - 1)
    dst.save(buf)
    body = {"model": "mistral-ocr-latest",
            "document": {"type": "document_url",
                         "document_url": "data:application/pdf;base64," +
                         base64.b64encode(buf.getvalue()).decode()},
            "include_image_base64": False}
    req = urllib.request.Request(API, data=json.dumps(body).encode(),
                                 headers={"Authorization": "Bearer " + load_key(),
                                          "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=180) as r:
        d = json.loads(r.read())
    md = "\n".join(p.get("markdown", "") for p in d.get("pages", []))
    out.write_text(md)
    print(f"ocr: {pdf} p{page_no} -> {out} ({d.get('usage_info')})")
    return md
