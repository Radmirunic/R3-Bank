import os
import unittest

os.environ["DATABASE_URL"] = "sqlite:///:memory:"
import shield
from app import app, find_user, issue_token


class GuardTests(unittest.TestCase):
    def setUp(self):
        self.c = app.test_client()
        with app.app_context():
            self.h = {"Authorization": "Bearer " + issue_token(find_user("rasul"))}
        key = self.c.post("/api/manager/login", json={"key": shield.ADMIN}).json["token"]
        self.admin = {"X-Manager": key}

    def safe(self, result):
        text = str(result.json).lower()
        for name in (
            "risk",
            "trace",
            "score",
            "flagged",
            "verdict",
            "риск",
            "подозрител",
            "порог",
            "антифрод",
            "checked_by",
            "перевода за",
            "новый получатель",
        ):
            self.assertNotIn(name, text)
        return result.json

    def send(self, amount, to="radmir"):
        b = {"to": to, "amount": amount}
        otp = self.safe(self.c.post("/api/request_pay_otp", headers=self.h, json=b))
        return self.safe(
            self.c.post(
                "/api/confirm_pay", headers=self.h, json=dict(**b, pin="1234", otp=otp["demo_otp"])
            )
        )

    def inbox(self):
        return self.c.get("/api/manager", headers=self.admin).json

    def test_client_and_admin(self):
        self.assertEqual(self.c.get("/api/manager", headers=self.h).status_code, 403)
        self.assertEqual(self.c.get("/api/patterns", headers=self.h).status_code, 403)
        self.assertNotIn("FraudDetectionChain", self.c.get("/patterns").text)
        self.assertIn("FraudDetectionChain", self.c.get("/patterns", headers=self.admin).text)
        self.safe(
            self.c.post(
                "/api/transfer/preview", headers=self.h, json=dict(to="radmir", amount=1500000)
            )
        )
        self.safe(
            self.c.post(
                "/api/interbank/preview",
                headers=self.h,
                json=dict(bank="ALATAU", holder="Demo", iban="KZ123456789012345678", amount=40000),
            )
        )
        self.assertEqual(self.inbox()["unread"], 0)
        self.assertEqual(self.send(1500000)["op_status"], "HOLD")
        self.assertEqual(self.inbox()["alerts"][0]["kind"], "HOLD")
        self.assertEqual(self.send(35000)["op_status"], "COMPLETED")
        for _ in range(3):
            self.send(100)
        self.assertIn("за 10 мин", self.inbox()["alerts"][0]["reason"])
        self.assertEqual(self.send(35000, "rollan")["op_status"], "BLOCKED")
        for url in ("me", "security", "notifications", "sync"):
            self.safe(self.c.get("/api/" + url, headers=self.h))
        self.assertEqual(self.c.post("/api/ai/ask", headers=self.h, json={}).status_code, 404)
        self.assertEqual(self.c.get("/api/ai/insights", headers=self.h).status_code, 404)
        inbox = self.inbox()
        self.assertEqual(inbox["alerts"][0]["name"], "rasul")
        self.assertEqual(inbox["alerts"][0]["kind"], "BLOCKED")
        self.assertGreaterEqual(inbox["alerts"][0]["score"], 80)
        body = {"op": "seen", "ids": [inbox["alerts"][0]["id"]]}
        self.assertEqual(
            self.c.post("/api/manager", json=body, headers=self.admin).json["unread"],
            inbox["unread"] - 1,
        )
        self.c.post("/api/manager/logout", json={}, headers=self.admin)
        self.assertEqual(self.c.get("/api/manager", headers=self.admin).status_code, 403)


if __name__ == "__main__":
    unittest.main()
