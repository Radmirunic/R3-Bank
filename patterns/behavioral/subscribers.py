"""Concrete observers subscribed to the BankCore event bus.

NotificationObserver is where three patterns meet:
Observer (gets the event) → Factory Method (creates the client's channel) →
Decorator (masks data, marks security alerts, logs delivery).
"""

from __future__ import annotations

import random

from extensions import db
from models import AuditLog, Reward
from money import TIYN, fmt_kzt
from patterns.behavioral.observer import DomainEvent, Observer
from patterns.creational.factory_method import Message, creator_for
from patterns.structural.decorator import decorate
from patterns.tracer import PatternTrace


def _message_for(event: DomainEvent) -> tuple[Message, bool] | None:
    p = event.payload
    name = event.name
    if name == "transaction.completed":
        if p.get("direction") == "in":
            return Message(
                "Зачисление",
                f"+{fmt_kzt(p['amount'])} от {p['counterparty']}. Операция {p['txn_id']}.",
                "CREDIT",
            ), False
        fee = f", комиссия {fmt_kzt(p['fee'])}" if p.get("fee") else ""
        return Message(
            "Списание",
            f"−{fmt_kzt(p['amount'])} → {p['counterparty']}{fee}. Операция {p['txn_id']}.",
            "DEBIT",
        ), False
    if name == "transaction.blocked":
        return Message(
            "Операция заблокирована", "Перевод не выполнен. Деньги не списаны.", "SECURITY"
        ), True
    if name == "transaction.reversed":
        return Message(
            "Перевод отменён",
            f"{fmt_kzt(p['amount'])} по операции {p['txn_id']} возвращены.",
            "CREDIT",
        ), False
    if name == "card.status_changed":
        state = "заморожена" if p["frozen"] else "разморожена"
        return Message(f"Карта {state}", f"Ваша карта R3 •••• 9012 {state}.", "SECURITY"), True
    if name == "security.pin_failed":
        return Message(
            "Неверный PIN", f"Введён неверный PIN. Осталось попыток: {p['left']}.", "SECURITY"
        ), True
    if name == "user.registered":
        return Message(
            "Добро пожаловать в R3 Bank", "Счёт открыт. Бонус 1 000 ₸ уже в кошельке.", "INFO"
        ), False
    if name == "deposit.completed":
        return Message(
            "Пополнение", f"+{fmt_kzt(p['amount'])} с банковского счёта.", "CREDIT"
        ), False
    if name == "bill.paid":
        return Message(
            f"Оплачено: {p['operator']}",
            f"{fmt_kzt(p['amount'])}, операция {p['txn_id']}.",
            "DEBIT",
        ), False
    return None


class ManagerAlertObserver(Observer):
    name = "ManagerAlertObserver"

    def update(self, event):
        from shield import ManagerAlert

        p = event.payload
        db.session.add(
            ManagerAlert(
                owner=event.user.id,
                target=p["counterparty"],
                amount=p["amount"],
                kind="BLOCKED" if event.name == "transaction.blocked" else "COMPLETED",
                score=p["score"],
                reason=p["flags"],
                ref=p["txn_id"],
            )
        )
        PatternTrace.record("Observer", self.name, "Уведомление менеджеру")


class NotificationObserver(Observer):
    name = "NotificationObserver"

    def update(self, event: DomainEvent) -> None:
        built = _message_for(event)
        if not built or event.user is None:
            return
        message, security = built
        # Security alerts always go at least to the in-app feed; others use the client's channel.
        creator = creator_for(event.user.notify_channel)
        creator.deliver(event.user, message, wrap=lambda ch: decorate(ch, security=security))


class AuditLogObserver(Observer):
    """Append-only audit trail (NB RK information-security requirements)."""

    name = "AuditLogObserver"
    SEVERITY = {
        "transaction.blocked": "critical",
        "transaction.flagged": "warning",
        "security.pin_failed": "warning",
        "card.status_changed": "warning",
        "transaction.reversed": "warning",
    }

    def update(self, event: DomainEvent) -> None:
        if event.user is None or event.payload.get("direction") == "in":
            return
        p = event.payload
        parts = []
        if "txn_id" in p:
            parts.append(p["txn_id"])
        if "amount" in p:
            parts.append(
                fmt_kzt(p["amount"]) + (f" → {p['counterparty']}" if p.get("counterparty") else "")
            )
        if "score" in p:
            parts.append(f"риск {p['score']}")
        if "frozen" in p:
            parts.append("карта заморожена" if p["frozen"] else "карта активна")
        if "left" in p:
            parts.append(f"осталось попыток PIN: {p['left']}")
        details = " · ".join(parts)
        db.session.add(
            AuditLog(
                user_id=event.user.id,
                event=event.name,
                details=details[:255],
                severity=self.SEVERITY.get(event.name, "info"),
            )
        )
        PatternTrace.record("Observer", self.name, f"запись в журнал аудита: {event.name}")


class CashbackObserver(Observer):
    """Scratch card for merchant payments and bills ≥ 1 000 ₸ (was inline in the bills route)."""

    name = "CashbackObserver"

    def update(self, event: DomainEvent) -> None:
        p = event.payload
        if event.user is None or p.get("direction") == "in":
            return
        from flask import g, has_request_context

        if has_request_context() and getattr(g, "club", False):
            PatternTrace.record(
                "Observer", self.name, "R³ Club: процентный кешбэк вместо скретч-карты"
            )
            return
        if p.get("channel") in ("MERCHANT", "BILL") and p.get("amount", 0) >= 1000 * TIYN:
            amount = random.randint(12, 65) * TIYN
            db.session.add(
                Reward(
                    user_id=event.user.id,
                    title=f"Кешбэк: {p['counterparty']}",
                    subtitle="Сотрите, чтобы узнать сумму",
                    amount_tiyn=amount,
                )
            )
            p["reward"] = {
                "title": f"Кешбэк: {p['counterparty']}",
                "amount": amount / 100,
                "max_cashback": 65,
            }
            PatternTrace.record("Observer", self.name, "выдана скретч-карта с кешбэком")


class FraudStatsObserver(Observer):
    """Counters for the security dashboard (kept in the BankCore singleton)."""

    name = "FraudStatsObserver"
    KEYS = {
        "transaction.blocked": "blocked",
        "transaction.flagged": "flagged",
        "transaction.completed": "completed",
        "transaction.reversed": "reversed",
    }

    def __init__(self, stats: dict):
        self.stats = stats

    def update(self, event: DomainEvent) -> None:
        key = self.KEYS.get(event.name)
        if key and event.payload.get("direction") != "in":
            self.stats[key] = self.stats.get(key, 0) + 1


def wire(core) -> None:
    """Composition root for observers and gateways (runs once per BankCore)."""
    if core.wired:
        return
    from patterns.structural.adapter import default_gateways

    bus = core.event_bus
    notifier, audit, cashback = NotificationObserver(), AuditLogObserver(), CashbackObserver()
    stats = FraudStatsObserver(core.stats)
    alerts = ManagerAlertObserver()
    for ev in ("transaction.flagged", "transaction.blocked"):
        bus.subscribe(ev, alerts)
    for ev in (
        "transaction.completed",
        "transaction.flagged",
        "transaction.blocked",
        "transaction.reversed",
        "card.status_changed",
        "security.pin_failed",
        "user.registered",
        "deposit.completed",
        "bill.paid",
    ):
        bus.subscribe(ev, notifier)
    for ev in (
        "transaction.completed",
        "transaction.flagged",
        "transaction.blocked",
        "transaction.reversed",
        "card.status_changed",
        "security.pin_failed",
        "deposit.completed",
        "bill.paid",
    ):
        bus.subscribe(ev, audit)
    for ev in ("transaction.completed", "bill.paid"):
        bus.subscribe(ev, cashback)
    for ev in (
        "transaction.completed",
        "transaction.flagged",
        "transaction.blocked",
        "transaction.reversed",
    ):
        bus.subscribe(ev, stats)
    core.gateways = default_gateways()
    core.wired = True
