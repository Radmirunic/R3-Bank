"""CHAIN OF RESPONSIBILITY — anti-fraud pipeline.

Problem: topic No. 23 requires "transaction validation and fraud detection
rules". Putting all rules in one function gives a long if-chain that cannot be
reordered, switched off or unit-tested rule by rule.

Solution: each rule is a handler with ``set_next()``. A handler evaluates its
own rule, adds points to the risk score and passes the request on. A hard rule
(daily limit) stops the chain immediately. Final verdict:
30+ manager alert, 60+ review before settlement, 80+ block.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime

from money import TIYN, fmt_kzt
from patterns.tracer import PatternTrace

ALLOW, REVIEW, BLOCK, DECLINE = "ALLOW", "REVIEW", "BLOCK", "DECLINE"


@dataclass
class RiskContext:
    """Everything the rules need, collected once by the Facade (rules stay DB-free)."""

    amount_tiyn: int
    wallet_balance_tiyn: int
    spent_today_tiyn: int
    daily_limit_tiyn: int
    recent_outgoing_count: int  # in the velocity window
    is_new_recipient: bool
    is_external: bool
    local_time: datetime
    purchase: bool = False
    night_count: int = 0
    median_tiyn: int = 0
    incoming_tiyn: int = 0
    watch: str = ""


@dataclass
class RiskAssessment:
    score: int = 0
    flags: list[str] = field(default_factory=list)
    hard_stop: str | None = None
    verdict: str = ALLOW
    checked_by: list[str] = field(default_factory=list)

    def add(self, points: int, flag: str) -> None:
        self.score += points
        self.flags.append(f"{flag} (+{points})")

    def as_dict(self) -> dict:
        return {
            "score": self.score,
            "flags": self.flags,
            "verdict": self.verdict,
            "hard_stop": self.hard_stop,
            "checked_by": self.checked_by,
        }


class FraudHandler(ABC):
    title = "Правило"

    def __init__(self, config):
        self.config = config
        self._next: FraudHandler | None = None

    def set_next(self, handler: "FraudHandler") -> "FraudHandler":
        self._next = handler
        return handler  # allows a.set_next(b).set_next(c)

    def handle(self, ctx: RiskContext, risk: RiskAssessment) -> RiskAssessment:
        before = risk.score
        self.check(ctx, risk)
        risk.checked_by.append(type(self).__name__)
        delta = risk.score - before
        PatternTrace.record(
            "Chain of Responsibility",
            type(self).__name__,
            f"{self.title}: "
            + (
                f"СТОП — {risk.hard_stop}"
                if risk.hard_stop
                else (f"+{delta} риск" if delta else "ок")
            ),
        )
        if risk.hard_stop:
            return risk
        if self._next:
            return self._next.handle(ctx, risk)
        return risk

    @abstractmethod
    def check(self, ctx: RiskContext, risk: RiskAssessment) -> None: ...


class DailyLimitHandler(FraudHandler):
    title = "Дневной лимит"

    def check(self, ctx, risk):
        if ctx.spent_today_tiyn + ctx.amount_tiyn > ctx.daily_limit_tiyn:
            risk.hard_stop = (
                f"превышен дневной лимит {fmt_kzt(ctx.daily_limit_tiyn)} "
                f"(уже потрачено {fmt_kzt(ctx.spent_today_tiyn)})"
            )


class LargeAmountHandler(FraudHandler):
    title = "Крупная сумма"

    def check(self, ctx, risk):
        if ctx.amount_tiyn >= self.config.large_amount_tiyn:
            risk.add(30, f"крупная сумма ≥ {fmt_kzt(self.config.large_amount_tiyn)}")


class AccountDrainHandler(FraudHandler):
    title = "Опустошение счёта"

    def check(self, ctx, risk):
        if (
            ctx.amount_tiyn >= 1_500_000 * TIYN
            and ctx.amount_tiyn >= ctx.wallet_balance_tiyn * self.config.drain_ratio
        ):
            risk.add(30, f"списывается ≥ {int(self.config.drain_ratio * 100)}% баланса")


class VelocityHandler(FraudHandler):
    title = "Частота операций"

    def check(self, ctx, risk):
        if not ctx.purchase and ctx.recent_outgoing_count >= self.config.velocity_max_count:
            risk.add(
                35, f"{ctx.recent_outgoing_count} перевода за {self.config.velocity_window_min} мин"
            )


class NewRecipientHandler(FraudHandler):
    title = "Новый получатель"

    def check(self, ctx, risk):
        if ctx.is_new_recipient and not ctx.purchase:
            risk.add(15, "первый перевод этому получателю")


class ExternalTransferHandler(FraudHandler):
    title = "Перевод в другой банк"

    def check(self, ctx, risk):
        if ctx.is_external:
            risk.add(10, "деньги уходят за пределы R3")


class NightTimeHandler(FraudHandler):
    title = "Ночное время"

    def check(self, ctx, risk):
        h = ctx.local_time.hour
        if (
            not ctx.purchase
            and ctx.night_count >= 3
            and self.config.night_start_hour <= h < self.config.night_end_hour
        ):
            risk.add(20, f"ночная операция ({ctx.local_time:%H:%M} по Алматы)")


class ProfileHandler(FraudHandler):
    title = "Отклонение от привычных сумм"

    def check(self, ctx, risk):
        if (
            not ctx.purchase
            and ctx.median_tiyn
            and ctx.amount_tiyn >= max(100_000 * TIYN, ctx.median_tiyn * 5)
        ):
            risk.add(20, "сумма в 5 раз выше обычной или больше")


class TransitHandler(FraudHandler):
    title = "Быстрый вывод поступлений"

    def check(self, ctx, risk):
        if (
            not ctx.purchase
            and ctx.incoming_tiyn >= 1_500_000 * TIYN
            and ctx.amount_tiyn >= ctx.incoming_tiyn * 0.9
        ):
            risk.add(25, "быстрый вывод крупного поступления за 30 минут")


class WatchHandler(FraudHandler):
    title = "Метки R³ Shield"

    def check(self, ctx, risk):
        if "deny" in ctx.watch:
            risk.add(100, "участник в локальном стоп-листе")
        elif "report" in ctx.watch:
            risk.add(60, "жалоба на участника, нужна проверка")
        elif "gaming" in ctx.watch:
            risk.add(35, "метка игрового сервиса")


class FraudDetectionChain:
    """Builds the chain once and returns the final verdict."""

    def __init__(self, config):
        self.config = config
        self.head = DailyLimitHandler(config)
        (
            self.head.set_next(LargeAmountHandler(config))
            .set_next(AccountDrainHandler(config))
            .set_next(VelocityHandler(config))
            .set_next(NewRecipientHandler(config))
            .set_next(ExternalTransferHandler(config))
            .set_next(NightTimeHandler(config))
            .set_next(ProfileHandler(config))
            .set_next(TransitHandler(config))
            .set_next(WatchHandler(config))
        )

    def evaluate(self, ctx: RiskContext) -> RiskAssessment:
        risk = self.head.handle(ctx, RiskAssessment())
        risk.score = min(100, risk.score)
        if risk.hard_stop:
            risk.verdict = DECLINE
        elif risk.score >= self.config.block_score:
            risk.verdict = BLOCK
        elif risk.score >= 60:
            risk.verdict = "HOLD"
        elif risk.score >= self.config.review_score:
            risk.verdict = REVIEW
        else:
            risk.verdict = ALLOW
        PatternTrace.record(
            "Chain of Responsibility",
            "FraudDetectionChain",
            f"итог: риск {risk.score} → {risk.verdict}",
        )
        return risk
