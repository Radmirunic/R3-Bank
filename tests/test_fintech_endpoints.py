import os
import unittest

os.environ["DATABASE_URL"] = "sqlite:///:memory:"
import sys

# Ensure UTF-8 output on Windows terminal
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")

from app import Transaction, User, app

client = app.test_client()


class FintechEndpoints(unittest.TestCase):
    def test_fintech_flows(self):
        login_res = client.post("/api/login", json={"username": "ayan", "password": "DemoR3@123"})
        import shield

        assert login_res.json["device"]
        login_res = client.post(
            "/api/login",
            json=dict(
                username="ayan",
                password="DemoR3@123",
                device_code=next(iter(shield.codes.values()))[0].decode(),
            ),
        )
        assert login_res.status_code == 200, f"Login failed: {login_res.data}"
        token = login_res.json.get("access_token") or login_res.json.get("token")
        headers = {"Authorization": f"Bearer {token}"}

        me_res = client.get("/api/me", headers=headers)
        assert me_res.status_code == 200
        me_data = me_res.json["data"]
        assert me_data["username"] == "ayan"
        wallet = me_data["wallet"]
        assert "card_frozen" in wallet
        assert "daily_limit_kzt" in wallet
        assert "primary_bank" in wallet

        rewards_res = client.get("/api/rewards", headers=headers)
        assert rewards_res.status_code == 200
        rewards = rewards_res.json["rewards"]
        assert len(rewards) >= 1
        unclaimed = [r for r in rewards if not r["claimed"]]

        if unclaimed:
            target_id = unclaimed[0]["id"]
            pre_bal = me_data["wallet_balance"]
            claim_res = client.post(
                "/api/rewards/claim", headers=headers, json={"reward_id": target_id}
            )
            assert claim_res.status_code == 200
            assert claim_res.json["claimed"] is True
            new_bal = claim_res.json["new_balance"]
            assert new_bal > pre_bal

        fetch_res = client.post(
            "/api/bills/fetch",
            headers=headers,
            json={"category": "electricity", "consumer_id": "102938475"},
        )
        assert fetch_res.status_code == 200
        bill = fetch_res.json["bill"]
        assert bill["biller"] == "Almaty Energy Demo"
        bill_id = bill["bill_id"]

        # Pay bill with default demo MPIN 1234
        pay_res = client.post(
            "/api/bills/pay", headers=headers, json={"bill_id": bill_id, "mpin": "1234"}
        )
        assert pay_res.status_code == 200
        assert pay_res.json["status"] == "success"

        # Freeze toggle
        freeze_res = client.post("/api/card/freeze", headers=headers)
        assert freeze_res.status_code == 200
        assert freeze_res.json["frozen"] is True

        unfreeze_res = client.post("/api/card/freeze", headers=headers)
        assert unfreeze_res.status_code == 200
        assert unfreeze_res.json["frozen"] is False

        # Reveal PAN & CVV — Protection Proxy: without PIN the details stay masked
        masked_res = client.post("/api/card/reveal", headers=headers)
        assert masked_res.status_code == 200
        assert masked_res.json["masked"] is True and masked_res.json["cvv"] == "•••"
        reveal_res = client.post("/api/card/reveal", headers=headers, json={"pin": "1234"})
        assert reveal_res.status_code == 200
        assert "card_number" in reveal_res.json
        assert reveal_res.json["cvv"] == "481"

        # Limit update
        limit_res = client.post("/api/card/limit", headers=headers, json={"limit_kzt": 85000})
        assert limit_res.status_code == 200
        assert limit_res.json["limit_kzt"] == 85000

        # Test daily cap boundary enforcement
        tight_limit = client.post("/api/card/limit", headers=headers, json={"limit_kzt": 5000})
        assert tight_limit.status_code == 200
        over_limit_bill = client.post(
            "/api/bills/pay",
            headers=headers,
            json={
                "category": "Electricity",
                "operator": "Almaty Energy Demo",
                "consumer_id": "999888",
                "amount": 7500.00,
                "mpin": "1234",
            },
        )
        assert over_limit_bill.status_code == 400
        err_msg = over_limit_bill.json.get("msg") or over_limit_bill.json.get("error", "")
        assert "дневной лимит" in err_msg.lower()

        # Reset limit back to healthy ₸100 000
        reset_lim = client.post("/api/card/limit", headers=headers, json={"limit_kzt": 100000})
        assert reset_lim.status_code == 200

        # Switch bank instrument
        bank_res = client.post("/api/card/switch_bank", headers=headers)
        assert bank_res.status_code == 200

        notif_res = client.get("/api/notifications", headers=headers)
        assert notif_res.status_code == 200
        assert len(notif_res.json["notifications"]) >= 1

        read_res = client.post("/api/notifications/read", headers=headers)
        assert read_res.status_code == 200

        sync_res = client.get("/api/sync", headers=headers)
        assert sync_res.status_code == 200
        sync_data = sync_res.json["wallet"]
        assert "wallet_balance" in sync_data
        assert "unread_notifications" in sync_data

        # Seed records must refer to the intended demo identity.
        with app.app_context():
            assert User.query.filter_by(username="ayan").one().wallet is not None
            assert (
                Transaction.query.filter_by(txn_id="TXN-SEED0001").one().receiver.username == "ayan"
            )


if __name__ == "__main__":
    unittest.main()
