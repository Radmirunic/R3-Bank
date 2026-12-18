import os
import unittest

os.environ["DATABASE_URL"] = "sqlite:///:memory:"
from app import app, find_user, issue_token


class Online(unittest.TestCase):
    def test_daily(self):
        c = app.test_client()
        with app.app_context():
            h = {"Authorization": "Bearer " + issue_token(find_user("radmir"))}

        def cap(n):
            return c.post("/api/card/online-limit", json={"limit": n}, headers=h).status_code

        def buy(n):
            return c.post(
                "/api/club/buy",
                headers=h,
                json=dict(key="train", pin="1234", nonce="shopping" + str(n)),
            )

        def me():
            return c.get("/api/me?history=all", headers=h).json["data"]

        for n in [-1, 0.5, 10000001]:
            self.assertEqual(cap(n), 400)
        self.assertEqual(cap(0), 200)
        self.assertEqual(buy(1).status_code, 400)
        self.assertEqual(cap(18000), 200)
        r = buy(2)
        self.assertEqual(r.status_code, 200, r.json)
        data = me()
        self.assertEqual(data["card"]["online_spent"], 18000)
        self.assertEqual(buy(3).status_code, 400)
        self.assertEqual(me()["wallet_balance"], data["wallet_balance"])
        self.assertEqual(cap(None), 200)
        self.assertIsNone(me()["card"]["online_limit"])


if __name__ == "__main__":
    unittest.main()
