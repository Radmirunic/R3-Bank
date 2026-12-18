import os
import unittest

os.environ["DATABASE_URL"] = "sqlite:///:memory:"
from app import app, find_user, issue_token
from shield import ADMIN


class Core(unittest.TestCase):
    def setUp(self):
        self.c = app.test_client()
        with app.app_context():
            user = find_user("radmir")
            self.uid = user.id
            self.user = {"Authorization": "Bearer " + issue_token(user)}
        self.key = {
            "X-Manager": self.c.post("/api/manager/login", json={"key": ADMIN}).json["token"]
        }

    def manage(self, op, amount=None):
        return self.c.post(
            "/api/manager", headers=self.key, json=dict(op=op, id=self.uid, amount=amount)
        )

    def snapshot(self):
        return self.c.get("/api/me", headers=self.user).json["data"]

    def test_account(self):
        for op, status in [("review", "review"), ("arrest", "arrest"), ("lock", "blocked")]:
            self.assertEqual(self.manage(op).status_code, 200)
            self.assertEqual(self.snapshot()["account_status"], status)
            for path in [
                "deposit",
                "confirm_pay",
                "card/limit",
                "interbank/transfer",
                "vaults/withdraw",
                "bills/pay",
                "club/buy",
                "card/reveal",
                "rewards/claim",
            ]:
                self.assertEqual(
                    self.c.post("/api/" + path, headers=self.user, json={}).status_code, 423, path
                )
            self.assertEqual(self.manage("fund", 250).status_code, 409)
            self.manage("unlock")
            self.assertEqual(self.snapshot()["account_status"], "active")

    def test_removed(self):
        for path in [
            "requests",
            "request_money",
            "split_bill",
            "requests/123/approve",
            "requests/123/cancel",
            "requests/123/decline",
        ]:
            self.assertEqual(
                self.c.post("/api/" + path, headers=self.user, json={}).status_code, 404
            )
        self.assertNotIn("requests", self.snapshot())
        self.assertEqual(
            self.c.post(
                "/api/request_pay_otp", headers=self.user, json={"request_id": "1"}
            ).status_code,
            410,
        )

    def test_reserve(self):
        amount = self.snapshot()["bank_balance"]
        self.assertEqual(
            self.c.post(
                "/api/manager", headers=self.user, json={"op": "fund", "amount": 25, "id": self.uid}
            ).status_code,
            403,
        )
        self.assertEqual(self.manage("fund", 1000000.25).json["reserve"], 99998999999.75)
        self.assertEqual(self.snapshot()["bank_balance"], amount + 1000000.25)
        self.assertEqual(self.manage("return", 50000000).status_code, 409)
        self.assertEqual(self.manage("return", 1000000.25).json["reserve"], 100000000000)
        self.assertEqual(self.snapshot()["bank_balance"], amount)


if __name__ == "__main__":
    unittest.main()
