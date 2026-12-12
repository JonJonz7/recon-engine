"""Per-industry config, validated on load. Unknown keys are errors."""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from .record import RECORD_FIELDS

LABELS = ("reversal", "duplicate", "missing_actual", "missing_expected", "timing",
          "denial", "short_pay", "overpay", "within_tolerance", "pending")
BREAK_LABELS = ("duplicate", "missing_actual", "missing_expected", "timing", "denial", "short_pay", "overpay")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RateTable(Strict):
    file: str
    keys: dict[str, str]            # record field -> rate table column
    rate_column: str


class Side(Strict):
    file: str
    map: dict[str, str | list[str]]  # record field -> column (list = joined composite key)
    rate_table: RateTable | None = None

    @field_validator("map")
    @classmethod
    def known_fields(cls, v):
        bad = set(v) - RECORD_FIELDS
        if bad:
            raise ValueError(f"unknown record fields in map: {sorted(bad)}")
        if "record_id" not in v:
            raise ValueError("map must set record_id")
        return v


def _no_float(v):
    if isinstance(v, float):
        raise ValueError("write money tolerances as quoted strings, e.g. \"1.00\"")
    return v


class Tolerance(Strict):
    absolute: Decimal
    percent: Decimal
    _check = field_validator("absolute", "percent", mode="before")(_no_float)


class Match(Strict):
    keys: list[str]
    amount_tolerance: Tolerance
    date_tolerance_days: int = 3
    timing_window_days: int = 30
    allow_one_to_many: bool = True

    @field_validator("keys")
    @classmethod
    def known_keys(cls, v):
        bad = set(v) - RECORD_FIELDS
        if bad:
            raise ValueError(f"unknown match keys: {sorted(bad)}")
        return v


class Classify(Strict):
    labels: dict[str, str] = {}
    delay_days_before_missing: int = 45
    non_denial_codes: list[str] = []   # prefixes that never make a zero-pay a denial
    duplicate_keys: list[str] = ["party", "item_code", "date", "amount", "group_key", "reference_id"]

    @field_validator("labels")
    @classmethod
    def known_labels(cls, v):
        bad = set(v) - set(LABELS)
        if bad:
            raise ValueError(f"unknown labels: {sorted(bad)}")
        return v


class Report(Strict):
    top_n: int = 25


class Config(Strict):
    industry: str
    date_format: str = "%Y-%m-%d"
    inputs: dict[Literal["expected", "actual"], Side]
    match: Match
    classify: Classify = Classify()
    report: Report = Report()
    base_dir: Path = Path(".")

    @model_validator(mode="after")
    def both_sides(self):
        if set(self.inputs) != {"expected", "actual"}:
            raise ValueError("inputs needs both expected and actual")
        return self

    def path(self, rel: str) -> Path:
        return (self.base_dir / rel).resolve()

    def label(self, canonical: str) -> str:
        return self.classify.labels.get(canonical, canonical)


def load_config(path: str | Path) -> Config:
    path = Path(path)
    data = yaml.safe_load(path.read_text())
    if not isinstance(data, dict):
        raise ValueError(f"{path}: config must be a mapping")
    data["base_dir"] = path.parent
    return Config.model_validate(data)
