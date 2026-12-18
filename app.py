"""Flask entry point for the R³ Bank teaching simulator.

Routes translate HTTP requests into domain operations. Transfer validation and
execution live in BankingFacade. Club rewards, account controls and shared
demonstrations have separate modules and use the same SQLite transaction.
"""

import hashlib
import hmac
import os
import re
import secrets
from datetime import datetime, timedelta

from flask import Flask, jsonify, render_template, request
from flask_jwt_extended import create_access_token, current_user, jwt_required
from sqlalchemy import delete, event, func, or_, update
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from werkzeug.security import check_password_hash, generate_password_hash

import club
import live
import shield
from extensions import db, jwt
from ids import generate_txn_id
from models import (
    WALLET_LIMIT_TIYN,
    AuditLog,
    BankReserve,
    Notification,
    OtpChallenge,
    Reward,
    Transaction,
    User,
    Vault,
    Wallet,
    utcnow,
)
from money import TIYN, fmt_kzt, parse_amount, to_tenge
from patterns.catalog import CATALOG, SPEAKERS
from patterns.creational.factory_method import CHANNEL_TITLES
from patterns.creational.singleton import BankCore
from patterns.errors import BankError
from patterns.structural.adapter import default_gateways
from patterns.structural.facade import BankingFacade
from patterns.structural.proxy import suffix
from patterns.tracer import PatternTrace
from phones import ensure_unique_phones, normalize_phone

# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #
BASE_DIR = os.path.abspath(os.path.dirname(__file__))
INSTANCE_DIR = os.path.join(BASE_DIR, "instance")
os.makedirs(INSTANCE_DIR, exist_ok=True)

OTP_TTL = timedelta(minutes=5)
OTP_MAX_ATTEMPTS = 5

USERNAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.\-]{1,31}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

CATEGORIES = {"Transfer", "Food", "Shopping", "Bills", "Travel", "Entertainment", "Other"}


def _load_or_create_secret(env_name: str, filename: str) -> str:
    value = os.environ.get(env_name)
    if value:
        return value
    path = os.path.join(INSTANCE_DIR, filename)
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return f.read().strip()
    value = secrets.token_urlsafe(64)
    with open(path, "w", encoding="utf-8") as f:
        f.write(value)
    return value


app = Flask(__name__, instance_path=INSTANCE_DIR)
app.config.update(
    SQLALCHEMY_DATABASE_URI=os.environ.get(
        "DATABASE_URL", "sqlite:///" + os.path.join(INSTANCE_DIR, "core.db")
    ),
    SQLALCHEMY_TRACK_MODIFICATIONS=False,
    JWT_SECRET_KEY=_load_or_create_secret("JWT_SECRET_KEY", ".jwt_secret"),
    JWT_ACCESS_TOKEN_EXPIRES=timedelta(hours=int(os.environ.get("JWT_EXPIRES_HOURS", "12"))),
    JSON_SORT_KEYS=False,
)
if app.config["SQLALCHEMY_DATABASE_URI"].startswith("sqlite"):
    app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {"connect_args": {"timeout": 15}}

shield.install(app)
live.family(app)
db.init_app(app)
jwt.init_app(app)


@event.listens_for(Engine, "connect")
def _sqlite_pragmas(dbapi_connection, _record):
    import sqlite3

    if isinstance(dbapi_connection, sqlite3.Connection):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.close()


@app.before_request
def _start_trace():
    PatternTrace.start()


@app.after_request
def no_cache(resp):
    resp.headers["Cache-Control"] = "no-store"
    return resp


def facade() -> BankingFacade:
    return BankingFacade()


# --------------------------------------------------------------------------- #
# Response helpers
# --------------------------------------------------------------------------- #
def api_response(status, msg, extra):
    if shield.manager_ok() and request.headers.get("X-Teaching") == "1":
        extra["trace"] = PatternTrace.dump()
    else:
        extra.pop("risk", None)
        if "preview" in extra:
            extra["preview"] = {k: v for k, v in extra["preview"].items() if k != "risk"}
        if extra.get("op_status") == "FLAGGED":
            extra["op_status"] = "COMPLETED"
    return jsonify(status=status, msg=msg, **extra)


def ok(msg: str = "OK", **extra):
    return api_response("success", msg, extra)


def err(msg: str, code: int = 400, **extra):
    return api_response("error", msg, extra), code


def json_body() -> dict:
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def iso(dt: datetime | None) -> str | None:
    return dt.replace(microsecond=0).isoformat() + "Z" if dt else None


def find_user(username: str) -> User | None:
    if not isinstance(username, str):
        return None
    username = username.strip()
    if not username:
        return None
    if username.startswith("+"):
        phone = normalize_phone(username)
        if not phone:
            return None
        return User.query.filter_by(phone=phone, is_merchant=False).one_or_none()
    return User.query.filter(func.lower(User.username) == username.lower()).first()


def find_recipient(value):
    """Reject ambiguous legacy identifiers instead of picking a payee by order."""
    phone = normalize_phone(value)
    if not phone:
        return find_user(value)
    recipient = find_user(phone)
    named = find_user(value)
    if named and named != recipient:
        return None
    return recipient


def clean_category(raw) -> str:
    cat = str(raw or "Transfer").strip()
    return cat if cat in CATEGORIES else "Transfer"


def clean_note(raw) -> str | None:
    note = str(raw or "").strip()
    return note[:140] or None


def run(fn):
    """One request = one DB transaction. BankError → rollback (or commit when the
    error itself must persist, e.g. a failed PIN attempt counter)."""
    try:
        response = fn()
        db.session.commit()
        return response
    except BankError as e:
        if e.extra.get("commit"):
            db.session.commit()
        else:
            db.session.rollback()
        extra = {k: v for k, v in e.extra.items() if k != "commit"}
        return err(e.msg, e.code, **extra)
    except IntegrityError:
        db.session.rollback()
        app.logger.exception("Integrity error")
        return err("Конфликт операции. Деньги не списаны — повторите попытку.", 409)
    except SQLAlchemyError:
        db.session.rollback()
        app.logger.exception("Database error")
        return err("Операция не выполнена и откатена. Деньги не списаны.", 500)


# --------------------------------------------------------------------------- #
# OTP (bound to receiver + amount, hashed, single use)
# --------------------------------------------------------------------------- #
def hash_otp(code: str) -> str:
    return hmac.new(
        app.config["JWT_SECRET_KEY"].encode(), code.encode(), hashlib.sha256
    ).hexdigest()


def issue_otp(user: User, purpose: str, receiver_id: int, amount_tiyn: int) -> str:
    code = f"{secrets.randbelow(9000) + 1000}"
    challenge = db.session.get(OtpChallenge, user.id) or OtpChallenge(user_id=user.id)
    challenge.code_hash = hash_otp(code)
    challenge.purpose = purpose
    challenge.receiver_id = receiver_id
    challenge.amount_tiyn = amount_tiyn
    challenge.attempts = 0
    challenge.expires_at = utcnow() + OTP_TTL
    db.session.add(challenge)
    db.session.commit()
    return code


def verify_otp(user: User, code: str, purpose: str, receiver_id: int, amount_tiyn: int):
    challenge = db.session.get(OtpChallenge, user.id)
    if not challenge or challenge.purpose != purpose:
        return None, err("Нет активного кода. Запросите новый.")
    if challenge.expires_at < utcnow():
        db.session.delete(challenge)
        db.session.commit()
        return None, err("Срок действия кода истёк. Запросите новый.")
    if challenge.attempts >= OTP_MAX_ATTEMPTS:
        db.session.delete(challenge)
        db.session.commit()
        return None, err("Слишком много неверных попыток. Запросите новый код.", 429)
    if challenge.receiver_id != receiver_id or challenge.amount_tiyn != amount_tiyn:
        return None, err("Данные платежа изменились после выдачи кода. Запросите новый.")
    if not hmac.compare_digest(challenge.code_hash, hash_otp(str(code or "").strip())):
        challenge.attempts += 1
        left = OTP_MAX_ATTEMPTS - challenge.attempts
        db.session.commit()
        return None, err(f"Неверный код. Осталось попыток: {left}.")
    return challenge, None


def consume_otp(challenge: OtpChallenge) -> None:
    result = db.session.execute(
        delete(OtpChallenge)
        .where(
            OtpChallenge.user_id == challenge.user_id, OtpChallenge.code_hash == challenge.code_hash
        )
        .execution_options(synchronize_session=False)
    )
    if getattr(result, "rowcount", 0) != 1:
        raise BankError("Этот код уже использован.", 409)


# --------------------------------------------------------------------------- #
# Serializers
# --------------------------------------------------------------------------- #
REVERSIBLE = (Transaction.CH_INTERNAL, Transaction.CH_MERCHANT, Transaction.CH_INTERBANK)


def serialize_txn(t: Transaction, me_id: int) -> dict:
    is_credit = t.receiver_id == me_id and t.sender_id != me_id
    if t.kind == Transaction.KIND_LOAD:
        counterparty = "R3 Bank"
        desc = t.note or "Пополнение R3 Bank"
    elif is_credit:
        counterparty = t.sender.username if t.sender else (t.counterparty or "R3 Bank")
        desc = t.note or f"Перевод от {counterparty}"
    else:
        counterparty = t.receiver.username if t.receiver else (t.counterparty or "Получатель")
        desc = t.note or f"Перевод → {counterparty}"
    window = timedelta(minutes=BankCore().config.reversal_window_min)
    can_reverse = (
        not is_credit
        and t.sender_id == me_id
        and t.status == "COMPLETED"
        and t.channel in REVERSIBLE
        and utcnow() - t.timestamp <= window
    )
    return {
        "txn_id": t.txn_id,
        "type": "CREDIT" if is_credit or t.kind == Transaction.KIND_LOAD else "DEBIT",
        "kind": t.kind,
        "channel": t.channel,
        "status": t.status,
        "category": t.category,
        "desc": desc,
        "counterparty": counterparty,
        "note": t.note,
        "amount": to_tenge(t.amount_tiyn),
        "fee": to_tenge(t.fee_tiyn),
        "external_ref": t.external_ref,
        "timestamp": iso(t.timestamp),
        "reversed_at": iso(t.reversed_at),
        "can_reverse": can_reverse,
    }


def serialize_vault(v: Vault) -> dict:
    pct = round((v.balance_tiyn / v.target_tiyn * 100), 1) if v.target_tiyn > 0 else 100.0
    return {
        "id": v.id,
        "name": v.name,
        "balance": to_tenge(v.balance_tiyn),
        "target": to_tenge(v.target_tiyn),
        "progress_pct": min(100.0, max(0.0, pct)),
    }


def user_snapshot(user: User, history_limit: int | None = 500) -> dict:
    wallet = user.wallet
    done = Transaction.status == "COMPLETED"
    total_in = (
        db.session.query(func.coalesce(func.sum(Transaction.amount_tiyn), 0))
        .filter(Transaction.receiver_id == user.id, done)
        .scalar()
    )
    total_out = (
        db.session.query(func.coalesce(func.sum(Transaction.amount_tiyn + Transaction.fee_tiyn), 0))
        .filter(Transaction.sender_id == user.id, done)
        .scalar()
    )
    txns = (
        Transaction.query.filter(
            or_(Transaction.sender_id == user.id, Transaction.receiver_id == user.id)
        )
        .order_by(Transaction.timestamp.desc(), Transaction.id.desc())
        .limit(history_limit)
        .all()
    )
    vaults_data = [serialize_vault(v) for v in (user.vaults or [])]
    vaults_total = sum(v["balance"] for v in vaults_data)
    wallet_bal = to_tenge(wallet.balance_tiyn)
    bank_bal = to_tenge(wallet.bank_balance_tiyn)
    card = {
        "frozen": bool(wallet.card_frozen),
        "daily_limit": to_tenge(wallet.daily_limit_tiyn),
        "primary_bank": wallet.primary_bank,
        "online_spent": to_tenge(wallet.online_spent()),
        "online_limit": None
        if wallet.online_limit_tiyn is None
        else to_tenge(wallet.online_limit_tiyn),
    }
    return {
        "club": club.summary(user.id),
        "family": live.cases(user.id),
        "last4": suffix(user),
        "display": shield.NAMES.get(user.username, user.username),
        "until": iso(wallet.pin_until) if wallet.pin_until else None,
        "reviews": [
            dict(target=r.target, amount=r.amount / 100, status=r.status, until=iso(r.until))
            for r in shield.Review.query.filter(
                shield.Review.owner == user.id,
                shield.Review.until > utcnow(),
                shield.Review.status != "used",
            )
        ],
        "username": user.username,
        "email": user.email,
        "phone": user.phone,
        "notify_channel": user.notify_channel,
        "notify_channel_title": CHANNEL_TITLES.get(user.notify_channel),
        "wallet_balance": wallet_bal,
        "bank_balance": bank_bal,
        "vaults_total": vaults_total,
        "net_worth": round(wallet_bal + bank_bal + vaults_total, 2),
        "vaults": vaults_data,
        "stats": {"in": to_tenge(total_in), "out": to_tenge(total_out)},
        "history": [serialize_txn(t, user.id) for t in txns],
        "account_status": wallet.account_status,
        "card": card,
        "wallet": {
            "card_frozen": card["frozen"],
            "daily_limit_kzt": card["daily_limit"],
            "primary_bank": card["primary_bank"],
        },
        "unread_notifications": Notification.query.filter_by(
            user_id=user.id, is_read=False
        ).count(),
        "unclaimed_rewards": Reward.query.filter_by(user_id=user.id, is_claimed=False).count(),
    }


def result_payload(res) -> dict:
    return {
        "txn_id": res.txn.txn_id if res.txn else None,
        "op_status": res.status,
        "fee": to_tenge(res.fee_tiyn),
        "risk": res.risk,
        "reward": res.reward,
        "reward_unlocked": res.reward,
    }


# --------------------------------------------------------------------------- #
# JWT wiring
# --------------------------------------------------------------------------- #
@jwt.user_lookup_loader
def _load_user(_jwt_header, jwt_data):
    u = db.session.get(User, int(jwt_data["sub"]))
    if u and u.wallet.account_status != "active" and request.method != "GET":
        if request.endpoint not in {"mark_notifications_read", "ai_ask", "check"}:
            return None
    return u


@jwt.user_lookup_error_loader
def _user_lookup_error(_h, _d):
    if db.session.get(User, int(_d["sub"])):
        return err("Счёт ограничен. Операции недоступны. Смотрите статус на главной.", 423)
    return err("Аккаунт не найден. Войдите снова.", 401, auth_error=True)


@jwt.expired_token_loader
def _expired_token(_h, _d):
    return err("Сессия истекла. Войдите снова.", 401, auth_error=True)


@jwt.invalid_token_loader
def _invalid_token(_reason):
    return err("Недействительный токен. Войдите снова.", 401, auth_error=True)


@jwt.unauthorized_loader
def _missing_token(_reason):
    return err("Требуется вход в систему.", 401, auth_error=True)


def issue_token(user: User) -> str:
    return create_access_token(identity=str(user.id), additional_claims={"username": user.username})


# --------------------------------------------------------------------------- #
# Pages
# --------------------------------------------------------------------------- #
@app.route("/")
def index():
    return render_template(
        "ruby.html", names=shield.NAMES, live_mode=os.environ.get("R3_LIVE") == "1"
    )


@app.route("/patterns")
def patterns_page():
    if not shield.manager_ok():
        return render_template("instructor.html")
    return (
        render_template("patterns.html", catalog=CATALOG, speakers=SPEAKERS),
        200,
        {"X-Instructor": "1"},
    )


@app.route("/api/patterns")
def patterns_api():
    if not shield.manager_ok():
        return err("R3 ADMIN", 403)
    return jsonify({"status": "success", "patterns": CATALOG, "speakers": SPEAKERS})


# --------------------------------------------------------------------------- #
# Auth & profile
# --------------------------------------------------------------------------- #
@app.route("/api/register", methods=["POST"])
@app.route("/api/signup", methods=["POST"])
def register():
    info = json_body()
    name = str(info.get("username") or info.get("user", "")).strip().lower()
    email = str(info.get("email", "")).strip()
    phone = normalize_phone(info.get("phone"))
    password = str(info.get("password", ""))
    if not name:
        return err("Укажите логин.")
    if normalize_phone(name):
        return err("Используйте логин, который отличается от телефонного номера.")
    if not USERNAME_RE.match(name):
        return err("Логин: 2–32 символа — буквы, цифры, пробел, «.», «_» или «-».")
    if not email or not info.get("phone"):
        return err("E-mail и телефон обязательны.")
    if not EMAIL_RE.match(email):
        return err("Введите корректный e-mail.")
    if not phone:
        return err("Используйте формат +7 7XX XXX XX XX.")
    if len(password) < 8:
        return err("Пароль должен быть не короче 8 символов.")
    if find_user(name):
        return err("Пользователь уже существует.")

    if find_user(phone):
        return err("Этот номер телефона уже зарегистрирован.", 409)
    user = User(username=name, email=email, phone=phone)
    user.set_password(password)
    user.wallet = Wallet(balance_tiyn=1000 * TIYN, bank_balance_tiyn=50_000 * TIYN)
    db.session.add(user)
    try:
        db.session.flush()
        facade().welcome(user)  # Observer → Factory Method → Decorator
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return err("Логин или номер телефона уже используется.", 409)
    return shield.remember(
        user,
        ok(
            "Аккаунт создан!",
            access_token=issue_token(user),
            username=user.username,
            user=user_snapshot(user),
        ),
    )


_DUMMY_HASH = generate_password_hash(secrets.token_hex(16))


@app.route("/api/login", methods=["POST"])
def login():
    info = json_body()
    name = str(info.get("username") or info.get("user", "")).strip().lower()
    password = str(info.get("password", ""))
    if not name or not password:
        return err("Введите логин и пароль.")
    user = find_user(name)
    if not user:
        check_password_hash(_DUMMY_HASH, password)  # same timing as a wrong password
        return err("Неверный логин или пароль.", 401)
    if not user.check_password(password):
        return err("Неверный логин или пароль.", 401)
    return shield.authenticate(
        user,
        info,
        lambda: ok(
            "С возвращением!",
            access_token=issue_token(user),
            username=user.username,
            user=user_snapshot(user),
        ),
        err,
    )


@app.route("/api/me", methods=["GET"])
@jwt_required()
def me():
    return ok(
        data=user_snapshot(current_user, None if request.args.get("history") == "all" else 500)
    )


@app.route("/api/settings/notify_channel", methods=["POST"])
@jwt_required()
def set_notify_channel():
    code = str(json_body().get("channel", "")).strip()
    return run(
        lambda: ok(
            f"Уведомления: {CHANNEL_TITLES.get(code, code)}",
            channel=facade().set_notify_channel(current_user, code),
        )
    )


@app.route("/api/security", methods=["GET"])
@jwt_required()
def security_overview():
    data = facade().security_overview(current_user)
    events = [
        x
        for x in data["audit"]
        if x["event"]
        in (
            "card.status_changed",
            "card.limit_changed",
            "device.confirmed",
            "pin.failure",
            "pin.suspended",
        )
    ]
    return ok(
        data=dict(
            audit=events,
            pin_attempts_left=data["pin_attempts_left"],
            notify_channel=data["notify_channel"],
        )
    )


# --------------------------------------------------------------------------- #
# Money movement — every route calls one BankingFacade method
# --------------------------------------------------------------------------- #
@app.route("/api/deposit", methods=["POST"])
@jwt_required()
def deposit():
    try:
        amt = parse_amount(json_body().get("amount", 0))
    except ValueError as e:
        return err(str(e))

    def work():
        res = facade().deposit(current_user, amt)
        return ok(res.message, **result_payload(res))

    return run(work)


@app.route("/api/transfer/preview", methods=["POST"])
@jwt_required()
def transfer_preview():
    body = json_body()
    receiver = find_recipient(body.get("to", ""))
    if not receiver:
        return err("Получатель не найден. Проверьте логин.", 404)
    try:
        amt = parse_amount(body.get("amount", 0), label="Transfer")
    except ValueError as e:
        return err(str(e))
    return run(
        lambda: ok(
            "Расчёт готов",
            preview=facade().preview_transfer(
                current_user,
                receiver,
                amt,
                clean_category(body.get("category")),
                clean_note(body.get("note")),
            ),
        )
    )


@app.route("/api/request_pay_otp", methods=["POST"])
@jwt_required()
def request_pay_otp():
    body = json_body()
    user = current_user
    if "request_id" in body:
        return err("Запросы на перевод отключены.", 410)
    receiver = find_recipient(body.get("to", ""))
    if not receiver:
        return err("Получатель не найден. Проверьте логин.", 404)
    if receiver.id == user.id:
        return err("Нельзя перевести деньги самому себе.")
    try:
        amt = parse_amount(body.get("amount", 0), label="Transfer")
    except ValueError as e:
        return err(str(e))
    try:
        live.guard(user.id, receiver.id)
        preview = facade().preview_transfer(
            user, receiver, amt, clean_category(body.get("category"))
        )
    except BankError as e:
        db.session.rollback()
        return err(e.msg, e.code)
    if user.wallet.balance_tiyn < int(round(preview["total"] * TIYN)):
        return err("Недостаточно средств в кошельке.")
    code = issue_otp(user, OtpChallenge.PURPOSE_PAY, receiver.id, amt)
    return ok(
        "Код отправлен",
        demo_otp=code,
        amount=to_tenge(amt),
        purpose="PAY",
        receiver=receiver.username,
        preview=preview,
        target_id=receiver.id,
        amount_tiyn=amt,
    )


def verify_transfer(user, receiver):
    live.guard(user.id, receiver.id)
    pin = str(json_body().get("pin") or "")
    if not pin:
        raise BankError("Подтвердите PIN", 401, need_pin=True)
    facade()._proxy(user, user).check_pin(pin)


@app.route("/api/confirm_pay", methods=["POST"])
@jwt_required()
def confirm_pay():
    body = json_body()
    sender = current_user
    receiver = find_recipient(body.get("to", ""))
    if not receiver:
        return err("Получатель не найден. Проверьте логин.", 404)
    try:
        amt = parse_amount(body.get("amount", 0), label="Transfer")
    except ValueError as e:
        return err(str(e))
    challenge, error = verify_otp(
        sender, str(body.get("otp") or ""), OtpChallenge.PURPOSE_PAY, receiver.id, amt
    )
    if error or challenge is None:
        return error or err("Неверный код.")

    def work():
        verify_transfer(sender, receiver)
        consume_otp(challenge)
        res = facade().transfer(
            sender,
            receiver,
            amt,
            clean_category(body.get("category")),
            clean_note(body.get("note")),
        )
        if res.status == "BLOCKED":
            db.session.commit()  # keep the BLOCKED record + alerts
            return err(res.message, 403, **result_payload(res))
        return ok(res.message, **result_payload(res))

    return run(work)


@app.route("/api/interbank/banks", methods=["GET"])
@jwt_required()
def interbank_banks():
    gws = facade().core.gateways or default_gateways()
    return ok(
        banks=[{"code": g.code, "title": g.title} for g in gws.values()],
        speeds=[
            {"code": "standard", "title": "Стандартно — 0,3 %, мин. 50 ₸"},
            {"code": "instant", "title": "Мгновенно — 1 %, мин. 150 ₸"},
        ],
    )


def _interbank_args(body):
    amt = parse_amount(body.get("amount", 0), label="Transfer")
    speed = "instant" if body.get("speed") == "instant" else "standard"
    return body.get("bank"), body.get("iban"), body.get("holder"), amt, speed


@app.route("/api/interbank/preview", methods=["POST"])
@jwt_required()
def interbank_preview():
    body = json_body()
    try:
        bank, iban, holder, amt, speed = _interbank_args(body)
    except ValueError as e:
        return err(str(e))
    return run(
        lambda: ok(
            "Расчёт готов",
            preview=facade().preview_interbank(current_user, bank, iban, holder, amt, speed),
        )
    )


@app.route("/api/interbank/transfer", methods=["POST"])
@jwt_required()
def interbank_transfer():
    body = json_body()
    try:
        bank, iban, holder, amt, speed = _interbank_args(body)
    except ValueError as e:
        return err(str(e))

    def work():
        res = facade().interbank_transfer(
            current_user,
            bank,
            iban,
            holder,
            amt,
            speed,
            str(body.get("pin", "")),
            clean_note(body.get("note")),
        )
        if res.status == "BLOCKED":
            db.session.commit()
            return err(res.message, 403, **result_payload(res))
        return ok(res.message, **result_payload(res))

    return run(work)


@app.route("/api/transactions/<txn_id>/reverse", methods=["POST"])
@jwt_required()
def reverse_transaction(txn_id):
    def work():
        res = facade().reverse(current_user, txn_id)
        club.refund(res.txn)
        return ok(res.message, **result_payload(res))

    return run(work)


# --------------------------------------------------------------------------- #
# Card controls (Proxy)
# --------------------------------------------------------------------------- #
@app.route("/api/card/freeze", methods=["POST"])
@jwt_required()
def toggle_freeze_card():
    def work():
        frozen = facade().toggle_card(current_user)
        return ok("Карта заморожена" if frozen else "Карта разморожена", frozen=frozen)

    return run(work)


@app.route("/api/card/reveal", methods=["POST"])
@jwt_required()
def reveal_card_details():
    pin = str(json_body().get("pin", "")).strip()

    def work():
        card = facade().card_details(current_user, pin)
        return ok(
            "Реквизиты замаскированы — введите PIN" if card["masked"] else "Реквизиты карты",
            card_number=card["pan"],
            pan=card["pan"],
            cvv=card["cvv"],
            expiry=card["expiry"],
            cardholder=card["holder"],
            holder=card["holder"],
            masked=card["masked"],
            card=card,
        )

    return run(work)


@app.post("/api/card/online-limit")
@jwt_required()
def online_limit():
    body = json_body()
    raw = body.get("limit", "")
    if raw is not None and (
        not str(raw).isascii()
        or not str(raw).isdigit()
        or len(str(raw)) > 8
        or int(raw) > 10_000_000
    ):
        return err("Введите целую сумму от 0 до 10 000 000 ₸.")

    def work():
        wallet = current_user.wallet
        wallet.online_limit_tiyn = None if raw is None else int(raw) * TIYN
        db.session.add(
            AuditLog(
                user_id=current_user.id, event="card.limit_changed", details=f"online_kzt={raw}"
            )
        )
        return ok("Лимит интернет-покупок обновлён")

    return run(work)


@app.route("/api/card/limit", methods=["POST"])
@jwt_required()
def set_card_limit():
    wallet = current_user.wallet
    body = json_body()
    try:
        limit_tiyn = int(round(float(body.get("limit_kzt", body.get("limit", 100000))) * TIYN))
    except (ValueError, TypeError, OverflowError):
        return err("Некорректный лимит.")
    wallet.daily_limit_tiyn = max(5000 * TIYN, min(10_000_000 * TIYN, limit_tiyn))
    limit_tenge = to_tenge(wallet.daily_limit_tiyn)
    db.session.add(
        AuditLog(
            user_id=current_user.id,
            event="card.limit_changed",
            details=f"limit={fmt_kzt(wallet.daily_limit_tiyn)}",
        )
    )
    db.session.commit()
    return ok(
        f"Дневной лимит: {fmt_kzt(wallet.daily_limit_tiyn)}",
        daily_limit=limit_tenge,
        limit_kzt=limit_tenge,
    )


@app.route("/api/card/switch_bank", methods=["POST"])
@jwt_required()
def switch_primary_bank():
    wallet = current_user.wallet
    wallet.primary_bank = (
        "Alatau Demo •••• 9924" if "R3" in wallet.primary_bank else "R3 Bank •••• 4821"
    )
    db.session.commit()
    return ok(f"Основной счёт: {wallet.primary_bank}", primary_bank=wallet.primary_bank)


# --------------------------------------------------------------------------- #
# Bills
# --------------------------------------------------------------------------- #
BILLERS = {
    "electricity": ("Almaty Energy Demo", 1480.00),
    "broadband": ("Alatau Fiber", 999.00),
    "mobile": ("Steppe Mobile", 299.00),
    "fastag": ("Alatau Demo Toll Roads", 500.00),
    "creditcard": ("R3 Bank Credit Card", 5420.00),
    "dth": ("Alatau TV", 450.00),
}


@app.route("/api/bills/fetch", methods=["POST"])
@jwt_required()
def fetch_bill():
    body = json_body()
    category = str(body.get("category", "Electricity"))
    consumer_id = str(body.get("consumer_id", "")).strip()
    if not consumer_id:
        return err("Укажите лицевой счёт.")
    operator, amount = BILLERS.get(category.lower(), ("R3 Utilities", 650.00))
    operator = body.get("operator") or operator
    bill_num = f"R3Pay/{operator[:4].upper()}/{secrets.token_hex(4).upper()}"
    name = current_user.username.title()
    return ok(
        bill={
            "category": category,
            "operator": operator,
            "biller": operator,
            "consumer_id": consumer_id,
            "customer_name": name,
            "consumer_name": name,
            "bill_date": "01.12.2026",
            "due_date": "20.12.2026",
            "amount": amount,
            "bill_id": bill_num,
            "bill_number": bill_num,
            "status": "UNPAID",
        }
    )


@app.route("/api/bills/pay", methods=["POST"])
@jwt_required()
def pay_bill():
    body = json_body()
    category = str(body.get("category", "Electricity")).strip()
    operator = str(body.get("operator", "Almaty Energy Demo")).strip()
    consumer_id = str(body.get("consumer_id", "102938475")).strip()
    try:
        amt = parse_amount(
            body.get("amount") or 1480.00, max_tiyn=WALLET_LIMIT_TIYN, label="Bill amount"
        )
    except ValueError as e:
        return err(str(e))

    def work():
        res = facade().pay_bill(
            current_user, amt, operator, category, consumer_id, str(body.get("mpin", ""))
        )
        return ok(
            res.message,
            biller=operator,
            amount=to_tenge(amt),
            user=user_snapshot(current_user),
            **result_payload(res),
        )

    return run(work)


# --------------------------------------------------------------------------- #
# Rewards
# --------------------------------------------------------------------------- #
@app.route("/api/rewards", methods=["GET"])
@jwt_required()
def get_rewards():
    rewards = (
        Reward.query.filter_by(user_id=current_user.id).order_by(Reward.created_at.desc()).all()
    )
    return ok(
        rewards=[
            {
                "id": r.id,
                "title": r.title,
                "subtitle": r.subtitle,
                "amount": to_tenge(r.amount_tiyn),
                "is_claimed": r.is_claimed,
                "claimed": r.is_claimed,
                "created_at": iso(r.created_at),
                "claimed_at": iso(r.claimed_at),
            }
            for r in rewards
        ]
    )


@app.route("/api/rewards/claim", methods=["POST"])
@jwt_required()
def claim_reward():
    user = current_user
    reward_id = json_body().get("reward_id")
    if not reward_id:
        return err("Не указан бонус.")

    def work():
        reward = Reward.query.filter_by(id=reward_id, user_id=user.id).first()
        if not reward:
            return err("Бонус не найден.", 404)
        if reward.is_claimed:
            return ok(
                "Уже получено",
                amount=to_tenge(reward.amount_tiyn),
                claimed=True,
                user=user_snapshot(user),
            )
        reward.is_claimed = True
        reward.claimed_at = utcnow()
        db.session.execute(
            update(Wallet)
            .where(Wallet.user_id == user.id)
            .values(balance_tiyn=Wallet.balance_tiyn + reward.amount_tiyn)
        )
        db.session.add(
            Transaction(
                txn_id=generate_txn_id(),
                sender_id=None,
                receiver_id=user.id,
                amount_tiyn=reward.amount_tiyn,
                category="Cashback",
                kind=Transaction.KIND_LOAD,
                channel=Transaction.CH_REWARD,
                note=f"Кешбэк: {reward.title}",
            )
        )
        db.session.add(
            Notification(
                user_id=user.id,
                kind="REWARD",
                title="Кешбэк зачислен",
                message=f"+{fmt_kzt(reward.amount_tiyn)} — {reward.title}.",
            )
        )
        db.session.flush()
        db.session.refresh(user.wallet)
        return ok(
            f"Получено {fmt_kzt(reward.amount_tiyn)} кешбэка!",
            cashback=to_tenge(reward.amount_tiyn),
            amount=to_tenge(reward.amount_tiyn),
            claimed=True,
            new_balance=to_tenge(user.wallet.balance_tiyn),
            user=user_snapshot(user),
        )

    return run(work)


# --------------------------------------------------------------------------- #
# Notifications & sync
# --------------------------------------------------------------------------- #
@app.route("/api/notifications", methods=["GET"])
@jwt_required()
def get_notifications():
    user = current_user
    notifs = (
        Notification.query.filter_by(user_id=user.id)
        .filter(
            ~Notification.title.in_(
                [
                    "Подозрительная операция",
                    "R³ Shield · report",
                    "R³ Shield · gaming",
                    "R³ Shield · deny",
                    "R³ Shield · clear",
                ]
            )
        )
        .order_by(Notification.created_at.desc(), Notification.id.desc())
        .limit(30)
        .all()
    )
    unread = Notification.query.filter_by(user_id=user.id, is_read=False).count()
    return ok(
        notifications=[
            {
                "id": n.id,
                "title": n.title,
                "message": "Деньги не списаны."
                if n.title == "Операция заблокирована"
                else n.message,
                "kind": n.kind,
                "category": n.kind.lower(),
                "channel": n.channel,
                "channel_title": CHANNEL_TITLES.get(n.channel, n.channel),
                "is_read": n.is_read,
                "read": n.is_read,
                "created_at": iso(n.created_at),
                "timestamp": iso(n.created_at),
            }
            for n in notifs
        ],
        unread_count=unread,
    )


@app.route("/api/notifications/read", methods=["POST"])
@jwt_required()
def mark_notifications_read():
    Notification.query.filter_by(user_id=current_user.id, is_read=False).update({"is_read": True})
    db.session.commit()
    return ok("Все уведомления прочитаны.")


@app.route("/api/sync", methods=["GET"])
@jwt_required()
def realtime_sync():
    snap = user_snapshot(current_user)
    return ok(
        data=snap,
        wallet={
            "wallet_balance": snap["wallet_balance"],
            "bank_balance": snap["bank_balance"],
            "card_frozen": snap["card"]["frozen"],
            "primary_bank": snap["card"]["primary_bank"],
            "unread_notifications": snap["unread_notifications"],
            "unclaimed_rewards": snap["unclaimed_rewards"],
        },
        unread_notifications=snap["unread_notifications"],
        unclaimed_rewards=snap["unclaimed_rewards"],
    )


MERCHANT_DIRECTORY = [
    {
        "username": "Dastarhan",
        "name": "Dastarhan",
        "type": "merchant",
        "category": "Food",
        "avatar": "🍕",
    },
    {
        "username": "Alma Food",
        "name": "Alma Food",
        "type": "merchant",
        "category": "Food",
        "avatar": "🍔",
    },
    {
        "username": "Alma Market",
        "name": "Alma Market KZ",
        "type": "merchant",
        "category": "Shopping",
        "avatar": "🛍️",
    },
    {
        "username": "Qala Rail",
        "name": "Qala Rail",
        "type": "merchant",
        "category": "Travel",
        "avatar": "🚆",
    },
    {
        "username": "Alatau Power",
        "name": "Alatau Power",
        "type": "merchant",
        "category": "Bills",
        "avatar": "⚡",
    },
]


@app.route("/api/users/directory", methods=["GET"])
@jwt_required()
def users_directory():
    users = (
        User.query.filter(User.id != current_user.id, User.is_merchant.is_(False))
        .order_by(User.created_at.desc())
        .limit(20)
        .all()
    )
    people = [
        {
            "username": u.username,
            "name": u.username.title(),
            "type": "user",
            "category": "Transfer",
            "avatar": u.username[0].upper(),
        }
        for u in users
    ]
    return ok(directory=people + MERCHANT_DIRECTORY)


@app.route("/api/users/search", methods=["GET"])
@jwt_required()
def search_users():
    q = request.args.get("q", "").strip().lower()
    if not q:
        return ok(users=[])
    escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    users = (
        User.query.filter(
            func.lower(User.username).like(f"{escaped}%", escape="\\"), User.id != current_user.id
        )
        .order_by(func.lower(User.username))
        .limit(8)
        .all()
    )
    return ok(users=[u.username for u in users])


# --------------------------------------------------------------------------- #
# Savings vaults
# --------------------------------------------------------------------------- #
@app.route("/api/vaults", methods=["GET"])
@jwt_required()
def get_vaults():
    return ok(vaults=[serialize_vault(v) for v in (current_user.vaults or [])])


def _find_vault(user, body):
    if body.get("vault_id"):
        return Vault.query.filter_by(id=body.get("vault_id"), user_id=user.id).first()
    if body.get("name"):
        return Vault.query.filter_by(name=body.get("name"), user_id=user.id).first()
    return None


@app.route("/api/vaults/deposit", methods=["POST"])
@jwt_required()
def deposit_vault():
    user, body = current_user, json_body()
    try:
        amt = parse_amount(
            body.get("amount", 0), max_tiyn=WALLET_LIMIT_TIYN, label="Deposit amount"
        )
    except ValueError as e:
        return err(str(e))

    def work():
        vault = _find_vault(user, body)
        if not vault:
            return err("Цель не найдена.", 404)
        facade()._proxy(user, user).debit(amt)  # Proxy: owner + frozen-card checks
        vault.balance_tiyn += amt
        db.session.add(
            Transaction(
                txn_id=generate_txn_id(),
                sender_id=user.id,
                receiver_id=user.id,
                amount_tiyn=amt,
                category="Savings",
                channel=Transaction.CH_VAULT,
                note=f"В копилку «{vault.name}»",
            )
        )
        db.session.flush()
        return ok(
            f"{fmt_kzt(amt)} отложено в «{vault.name}»",
            vault=serialize_vault(vault),
            user=user_snapshot(user),
        )

    return run(work)


@app.route("/api/vaults/withdraw", methods=["POST"])
@jwt_required()
def withdraw_vault():
    user, body = current_user, json_body()
    try:
        amt = parse_amount(
            body.get("amount", 0), max_tiyn=WALLET_LIMIT_TIYN, label="Withdrawal amount"
        )
    except ValueError as e:
        return err(str(e))

    def work():
        vault = _find_vault(user, body)
        if not vault:
            return err("Цель не найдена.", 404)
        if vault.balance_tiyn < amt:
            return err(f"В копилке только {fmt_kzt(vault.balance_tiyn)}.")
        vault.balance_tiyn -= amt
        facade()._proxy(user, user).credit(amt)
        db.session.add(
            Transaction(
                txn_id=generate_txn_id(),
                sender_id=user.id,
                receiver_id=user.id,
                amount_tiyn=amt,
                category="Savings",
                channel=Transaction.CH_VAULT,
                note=f"Из копилки «{vault.name}»",
            )
        )
        db.session.flush()
        return ok(
            f"{fmt_kzt(amt)} возвращено из «{vault.name}»",
            vault=serialize_vault(vault),
            user=user_snapshot(user),
        )

    return run(work)


# --------------------------------------------------------------------------- #
# Demo data
# --------------------------------------------------------------------------- #
def seed_demo_accounts() -> None:
    demo = [
        ("ayan", "ayan@r3bank.dev", "+77000000000", 45_000, 150_000),
        ("dana", "dana@r3bank.dev", "+77000000002", 20_000, 80_000),
        ("timur", "timur@r3bank.dev", "+77000000003", 15_000, 60_000),
    ]
    users = {}
    for name, email, phone, wallet_t, bank_t in demo:
        u = find_user(name)
        if not u:
            u = User(username=name, email=email, phone=phone)
            u.set_password("DemoR3@123")
            u.wallet = Wallet(balance_tiyn=wallet_t * TIYN, bank_balance_tiyn=bank_t * TIYN)
            db.session.add(u)
        users[name] = u
    for m in MERCHANT_DIRECTORY:
        if not find_user(m["username"]):
            mu = User(
                username=m["username"],
                email=f"{m['username'].lower().replace(' ', '')}@merchant.r3demo.dev",
                phone=None,
                is_merchant=True,
            )
            mu.set_password(secrets.token_urlsafe(16))
            mu.wallet = Wallet(balance_tiyn=0, bank_balance_tiyn=500_000 * TIYN)
            db.session.add(mu)
    db.session.commit()

    for i, (name, amount) in enumerate(zip(shield.NAMES, [1_600_000, 340_000, 120_000])):
        if not find_user(name):
            u = User(username=name, email=name + "@r3.example", phone="+7700000110" + str(i))
            u.set_password("DemoR3@123")
            u.wallet = Wallet(
                balance_tiyn=amount * TIYN,
                bank_balance_tiyn=2_000_000 * TIYN,
                daily_limit_tiyn=5_000_000 * TIYN,
            )
            db.session.add(u)
            db.session.flush()
            db.session.add(
                Vault(
                    user_id=u.id,
                    name="R³ Reserve",
                    balance_tiyn=25000 * TIYN,
                    target_tiyn=500000 * TIYN,
                )
            )
            for j, (merchant, price) in enumerate(
                [("Dastarhan", 4200), ("Alma Market", 12900), ("Qala Rail", 7500)]
            ):
                shop = find_user(merchant)
                if shop:
                    db.session.add(
                        Transaction(
                            txn_id=generate_txn_id(),
                            sender_id=u.id,
                            receiver_id=shop.id,
                            amount_tiyn=price * TIYN,
                            channel=Transaction.CH_MERCHANT,
                            category=["Food", "Shopping", "Travel"][j],
                            timestamp=utcnow() - timedelta(days=j + 1),
                        )
                    )
    db.session.commit()
    ayan = users["ayan"]
    if not ayan.vaults:
        db.session.add_all(
            [
                Vault(
                    user_id=ayan.id,
                    name="Резервный фонд",
                    balance_tiyn=10_000 * TIYN,
                    target_tiyn=25_000 * TIYN,
                ),
                Vault(
                    user_id=ayan.id,
                    name="Ноутбук",
                    balance_tiyn=15_000 * TIYN,
                    target_tiyn=120_000 * TIYN,
                ),
            ]
        )
    if (
        Transaction.query.filter(
            or_(Transaction.sender_id == ayan.id, Transaction.receiver_id == ayan.id)
        ).count()
        == 0
    ):
        base = utcnow() - timedelta(days=5)
        market, food, dana = find_user("Alma Market"), find_user("Dastarhan"), users["dana"]
        db.session.add_all(
            [
                Transaction(
                    txn_id="TXN-SEED0001",
                    receiver_id=ayan.id,
                    amount_tiyn=50_000 * TIYN,
                    category="Deposit",
                    kind=Transaction.KIND_LOAD,
                    channel=Transaction.CH_DEPOSIT,
                    note="Пополнение R3 Bank",
                    timestamp=base + timedelta(hours=2),
                ),
                Transaction(
                    txn_id="TXN-SEED0002",
                    sender_id=ayan.id,
                    receiver_id=market.id,
                    amount_tiyn=2499 * TIYN,
                    category="Shopping",
                    channel=Transaction.CH_MERCHANT,
                    note="Alma Market — заказ",
                    timestamp=base + timedelta(days=1, hours=4),
                ),
                Transaction(
                    txn_id="TXN-SEED0003",
                    sender_id=ayan.id,
                    receiver_id=food.id,
                    amount_tiyn=640 * TIYN,
                    category="Food",
                    channel=Transaction.CH_MERCHANT,
                    note="Dastarhan — ужин",
                    timestamp=base + timedelta(days=2, hours=6),
                ),
                Transaction(
                    txn_id="TXN-SEED0004",
                    sender_id=ayan.id,
                    receiver_id=dana.id,
                    amount_tiyn=3000 * TIYN,
                    category="Transfer",
                    channel=Transaction.CH_INTERNAL,
                    note="За билеты",
                    timestamp=base + timedelta(days=3, hours=1),
                ),
            ]
        )
    if Reward.query.filter_by(user_id=ayan.id).count() == 0:
        db.session.add_all(
            [
                Reward(user_id=ayan.id, title="Бонус за первый месяц", amount_tiyn=42 * TIYN),
                Reward(user_id=ayan.id, title="Кешбэк недели", amount_tiyn=78 * TIYN),
            ]
        )
    if Notification.query.filter_by(user_id=ayan.id).count() == 0:
        db.session.add_all(
            [
                Notification(
                    user_id=ayan.id,
                    kind="CREDIT",
                    title="Пополнение",
                    message="+50 000 ₸ с банковского счёта •••• 4821.",
                ),
                Notification(
                    user_id=ayan.id,
                    kind="REWARD",
                    title="2 скретч-карты",
                    message="Откройте раздел бонусов и сотрите карты.",
                ),
            ]
        )
    db.session.commit()


club.install(app, facade, ok, run)


def init_db() -> None:
    with app.app_context():
        db.create_all()
        from sqlalchemy import inspect, text

        if "online_limit_tiyn" not in {
            c["name"] for c in inspect(db.engine).get_columns("wallets")
        }:
            db.session.execute(text("ALTER TABLE wallets ADD COLUMN online_limit_tiyn BIGINT"))
            db.session.commit()
        ensure_unique_phones()
        if not db.session.get(BankReserve, 1):
            db.session.add(BankReserve(id=1, balance=100_000_000_000 * TIYN))
            db.session.commit()
        seed_demo_accounts()


init_db()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    import logging

    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    print("R3 ADMIN /", shield.ADMIN, flush=True)
    print(f"R3 Bank · Patterns edition → http://127.0.0.1:{port}  (паттерны: /patterns)")
    sharing = os.environ.get("R3_LIVE") == "1"
    if sharing:
        app.config["LIVE_TOKEN"] = issue_token
        live.install(app)
        print("Laptop: http://<phone hotspot gateway>:%d / private hotspot only" % port, flush=True)
    app.run(host="0.0.0.0" if sharing else "127.0.0.1", port=port, debug=False, threaded=False)
