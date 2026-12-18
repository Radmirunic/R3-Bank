import os

os.environ["DATABASE_URL"] = "sqlite:///:memory:"
import unittest
from datetime import datetime, timedelta

import shield
from app import app, db, find_user, utcnow
from patterns.behavioral.chain import FraudDetectionChain, RiskContext
from patterns.creational.singleton import BankConfig


class ShieldTest(unittest.TestCase):
    def setUp(self):
        self.c = app.test_client()
        self.data = dict(username="rasul", password="DemoR3@123")
        self.assertTrue(self.post("login", self.data).json["device"])
        with app.app_context():
            code = shield.codes[find_user("rasul").id][0].decode()
        self.h = {
            "Authorization": "Bearer "
            + self.post("login", dict(**self.data, device_code=code)).json["access_token"]
        }
        self.ad = {"X-Manager": self.post("manager/login", {"key": shield.ADMIN}).json["token"]}

    def post(self, url, data, headers=None):
        return self.c.post("/api/" + url, json=data, headers=headers or {})

    def send(self, amount, pin="1234", to="radmir"):
        body = dict(to=to, amount=amount)
        o = self.post("request_pay_otp", body, self.h).json
        return self.post("confirm_pay", dict(**body, otp=o["demo_otp"], pin=pin), self.h)

    def balance(self):
        return self.c.get("/api/me", headers=self.h).json["data"]["wallet_balance"]

    def test_01_device_manager(self):
        self.assertIn("access_token", self.post("login", self.data).json)
        self.assertEqual(self.c.get("/api/manager", headers=self.h).status_code, 403)
        other = app.test_client()
        self.assertTrue(other.post("/api/login", json=self.data).json["device"])
        self.assertNotIn(
            "access_token", other.post("/api/login", json=dict(**self.data, device_code="no")).json
        )

    def test_02_pin(self):
        def pin(v):
            return self.post("card/reveal", dict(pin=v), self.h).status_code

        for _ in range(3):
            self.assertEqual(pin("0000"), 401)
        self.assertEqual(pin("1234"), 423)
        with app.app_context():
            u = find_user("rasul")
            uid = u.id
            self.assertTrue(590 < (u.wallet.pin_until - utcnow()).total_seconds() <= 600)
            u.wallet.pin_until = utcnow() - timedelta(seconds=1)
            db.session.commit()
        self.assertEqual(pin("0000"), 423)
        self.assertEqual(self.post("login", self.data).json["user"]["account_status"], "blocked")
        self.post("manager", dict(op="unlock", id=uid), self.ad)
        self.assertEqual(pin("1234"), 200)

    def test_03_hold(self):
        self.assertEqual(self.send(1500000).json["op_status"], "HOLD")
        self.assertEqual(self.balance(), 1600000)
        r = self.c.get("/api/manager", headers=self.ad).json["reviews"][0]
        self.assertEqual(r["score"], 75)
        self.post("manager", dict(op="approved", id=r["id"]), self.ad)
        self.assertEqual(self.send(1500001).json["op_status"], "HOLD")
        self.assertEqual(self.send(1500000).status_code, 200)
        self.assertEqual(self.balance(), 100000)
        with app.app_context():
            self.assertEqual(db.session.get(shield.Review, r["id"]).status, "used")

    def test_04_medium_and_stop(self):
        self.assertTrue(self.send(35000, pin="", to="rollan").json["need_pin"])
        self.assertEqual(self.send(35000, to="rollan").status_code, 200)
        with app.app_context():
            uid = find_user("rollan").id
        self.post("manager", dict(op="deny", id=uid), self.ad)
        bal = self.balance()
        self.assertEqual(self.send(100, to="rollan").json["op_status"], "BLOCKED")
        self.assertEqual(self.balance(), bal)

    def test_rules(self):
        def score(v, **kw):
            ctx = RiskContext(
                v * 100, v * 100, 0, 500000000, 0, False, False, datetime(2026, 12, 5, 2), **kw
            )
            return FraudDetectionChain(BankConfig()).evaluate(ctx).score

        for amount in (500, 1000, 10000):
            self.assertEqual(score(amount), 0)
        self.assertEqual(score(1000, night_count=3), 20)
        self.assertEqual(score(1000, night_count=3, purchase=True), 0)
        self.assertEqual(score(1500000, incoming_tiyn=150000000), 85)
        self.assertEqual(score(100000, median_tiyn=100000), 50)


if __name__ == "__main__":
    unittest.main()
