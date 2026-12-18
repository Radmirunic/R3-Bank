"""R³ Club: fictional partner catalogue, KZT amounts in integer tiyn."""

from datetime import timedelta

from flask import g, request
from flask_jwt_extended import current_user, jwt_required
from sqlalchemy import func

from extensions import db
from ids import generate_txn_id
from models import Notification, Transaction, User, utcnow
from money import TIYN, fmt_kzt, to_tenge
from patterns.errors import BankError
from patterns.structural.proxy import WalletService

# Merchant, category, list price in KZT, instant discount %, cashback %
OFFERS = {
    "train": ("Qala Rail", "Travel", 20000, 10, 6),
    "basket": ("Alma Market", "Shopping", 10000, 5, 4),
    "lunch": ("Dastarhan", "Food", 2500, 8, 3),
    "meal": ("Alma Food", "Food", 6000, 5, 5),
}
CAP = 30000 * TIYN
BONUS = 500 * TIYN


class Member(db.Model):
    uid = db.Column(db.Integer, primary_key=True)
    sponsor = db.Column(db.Integer)
    earned_on = db.Column(db.String(20))


class Sale(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    uid = db.Column(db.Integer, index=True)
    nonce = db.Column(db.String(80), unique=True)
    txn = db.Column(db.String(20), unique=True)
    item = db.Column(db.String(16))
    saved = db.Column(db.Integer)
    cashback = db.Column(db.Integer)
    bonus = db.Column(db.Integer, default=0)
    created = db.Column(db.DateTime, default=utcnow)
    active = db.Column(db.Boolean, default=True)


def code(uid):
    return f"R3-{uid:05d}"


def totals(uid):
    now = utcnow() + timedelta(hours=5)
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0) - timedelta(hours=5)
    sales = Sale.query.filter_by(uid=uid, active=True)
    spent = sales.filter(Sale.created >= start).with_entities(func.sum(Sale.cashback)).scalar() or 0
    saved = sales.with_entities(func.sum(Sale.saved + Sale.cashback)).scalar() or 0
    return max(0, CAP - spent), saved


def quote(key, left):
    merchant, category, base, discount, rate = OFFERS[key]
    price = base * TIYN
    saved = price * discount // 100
    net = price - saved
    return dict(
        key=key,
        merchant=merchant,
        category=category,
        base=base,
        discount=discount,
        rate=rate,
        net=net,
        saved=saved,
        cashback=min(left, net * rate // 100),
    )


def summary(uid):
    left, saved = totals(uid)
    m = db.session.get(Member, uid)
    friends = Member.query.filter_by(sponsor=uid)
    paid = friends.filter(Member.earned_on.isnot(None)).count()
    return dict(
        code=code(uid),
        saving=to_tenge(saved),
        left=to_tenge(left),
        referrals=paid,
        earned=to_tenge((paid + int(bool(m and m.earned_on))) * BONUS),
        sponsor=code(m.sponsor) if m else None,
        eligible=not m and not Sale.query.filter_by(uid=uid).first(),
        offers=[quote(k, left) for k in OFFERS],
    )


def credit(user, amount, txn, label):
    if not amount:
        return
    WalletService(user).credit(amount)
    db.session.add(
        Transaction(
            txn_id=generate_txn_id(),
            receiver_id=user.id,
            channel="REWARD",
            category="R3 Club",
            counterparty=label,
            note=label,
            amount_tiyn=amount,
            external_ref=txn,
        )
    )
    db.session.add(
        Notification(user_id=user.id, title=label, message="+" + fmt_kzt(amount), kind="REWARD")
    )


def refund(txn):
    sale = Sale.query.filter_by(txn=txn.txn_id, active=True).first()
    if not sale:
        return
    for entry in Transaction.query.filter_by(
        channel="REWARD", external_ref=txn.txn_id, status="COMPLETED"
    ):
        WalletService(db.session.get(User, entry.receiver_id)).debit(entry.amount_tiyn)
        entry.status = "REVERSED"
        entry.reversed_at = utcnow()
        db.session.add(
            Notification(
                user_id=entry.receiver_id,
                title="R³ Club",
                message="Возврат бонуса −" + fmt_kzt(entry.amount_tiyn),
                kind="REWARD",
            )
        )
    sale.active = False
    m = db.session.get(Member, sale.uid)
    if m and m.earned_on == txn.txn_id:
        m.earned_on = None


def install(app, facade, ok, run):
    @app.post("/api/club/invite")
    @jwt_required()
    def invite():
        def work():
            uid = current_user.id
            value = str(request.json.get("code", "")).upper().strip()
            suffix = value.removeprefix("R3-")
            if (
                not suffix.isascii()
                or not suffix.isdigit()
                or len(suffix) > 9
                or code(int(suffix)) != value
            ):
                raise BankError("Неверный код R³ Club")
            partner = db.session.get(User, int(suffix))
            if not partner or partner.is_merchant or partner.id == uid or partner.wallet.suspended:
                raise BankError("Нужен действующий код другого клиента")
            if not summary(uid)["eligible"]:
                raise BankError("Код можно ввести один раз до первой покупки в клубе")
            ancestor = partner.id
            while ancestor:
                if ancestor == uid:
                    raise BankError("Взаимные приглашения недоступны")
                link = db.session.get(Member, ancestor)
                ancestor = link.sponsor if link else None
            db.session.add(Member(uid=uid, sponsor=partner.id))
            return ok()

        return run(work)

    @app.post("/api/club/buy")
    @jwt_required()
    def buy():
        def work():
            b = request.json
            uid = current_user.id
            key = str(b.get("key", ""))
            nonce = str(b.get("nonce", ""))
            if key not in OFFERS or not 8 <= len(nonce) <= 60:
                raise BankError("Проверьте предложение")
            nonce = f"{uid}:{nonce}"
            if Sale.query.filter_by(nonce=nonce).first():
                raise BankError("Заказ уже оплачен", 409)
            offer = quote(key, totals(uid)[0])
            shop = User.query.filter_by(username=offer["merchant"], is_merchant=True).one()
            service = facade()
            service._proxy(current_user, current_user).check_pin(str(b.get("pin", "")))
            g.club = True
            result = service.transfer(
                current_user, shop, offer["net"], offer["category"], "R³ Club · " + key
            )
            if result.status == "BLOCKED":
                raise BankError(
                    result.message, 403, commit=True, op_status="BLOCKED", risk=result.risk
                )
            txn = result.txn.txn_id
            sale = Sale(
                uid=uid,
                nonce=nonce,
                txn=txn,
                item=key,
                saved=offer["saved"],
                cashback=offer["cashback"],
            )
            db.session.add(sale)
            credit(current_user, offer["cashback"], txn, "R³ Club · Cashback")
            m = db.session.get(Member, uid)
            bonus = 0
            if m and not m.earned_on and offer["net"] >= 5000 * TIYN:
                bonus = BONUS
                m.earned_on = txn
                sale.bonus = bonus
                for client in (current_user, db.session.get(User, m.sponsor)):
                    credit(client, BONUS, txn, "R³ Club · Friends")
            return ok(txn_id=txn, offer=offer, bonus=bonus)

        return run(work)
