import os
import unittest

os.environ["DATABASE_URL"] = "sqlite:///:memory:"
import sys

sys.stdout.reconfigure(encoding="utf-8")
from app import User, app, db


class AuthFlow(unittest.TestCase):
    def test_auth_and_features(self):
        client = app.test_client()

        with app.app_context():
            old = User.query.filter_by(username="testuser1").first()
            if old:
                db.session.delete(old)
                db.session.commit()

        res = client.post(
            "/api/register",
            json={
                "username": "TestUser1 ",
                "email": "testuser1@r3bank.dev",
                "phone": "+77000000001",
                "password": "Password@123",
            },
        )
        assert res.status_code == 200, f"Register failed: {res.data}"
        reg_data = res.get_json()
        assert reg_data["status"] == "success"
        assert "access_token" in reg_data, "No access token in registration response!"
        assert reg_data["username"] == "testuser1", (
            f"Username was not normalized: {reg_data['username']}"
        )
        token = reg_data["access_token"]
        user_data = reg_data["user"]
        assert user_data["wallet_balance"] == 1000.0, (
            f"Expected 1000.0, got {user_data['wallet_balance']}"
        )
        assert user_data["bank_balance"] == 50000.0, (
            f"Expected 50000.0, got {user_data['bank_balance']}"
        )

        res_me = client.get("/api/me", headers={"Authorization": f"Bearer {token}"})
        assert res_me.status_code == 200, f"Me failed: {res_me.data}"
        me_data = res_me.get_json()
        assert me_data["data"]["username"] == "testuser1"

        res_login = client.post(
            "/api/login", json={"username": "  TESTUSER1  ", "password": "Password@123"}
        )
        assert res_login.status_code == 200, f"Login failed: {res_login.data}"
        login_data = res_login.get_json()
        assert login_data["status"] == "success"
        assert "access_token" in login_data
        assert login_data["access_token"]

        res_founder = client.post("/api/login", json={"username": "Ayan", "password": "DemoR3@123"})
        import shield

        assert res_founder.json["device"]
        res_founder = client.post(
            "/api/login",
            json=dict(
                username="ayan",
                password="DemoR3@123",
                device_code=next(iter(shield.codes.values()))[0].decode(),
            ),
        )
        assert res_founder.status_code == 200
        founder_data = res_founder.get_json()
        f_user = founder_data["user"]
        assert f_user["wallet_balance"] == 45000.0, (
            f"Expected 45000.0, got {f_user['wallet_balance']}"
        )
        assert f_user["bank_balance"] == 150000.0, (
            f"Expected 150000.0, got {f_user['bank_balance']}"
        )
        assert f_user["net_worth"] == 220000.0, f"Expected 220000.0, got {f_user['net_worth']}"

        f_token = founder_data["access_token"]
        res_dir = client.get("/api/users/directory", headers={"Authorization": f"Bearer {f_token}"})
        assert res_dir.status_code == 200
        dir_data = res_dir.get_json()["directory"]
        dir_usernames = [d["username"] for d in dir_data]
        assert "testuser1" in dir_usernames
        assert "Dastarhan" in dir_usernames
        assert "Alma Market" in dir_usernames

        res_vaults = client.get("/api/vaults", headers={"Authorization": f"Bearer {f_token}"})
        assert res_vaults.status_code == 200
        vaults = res_vaults.get_json()["vaults"]
        assert len(vaults) == 2
        v1_id = vaults[0]["id"]
        res_dep = client.post(
            "/api/vaults/deposit",
            json={"vault_id": v1_id, "amount": 1000},
            headers={"Authorization": f"Bearer {f_token}"},
        )
        assert res_dep.status_code == 200
        res_with = client.post(
            "/api/vaults/withdraw",
            json={"vault_id": v1_id, "amount": 1000},
            headers={"Authorization": f"Bearer {f_token}"},
        )
        assert res_with.status_code == 200

        # Analytics use the same ledger totals as the web dashboard.
        snapshot = client.get("/api/me", headers={"Authorization": f"Bearer {f_token}"}).get_json()[
            "data"
        ]
        assert snapshot["stats"]["in"] > 0
        assert snapshot["stats"]["out"] > 0


if __name__ == "__main__":
    unittest.main()
