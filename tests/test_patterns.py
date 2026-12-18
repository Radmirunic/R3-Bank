"""Tests for the 12 patterns and 7 end-to-end user scenarios.

Run this module through python run_tests.py to isolate its database.
"""

import os
import sys
import unittest
import uuid
from datetime import datetime
from itertools import count

os.environ["DATABASE_URL"] = "sqlite:///:memory:"
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")

from app import app  # noqa: E402
from models import AuditLog, User  # noqa: E402
from money import TIYN  # noqa: E402
from patterns.behavioral.chain import (  # noqa: E402
    ALLOW,
    BLOCK,
    DECLINE,
    REVIEW,
    FraudDetectionChain,
    RiskContext,
)
from patterns.behavioral.observer import DomainEvent, EventBus, Observer  # noqa: E402
from patterns.behavioral.state import TransactionLifecycle  # noqa: E402
from patterns.behavioral.strategy import (  # noqa: E402
    FeeCalculator,
    InterbankInstantFee,
    InterbankStandardFee,
    InternalTransferFee,
)
from patterns.creational.builder import TransactionBuilder  # noqa: E402
from patterns.creational.factory_method import EmailChannel, SmsChannel, creator_for  # noqa: E402
from patterns.creational.singleton import BankConfig, BankCore  # noqa: E402
from patterns.errors import BankError, InvalidTransition  # noqa: E402
from patterns.structural.adapter import AlatauApiAdapter, SteppeSwiftAdapter  # noqa: E402
from patterns.structural.decorator import MaskSensitiveDataDecorator  # noqa: E402

client = app.test_client()
import shield

manager_token = client.post("/api/manager/login", json={"key": shield.ADMIN}).json["token"]
CORE = BankCore()
CORE.config.night_start_hour = CORE.config.night_end_hour = 0  # deterministic: no night-time rule


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
numbers = count(1)


def register(prefix="u", deposit=None):
    name = f"{prefix}{uuid.uuid4().hex[:6]}"
    res = client.post(
        "/api/register",
        json={
            "username": name,
            "email": f"{name}@test.kz",
            "phone": f"+7709{next(numbers):07d}",
            "password": "Password@123",
        },
    )
    assert res.status_code == 200, res.get_json()
    headers = {
        "X-Manager": manager_token,
        "X-Teaching": "1",
        "Authorization": f"Bearer {res.get_json()['access_token']}",
    }
    if deposit:
        r = client.post("/api/deposit", headers=headers, json={"amount": deposit})
        assert r.status_code == 200, r.get_json()
    return name, headers


def pay(headers, to, amount, category="Transfer"):
    otp = client.post(
        "/api/request_pay_otp", headers=headers, json={"to": to, "amount": amount}
    ).get_json()
    assert "demo_otp" in otp, otp
    return client.post(
        "/api/confirm_pay",
        headers=headers,
        json={
            "to": to,
            "amount": amount,
            "otp": otp["demo_otp"],
            "pin": "1234",
            "category": category,
        },
    )


def me(headers):
    return client.get("/api/me", headers=headers).get_json()["data"]


def ctx(**kw):
    base = dict(
        amount_tiyn=1000 * TIYN,
        wallet_balance_tiyn=50_000 * TIYN,
        spent_today_tiyn=0,
        daily_limit_tiyn=100_000 * TIYN,
        recent_outgoing_count=0,
        is_new_recipient=False,
        is_external=False,
        local_time=datetime(2026, 12, 13, 14, 0),
    )
    base.update(kw)
    return RiskContext(**base)


class _User:
    def __init__(self, id, username):
        self.id, self.username = id, username


# --------------------------------------------------------------------------- #
# Unit tests — one per pattern family
# --------------------------------------------------------------------------- #
class PatternUnitTests(unittest.TestCase):
    def test_singleton_returns_same_instance(self):
        self.assertIs(BankCore(), BankCore())
        self.assertIs(BankCore().event_bus, CORE.event_bus)

    def test_strategy_fees_and_runtime_switch(self):
        calc = FeeCalculator(InternalTransferFee())
        self.assertEqual(calc.fee_for(10_000 * TIYN), 0)
        calc.set_strategy(InterbankStandardFee())
        self.assertEqual(calc.fee_for(10_000 * TIYN), 50 * TIYN)  # 0.3 % = 30 ₸ → minimum 50 ₸
        calc.set_strategy(InterbankInstantFee())
        self.assertEqual(calc.fee_for(40_000 * TIYN), 400 * TIYN)  # 1 %

    def test_builder_validates_and_is_immutable(self):
        a, b = _User(1, "a"), _User(2, "b")
        draft = (
            TransactionBuilder(a)
            .to_user(b)
            .amount(500 * TIYN)
            .category("Food")
            .note(" обед ")
            .build()
        )
        self.assertEqual(
            (draft.channel, draft.category, draft.note, draft.fee_tiyn),
            ("INTERNAL", "Food", "обед", 0),
        )
        with self.assertRaises(Exception):
            draft.amount_tiyn = 1  # frozen dataclass
        with self.assertRaises(BankError):
            TransactionBuilder(a).to_user(a).amount(100).build()  # self-transfer
        with self.assertRaises(BankError):
            TransactionBuilder(a).amount(100).build()  # no receiver

    def test_chain_of_responsibility_verdicts(self):
        chain = FraudDetectionChain(BankConfig(night_start_hour=0, night_end_hour=0))
        self.assertEqual(chain.evaluate(ctx()).verdict, ALLOW)
        review = chain.evaluate(ctx(amount_tiyn=35_000 * TIYN, is_new_recipient=True))  # 30 + 15
        self.assertEqual((review.verdict, review.score), (REVIEW, 45))
        block = chain.evaluate(
            ctx(amount_tiyn=35_000 * TIYN, is_new_recipient=True, recent_outgoing_count=3)
        )
        self.assertEqual((block.verdict, block.score), (BLOCK, 80))
        stop = chain.evaluate(ctx(spent_today_tiyn=99_500 * TIYN))
        self.assertEqual(stop.verdict, DECLINE)
        self.assertEqual(stop.checked_by, ["DailyLimitHandler"])  # hard stop ends the chain

    def test_chain_night_rule(self):
        chain = FraudDetectionChain(BankConfig())
        night = chain.evaluate(ctx(local_time=datetime(2026, 12, 13, 3, 15)))
        self.assertEqual(night.score, 0)

    def test_state_transitions(self):
        life = TransactionLifecycle()
        life.verify()
        life.complete()
        life.reverse()
        self.assertEqual(life.history, ["DRAFT", "VERIFIED", "COMPLETED", "REVERSED"])
        with self.assertRaises(InvalidTransition):
            life.reverse()  # cannot reverse twice
        blocked = TransactionLifecycle()
        blocked.block("fraud")
        with self.assertRaises(InvalidTransition):
            blocked.require_money_movement()
        with self.assertRaises(InvalidTransition):
            TransactionLifecycle().complete()  # DRAFT cannot complete

    def test_adapters_share_one_interface(self):
        for gw in (SteppeSwiftAdapter(), AlatauApiAdapter()):
            ok = gw.send("KZ123456789012345678", "Test", 12_345_67, "ref")
            bad = gw.send("KZ123456789012340000", "Test", 100, "ref")
            self.assertTrue(ok.ok and ok.external_ref)
            self.assertFalse(bad.ok)
            self.assertTrue(gw.recall(ok.external_ref))

    def test_observer_publish_subscribe(self):
        bus, got = EventBus(), []

        class Spy(Observer):
            name = "Spy"

            def update(self, event):
                got.append(event.name)

        spy = Spy()
        bus.subscribe("x", spy)
        bus.subscribe("*", spy)
        self.assertEqual(bus.publish(DomainEvent("x", None)), 2)
        bus.unsubscribe("x", spy)
        bus.publish(DomainEvent("x", None))
        self.assertEqual(got, ["x", "x", "x"])

    def test_factory_method_and_decorator(self):
        self.assertIsInstance(creator_for("sms").create_channel(), SmsChannel)
        self.assertIsInstance(creator_for("email").create_channel(), EmailChannel)
        sent = []

        class Fake(SmsChannel):
            def send(self, user, message):
                sent.append(message.body)

        MaskSensitiveDataDecorator(Fake()).send(
            None,
            type(
                "M",
                (),
                {
                    "title": "t",
                    "kind": "INFO",
                    "body": "IBAN KZ123456789012345678, карта 4532 8812 7640 9012",
                },
            )(),
        )
        self.assertEqual(sent[0], "IBAN KZ••••5678, карта •••• 9012")


# --------------------------------------------------------------------------- #
# User scenarios (Lab 14-15 requirement 11: at least five)
# --------------------------------------------------------------------------- #
class UserScenarios(unittest.TestCase):
    def test_s1_register_login_profile_logout(self):
        """S1. Регистрация → вход → личный кабинет → выход (токен больше не нужен)."""
        name, h = register("s1")
        res = client.post("/api/login", json={"username": name.upper(), "password": "Password@123"})
        self.assertEqual(res.status_code, 200)
        profile = me(h)
        self.assertEqual((profile["wallet_balance"], profile["bank_balance"]), (1000.0, 50_000.0))
        notes = client.get("/api/notifications", headers=h).get_json()["notifications"]
        self.assertEqual(
            notes[0]["title"], "Добро пожаловать в R3 Bank"
        )  # Observer → Factory Method
        self.assertEqual(client.get("/api/me").status_code, 401)  # logged out = no token
        self.assertEqual(
            client.post("/api/login", json={"username": name, "password": "wrong"}).status_code, 401
        )

    def test_s2_internal_transfer_with_otp(self):
        """S2. Перевод клиенту R3 с OTP: баланс, уведомления, журнал аудита, трасса паттернов."""
        a, ha = register("s2a", deposit=20_000)
        b, hb = register("s2b")
        res = pay(ha, b, "2500")
        body = res.get_json()
        self.assertEqual(res.status_code, 200, body)
        self.assertEqual(me(ha)["wallet_balance"], 21_000 - 2500)
        self.assertEqual(me(hb)["wallet_balance"], 1000 + 2500)
        used = [s["pattern"] for s in body["trace"]]
        for p in (
            "Singleton",
            "Facade",
            "Proxy",
            "Builder",
            "Strategy",
            "Chain of Responsibility",
            "State",
            "Command",
            "Observer",
            "Factory Method",
            "Decorator",
        ):
            self.assertIn(p, used)
        with app.app_context():
            uid = User.query.filter_by(username=a).first().id
            self.assertTrue(
                AuditLog.query.filter_by(user_id=uid, event="transaction.completed").count() >= 1
            )

    def test_s3_fraud_is_blocked_and_money_stays(self):
        """S3. 3 перевода подряд + крупный перевод новому получателю → БЛОК, деньги не списаны."""
        a, ha = register("s3a", deposit=49_000)
        b, _ = register("s3b")
        c, _ = register("s3c")
        for _ in range(3):
            self.assertEqual(pay(ha, b, "100").status_code, 200)
        before = me(ha)["wallet_balance"]
        res = pay(ha, c, "35000")
        body = res.get_json()
        self.assertEqual(res.status_code, 403, body)
        self.assertEqual(body["op_status"], "BLOCKED")
        self.assertGreaterEqual(body["risk"]["score"], CORE.config.block_score)
        self.assertEqual(me(ha)["wallet_balance"], before)
        blocked = [t for t in me(ha)["history"] if t["status"] == "BLOCKED"]
        self.assertEqual(len(blocked), 1)
        alerts = client.get("/api/notifications", headers=ha).get_json()["notifications"]
        self.assertTrue(
            any(n["kind"] == "SECURITY" and "заблокирована" in n["title"] for n in alerts)
        )

    def test_s4_interbank_transfer_via_adapter(self):
        """S4. Перевод в другой банк: мгновенный тариф 1 % (мин. 150 ₸); отказ банка → полный откат."""
        a, ha = register("s4", deposit=20_000)
        base = {
            "bank": "ALATAU",
            "iban": "KZ12 3456 7890 1234 5678",
            "holder": "Aigerim S.",
            "amount": "10000",
            "speed": "instant",
            "pin": "1234",
        }
        res = client.post("/api/interbank/transfer", headers=ha, json=base)
        body = res.get_json()
        self.assertEqual(res.status_code, 200, body)
        self.assertEqual(body["fee"], 150.0)
        self.assertIn("Adapter", [s["pattern"] for s in body["trace"]])
        self.assertEqual(me(ha)["wallet_balance"], 21_000 - 10_150)
        before = me(ha)["wallet_balance"]
        bad = client.post(
            "/api/interbank/transfer",
            headers=ha,
            json={**base, "bank": "STEPPE", "iban": "KZ12 3456 7890 1234 0000", "amount": "1000"},
        )
        self.assertEqual(bad.status_code, 502, bad.get_json())
        self.assertEqual(me(ha)["wallet_balance"], before)  # rolled back

    def test_s5_reverse_transfer_command_undo(self):
        """S5. Отмена перевода (Command.undo + State): COMPLETED → REVERSED, повторная отмена запрещена."""
        a, ha = register("s5a", deposit=10_000)
        b, hb = register("s5b")
        txn_id = pay(ha, b, "3000").get_json()["txn_id"]
        res = client.post(f"/api/transactions/{txn_id}/reverse", headers=ha)
        self.assertEqual(res.status_code, 200, res.get_json())
        self.assertEqual(me(ha)["wallet_balance"], 11_000)
        self.assertEqual(me(hb)["wallet_balance"], 1000)
        again = client.post(f"/api/transactions/{txn_id}/reverse", headers=ha)
        self.assertEqual(again.status_code, 409)
        self.assertEqual(
            client.post(f"/api/transactions/{txn_id}/reverse", headers=hb).status_code, 404
        )

    def test_s6_frozen_card_and_pin_proxy(self):
        """S6. Proxy: заморозка блокирует перевод; реквизиты без PIN скрыты; 3 неверных PIN → блокировка."""
        a, ha = register("s6a", deposit=5_000)
        b, _ = register("s6b")
        self.assertTrue(client.post("/api/card/freeze", headers=ha).get_json()["frozen"])
        res = client.post("/api/request_pay_otp", headers=ha, json={"to": b, "amount": "100"})
        self.assertEqual(res.status_code, 403)
        client.post("/api/card/freeze", headers=ha)
        masked = client.post("/api/card/reveal", headers=ha, json={}).get_json()
        self.assertTrue(masked["masked"])
        self.assertIn("••••", masked["card_number"])
        codes = [
            client.post("/api/card/reveal", headers=ha, json={"pin": "0000"}).status_code
            for _ in range(4)
        ]
        self.assertEqual(codes, [401, 401, 401, 423])
        self.assertEqual(
            client.post("/api/card/reveal", headers=ha, json={"pin": "1234"}).status_code, 423
        )

    def test_s7_notification_channel_and_masking(self):
        """S7. Клиент выбирает SMS → уведомления приходят через SmsChannel, IBAN замаскирован."""
        a, ha = register("s7", deposit=5_000)
        r = client.post("/api/settings/notify_channel", headers=ha, json={"channel": "sms"})
        self.assertEqual(r.status_code, 200)
        res = client.post(
            "/api/interbank/transfer",
            headers=ha,
            json={
                "bank": "STEPPE",
                "iban": "KZ98 7654 3210 9876 5432",
                "holder": "Test",
                "amount": "500",
                "speed": "standard",
                "pin": "1234",
                "note": "KZ987654321098765432",
            },
        )
        self.assertEqual(res.status_code, 200, res.get_json())
        n = client.get("/api/notifications", headers=ha).get_json()["notifications"][0]
        self.assertEqual(n["channel"], "sms")
        self.assertNotIn("KZ987654321098765432", n["message"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
