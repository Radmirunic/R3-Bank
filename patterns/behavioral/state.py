"""STATE — transaction lifecycle.

Problem: a transaction may be cancelled only if it is COMPLETED and recent; a
BLOCKED one must never move money; a REVERSED one cannot be reversed twice.
Status strings plus scattered ``if status == ...`` checks make illegal
transitions easy to miss.

Solution: each status is a class that knows which actions it allows.
TransactionLifecycle (the context) delegates every action to its current state
object; an illegal action raises InvalidTransition. The status column of the
Transaction row is kept in sync.

    DRAFT ──verify──▶ VERIFIED ──complete──▶ COMPLETED ──reverse──▶ REVERSED
      │                  │
      └──────block───────┴──────────▶ BLOCKED
"""

from __future__ import annotations

from abc import ABC

from patterns.errors import InvalidTransition
from patterns.tracer import PatternTrace


class TransactionState(ABC):
    code = "?"
    title = "?"

    def verify(self, ctx: "TransactionLifecycle") -> None:
        raise InvalidTransition(f"Операцию в статусе «{self.title}» нельзя подтвердить.")

    def complete(self, ctx: "TransactionLifecycle") -> None:
        raise InvalidTransition(f"Операцию в статусе «{self.title}» нельзя провести.")

    def block(self, ctx: "TransactionLifecycle", reason: str) -> None:
        raise InvalidTransition(f"Операцию в статусе «{self.title}» нельзя заблокировать.")

    def reverse(self, ctx: "TransactionLifecycle") -> None:
        raise InvalidTransition(f"Операцию в статусе «{self.title}» нельзя отменить.")

    @property
    def can_move_money(self) -> bool:
        return False


class DraftState(TransactionState):
    code, title = "DRAFT", "Черновик"

    def verify(self, ctx):
        ctx.transition_to(VerifiedState())

    def block(self, ctx, reason):
        ctx.block_reason = reason
        ctx.transition_to(BlockedState())


class VerifiedState(TransactionState):
    code, title = "VERIFIED", "Проверена"

    @property
    def can_move_money(self) -> bool:
        return True

    def complete(self, ctx):
        ctx.transition_to(CompletedState())

    def block(self, ctx, reason):
        ctx.block_reason = reason
        ctx.transition_to(BlockedState())


class CompletedState(TransactionState):
    code, title = "COMPLETED", "Проведена"

    def reverse(self, ctx):
        ctx.transition_to(ReversedState())


class BlockedState(TransactionState):
    code, title = "BLOCKED", "Заблокирована антифродом"


class ReversedState(TransactionState):
    code, title = "REVERSED", "Отменена"


STATES = {
    cls.code: cls
    for cls in (DraftState, VerifiedState, CompletedState, BlockedState, ReversedState)
}


class TransactionLifecycle:
    """Context. Optionally bound to a Transaction row whose ``status`` it keeps in sync."""

    def __init__(self, state: TransactionState | None = None, txn=None):
        self._state = state or DraftState()
        self.txn = txn
        self.block_reason: str | None = None
        self.history: list[str] = [self._state.code]

    @classmethod
    def of(cls, txn) -> "TransactionLifecycle":
        return cls(STATES.get(txn.status, CompletedState)(), txn)

    @property
    def state(self) -> TransactionState:
        return self._state

    @property
    def status(self) -> str:
        return self._state.code

    def transition_to(self, new_state: TransactionState) -> None:
        PatternTrace.record(
            "State", "TransactionLifecycle", f"{self._state.code} → {new_state.code}"
        )
        self._state = new_state
        self.history.append(new_state.code)
        if self.txn is not None:
            self.txn.status = new_state.code

    def bind(self, txn) -> None:
        self.txn = txn
        txn.status = self._state.code

    # Delegation: the context does not contain a single status "if".
    def verify(self) -> None:
        self._state.verify(self)

    def complete(self) -> None:
        self._state.complete(self)

    def block(self, reason: str) -> None:
        self._state.block(self, reason)

    def reverse(self) -> None:
        self._state.reverse(self)

    def require_money_movement(self) -> None:
        if not self._state.can_move_money:
            raise InvalidTransition(f"Деньги нельзя двигать в статусе «{self._state.title}».")
