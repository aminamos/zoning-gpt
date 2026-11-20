"""Score modern DistrictExtraction JSON results against data/ground_truth.csv."""

from __future__ import annotations

import csv
import json
from pathlib import Path
import sys


FIELDS = [
    ("min_lot_size", "min_lot_size_gt", "min_lot_size_gt_orig", "min_lot_size_page_gt"),
    ("min_unit_size", "min_unit_size_gt", "min_unit_size_gt_orig", "min_unit_size_page_gt"),
    ("max_height", "max_height_gt", "max_height_gt_orig", "max_height_page_gt"),
    ("max_lot_coverage", "max_lot_coverage_gt", "max_lot_coverage_gt_orig", "max_lot_coverage_page_gt"),
    ("max_lot_coverage_pavement", "max_lot_coverage_pavement_gt", "max_lot_coverage_pavement_gt_orig", "max_lot_coverage_pavement_page_gt"),
    ("min_parking_spaces", "min_parking_spaces_gt", "min_parking_spaces_gt_orig", "min_parking_spaces_page_gt"),
    ("floor_to_area_ratio", "floor_to_area_ratio_gt", "floor_to_area_ratio_gt_orig", "floor_to_area_ratio_page_gt"),
]


def score_extraction(extraction: dict, gt_path: str | Path = "data/ground_truth.csv") -> dict:
    """Compare one extracted district dict against its ground_truth.csv row."""
    town = extraction["town"]
    abb = extraction["district_abb"]
    with open(gt_path, newline="", encoding="utf-8") as f:
        rows = [r for r in csv.DictReader(f) if r["town"] == town and r["district_abb"] == abb]
    if not rows:
        raise ValueError(f"No ground truth row found for {town} / {abb}")
    gt = rows[0]

    results = []
    matched = 0
    total = 0
    for field_name, gt_col, gt_orig_col, gt_page_col in FIELDS:
        gt_val = (gt.get(gt_col) or "").strip()
        gt_orig = (gt.get(gt_orig_col) or "").strip()
        gt_page = (gt.get(gt_page_col) or "").strip()
        if not gt_val and not gt_orig:
            continue
        total += 1
        pred = extraction.get(field_name) or {}
        pred_val = str(pred.get("value", "")).strip()
        pred_cond = str(pred.get("conditions") or "").strip()
        pred_page = str((pred.get("provenance") or {}).get("page", "")).strip()

        target = gt_val or gt_orig
        is_match = bool(pred_val) and (
            (pred_val == target)
            or (gt_val and gt_val in pred_val)
            or (gt_orig and pred_val in gt_orig)
        )
        if is_match:
            matched += 1
        results.append({
            "field": field_name,
            "gt": gt_val or gt_orig,
            "gt_orig": gt_orig,
            "gt_page": gt_page,
            "pred": pred_val,
            "pred_conditions": pred_cond,
            "pred_page": pred_page,
            "match": is_match,
        })

    return {
        "town": town,
        "district_abb": abb,
        "matched": matched,
        "total_annotated": total,
        "accuracy": round(matched / total, 4) if total else None,
        "fields": results,
    }


if __name__ == "__main__":
    data = json.loads(Path(sys.argv[1]).read_text())
    print(json.dumps(score_extraction(data), indent=2))
