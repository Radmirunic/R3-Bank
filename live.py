"""Optional closed classroom demonstration. No public proxy or Internet hosting."""

import ipaddress
import secrets
import time
from datetime import timedelta

from flask import jsonify, make_response, redirect, render_template, request
from flask_jwt_extended import current_user, jwt_required

from extensions import db
from models import AuditLog, Notification, OtpChallenge, User, utcnow
from money import fmt_kzt, to_tenge
from patterns.errors import BankError
from shield import NAMES, digest

PRIVATE = tuple(map(ipaddress.ip_network, ["10.0.0.0/8", "192.168.0.0/16", "172.16.0.0/12"]))
keys = {}
browsers = {}
attempts = {}


def rotate(name):
    keys[name] = f"{secrets.randbelow(1000000):06}"
    print(f"R3 LIVE / {name} / {keys[name]}", flush=True)


def local():
    return request.remote_addr in ("127.0.0.1", "::1")


def install(app):
    for name in NAMES:
        rotate(name)

    @app.before_request
    def gate():
        if not local():
            if not any(ipaddress.ip_address(request.remote_addr) in n for n in PRIVATE):
                return "Private demo only", 403
            if request.path.startswith("/api/manager") or request.headers.get("X-Manager"):
                return jsonify(msg="Управление доступно только на телефоне через 127.0.0.1"), 403
        if request.path == "/join":
            return
        if browsers.get(digest(request.cookies.get("r3live", "")), 0) > time.monotonic():
            return
        if request.path.startswith("/api/"):
            return jsonify(msg="Откройте /join и введите новый код R3 LIVE.", join=True), 401
        return redirect("/join")

    @app.route("/join", methods=["GET", "POST"])
    def join():
        error = ""
        if request.method == "POST":
            ip = request.remote_addr
            now = time.monotonic()
            recent = [v for v in attempts.get(ip, []) if v > now - 60]
            name = request.form.get("name", "")
            key = request.form.get("key", "").strip()
            if len(recent) >= 6:
                error = "Слишком много ошибок. Подождите минуту."
            elif name in keys and secrets.compare_digest(keys[name].encode(), key.encode()):
                issue_token = app.config["LIVE_TOKEN"]
                user = User.query.filter_by(username=name).one()
                attempts.pop(ip, None)
                rotate(name)
                value = secrets.token_urlsafe(32)
                browsers[digest(value)] = now + 3 * 3600
                response = make_response(render_template("join.html", token=issue_token(user)))
                response.set_cookie(
                    "r3live", value, httponly=True, samesite="Strict", max_age=10800
                )
                response.headers["Cache-Control"] = "no-store"
                return response
            else:
                attempts[ip] = recent + [now]
                error = "Код не подходит. Найдите последнюю строку R3 LIVE для выбранного логина."
        return render_template(
            "join.html", names=NAMES, error=error, selected=request.form.get("name", "rasul")
        )


class CheckIn(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    owner = db.Column(db.Integer, index=True)
    target = db.Column(db.Integer)
    helper = db.Column(db.Integer, index=True)
    amount = db.Column(db.Integer)
    state = db.Column(db.String(12), default="waiting")
    expires = db.Column(db.DateTime)


def guard(owner, target):
    case = CheckIn.query.filter(
        CheckIn.owner == owner,
        CheckIn.target == target,
        CheckIn.state.in_(["waiting", "stop"]),
        CheckIn.expires > utcnow(),
    ).first()
    if case:
        raise BankError(
            "Переводы этому получателю на паузе. Проверьте раздел «Близкий рядом».", 409
        )


def cases(uid):
    rows = CheckIn.query.filter(
        ((CheckIn.owner == uid) | (CheckIn.helper == uid)), CheckIn.expires > utcnow()
    ).all()

    def who(i):
        u = db.session.get(User, i)
        return NAMES.get(u.username, u.username)

    return [
        dict(
            id=c.id,
            mine=c.owner == uid,
            owner=who(c.owner),
            target=who(c.target),
            helper=who(c.helper),
            amount=to_tenge(c.amount),
            state=c.state,
            until=c.expires.isoformat() + "Z",
        )
        for c in rows
    ]


def family(app):
    @app.post("/api/family")
    @jwt_required()
    def check():
        b = request.get_json(silent=True) or {}
        uid = current_user.id
        if "id" in b:
            c = db.session.get(CheckIn, b["id"])
            if not c or c.helper != uid or c.state != "waiting" or c.expires <= utcnow():
                return jsonify(msg="Запрос недоступен"), 409
            if b.get("answer") not in ("stop", "talked"):
                return jsonify(msg="Некорректный ответ"), 400
            c.state = b["answer"]
            dest = c.owner
            if c.state == "stop":
                c.expires = utcnow() + timedelta(minutes=10)
                msg = "Близкий просит остановиться и перезвонить. Пауза 10 минут."
            else:
                msg = "Близкий подтвердил разговор. Решение о переводе остаётся за вами."
        else:
            otp = db.session.get(OtpChallenge, uid)
            helper = User.query.filter_by(username=b.get("helper")).first()
            if (
                not otp
                or otp.purpose != OtpChallenge.PURPOSE_PAY
                or otp.expires_at <= utcnow()
                or not helper
                or helper.username not in NAMES
                or helper.id in (uid, otp.receiver_id)
                or otp.receiver_id != b.get("target")
                or otp.amount_tiyn != b.get("amount")
            ):
                return jsonify(
                    msg="Запрос устарел. Повторите перевод и выберите другого помощника."
                ), 409
            try:
                guard(uid, otp.receiver_id)
            except BankError as e:
                return jsonify(msg=e.msg), 409
            c = CheckIn(
                owner=uid,
                helper=helper.id,
                target=otp.receiver_id,
                amount=otp.amount_tiyn,
                expires=utcnow() + timedelta(minutes=10),
                state="waiting",
            )
            db.session.add(c)
            db.session.delete(otp)
            dest = helper.id
            msg = f"@{current_user.username} просит проверить просьбу о переводе {fmt_kzt(c.amount)}. Перезвоните лично."
        db.session.add(
            Notification(user_id=dest, title="Близкий рядом", message=msg, kind="SECURITY")
        )
        db.session.add(AuditLog(user_id=uid, event="family." + c.state, details="No funds moved"))
        db.session.commit()
        return jsonify(status="success")
