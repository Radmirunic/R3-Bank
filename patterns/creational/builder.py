"""BUILDER — TransactionBuilder.

Problem: a transfer has many optional parts (internal receiver OR external
bank+IBAN, category, note, fee, risk score). A constructor with 12 arguments
is unreadable and lets half-filled objects slip through.

Solution: the builder assembles a TransferDraft step by step with a fluent
interface, takes the fee Strategy and the risk result, and ``build()``
validates the whole object once. The draft is immutable (frozen dataclass),
so nothing can change it between the anti-fraud check and execution.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from money import fmt_kzt
from patterns.behavioral.strategy import FeeCalculator, FeeStrategy, InternalTransferFee
from patterns.errors import BankError
from patterns.tracer import PatternTrace

CATEGORIES = {"Transfer", "Food", "Shopping", "Bills", "Travel", "Entertainment", "Other"}


@dataclass(frozen=True)
class TransferDraft:
    sender: object
    receiver: object | None
    channel: str
    amount_tiyn: int
    fee_tiyn: int
    fee_title: str
    category: str
    note: str | None
    bank_code: str | None = None
    iban: str | None = None
    holder: str | None = None
    risk_score: int = 0
    risk_flags: tuple[str, ...] = ()

    @property
    def total_debit_tiyn(self) -> int:
        return self.amount_tiyn + self.fee_tiyn

    def with_risk(self, score: int, flags) -> "TransferDraft":
        """Immutable update: returns a copy carrying the anti-fraud result."""
        return replace(self, risk_score=score, risk_flags=tuple(flags))

    @property
    def counterparty(self) -> str:
        if self.receiver is not None:
            return self.receiver.username
        return f"{self.bank_code} · {self.iban[:4]}••••{self.iban[-4:]}" if self.iban else "—"


class TransactionBuilder:
    def __init__(self, sender):
        self._sender = sender
        self._receiver = None
        self._channel = "INTERNAL"
        self._amount = 0
        self._category = "Transfer"
        self._note = None
        self._bank_code = self._iban = self._holder = None
        self._strategy: FeeStrategy = InternalTransferFee()
        PatternTrace.record(
            "Builder", "TransactionBuilder", f"новый черновик от @{sender.username}"
        )

    def to_user(self, receiver, merchant: bool = False) -> "TransactionBuilder":
        self._receiver = receiver
        self._channel = "MERCHANT" if merchant else "INTERNAL"
        return self

    def to_external(self, bank_code: str, iban: str, holder: str) -> "TransactionBuilder":
        self._bank_code, self._iban, self._holder = bank_code, iban, holder
        self._channel = "INTERBANK"
        return self

    def amount(self, amount_tiyn: int) -> "TransactionBuilder":
        self._amount = amount_tiyn
        return self

    def category(self, category: str | None) -> "TransactionBuilder":
        self._category = category if category in CATEGORIES else "Transfer"
        return self

    def note(self, note: str | None) -> "TransactionBuilder":
        self._note = (str(note).strip()[:140] or None) if note else None
        return self

    def fee_strategy(self, strategy: FeeStrategy) -> "TransactionBuilder":
        self._strategy = strategy
        return self

    @property
    def channel(self) -> str:
        return self._channel

    def build(self) -> TransferDraft:
        if self._receiver is None and self._channel != "INTERBANK":
            raise BankError("Не указан получатель.")
        if self._receiver is not None and self._receiver.id == self._sender.id:
            raise BankError("Нельзя перевести деньги самому себе.")
        if self._amount <= 0:
            raise BankError("Сумма должна быть больше нуля.")
        fee = FeeCalculator(self._strategy).fee_for(self._amount)
        draft = TransferDraft(
            sender=self._sender,
            receiver=self._receiver,
            channel=self._channel,
            amount_tiyn=self._amount,
            fee_tiyn=fee,
            fee_title=self._strategy.title,
            category=self._category,
            note=self._note,
            bank_code=self._bank_code,
            iban=self._iban,
            holder=self._holder,
        )
        PatternTrace.record(
            "Builder",
            "TransactionBuilder",
            f"build(): {draft.channel}, {fmt_kzt(draft.amount_tiyn)} + комиссия {fmt_kzt(fee)} "
            f"→ {draft.counterparty}",
        )
        return draft
