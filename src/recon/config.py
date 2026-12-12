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


class Cleaner(Strict):
    """One cleaning step on a raw value, applied in order before key cleanup and aliasing."""
    regex_sub: tuple[str, str] | None = None   # (pattern, replacement), case-insensitive
    regex_extract: str | None = None           # keep group 1 (or the whole match); no match -> blank
    zfill: int | None = None

    @model_validator(mode="after")
    def exactly_one(self):
        if sum(x is not None for x in (self.regex_sub, self.regex_extract, self.zfill)) != 1:
            raise ValueError("a cleaner sets exactly one of regex_sub, regex_extract, zfill")
        return self


class Exclude(Strict):
    """Rows matching this are out of scope (counted, not quarantined): self-pay, debits on a bank statement."""
    column: str
    equals: list[str] | None = None            # case-insensitive
    pattern: str | None = None                 # case-insensitive regex search
    blank: bool = False


class RateTable(Strict):
    file: str
    keys: dict[str, str]            # record field -> rate table column
    rate_column: str
    effective_from: str | None = None
    effective_to: str | None = None


class Side(Strict):
    file: str                                   # path or glob, relative to the config file
    format: Literal["csv", "xlsx", "x12_835"] | None = None   # default: from the file suffix
    x12_table: Literal["lines", "payments"] = "lines"
    map: dict[str, str | list[str]]             # record field -> column, "=constant", or list (composite key)
    rate_table: RateTable | None = None
    clean: dict[str, list[Cleaner]] = {}
    aliases: dict[str, str] = {}                # record field -> CSV with columns raw,canonical
    exclude: list[Exclude] = []
    date_formats: list[str] | None = None
    keep_columns: list[str] = []                # unmapped columns kept in Record.extra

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
    allow_negative_expected: bool = False

    @field_validator("labels")
    @classmethod
    def known_labels(cls, v):
        bad = set(v) - set(LABELS)
        if bad:
            raise ValueError(f"unknown labels: {sorted(bad)}")
        return v


class Monitor(Strict):
    group_by: list[str] = ["party", "item_code"]
    min_weeks: int = 8          # baseline length
    z: float = 4.0              # how unusual a week must be
    min_change: float = 0.02    # and by at least this much (2 points of pay ratio)
    min_lines: int = 20         # ignore thin weeks
    consecutive: int = 2        # weeks in a row before alarming


class Report(Strict):
    top_n: int = 25


class Config(Strict):
    industry: str
    date_formats: list[str] = ["%Y-%m-%d"]
    inputs: dict[Literal["expected", "actual"], Side]
    match: Match
    classify: Classify = Classify()
    monitor: Monitor | None = None
    report: Report = Report()
    base_dir: Path = Path(".")

    @model_validator(mode="after")
    def both_sides(self):
        if set(self.inputs) != {"expected", "actual"}:
            raise ValueError("inputs needs both expected and actual")
        return self

    def path(self, rel: str) -> Path:
        return (self.base_dir / rel).resolve()

    def files(self, rel: str) -> list[Path]:
        p = self.base_dir / rel
        if any(ch in rel for ch in "*?["):
            found = sorted(x.resolve() for x in p.parent.glob(p.name))
            if not found:
                raise FileNotFoundError(f"no files match {p}")
            return found
        return [p.resolve()]

    def label(self, canonical: str) -> str:
        return self.classify.labels.get(canonical, canonical)


def load_config(path: str | Path) -> Config:
    path = Path(path)
    data = yaml.safe_load(path.read_text())
    if not isinstance(data, dict):
        raise ValueError(f"{path}: config must be a mapping")
    data["base_dir"] = path.parent
    return Config.model_validate(data)
