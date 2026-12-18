"""Local demo only. A browser cookie identifies a browser profile, not hardware."""

import hashlib
import json
import secrets
import time
from datetime import timedelta

from flask import jsonify, request
from sqlalchemy import update

from extensions import db
from models import (
    AuditLog,
    BankReserve,
    Notification,
    OtpChallenge,
    Transaction,
    User,
    Wallet,
    utcnow,
)
from money import TIYN, fmt_kzt, parse_amount
from patterns.errors import BankError

NAMES = {"rasul": "Ашуров Мухаммат Расул", "radmir": "Азатов Радмир", "rollan": "Агисаев Роллан"}
ADMIN = secrets.token_hex(5).upper()
codes = {}
sessions = {}


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


class Browser(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    owner = db.Column(db.Integer, index=True)
    key = db.Column(db.String(64))


class Review(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    owner = db.Column(db.Integer, index=True)
    key = db.Column(db.String(64), index=True)
    target = db.Column(db.String(120))
    amount = db.Column(db.Integer)
    score = db.Column(db.Integer)
    details = db.Column(db.Text)
    status = db.Column(db.String(20), default="pending")
    until = db.Column(db.DateTime)


class ManagerAlert(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    owner = db.Column(db.Integer, nullable=False)
    target = db.Column(db.String(120))
    amount = db.Column(db.Integer, nullable=False)
    ref = db.Column(db.String(64), unique=True)
    kind = db.Column(db.String(20))
    score = db.Column(db.Integer)
    reason = db.Column(db.Text)
    created = db.Column(db.DateTime, default=utcnow)
    seen = db.Column(db.Boolean, default=False, index=True)


def manager_ok():
    return sessions.get(request.headers.get("X-Manager"), 0) > time.monotonic()


def check_hold(d, r):
    key = digest(
        json.dumps(
            [
                d.sender.id,
                d.counterparty,
                d.iban,
                d.holder,
                d.amount_tiyn,
                d.fee_tiyn,
                d.channel,
                d.fee_title,
                d.category,
                d.note,
                r.score,
                d.sender.wallet.watch,
                d.receiver.wallet.watch if d.receiver else None,
            ]
        )
    )
    case = (
        Review.query.filter(Review.key == key, Review.until > utcnow(), Review.status != "used")
        .order_by(Review.id.desc())
        .first()
    )
    if case and case.status == "approved":
        if (
            db.session.execute(
                update(Review)
                .where(Review.id == case.id, Review.status == "approved")
                .values(status="used")
            ).rowcount
            != 1
        ):
            raise BankError("Разрешение уже использовано.", 409)
        return
    if case and case.status == "declined":
        raise BankError("Менеджер отклонил перевод. Списания нет.", 403, op_status="REJECTED")
    if not case:
        case = Review(
            owner=d.sender.id,
            key=key,
            target=d.counterparty,
            amount=d.amount_tiyn,
            score=r.score,
            details=" · ".join(r.flags),
            until=utcnow() + timedelta(minutes=15),
        )
        db.session.add(case)
        db.session.flush()
        db.session.add(
            ManagerAlert(
                owner=case.owner,
                target=case.target,
                amount=case.amount,
                ref=f"REVIEW-{case.id}",
                kind="HOLD",
                score=case.score,
                reason="; ".join(r.flags),
            )
        )
        db.session.add(
            AuditLog(
                user_id=d.sender.id, event="shield.hold", details=case.details, severity="warning"
            )
        )
    raise BankError(
        "Перевод на проверке. Деньги не списаны.",
        409,
        commit=True,
        op_status="HOLD",
        risk=r.as_dict(),
    )


def remember(user, response):
    value = request.cookies.get("ruby_browser") or secrets.token_urlsafe(32)
    db.session.add(Browser(owner=user.id, key=digest(value)))
    db.session.add(AuditLog(user_id=user.id, event="device.confirmed"))
    db.session.commit()
    response.set_cookie("ruby_browser", value, max_age=2592000, httponly=True, samesite="Strict")
    return response


def authenticate(user, info, success, err):
    cookie = request.cookies.get("ruby_browser")
    if cookie and Browser.query.filter_by(owner=user.id, key=digest(cookie)).first():
        return success()
    now = time.monotonic()
    row = codes.get(user.id)
    if row and row[1] > now and info.get("device_code"):
        if row[2] <= 0:
            return err("Исчерпаны попытки. Дождитесь истечения 3 минут.", 429)
        row[2] -= 1
        if secrets.compare_digest(row[0], str(info["device_code"]).strip().encode()):
            codes.pop(user.id, None)
            return remember(user, success())
        return err("Неверный код устройства.", 401, device=True)
    if not row or row[1] <= now:
        code = f"{secrets.randbelow(1000000):06}"
        codes[user.id] = [code.encode(), now + 180, 5]
        print(f"R3 DEVICE / {user.username} / {code} (180s)", flush=True)
    return err("Код подтверждения в терминале R3 DEVICE", 401, device=True)


def install(app):
    @app.post("/api/manager/login")
    def login_manager():
        if not secrets.compare_digest(
            str(request.json.get("key", "")).upper().strip().encode(), ADMIN.encode()
        ):
            return jsonify(msg="Неверный ключ R3 ADMIN"), 403
        token = secrets.token_urlsafe(32)
        sessions[token] = time.monotonic() + 1800
        return jsonify(token=token)

    @app.post("/api/manager/logout")
    def logout_manager():
        sessions.pop(request.headers.get("X-Manager"), None)
        return jsonify(status="success")

    @app.route("/api/manager", methods=["GET", "POST"])
    def manage():
        if not manager_ok():
            return jsonify(msg="R3 ADMIN"), 403
        if request.method == "POST" and request.json.get("op") == "seen":
            ids = request.json.get("ids", [])
            if not isinstance(ids, list) or len(ids) > 50 or any(type(i) is not int for i in ids):
                return jsonify(msg="400"), 400
            db.session.execute(
                update(ManagerAlert).where(ManagerAlert.id.in_(ids)).values(seen=True)
            )
            db.session.commit()
        elif request.method == "POST":
            b = request.json
            op = b.get("op")
            if op in ("approved", "declined"):
                row = db.session.get(Review, b["id"])
                if not row or row.status != "pending" or row.until <= utcnow():
                    return jsonify(msg="Заявка уже закрыта"), 409
                u = db.session.get(User, row.owner)
                row.status = op
                detail = f"#{row.id} {row.target} {row.amount / 100:g} ₸"
            else:
                u = db.session.get(User, b["id"])
                if not u:
                    return jsonify(msg="404"), 404
                w = u.wallet
                if op in ("fund", "return"):
                    if u.is_merchant or w.account_status != "active":
                        return jsonify(msg="Нужен активный клиентский счёт."), 409
                    try:
                        amount = parse_amount(b.get("amount"), max_tiyn=100_000_000_000 * TIYN)
                    except ValueError as ex:
                        return jsonify(msg=str(ex)), 400
                    delta = amount if op == "fund" else -amount
                    debit = db.session.execute(
                        update(BankReserve)
                        .where(BankReserve.id == 1, BankReserve.balance >= delta)
                        .values(balance=BankReserve.balance - delta)
                    )
                    credit = db.session.execute(
                        update(Wallet)
                        .where(
                            Wallet.user_id == u.id,
                            Wallet.bank_balance_tiyn >= -delta,
                            Wallet.suspended.is_(False),
                            Wallet.restriction == "active",
                        )
                        .values(bank_balance_tiyn=Wallet.bank_balance_tiyn + delta)
                    )
                    if debit.rowcount != 1 or credit.rowcount != 1:
                        db.session.rollback()
                        return jsonify(msg="Недостаточно средств на выбранном счёте."), 409
                elif op in ("lock", "arrest", "review"):
                    if w.suspended and op != "lock":
                        return jsonify(msg="Сначала снимите блокировку."), 409
                    w.suspended = op == "lock"
                    w.restriction = "active" if op == "lock" else op
                    db.session.execute(db.delete(OtpChallenge).where(OtpChallenge.user_id == u.id))
                elif op == "unlock":
                    w.suspended = False
                    w.restriction = "active"
                    w.pin_until = None
                    w.pin_attempts = 0
                elif op in ("report", "deny", "gaming", "clear"):
                    w.watch = op
                else:
                    return jsonify(msg="400"), 400
                detail = u.username
                if op in ("fund", "return"):
                    detail += " · " + fmt_kzt(amount)
            db.session.add(AuditLog(user_id=u.id, event="manager." + op, details=detail))
            captions = {
                "review": "Счёт на проверке",
                "arrest": "На счёт наложен арест",
                "fund": "Пополнение банковского счёта из резерва",
                "return": "Возврат в резерв банка",
                "approved": "Перевод одобрен. Повторите операцию",
                "declined": "Перевод отклонён",
                "lock": "Счёт заблокирован",
                "unlock": "Счёт разблокирован",
            }
            if op in captions:
                db.session.add(
                    Notification(user_id=u.id, kind="SECURITY", title=captions[op], message=detail)
                )
            db.session.commit()
        users = User.query.order_by(User.is_merchant, User.id).all()
        names = {u.id: u.username for u in users}
        inbox = (
            ManagerAlert.query.order_by(ManagerAlert.seen.asc(), ManagerAlert.id.desc())
            .limit(50)
            .all()
        )
        return jsonify(
            reserve=db.session.get(BankReserve, 1).balance / 100,
            unread=ManagerAlert.query.filter_by(seen=False).count(),
            alerts=[
                dict(
                    id=a.id,
                    name=names.get(a.owner),
                    target=a.target,
                    amount=a.amount / 100,
                    ref=a.ref,
                    kind=a.kind,
                    score=a.score,
                    reason=a.reason,
                    at=a.created.isoformat() + "Z",
                    seen=a.seen,
                )
                for a in inbox
            ],
            users=[
                dict(
                    id=u.id,
                    name=u.username,
                    balance=u.wallet.balance_tiyn / 100,
                    watch=u.wallet.watch,
                    account_status=u.wallet.account_status,
                    bank=u.wallet.bank_balance_tiyn / 100,
                    locked=u.wallet.suspended,
                    paused=bool(u.wallet.pin_until),
                    merchant=u.is_merchant,
                )
                for u in users
            ],
            reviews=[
                dict(
                    id=r.id,
                    name=names[r.owner],
                    target=r.target,
                    amount=r.amount / 100,
                    score=r.score,
                    details=r.details,
                    until=r.until.isoformat() + "Z",
                    status=r.status,
                )
                for r in Review.query.filter(Review.until > utcnow()).order_by(Review.id.desc())
            ],
            events=[
                dict(
                    name=names.get(a.user_id),
                    event=a.event,
                    detail=a.details,
                    time=a.created_at.isoformat() + "Z",
                )
                for a in AuditLog.query.order_by(AuditLog.id.desc()).limit(35)
            ],
            tx=[
                dict(
                    name=names.get(t.sender_id, "R³"),
                    target=names.get(t.receiver_id, t.counterparty or "R³"),
                    score=t.risk_score,
                    status=t.status,
                    amount=t.amount_tiyn / 100,
                    flags=t.risk_flags,
                )
                for t in Transaction.query.order_by(Transaction.id.desc()).limit(60)
            ],
        )
