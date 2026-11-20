"""Structured output schema for NZA district-level zoning extraction."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Optional


@dataclass
class Provenance:
    """Exact source citation for an extracted regulatory value."""

    page: int
    section: str
    verbatim_quote: str
    cross_references: list[str] = field(default_factory=list)


@dataclass
class ExtractedField:
    """Single extracted regulatory field with normalized value and provenance."""

    value: Optional[str | int | float]
    unit: Optional[str] = None
    conditions: Optional[str] = None
    provenance: Optional[Provenance] = None


@dataclass
class DistrictExtraction:
    """Complete NZA extraction for a single zoning district."""

    town: str
    district_abb: str
    district: str
    district_page: Optional[int] = None
    min_lot_size: Optional[ExtractedField] = None
    min_unit_size: Optional[ExtractedField] = None
    max_height: Optional[ExtractedField] = None
    max_lot_coverage: Optional[ExtractedField] = None
    max_lot_coverage_pavement: Optional[ExtractedField] = None
    min_parking_spaces: Optional[ExtractedField] = None
    floor_to_area_ratio: Optional[ExtractedField] = None

    def to_dict(self) -> dict:
        return asdict(self)
