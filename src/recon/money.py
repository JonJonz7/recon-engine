"""Money handling. Amounts are Decimal quantized to cents. Floats are refused."""
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

CENT = Decimal("0.01")


def money(value) -> Decimal:
    if isinstance(value, float):
        raise TypeError("floats are not allowed for money; pass a string or Decimal")
    if isinstance(value, Decimal):
        d = value
    else:
        s = str(value).strip().replace(",", "").replace("$", "")
        if s.startswith("(") and s.endswith(")"):  # accounting negative: (12.50)
            s = "-" + s[1:-1]
        try:
            d = Decimal(s)
        except InvalidOperation:
            raise ValueError(f"not a money value: {value!r}") from None
    if not d.is_finite():
        raise ValueError(f"not a money value: {value!r}")
    return d.quantize(CENT, rounding=ROUND_HALF_UP)


def within_tolerance(actual: Decimal, target: Decimal, absolute: Decimal, percent: Decimal) -> bool:
    """True when |actual - target| is at most the larger of the absolute and percent limits.
    A difference exactly on the limit counts as within tolerance."""
    limit = max(absolute, (abs(target) * percent).quantize(CENT, rounding=ROUND_HALF_UP))
    return abs(actual - target) <= limit
