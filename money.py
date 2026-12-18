"""KZT amounts are stored in integer tiyn."""

from decimal import Decimal, InvalidOperation

TIYN = 100
MAX_TXN_TIYN = 10_000_000 * TIYN


def fmt_kzt(tiyn: int) -> str:
    whole, fraction = divmod(abs(tiyn), TIYN)
    grouped = f"{whole:,}".replace(",", " ")
    return ("-" if tiyn < 0 else "") + grouped + (f",{fraction:02d}" if fraction else "") + " ₸"


def to_tenge(tiyn: int) -> float:
    return (tiyn or 0) / TIYN


def parse_amount(raw, max_tiyn: int = MAX_TXN_TIYN, label: str = "Amount") -> int:
    try:
        value = Decimal(str(raw).strip())
    except InvalidOperation as exc:
        raise ValueError("Invalid amount format!") from exc
    if not value.is_finite() or not 1 <= value <= Decimal(max_tiyn) / TIYN:
        raise ValueError(f"{label} must be between 1 ₸ and {fmt_kzt(max_tiyn)}")
    if value != value.quantize(Decimal("0.01")):
        raise ValueError("Amount can have at most 2 decimal places.")
    return int(value * TIYN)
