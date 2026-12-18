"""COMMAND — money operations as objects with execute() and undo().

Problem: the original routes moved money inline, so a transfer could not be
queued, logged uniformly or cancelled; "undo" would need a second hand-written
copy of every operation.

Solution: each operation (transfer, interbank transfer, deposit, bill payment)
is a Command that stores everything needed to run it AND to compensate it.
CommandInvoker executes commands, keeps a history and calls undo() for a
reversal. The money itself moves through the Proxy (client side) and, for
other banks, through the Adapter.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections import deque
from datetime import datetime

from extensions import db
from ids import generate_txn_id
from models import Transaction, utcnow
from money import fmt_kzt
from patterns.errors import BankError
from patterns.tracer import PatternTrace


class Command(ABC):
    name = "Command"
    txn: Transaction | None = None

    @abstractmethod
    def execute(self) -> Transaction: ...

    @abstractmethod
    def undo(self) -> None: ...


class TransferCommand(Command):
    """Internal or merchant transfer between two R3 wallets."""

    name = "TransferCommand"

    def __init__(self, draft, lifecycle, sender_wallet, receiver_wallet):
        self.draft, self.lifecycle = draft, lifecycle
        self.sender_wallet, self.receiver_wallet = sender_wallet, receiver_wallet

    def execute(self) -> Transaction:
        self.lifecycle.require_money_movement()
        d = self.draft
        # Lock rows in a consistent order (by user id) to avoid deadlocks.
        ops = sorted([(d.sender.id, "debit"), (d.receiver.id, "credit")])
        for _, op in ops:
            if op == "debit":
                self.sender_wallet.debit(d.total_debit_tiyn)
            else:
                self.receiver_wallet.credit(d.amount_tiyn)
        self.txn = _ledger_row(d, kind=Transaction.KIND_TRANSFER)
        return self.txn

    def undo(self) -> None:
        t = self.txn
        try:
            self.receiver_wallet.debit(t.amount_tiyn)
        except BankError:
            raise BankError("Отмена невозможна: получатель уже потратил эти деньги.", 409)
        self.sender_wallet.credit(t.amount_tiyn + t.fee_tiyn)

    @classmethod
    def restore(cls, txn, sender_wallet, receiver_wallet) -> "TransferCommand":
        cmd = cls.__new__(cls)
        cmd.txn, cmd.sender_wallet, cmd.receiver_wallet = txn, sender_wallet, receiver_wallet
        return cmd


class InterbankTransferCommand(Command):
    """Transfer to another bank. The gateway is an Adapter over a foreign API."""

    name = "InterbankTransferCommand"

    def __init__(self, draft, lifecycle, sender_wallet, gateway):
        self.draft, self.lifecycle = draft, lifecycle
        self.sender_wallet, self.gateway = sender_wallet, gateway

    def execute(self) -> Transaction:
        self.lifecycle.require_money_movement()
        d = self.draft
        self.sender_wallet.debit(d.total_debit_tiyn)
        receipt = self.gateway.send(
            iban=d.iban,
            holder=d.holder,
            amount_tiyn=d.amount_tiyn,
            reference=d.note or "R3 transfer",
        )
        if not receipt.ok:
            # Raising rolls back the debit together with the whole DB transaction.
            raise BankError(f"Банк-получатель отклонил перевод: {receipt.message}", 502)
        self.txn = _ledger_row(d, kind=Transaction.KIND_TRANSFER, external_ref=receipt.external_ref)
        return self.txn

    def undo(self) -> None:
        t = self.txn
        if not self.gateway.recall(t.external_ref):
            raise BankError("Банк-получатель не вернул средства — отмена невозможна.", 409)
        self.sender_wallet.credit(t.amount_tiyn + t.fee_tiyn)

    @classmethod
    def restore(cls, txn, sender_wallet, gateway) -> "InterbankTransferCommand":
        cmd = cls.__new__(cls)
        cmd.txn, cmd.sender_wallet, cmd.gateway = txn, sender_wallet, gateway
        return cmd


class DepositCommand(Command):
    """Linked bank account → wallet."""

    name = "DepositCommand"

    def __init__(self, user, wallet, amount_tiyn: int):
        self.user, self.wallet, self.amount = user, wallet, amount_tiyn

    def execute(self) -> Transaction:
        self.wallet.load_from_bank(self.amount)
        self.txn = Transaction(
            txn_id=generate_txn_id(),
            sender_id=None,
            receiver_id=self.user.id,
            amount_tiyn=self.amount,
            category="Bank Load",
            kind=Transaction.KIND_LOAD,
            channel=Transaction.CH_DEPOSIT,
            note="Пополнение с банковского счёта",
            status="COMPLETED",
        )
        db.session.add(self.txn)
        db.session.flush()
        return self.txn

    def undo(self) -> None:
        self.wallet.unload_to_bank(self.txn.amount_tiyn)


class BillPaymentCommand(Command):
    name = "BillPaymentCommand"

    def __init__(
        self, user, wallet, amount_tiyn: int, operator: str, category: str, consumer_id: str
    ):
        self.user, self.wallet, self.amount = user, wallet, amount_tiyn
        self.operator, self.category, self.consumer_id = operator, category, consumer_id

    def execute(self) -> Transaction:
        self.wallet.debit(self.amount)
        self.txn = Transaction(
            txn_id=generate_txn_id(),
            sender_id=self.user.id,
            receiver_id=None,
            counterparty=self.operator,
            amount_tiyn=self.amount,
            category="Bills",
            kind=Transaction.KIND_TRANSFER,
            channel=Transaction.CH_BILL,
            note=f"Оплата: {self.operator} ({self.category}) — {self.consumer_id}",
            status="COMPLETED",
        )
        db.session.add(self.txn)
        db.session.flush()
        return self.txn

    def undo(self) -> None:
        self.wallet.credit(self.txn.amount_tiyn)


def _ledger_row(d, kind: str, external_ref: str | None = None) -> Transaction:
    txn = Transaction(
        txn_id=generate_txn_id(),
        sender_id=d.sender.id,
        receiver_id=d.receiver.id if d.receiver is not None else None,
        counterparty=None if d.receiver is not None else d.counterparty,
        amount_tiyn=d.amount_tiyn,
        fee_tiyn=d.fee_tiyn,
        category=d.category,
        kind=kind,
        channel=d.channel,
        note=d.note,
        risk_score=d.risk_score,
        risk_flags="; ".join(d.risk_flags) or None,
        external_ref=external_ref,
    )
    db.session.add(txn)
    return txn


class CommandInvoker:
    """Runs commands and remembers them (last 50) — the bank's operation journal."""

    def __init__(self, max_history: int = 50):
        self.history: deque[dict] = deque(maxlen=max_history)

    def execute(self, command: Command) -> Transaction:
        txn = command.execute()
        db.session.flush()
        self.history.appendleft(
            {
                "command": command.name,
                "txn_id": txn.txn_id,
                "action": "execute",
                "at": datetime.now().strftime("%H:%M:%S"),
            }
        )
        PatternTrace.record(
            "Command",
            command.name,
            f"execute() → {txn.txn_id}, {fmt_kzt(txn.amount_tiyn)}; в истории {len(self.history)}",
        )
        return txn

    def undo(self, command: Command) -> None:
        command.undo()
        command.txn.reversed_at = utcnow()
        self.history.appendleft(
            {
                "command": command.name,
                "txn_id": command.txn.txn_id,
                "action": "undo",
                "at": datetime.now().strftime("%H:%M:%S"),
            }
        )
        PatternTrace.record(
            "Command", command.name, f"undo() → деньги по {command.txn.txn_id} возвращены"
        )
