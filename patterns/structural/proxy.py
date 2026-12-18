"""Protection proxy for customer wallet access.

The proxy checks ownership and account restrictions before delegating to
WalletService. Card details stay masked until PIN verification succeeds.
Three PIN errors trigger a cooldown. A further failure after the cooldown
requires a manager to restore access.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import timedelta
from typing import Any

from sqlalchemy import update

from extensions import db
from models import WALLET_LIMIT_TIYN, AuditLog, Wallet, utcnow
from money import fmt_kzt
from patterns.errors import BankError
from patterns.tracer import PatternTrace

DEMO_PAN = "4532 8812 7640 9012"
DEMO_CVV = "481"
DEMO_EXPIRY = "09/29"


def suffix(owner):
    return {"rasul": "3001", "radmir": "3002", "rollan": "3003"}.get(owner.username, DEMO_PAN[-4:])


class WalletAccess(ABC):
    """Subject interface shared by the real wallet and its proxy."""

    @abstractmethod
    def balance(self) -> int: ...

    @abstractmethod
    def debit(self, amount_tiyn: int) -> None: ...

    @abstractmethod
    def credit(self, amount_tiyn: int) -> None: ...

    @abstractmethod
    def load_from_bank(self, amount_tiyn: int) -> None: ...

    @abstractmethod
    def unload_to_bank(self, amount_tiyn: int) -> None: ...

    @abstractmethod
    def card_details(self, pin: str | None) -> dict[str, Any]: ...


class WalletService(WalletAccess):
    """Real subject: atomic, race-free balance changes (conditional UPDATE)."""

    def __init__(self, owner):
        self.owner = owner

    def _wallet(self) -> Wallet:
        return self.owner.wallet

    def balance(self) -> int:
        db.session.refresh(self._wallet())
        return self._wallet().balance_tiyn

    def _apply(self, delta: int, *, bank_delta: int = 0) -> bool:
        stmt = update(Wallet).where(Wallet.user_id == self.owner.id)
        if delta < 0:
            stmt = stmt.where(Wallet.balance_tiyn >= -delta)
        elif delta > 0:
            stmt = stmt.where(Wallet.balance_tiyn + delta <= WALLET_LIMIT_TIYN)
        if bank_delta < 0:
            stmt = stmt.where(Wallet.bank_balance_tiyn >= -bank_delta)
        stmt = stmt.values(
            balance_tiyn=Wallet.balance_tiyn + delta,
            bank_balance_tiyn=Wallet.bank_balance_tiyn + bank_delta,
            updated_at=utcnow(),
        )
        result = db.session.execute(stmt.execution_options(synchronize_session=False))
        return getattr(result, "rowcount", 0) == 1

    def debit(self, amount_tiyn: int) -> None:
        if not self._apply(-amount_tiyn):
            raise BankError(f"Недостаточно средств в кошельке (нужно {fmt_kzt(amount_tiyn)}).")

    def credit(self, amount_tiyn: int) -> None:
        if not self._apply(amount_tiyn):
            raise BankError("Кошелёк получателя не может хранить больше 50 000 000 ₸.")

    def load_from_bank(self, amount_tiyn: int) -> None:
        if not self._apply(amount_tiyn, bank_delta=-amount_tiyn):
            db.session.refresh(self._wallet())
            if self._wallet().balance_tiyn + amount_tiyn > WALLET_LIMIT_TIYN:
                raise BankError("Превышен лимит кошелька 50 000 000 ₸.")
            raise BankError("Недостаточно средств на банковском счёте.")

    def unload_to_bank(self, amount_tiyn: int) -> None:
        if not self._apply(-amount_tiyn, bank_delta=amount_tiyn):
            raise BankError("Недостаточно средств в кошельке для возврата на счёт.")

    def card_details(self, pin: str | None) -> dict[str, Any]:
        from shield import NAMES

        holder = NAMES.get(self.owner.username, self.owner.username).upper()
        return {
            "pan": DEMO_PAN[:-4] + suffix(self.owner),
            "cvv": DEMO_CVV,
            "expiry": DEMO_EXPIRY,
            "holder": holder,
            "masked": False,
        }


class SecureWalletProxy(WalletAccess):
    """Protection proxy: same interface, adds access control + masking + lock-out."""

    def __init__(self, owner, actor, real: WalletAccess | None = None, max_pin_attempts: int = 3):
        self.owner = owner
        self.actor = actor
        self._real = real or WalletService(owner)
        self.max_pin_attempts = max_pin_attempts

    # --- guards ---------------------------------------------------------------
    def _require_owner(self, action: str) -> None:
        if self.actor is None or self.actor.id != self.owner.id:
            PatternTrace.record("Proxy", "SecureWalletProxy", f"ОТКАЗ: {action} чужого кошелька")
            raise BankError("Нет доступа к чужому кошельку.", 403)

    def _require_active_card(self) -> None:
        if self.owner.wallet.account_status != "active":
            raise BankError("Счёт заблокирован. Обратитесь к менеджеру.", 423)
        if self.owner.wallet.pin_until:
            raise BankError("Подтвердите PIN в разделе карты после окончания паузы.", 423)
        if self.owner.wallet.card_frozen:
            PatternTrace.record("Proxy", "SecureWalletProxy", "ОТКАЗ: карта заморожена")
            raise BankError("Карта заморожена. Разморозьте её, чтобы проводить операции.", 403)

    def authorize_debit(self) -> None:
        """Fail-fast check used by the Facade before any calculation starts."""
        self._require_owner("списание с")
        self._require_active_card()
        PatternTrace.record(
            "Proxy",
            "SecureWalletProxy",
            f"контроль доступа: @{self.actor.username} — владелец, карта активна",
        )

    # --- interface ------------------------------------------------------------
    def balance(self) -> int:
        self._require_owner("просмотр баланса")
        return self._real.balance()

    def debit(self, amount_tiyn: int) -> None:
        self._require_owner("списание с")
        self._require_active_card()
        PatternTrace.record(
            "Proxy",
            "SecureWalletProxy",
            f"доступ разрешён: владелец @{self.owner.username}, карта активна → списание {fmt_kzt(amount_tiyn)}",
        )
        self._real.debit(amount_tiyn)

    def credit(self, amount_tiyn: int) -> None:
        PatternTrace.record(
            "Proxy",
            "SecureWalletProxy",
            f"зачисление @{self.owner.username}: {fmt_kzt(amount_tiyn)}",
        )
        self._real.credit(amount_tiyn)

    def load_from_bank(self, amount_tiyn: int) -> None:
        self._require_owner("пополнение")
        PatternTrace.record(
            "Proxy", "SecureWalletProxy", "владелец подтверждён → пополнение из банка"
        )
        self._real.load_from_bank(amount_tiyn)

    def unload_to_bank(self, amount_tiyn: int) -> None:
        self._require_owner("вывод из")
        self._real.unload_to_bank(amount_tiyn)

    def check_pin(self, pin: str) -> None:
        """Validates the MPIN with lock-out; used by card reveal, bills and interbank transfers."""
        wallet = self.owner.wallet
        if wallet.suspended or (wallet.pin_until and wallet.pin_until > utcnow()):
            PatternTrace.record(
                "Proxy", "SecureWalletProxy", "ОТКАЗ: PIN заблокирован после 3 ошибок"
            )
            raise BankError("PIN временно заблокирован. Проверьте статус в R³ Shield.", 423)
        if not wallet.check_mpin(str(pin or "")):
            if wallet.pin_until:
                wallet.suspended = True
                db.session.add(
                    AuditLog(user_id=self.owner.id, event="pin.suspended", severity="critical")
                )
                raise BankError(
                    "Повторная ошибка. Счёт заблокирован до проверки менеджером.", 423, commit=True
                )
            wallet.pin_attempts += 1
            db.session.add(
                AuditLog(
                    user_id=self.owner.id, event="pin.failure", details=str(wallet.pin_attempts)
                )
            )
            if wallet.pin_attempts >= self.max_pin_attempts:
                wallet.pin_until = utcnow() + timedelta(minutes=10)
                raise BankError("Три ошибки. PIN заблокирован на 10 минут.", 401, commit=True)
            left = self.max_pin_attempts - wallet.pin_attempts
            PatternTrace.record(
                "Proxy", "SecureWalletProxy", f"неверный PIN, осталось попыток: {left}"
            )
            raise BankError(f"Неверный PIN. Осталось попыток: {left}.", 401, commit=True)
        wallet.pin_until = None
        wallet.pin_attempts = 0
        PatternTrace.record("Proxy", "SecureWalletProxy", "PIN верный")

    def card_details(self, pin: str | None) -> dict[str, Any]:
        self._require_owner("просмотр реквизитов")
        if not pin:
            PatternTrace.record(
                "Proxy", "SecureWalletProxy", "PIN не указан → реквизиты замаскированы"
            )
            from shield import NAMES

            holder = NAMES.get(self.owner.username, self.owner.username).upper()
            return {
                "pan": "4532 •••• •••• " + suffix(self.owner),
                "cvv": "•••",
                "expiry": DEMO_EXPIRY,
                "holder": holder,
                "masked": True,
            }
        self.check_pin(pin)
        PatternTrace.record("Proxy", "SecureWalletProxy", "делегирование реальному WalletService")
        return self._real.card_details(pin)
