"""FACADE — BankingFacade.

Problem: one transfer touches 11 collaborating objects (core, proxy, builder,
fee strategy, fraud chain, lifecycle, command, gateway, event bus, channel
factory, decorators). If every Flask route wired them itself, routes would
again become 100-line functions coupled to every subsystem.

Solution: a facade with a few business-level methods (transfer, interbank,
deposit, pay_bill, reverse, card_details). Routes call one method; the facade
orchestrates the subsystems in the right order. The subsystems stay usable
on their own (tests call them directly).

Transfer pipeline:
Singleton → Facade → Proxy → Builder(+Strategy) → Chain of Responsibility →
State → Command(→Proxy, →Adapter) → State → Observer → Factory Method → Decorator
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
from statistics import median

from sqlalchemy import func, or_

from extensions import db
from models import Transaction, User, utcnow
from money import fmt_kzt
from patterns.behavioral.chain import (
    BLOCK,
    DECLINE,
    REVIEW,
    DailyLimitHandler,
    FraudDetectionChain,
    RiskContext,
)
from patterns.behavioral.command import (
    BillPaymentCommand,
    DepositCommand,
    InterbankTransferCommand,
    TransferCommand,
)
from patterns.behavioral.observer import DomainEvent
from patterns.behavioral.state import TransactionLifecycle
from patterns.behavioral.strategy import strategy_for
from patterns.behavioral.subscribers import wire
from patterns.creational.builder import TransactionBuilder
from patterns.creational.factory_method import CREATORS
from patterns.creational.singleton import BankCore
from patterns.errors import BankError
from patterns.structural.adapter import IBAN_RE
from patterns.structural.proxy import SecureWalletProxy
from patterns.tracer import PatternTrace
from shield import check_hold, digest

OUTGOING_CHANNELS = (
    Transaction.CH_INTERNAL,
    Transaction.CH_MERCHANT,
    Transaction.CH_INTERBANK,
    Transaction.CH_BILL,
)


@dataclass
class OperationResult:
    status: str
    txn: Transaction | None = None
    fee_tiyn: int = 0
    risk: dict = field(default_factory=dict)
    message: str = ""
    reward: dict | None = None


class BankingFacade:
    def __init__(self):
        self.core = BankCore()
        wire(self.core)
        self.chain = FraudDetectionChain(self.core.config)

    # ------------------------------------------------------------------ helpers
    def _enter(self, operation: str) -> None:
        PatternTrace.record(
            "Facade",
            "BankingFacade",
            f"{operation}: единая точка входа, контроллер не знает подсистем",
        )

    def _proxy(self, owner, actor) -> SecureWalletProxy:
        return SecureWalletProxy(owner, actor, max_pin_attempts=self.core.config.max_pin_attempts)

    def _publish(self, name: str, user, **payload) -> dict:
        self.core.event_bus.publish(DomainEvent(name, user, payload))
        return payload

    def _local_midnight_utc(self):
        off = timedelta(hours=self.core.config.utc_offset_hours)
        local = utcnow() + off
        return local.replace(hour=0, minute=0, second=0, microsecond=0) - off

    def _risk_context(self, sender, amount_tiyn: int, receiver=None, iban=None) -> RiskContext:
        cfg = self.core.config
        mine = Transaction.query.filter(
            Transaction.sender_id == sender.id, Transaction.channel.in_(OUTGOING_CHANNELS)
        )
        spent_today = (
            mine.filter(
                Transaction.status == "COMPLETED",
                Transaction.timestamp >= self._local_midnight_utc(),
            )
            .with_entities(
                func.coalesce(func.sum(Transaction.amount_tiyn + Transaction.fee_tiyn), 0)
            )
            .scalar()
        )
        window_start = utcnow() - timedelta(minutes=cfg.velocity_window_min)
        transfers = mine.filter(Transaction.channel.in_(("INTERNAL", "INTERBANK")))
        history = transfers.filter(Transaction.status == "COMPLETED")
        typical = [
            r[0]
            for r in history.order_by(Transaction.timestamp.desc())
            .with_entities(Transaction.amount_tiyn)
            .limit(20)
        ]
        nights = history.filter(Transaction.timestamp >= self._local_midnight_utc()).count()
        inbound = Transaction.query.filter(
            Transaction.receiver_id == sender.id,
            Transaction.status == "COMPLETED",
            Transaction.channel.in_(("INTERNAL", "DEPOSIT")),
            Transaction.timestamp >= utcnow() - timedelta(minutes=30),
        )
        incoming = inbound.with_entities(func.sum(Transaction.amount_tiyn)).scalar() or 0
        recent = transfers.filter(
            Transaction.status.in_(("COMPLETED", "BLOCKED")), Transaction.timestamp >= window_start
        ).count()
        if receiver is not None:
            known = mine.filter(
                Transaction.receiver_id == receiver.id, Transaction.status == "COMPLETED"
            ).count()
        else:
            known = mine.filter(
                Transaction.iban_digest == digest(iban), Transaction.status == "COMPLETED"
            ).count()
        return RiskContext(
            amount_tiyn=amount_tiyn,
            wallet_balance_tiyn=sender.wallet.balance_tiyn,
            spent_today_tiyn=int(spent_today or 0),
            daily_limit_tiyn=sender.wallet.daily_limit_tiyn,
            recent_outgoing_count=recent,
            is_new_recipient=known == 0,
            is_external=receiver is None,
            purchase=bool(receiver and receiver.is_merchant),
            night_count=nights,
            incoming_tiyn=incoming,
            median_tiyn=int(median(typical)) if len(typical) >= 5 else 0,
            watch=(sender.wallet.watch or "")
            + " "
            + ((receiver.wallet.watch or "") if receiver else ""),
            local_time=utcnow() + timedelta(hours=cfg.utc_offset_hours),
        )

    def _prepare(
        self,
        sender,
        amount_tiyn,
        *,
        receiver=None,
        bank_code=None,
        iban=None,
        holder=None,
        speed="standard",
        category=None,
        note=None,
    ):
        """Authorize the sender and compute fees and risk before settlement."""
        sender_proxy = self._proxy(sender, sender)
        sender_proxy.authorize_debit()
        builder = TransactionBuilder(sender)
        if receiver is not None:
            builder.to_user(receiver, merchant=bool(receiver.is_merchant))
        else:
            builder.to_external(bank_code, iban, holder)
        draft = (
            builder.amount(amount_tiyn)
            .category(category)
            .note(note)
            .fee_strategy(strategy_for(builder.channel, speed, self.core.config))
            .build()
        )
        risk = self.chain.evaluate(
            self._risk_context(sender, draft.total_debit_tiyn, receiver, iban)
        )
        return sender_proxy, draft.with_risk(risk.score, risk.flags), risk

    def _finish_blocked(self, draft, risk, life) -> OperationResult:
        reason = "; ".join(risk.flags)
        life.block(reason)
        txn = Transaction(
            txn_id=_blocked_id(),
            sender_id=draft.sender.id,
            receiver_id=draft.receiver.id if draft.receiver is not None else None,
            counterparty=None if draft.receiver is not None else draft.counterparty,
            amount_tiyn=draft.amount_tiyn,
            fee_tiyn=0,
            category=draft.category,
            channel=draft.channel,
            note=draft.note,
            risk_score=risk.score,
            risk_flags=reason,
        )
        db.session.add(txn)
        life.bind(txn)
        db.session.flush()
        self._publish(
            "transaction.blocked",
            draft.sender,
            txn_id=txn.txn_id,
            amount=draft.amount_tiyn,
            counterparty=draft.counterparty,
            score=risk.score,
            flags=reason,
            channel=draft.channel,
        )
        return OperationResult(
            "BLOCKED", txn, 0, risk.as_dict(), "Перевод не выполнен. Деньги не списаны."
        )

    def _after_success(self, draft, risk, txn) -> OperationResult:
        p = self._publish(
            "transaction.completed",
            draft.sender,
            direction="out",
            txn_id=txn.txn_id,
            amount=draft.amount_tiyn,
            fee=draft.fee_tiyn,
            counterparty=draft.counterparty,
            channel=draft.channel,
        )
        if draft.receiver is not None:
            self._publish(
                "transaction.completed",
                draft.receiver,
                direction="in",
                txn_id=txn.txn_id,
                amount=draft.amount_tiyn,
                counterparty=draft.sender.username,
                channel=draft.channel,
            )
        if risk.verdict == REVIEW:
            self._publish(
                "transaction.flagged",
                draft.sender,
                txn_id=txn.txn_id,
                amount=draft.amount_tiyn,
                counterparty=draft.counterparty,
                score=risk.score,
                flags="; ".join(risk.flags),
                channel=draft.channel,
            )
        status = "FLAGGED" if risk.verdict == REVIEW else "COMPLETED"
        msg = f"Перевод {fmt_kzt(draft.amount_tiyn)} → {draft.counterparty} выполнен."
        if draft.fee_tiyn:
            msg += f" Комиссия {fmt_kzt(draft.fee_tiyn)}."
        return OperationResult(status, txn, draft.fee_tiyn, risk.as_dict(), msg, p.get("reward"))

    # ------------------------------------------------------------------ public API
    def preview_transfer(self, sender, receiver, amount_tiyn, category=None, note=None) -> dict:
        self._enter("preview_transfer()")
        _, draft, risk = self._prepare(
            sender, amount_tiyn, receiver=receiver, category=category, note=note
        )
        return _preview_dict(draft, risk)

    def transfer(self, sender, receiver, amount_tiyn, category=None, note=None) -> OperationResult:
        self._enter("transfer()")
        if receiver and receiver.is_merchant:
            # Serialize purchases on this wallet before reading today's ledger.
            from sqlalchemy import update

            from models import Wallet

            db.session.execute(
                update(Wallet)
                .where(Wallet.user_id == sender.id)
                .values(online_limit_tiyn=Wallet.online_limit_tiyn)
            )
            wallet = sender.wallet
            db.session.refresh(wallet, ["online_limit_tiyn"])
            cap = wallet.online_limit_tiyn
            if cap is not None:
                left = max(0, cap - wallet.online_spent())
                if amount_tiyn > left:
                    raise BankError(f"Лимит интернет-покупок. Доступно сегодня: {fmt_kzt(left)}.")
        sender_proxy, draft, risk = self._prepare(
            sender, amount_tiyn, receiver=receiver, category=category, note=note
        )
        return self._run(
            draft,
            risk,
            lambda life: TransferCommand(draft, life, sender_proxy, self._proxy(receiver, sender)),
        )

    def preview_interbank(self, sender, bank_code, iban, holder, amount_tiyn, speed) -> dict:
        self._enter("preview_interbank()")
        bank_code, iban, holder = self._check_external(bank_code, iban, holder)
        _, draft, risk = self._prepare(
            sender, amount_tiyn, bank_code=bank_code, iban=iban, holder=holder, speed=speed
        )
        return _preview_dict(draft, risk)

    def interbank_transfer(
        self, sender, bank_code, iban, holder, amount_tiyn, speed, pin, note=None
    ) -> OperationResult:
        self._enter("interbank_transfer()")
        bank_code, iban, holder = self._check_external(bank_code, iban, holder)
        self._proxy(sender, sender).check_pin(pin)
        sender_proxy, draft, risk = self._prepare(
            sender,
            amount_tiyn,
            bank_code=bank_code,
            iban=iban,
            holder=holder,
            speed=speed,
            note=note,
        )
        gateway = self.core.gateways[bank_code]
        return self._run(
            draft, risk, lambda life: InterbankTransferCommand(draft, life, sender_proxy, gateway)
        )

    def _check_external(self, bank_code, iban, holder):
        bank_code = str(bank_code or "").upper()
        iban = str(iban or "").replace(" ", "").upper()
        holder = str(holder or "").strip()[:60]
        if bank_code not in self.core.gateways:
            raise BankError("Выберите банк получателя.")
        if not IBAN_RE.match(iban):
            raise BankError(
                "IBAN должен быть в формате KZ + 18 символов (например, KZ12 3456 7890 1234 5678)."
            )
        if len(holder) < 3:
            raise BankError("Укажите имя получателя.")
        return bank_code, iban, holder

    def _run(self, draft, risk, make_command) -> OperationResult:
        if risk.verdict == DECLINE:
            raise BankError(f"Операция отклонена: {risk.hard_stop}.", 400, risk=risk.as_dict())
        life = TransactionLifecycle()
        if risk.verdict == BLOCK:
            return self._finish_blocked(draft, risk, life)
        if risk.verdict == "HOLD":
            check_hold(draft, risk)
            risk.verdict = REVIEW
        life.verify()
        txn = self.core.invoker.execute(make_command(life))
        if draft.iban:
            txn.iban_digest = digest(draft.iban)
        life.bind(txn)
        life.complete()
        return self._after_success(draft, risk, txn)

    def deposit(self, user, amount_tiyn) -> OperationResult:
        self._enter("deposit()")
        txn = self.core.invoker.execute(DepositCommand(user, self._proxy(user, user), amount_tiyn))
        self._publish("deposit.completed", user, txn_id=txn.txn_id, amount=amount_tiyn)
        return OperationResult(
            "COMPLETED", txn, message=f"Кошелёк пополнен на {fmt_kzt(amount_tiyn)}."
        )

    def pay_bill(self, user, amount_tiyn, operator, category, consumer_id, pin) -> OperationResult:
        self._enter("pay_bill()")
        proxy = self._proxy(user, user)
        proxy.check_pin(pin)
        proxy.authorize_debit()
        limit = DailyLimitHandler(self.core.config)
        ctx = self._risk_context(user, amount_tiyn, receiver=user)
        from patterns.behavioral.chain import RiskAssessment

        risk = limit.handle(ctx, RiskAssessment())
        if risk.hard_stop:
            raise BankError(f"Платёж отклонён: {risk.hard_stop}.", 400)
        txn = self.core.invoker.execute(
            BillPaymentCommand(user, proxy, amount_tiyn, operator, category, consumer_id)
        )
        p = self._publish(
            "bill.paid",
            user,
            txn_id=txn.txn_id,
            amount=amount_tiyn,
            operator=operator,
            counterparty=operator,
            channel=Transaction.CH_BILL,
        )
        return OperationResult(
            "COMPLETED",
            txn,
            message=f"Оплачено {fmt_kzt(amount_tiyn)} — {operator}.",
            reward=p.get("reward"),
        )

    def reverse(self, user, txn_id: str) -> OperationResult:
        self._enter("reverse()")
        txn = Transaction.query.filter_by(txn_id=txn_id, sender_id=user.id).first()
        if not txn:
            raise BankError("Операция не найдена.", 404)
        if txn.channel not in (
            Transaction.CH_INTERNAL,
            Transaction.CH_MERCHANT,
            Transaction.CH_INTERBANK,
        ):
            raise BankError("Этот тип операции нельзя отменить.")
        life = TransactionLifecycle.of(txn)
        window = timedelta(minutes=self.core.config.reversal_window_min)
        if life.status == "COMPLETED" and utcnow() - txn.timestamp > window:
            raise BankError(
                f"Отменить перевод можно только в течение {self.core.config.reversal_window_min} минут.",
                409,
            )
        life.reverse()  # State: COMPLETED → REVERSED (or InvalidTransition)
        sender_wallet = self._proxy(user, user)
        if txn.channel == Transaction.CH_INTERBANK:
            gateway = self.core.gateways[(txn.counterparty or "").split(" ·")[0]]
            cmd = InterbankTransferCommand.restore(txn, sender_wallet, gateway)
        else:
            receiver = db.session.get(User, txn.receiver_id)
            # The bank (system), not the client, takes the money back from the receiver.
            from patterns.structural.proxy import WalletService

            cmd = TransferCommand.restore(txn, sender_wallet, WalletService(receiver))
        self.core.invoker.undo(cmd)
        self._publish(
            "transaction.reversed",
            user,
            txn_id=txn.txn_id,
            amount=txn.amount_tiyn + txn.fee_tiyn,
            counterparty=txn.receiver.username if txn.receiver else txn.counterparty,
        )
        return OperationResult(
            "REVERSED",
            txn,
            message=f"Операция {txn.txn_id} отменена, {fmt_kzt(txn.amount_tiyn + txn.fee_tiyn)} возвращены.",
        )

    def card_details(self, user, pin) -> dict:
        self._enter("card_details()")
        proxy = self._proxy(user, user)
        try:
            return proxy.card_details(pin)
        except BankError as e:
            if e.code == 401:
                self._publish(
                    "security.pin_failed",
                    user,
                    left=self.core.config.max_pin_attempts - user.wallet.pin_attempts,
                )
            raise

    def toggle_card(self, user) -> bool:
        self._enter("toggle_card()")
        user.wallet.card_frozen = not user.wallet.card_frozen
        self._publish("card.status_changed", user, frozen=user.wallet.card_frozen)
        return user.wallet.card_frozen

    def welcome(self, user) -> None:
        self._enter("register()")
        self._publish("user.registered", user)

    def set_notify_channel(self, user, code: str) -> str:
        if code not in CREATORS:
            raise BankError("Неизвестный канал уведомлений.")
        user.notify_channel = code
        return code

    def security_overview(self, user) -> dict:
        from models import AuditLog
        from patterns.structural.decorator import DELIVERY_LOG

        rows = (
            AuditLog.query.filter_by(user_id=user.id)
            .order_by(AuditLog.created_at.desc())
            .limit(30)
            .all()
        )
        blocked = Transaction.query.filter(
            or_(Transaction.sender_id == user.id), Transaction.status == "BLOCKED"
        ).count()
        flagged = Transaction.query.filter(
            Transaction.sender_id == user.id,
            Transaction.risk_score >= self.core.config.review_score,
            Transaction.status != "BLOCKED",
        ).count()
        return {
            "audit": [
                {
                    "event": r.event,
                    "details": r.details,
                    "severity": r.severity,
                    "at": r.created_at.replace(microsecond=0).isoformat() + "Z",
                }
                for r in rows
            ],
            "blocked": blocked,
            "flagged": flagged,
            "deliveries": [d for d in DELIVERY_LOG if d["user"] == user.username][:15],
            "commands": list(self.core.invoker.history)[:15],
            "config": {
                "block_score": self.core.config.block_score,
                "review_score": self.core.config.review_score,
                "reversal_window_min": self.core.config.reversal_window_min,
            },
            "notify_channel": user.notify_channel,
            "pin_attempts_left": self.core.config.max_pin_attempts - user.wallet.pin_attempts,
        }


def _blocked_id() -> str:
    from ids import random_id

    return random_id("BLK-")


def _preview_dict(draft, risk) -> dict:
    return {
        "amount": draft.amount_tiyn / 100,
        "fee": draft.fee_tiyn / 100,
        "total": draft.total_debit_tiyn / 100,
        "fee_title": draft.fee_title,
        "channel": draft.channel,
        "counterparty": draft.counterparty,
        "risk": risk.as_dict(),
    }
