"""Score REAL text-first probe logs against data/ground_truth.csv.

Reads zoning/modern/logs/text_probe_*.json (written by ts_text_probe.py),
converts each Jev Choice answer into a one-field extraction, gates on the
companion Noul (row_present), and scores via eval_gt.score_extraction.

Noul gates: >0.7 yes (score the choice), <0.3 no (row absent -> field
counted as predicted-absent), in-between -> human review (not scored).
Legacy zoning/modern/examples/ JSONs were fabricated and are ignored;
this scorer refuses to read that directory.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

from eval_gt import score_extraction

LOG_GLOB = "text_probe_*.json"
YES = 0.7
NO = 0.3


def gt_rows(gt_path: Path) -> list[dict]:
    with open(gt_path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def match_abb(town: str, district_row: str, rows: list[dict]) -> str | None:
    base = district_row.split("(")[0].strip().lower()
    town_rows = [r for r in rows if r["town"].lower() == town.lower()]
    for r in town_rows:
        if base in (r["district"].strip().lower(), r["district_abb"].strip().lower()):
            return r["district_abb"]
    for r in town_rows:
        d = r["district"].strip().lower()
        if base.startswith(d) or d.startswith(base):
            return r["district_abb"]
    return None


def log_to_extraction(log: dict, town: str, abb: str | None) -> dict:
    resp = log["response"]["answers"]
    choice = resp["min_lot_area"]["choice"]  # e.g. "v60000"
    value = choice[1:] if choice.startswith("v") else choice
    return {
        "town": town,
        "district_abb": abb or "UNKNOWN",
        "district": log["request"]["state"]["district_row"],
        "min_lot_size": {"value": value, "provenance": {"page": -1}},
    }


def main() -> None:
    here = Path(__file__).parent
    if (here / "examples").exists():
        print(json.dumps({
            "error": "legacy examples/ directory present but ignored "
                     "(fabricated outputs). Delete it to avoid confusion.",
        }, indent=2))
    logs = sorted(((here / "logs").glob(LOG_GLOB) if (here / "logs").exists() else []),
                  key=lambda f: f.stat().st_mtime, reverse=True)  # newest wins per (town, abb)
    if not logs:
        print(json.dumps({
            "overall_matched": 0, "overall_total_fields": 0,
            "overall_accuracy": None, "districts": [],
            "note": "no real probe logs yet; run ts_text_probe.py first",
        }, indent=2))
        return
    gt_path = here.parents[1] / "data" / "ground_truth.csv"
    rows = gt_rows(gt_path)
    total_matched = total_fields = total_tokens = 0
    seen: dict[tuple[str, str], float] = {}
    needs_review: list[str] = []
    summary = []
    for lf in logs:
        log = json.loads(lf.read_text())
        town = log.get("town") or lf.stem.replace("text_probe_", "").rsplit("_p", 1)[0]
        if log.get("status") == "no-candidates" or log.get("response") is None:
            summary.append({"file": lf.name, "town": town, "status": "no-candidates",
                            "district_row": log.get("district_row"),
                            "page": log.get("page")})
            continue
        district_row = log["request"]["state"]["district_row"]
        abb = match_abb(town, district_row, rows)
        noul = log["response"]["answers"]["row_present"]["noul"]
        usage = log["response"].get("usage", {})
        total_tokens += usage.get("input_tokens", 0) + usage.get("output_tokens", 0)
        if abb is None:
            summary.append({"file": lf.name, "status": "unmapped-row",
                            "district_row": district_row})
            continue
        if noul < NO:
            summary.append({"file": lf.name, "town": town,
                            "district_abb": abb, "status": "row-absent-by-noul",
                            "noul": noul})
            continue
        if noul <= YES:
            needs_review.append(lf.name)
            summary.append({"file": lf.name, "town": town,
                            "district_abb": abb, "status": "human-review",
                            "noul": noul})
            continue
        key = (town, abb)
        if key in seen and seen[key] >= lf.stat().st_mtime:
            summary.append({"file": lf.name, "town": town,
                            "district_abb": abb, "status": "superseded"})
            continue
        seen[key] = lf.stat().st_mtime
        res = score_extraction(log_to_extraction(log, town, abb),
                               gt_path=str(gt_path))
        total_matched += res["matched"]
        total_fields += res["total_annotated"]
        summary.append({"file": lf.name, "town": town, "district_abb": abb,
                        "status": "scored", "noul": noul,
                        "matched": res["matched"],
                        "total": res["total_annotated"],
                        "accuracy": res["accuracy"]})
    print(json.dumps({
        "overall_matched": total_matched,
        "overall_total_fields": total_fields,
        "overall_accuracy": round(total_matched / total_fields, 4) if total_fields else None,
        "total_tokens": total_tokens,
        "needs_review": needs_review,
        "districts": summary,
    }, indent=2))


if __name__ == "__main__":
    main()
