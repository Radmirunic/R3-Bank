import os
import unittest

os.environ["DATABASE_URL"] = "sqlite:///:memory:"
from app import app, db, find_user, issue_token
from club import CAP, Sale
from models import Reward


class ClubTest(unittest.TestCase):
    def setUp(self):
        self.c = app.test_client()
        with app.app_context():
            self.a, self.b = [
                {"Authorization": "Bearer " + issue_token(find_user(n))}
                for n in ("rasul", "radmir")
            ]

    def post(self, path, headers, **fields):
        return self.c.post("/api/" + path, headers=headers, json=fields)

    def me(self, h):
        return self.c.get("/api/me", headers=h).json["data"]

    def test_cashback_referrals_reversal(self):
        first, second = self.me(self.a), self.me(self.b)
        code = first["club"]["code"]
        self.assertEqual(self.post("club/invite", self.a, code=code).status_code, 400)
        self.assertEqual(self.post("club/invite", self.b, code=code).status_code, 200)
        self.assertEqual(self.post("club/invite", self.b, code=code).status_code, 400)
        self.assertEqual(
            self.post("club/invite", self.a, code=second["club"]["code"]).status_code, 400
        )

        def buy(n, key="train"):
            return self.post(
                "club/buy", self.b, key=key, pin="1234", nonce="testcase" + str(n), price=1, rate=99
            )

        with app.app_context():
            before = Reward.query.count()
        r = buy(1)
        self.assertEqual(r.status_code, 200, r.json)
        self.assertEqual(r.json["offer"]["cashback"], 108000)
        self.assertEqual(buy(1).status_code, 409)
        self.assertEqual(self.me(self.b)["wallet_balance"], 340000 - 18000 + 1080 + 500)
        self.assertEqual(self.me(self.a)["wallet_balance"], 1600500)
        self.assertEqual(
            self.post("transactions/" + r.json["txn_id"] + "/reverse", self.b).status_code, 200
        )
        self.assertEqual(self.me(self.b)["wallet_balance"], 340000)
        self.assertEqual(self.me(self.a)["wallet_balance"], 1600000)
        self.assertEqual(self.me(self.b)["club"]["saving"], 0)
        self.assertEqual(buy(2, "lunch").json["bonus"], 0)
        self.assertEqual(buy(3, "basket").json["bonus"], 50000)
        self.assertEqual(buy(4, "meal").json["bonus"], 0)
        with app.app_context():
            self.assertEqual(before, Reward.query.count())
            row = Sale.query.filter_by(active=True).first()
            row.cashback = CAP
            db.session.commit()
        self.assertEqual(buy(5).json["offer"]["cashback"], 0)


if __name__ == "__main__":
    unittest.main()
