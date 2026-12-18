"""Registration, database enforcement, migration and phone-based payments."""

import os
import unittest

os.environ["DATABASE_URL"] = "sqlite:///:memory:"
from sqlalchemy.exc import IntegrityError

from app import app, db, find_user, issue_token
from models import User
from phones import ensure_unique_phones, normalize_phone


class PhoneTests(unittest.TestCase):
    def setUp(self):
        self.c = app.test_client()

    def register(self, name, number):
        return self.c.post(
            "/api/register",
            json=dict(
                username=name, phone=number, email=name + "@example.org", password="Example123"
            ),
        )

    def test_formats(self):
        for value in ("+7 (701) 555-12-34", "87015551234", "77015551234"):
            self.assertEqual(normalize_phone(value), "+77015551234")
        for value in ("+7", "7.1", "123", "1+77015551234", None, True):
            self.assertIsNone(normalize_phone(value))

    def test_format_variants_conflict(self):
        self.assertEqual(self.register("first", "+7 701 555 00 10").status_code, 200)
        for v in ("77015550010", "8(701)5550010"):
            self.assertEqual(self.register("second", v).status_code, 409)
        self.assertEqual(self.register("87015551234", "+77015550020").status_code, 400)

    def test_unique_index(self):
        with app.app_context():
            db.session.add(
                User(username="duplicate", phone=find_user("rasul").phone, password_hash="unused")
            )
            with self.assertRaises(IntegrityError):
                db.session.commit()
            db.session.rollback()

    def test_payment_uses_normalized_recipient(self):
        with app.app_context():
            auth = {"Authorization": "Bearer " + issue_token(find_user("rasul"))}
        r = self.c.post(
            "/api/request_pay_otp", headers=auth, json=dict(to="8 (700) 000-11-01", amount=250)
        )
        self.assertEqual(r.json["receiver"], "radmir")
        r = self.c.post(
            "/api/confirm_pay",
            headers=auth,
            json=dict(to="+77000001101", amount=250, otp=r.json["demo_otp"], pin="1234"),
        )
        self.assertEqual(r.status_code, 200, r.json)
        with app.app_context():
            self.assertEqual(find_user("radmir").wallet.balance_tiyn, 34025000)

    def test_legacy_conflict_does_not_pick_an_owner(self):
        with app.app_context():
            db.session.add(
                User(username="legacy", phone="8 (700) 000-11-00", password_hash="unused")
            )
            db.session.flush()
            with self.assertRaisesRegex(RuntimeError, "Duplicate phone"):
                ensure_unique_phones()
            db.session.rollback()


if __name__ == "__main__":
    unittest.main()
