"""Live probe: TypeSafe Jev image questions against a rendered zoning-code page.

Pattern: "select instead of generate". PyMuPDF supplies candidate values from the
page's text layer; Jev looks at the rendered page image and picks which candidate
answers the question. A Box + companion Noul shows where it looked.
"""

from __future__ import annotations

import base64
import json
import os
import re
import sys
import urllib.request
import uuid
from pathlib import Path

import fitz

API = "https://api.typesafe.ai/v1/systemone"


def load_key() -> str:
    if os.environ.get("TYPESAFE_API_KEY"):
        return os.environ["TYPESAFE_API_KEY"]
    for line in (Path(__file__).resolve().parents[2] / ".env").read_text().splitlines():
        if line.startswith("TYPESAFE_API_KEY="):
            return line.split("=", 1)[1].strip()
    raise SystemExit("TYPESAFE_API_KEY not set")


def render_page(pdf: str, page_no: int) -> tuple[bytes, tuple[int, int]]:
    """Render a 1-indexed page to PNG with longest side <= 1568 px (API limit)."""
    page = fitz.open(pdf)[page_no - 1]
    zoom = 1568 / max(page.rect.width, page.rect.height)
    pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom))
    return pix.tobytes("png"), (pix.width, pix.height)


def candidates(pdf: str, page_no: int) -> list[str]:
    text = fitz.open(pdf)[page_no - 1].get_text()
    nums = re.findall(r"\b\d{4,6}\b", text)
    return sorted(set(nums), key=int)


def ask(pdf: str, page_no: int, district_row: str) -> dict:
    png, size = render_page(pdf, page_no)
    ref = f"{uuid.uuid4()}-page"
    cands = candidates(pdf, page_no)
    body = {
        "model": "jev-1.14.0",
        "state": {"page": ref},
        "assets": {ref: {"type": "image", "format": "png",
                         "data_base64": base64.b64encode(png).decode()}},
        "questions": {
            "row_present": {
                "type": "noul",
                "instructions": f"Does the table in `page` have a row for \"{district_row}\"?",
            },
            "row_box": {
                "type": "box",
                "instructions": f"the table row labeled \"{district_row}\" in `page`",
            },
            "min_lot_area": {
                "type": "choice",
                "instructions": (
                    f"In `page`, what is the minimum lot area in square feet for the row "
                    f"\"{district_row}\"?"
                ),
                "criteria": {f"v{c}": f"{int(c):,} square feet" for c in cands},
            },
        },
    }
    req = urllib.request.Request(
        API,
        data=json.dumps(body).encode(),
        headers={
            "Authorization": f"Bearer {load_key()}",
            "Content-Type": "application/json",
            "TypeSafe-Danger-Zone-Images": "true",
        },
    )
    with urllib.request.urlopen(req, timeout=60) as r:
        resp = json.loads(r.read())
    return {"image_px": size, "candidates": cands, "response": resp}


if __name__ == "__main__":
    pdf, page, row = sys.argv[1], int(sys.argv[2]), sys.argv[3]
    print(json.dumps(ask(pdf, page, row), indent=2))
