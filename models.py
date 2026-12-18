"""Data layer: SQLAlchemy models of R3 Bank.

All money is stored as INTEGER tiyn (1 KZT = 100 tiyn).
"""

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import CheckConstraint, func
from werkzeug.security import check_password_hash, generate_password_hash

from extensions import db
from money import TIYN

WALLET_LIMIT_TIYN = 50_000_000 * TIYN
DEFAULT_BANK_TIYN = 50_000 * TIYN  # Mock linked bank balance on signup
DEFAULT_DAILY_LIMIT_TIYN = 100_000 * TIYN


def utcnow() -> datetime:
    """Naive UTC timestamp (SQLite has no timezone support)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class DefaultsMixin:
    """Applies scalar column defaults at construction time, so a freshly built
    object already has e.g. ``status == 'COMPLETED'`` before it is flushed."""

    def __init__(self, **kwargs: Any) -> None:
        for col in self.__table__.columns:  # type: ignore[attr-defined]
            default = col.default
            if (
                col.name not in kwargs
                and default is not None
                and getattr(default, "is_scalar", False)
            ):
                kwargs[col.name] = default.arg
        super().__init__(**kwargs)


class User(DefaultsMixin, db.Model):
    __tablename__ = "users"
    __allow_unmapped__ = True

    id: Any = db.Column(db.Integer, primary_key=True)
    username: Any = db.Column(db.String(32), nullable=False)
    email: Any = db.Column(db.String(255))
    phone: Any = db.Column(db.String(20))
    password_hash: Any = db.Column(db.String(255), nullable=False)
    # Preferred notification channel: in_app | sms | email | push (Factory Method picks the creator)
    notify_channel: Any = db.Column(db.String(12), nullable=False, default="in_app")
    is_merchant: Any = db.Column(db.Boolean, nullable=False, default=False)
    created_at: Any = db.Column(db.DateTime, nullable=False, default=utcnow)

    wallet: Any = db.relationship(
        "Wallet", back_populates="user", uselist=False, cascade="all, delete-orphan"
    )

    __table_args__ = (db.Index("ux_users_username_lower", func.lower(username), unique=True),)

    def set_password(self, raw: str) -> None:
        self.password_hash = generate_password_hash(raw)

    def check_password(self, raw: str) -> bool:
        return check_password_hash(self.password_hash, raw)


class Wallet(DefaultsMixin, db.Model):
    __tablename__ = "wallets"
    __allow_unmapped__ = True

    id: Any = db.Column(db.Integer, primary_key=True)
    user_id: Any = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    balance_tiyn: Any = db.Column(db.Integer, nullable=False, default=0)
    bank_balance_tiyn: Any = db.Column(db.Integer, nullable=False, default=DEFAULT_BANK_TIYN)
    card_frozen: Any = db.Column(db.Boolean, nullable=False, default=False)
    daily_limit_tiyn: Any = db.Column(db.Integer, nullable=False, default=DEFAULT_DAILY_LIMIT_TIYN)
    online_limit_tiyn = db.Column(db.BigInteger, nullable=True)

    def online_spent(self):
        from datetime import timedelta

        offset = timedelta(hours=5)
        start = (utcnow() + offset).replace(hour=0, minute=0, second=0, microsecond=0) - offset
        return (
            db.session.query(func.sum(Transaction.amount_tiyn))
            .filter(
                Transaction.sender_id == self.user_id,
                Transaction.channel == Transaction.CH_MERCHANT,
                Transaction.status == "COMPLETED",
                Transaction.timestamp >= start,
            )
            .scalar()
            or 0
        )

    primary_bank: Any = db.Column(db.String(64), nullable=False, default="R3 Bank •••• 4821")
    mpin_hash: Any = db.Column(db.String(255), nullable=True)
    restriction = db.Column(db.String(16), nullable=False, default="active")

    @property
    def account_status(self):
        return "blocked" if self.suspended else self.restriction

    pin_until = db.Column(db.DateTime)
    suspended = db.Column(db.Boolean, default=False)
    watch = db.Column(db.String(24), default="clear")
    pin_attempts: Any = db.Column(
        db.Integer, nullable=False, default=0
    )  # Protection Proxy lock-out
    updated_at: Any = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    user: Any = db.relationship("User", back_populates="wallet")

    __table_args__ = (
        CheckConstraint("balance_tiyn >= 0", name="ck_wallet_balance_non_negative"),
        CheckConstraint("bank_balance_tiyn >= 0", name="ck_bank_balance_non_negative"),
    )

    def set_mpin(self, pin: str) -> None:
        self.mpin_hash = generate_password_hash(pin)

    def check_mpin(self, pin: str) -> bool:
        if not self.mpin_hash:
            return pin == "1234"  # Default demo MPIN
        return check_password_hash(self.mpin_hash, pin)


class Transaction(DefaultsMixin, db.Model):
    """Ledger entry. Its ``status`` is driven by the State pattern
    (DRAFT → VERIFIED → COMPLETED / BLOCKED, COMPLETED → REVERSED)."""

    __tablename__ = "transactions"
    __allow_unmapped__ = True

    KIND_LOAD = "LOAD"
    KIND_TRANSFER = "TRANSFER"

    CH_INTERNAL = "INTERNAL"
    CH_MERCHANT = "MERCHANT"
    CH_INTERBANK = "INTERBANK"
    CH_DEPOSIT = "DEPOSIT"
    CH_BILL = "BILL"
    CH_VAULT = "VAULT"
    CH_REWARD = "REWARD"

    id: Any = db.Column(db.Integer, primary_key=True)
    txn_id: Any = db.Column(db.String(20), unique=True, nullable=False, index=True)
    sender_id: Any = db.Column(db.Integer, db.ForeignKey("users.id"), index=True)
    receiver_id: Any = db.Column(
        db.Integer, db.ForeignKey("users.id"), index=True
    )  # NULL for interbank
    counterparty: Any = db.Column(db.String(80))  # external bank / IBAN for interbank
    amount_tiyn: Any = db.Column(db.Integer, nullable=False)
    fee_tiyn: Any = db.Column(db.Integer, nullable=False, default=0)
    category: Any = db.Column(db.String(32), nullable=False, default="Transfer")
    kind: Any = db.Column(db.String(16), nullable=False, default=KIND_TRANSFER)
    channel: Any = db.Column(db.String(12), nullable=False, default=CH_INTERNAL)
    status: Any = db.Column(db.String(12), nullable=False, default="COMPLETED", index=True)
    risk_score: Any = db.Column(db.Integer, nullable=False, default=0)
    risk_flags: Any = db.Column(db.String(255))
    iban_digest = db.Column(db.String(64))
    external_ref: Any = db.Column(db.String(40))
    note: Any = db.Column(db.String(140))
    timestamp: Any = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)
    reversed_at: Any = db.Column(db.DateTime)

    sender: Any = db.relationship("User", foreign_keys=[sender_id])
    receiver: Any = db.relationship("User", foreign_keys=[receiver_id])

    __table_args__ = (
        CheckConstraint("amount_tiyn > 0", name="ck_txn_amount_positive"),
        CheckConstraint("fee_tiyn >= 0", name="ck_txn_fee_non_negative"),
    )


class Vault(DefaultsMixin, db.Model):
    """Savings goal (ring-fenced funds)."""

    __tablename__ = "vaults"
    __allow_unmapped__ = True

    id: Any = db.Column(db.Integer, primary_key=True)
    user_id: Any = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Any = db.Column(db.String(64), nullable=False)
    balance_tiyn: Any = db.Column(db.Integer, nullable=False, default=0)
    target_tiyn: Any = db.Column(db.Integer, nullable=False, default=0)
    created_at: Any = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at: Any = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    user: Any = db.relationship(
        "User", backref=db.backref("vaults", cascade="all, delete-orphan", lazy=True)
    )

    __table_args__ = (
        CheckConstraint("balance_tiyn >= 0", name="ck_vault_balance_non_negative"),
        CheckConstraint("target_tiyn >= 0", name="ck_vault_target_non_negative"),
    )


class Reward(DefaultsMixin, db.Model):
    """Scratch-card cashback. Created by CashbackObserver."""

    __tablename__ = "rewards"
    __allow_unmapped__ = True

    id: Any = db.Column(db.Integer, primary_key=True)
    user_id: Any = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Any = db.Column(db.String(100), nullable=False)
    subtitle: Any = db.Column(db.String(150), default="Сотрите, чтобы узнать кешбэк")
    amount_tiyn: Any = db.Column(db.Integer, nullable=False)
    is_claimed: Any = db.Column(db.Boolean, default=False)
    created_at: Any = db.Column(db.DateTime, default=utcnow)
    claimed_at: Any = db.Column(db.DateTime, nullable=True)

    user: Any = db.relationship(
        "User", backref=db.backref("rewards", cascade="all, delete-orphan", lazy=True)
    )


class Notification(DefaultsMixin, db.Model):
    """A delivered message. ``channel`` tells which Factory Method product sent it."""

    __tablename__ = "notifications"
    __allow_unmapped__ = True

    id: Any = db.Column(db.Integer, primary_key=True)
    user_id: Any = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Any = db.Column(db.String(120), nullable=False)
    message: Any = db.Column(db.String(255), nullable=False)
    kind: Any = db.Column(db.String(20), default="INFO")  # CREDIT, DEBIT, REWARD, SECURITY, INFO
    channel: Any = db.Column(db.String(12), nullable=False, default="in_app")
    is_read: Any = db.Column(db.Boolean, default=False)
    created_at: Any = db.Column(db.DateTime, default=utcnow)

    user: Any = db.relationship(
        "User", backref=db.backref("notifications", cascade="all, delete-orphan", lazy=True)
    )


class AuditLog(DefaultsMixin, db.Model):
    """Append-only security journal written by AuditLogObserver."""

    __tablename__ = "audit_log"
    __allow_unmapped__ = True

    id: Any = db.Column(db.Integer, primary_key=True)
    user_id: Any = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), index=True)
    event: Any = db.Column(db.String(40), nullable=False)
    details: Any = db.Column(db.String(255), nullable=False, default="")
    severity: Any = db.Column(
        db.String(10), nullable=False, default="info"
    )  # info | warning | critical
    created_at: Any = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)


class OtpChallenge(DefaultsMixin, db.Model):
    """One active OTP per user, bound to a specific payment."""

    __tablename__ = "otp_challenges"
    __allow_unmapped__ = True

    PURPOSE_PAY = "PAY"

    user_id: Any = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    code_hash: Any = db.Column(db.String(64), nullable=False)
    purpose: Any = db.Column(db.String(12), nullable=False)
    receiver_id: Any = db.Column(db.Integer, db.ForeignKey("users.id"))
    amount_tiyn: Any = db.Column(db.Integer, nullable=False)
    attempts: Any = db.Column(db.Integer, nullable=False, default=0)
    expires_at: Any = db.Column(db.DateTime, nullable=False)


class BankReserve(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    balance = db.Column(db.BigInteger, nullable=False)
    __table_args__ = (CheckConstraint("balance >= 0", name="reserve_nonnegative"),)
