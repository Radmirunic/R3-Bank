"""STRATEGY — fee calculation.

Problem: the fee depends on the route (R3 client, merchant, other bank) and on
the speed the client picks for interbank transfers. An if/elif ladder in the
route would grow with every new tariff and mix pricing with transfer logic.

Solution: every tariff is a class with the same ``calculate()`` method. The
Builder receives the strategy and does not know which tariff it is. New
tariff = new class (Open/Closed principle).
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from money import TIYN, fmt_kzt
from patterns.tracer import PatternTrace


class FeeStrategy(ABC):
    code = "base"
    title = "Тариф"

    @abstractmethod
    def calculate(self, amount_tiyn: int) -> int: ...

    def describe(self) -> str:
        return self.title


class InternalTransferFee(FeeStrategy):
    code = "internal"
    title = "Перевод клиенту R3 — 0 ₸"

    def calculate(self, amount_tiyn: int) -> int:
        return 0


class MerchantPaymentFee(FeeStrategy):
    code = "merchant"
    title = "Оплата партнёру — 0 ₸ (комиссию платит магазин)"

    def calculate(self, amount_tiyn: int) -> int:
        return 0


class InterbankStandardFee(FeeStrategy):
    code = "standard"
    title = "В другой банк, стандартно — 0,3 %, мин. 50 ₸"

    def __init__(self, rate: float = 0.003, min_tiyn: int = 50 * TIYN):
        self.rate, self.min_tiyn = rate, min_tiyn

    def calculate(self, amount_tiyn: int) -> int:
        return max(self.min_tiyn, round(amount_tiyn * self.rate))


class InterbankInstantFee(FeeStrategy):
    code = "instant"
    title = "В другой банк, мгновенно — 1 %, мин. 150 ₸"

    def __init__(self, rate: float = 0.01, min_tiyn: int = 150 * TIYN):
        self.rate, self.min_tiyn = rate, min_tiyn

    def calculate(self, amount_tiyn: int) -> int:
        return max(self.min_tiyn, round(amount_tiyn * self.rate))


class FeeCalculator:
    """Context: holds a strategy and can switch it at runtime."""

    def __init__(self, strategy: FeeStrategy):
        self._strategy = strategy

    def set_strategy(self, strategy: FeeStrategy) -> None:
        self._strategy = strategy

    @property
    def strategy(self) -> FeeStrategy:
        return self._strategy

    def fee_for(self, amount_tiyn: int) -> int:
        fee = self._strategy.calculate(amount_tiyn)
        PatternTrace.record(
            "Strategy",
            type(self._strategy).__name__,
            f"{self._strategy.title}: комиссия {fmt_kzt(fee)} с {fmt_kzt(amount_tiyn)}",
        )
        return fee


def strategy_for(channel: str, speed: str = "standard", config=None) -> FeeStrategy:
    """Picks the tariff for a route. Config values come from the BankCore singleton."""
    if channel == "MERCHANT":
        return MerchantPaymentFee()
    if channel == "INTERBANK":
        if speed == "instant":
            return (
                InterbankInstantFee(
                    config.interbank_instant_rate, config.interbank_instant_min_tiyn
                )
                if config
                else InterbankInstantFee()
            )
        return (
            InterbankStandardFee(config.interbank_standard_rate, config.interbank_standard_min_tiyn)
            if config
            else InterbankStandardFee()
        )
    return InternalTransferFee()
