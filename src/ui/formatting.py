"""Backwards-compatible UI re-export shim for pure formatting helpers in src.utils.formatting."""

from __future__ import annotations

from src.utils.formatting import (
    DEFAULT_WEIGHT_UNIT,
    GRAMS_PER_OZ,
    OZ_PER_LB,
    PRIMARY_UNIT_STATE_KEY,
    VALID_WEIGHT_UNITS,
    format_carp_ratio,
    format_duration,
    format_time_window,
    format_weight,
    get_primary_weight_unit,
    grams_to_kg,
    grams_to_lb_oz,
    kg_to_grams,
    lb_oz_to_grams,
    normalize_weight_unit,
)

__all__ = [
    "DEFAULT_WEIGHT_UNIT",
    "GRAMS_PER_OZ",
    "OZ_PER_LB",
    "PRIMARY_UNIT_STATE_KEY",
    "VALID_WEIGHT_UNITS",
    "format_carp_ratio",
    "format_duration",
    "format_time_window",
    "format_weight",
    "get_primary_weight_unit",
    "grams_to_kg",
    "grams_to_lb_oz",
    "kg_to_grams",
    "lb_oz_to_grams",
    "normalize_weight_unit",
]
