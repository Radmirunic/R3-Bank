"""Customer phone numbers for the Kazakhstan demo, stored in +77XXXXXXXXX form."""

import re

from sqlalchemy import text

from extensions import db
from models import User


def normalize_phone(raw: str) -> str | None:
    if not isinstance(raw, str):
        return None
    digits = re.sub(r"[()\s-]", "", raw)
    if re.fullmatch(r"[78]7[0-9]{9}", digits):
        digits = "+7" + digits[1:]
    return digits if re.fullmatch(r"\+77[0-9]{9}", digits) else None


def ensure_unique_phones() -> None:
    """Check old SQLite databases before indexing. Never merge or reassign customers."""
    owners = {}
    changes = []
    for user in User.query.filter_by(is_merchant=False).order_by(User.id):
        phone = normalize_phone(user.phone)
        if phone is None:
            raise RuntimeError(
                f"Invalid phone for customer #{user.id}. Fix a copy of the demo database first."
            )
        if phone in owners:
            raise RuntimeError(
                f"Duplicate phone for customers #{owners[phone]} and #{user.id}. "
                "Resolve the conflict in a copy or start with a fresh demo database."
            )
        owners[phone] = user.id
        if user.phone != phone:
            changes.append((user, phone))
    for user, phone in changes:
        user.phone = phone
    db.session.flush()
    db.session.execute(
        text(
            "CREATE UNIQUE INDEX IF NOT EXISTS ux_customer_phone "
            "ON users(phone) WHERE is_merchant = 0"
        )
    )
    db.session.commit()
