import base64
from decimal import Decimal, InvalidOperation
import json
import logging
import time
from typing import Literal

import httpx
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, EmailStr, Field
from pymongo.errors import DuplicateKeyError

from auth import get_current_user, hash_password, require_admin
from core import USERNAME_RE, audit, d128, db, iso, decrypt, get_settings, new_id, now, rate_limit, serialize, validate_password
from lobby import _cache as lobby_cache, _cfg as lobby_cfg

log = logging.getLogger("paygate.gaming")
router = APIRouter(prefix="/api", tags=["gaming"])

DEMO_ROLE = "demo"
DEMO_DROP = ("password_hash", "mfa_secret_enc", "mfa_pending_secret_enc", "failed_logins", "locked_until", "approval_history")
GAME_ERRORS = {10008: "This game is not available right now.", 10030: "Too many requests. Please wait a moment and try again.",
               10034: "Games are under scheduled maintenance. Please try again later."}


def aes_encrypt(key: str, text: str) -> str:
    p = padding.PKCS7(128).padder()
    enc = Cipher(algorithms.AES(key.encode()), modes.ECB()).encryptor()
    return base64.b64encode(enc.update(p.update(text.encode()) + p.finalize()) + enc.finalize()).decode()


def aes_decrypt(key: str, b64: str) -> str:
    dec = Cipher(algorithms.AES(key.encode()), modes.ECB()).decryptor()
    u = padding.PKCS7(128).unpadder()
    raw = dec.update(base64.b64decode(b64)) + dec.finalize()
    return (u.update(raw) + u.finalize()).decode()


async def require_demo(user: dict = Depends(get_current_user)) -> dict:
    if user.get("role") != DEMO_ROLE:
        raise HTTPException(403, "Games are not available on this account.")
    return user


def member_account(user: dict, prefix: str | None) -> str:
    return ((prefix or "d") + user["_id"].replace("-", ""))[:20]


def ms() -> str:
    return str(int(time.time() * 1000))


async def _base(request: Request) -> str:
    s = await get_settings()
    if s.get("public_base_url"):
        return s["public_base_url"].rstrip("/")
    return f"https://{request.headers.get('x-forwarded-host') or request.headers.get('host')}"


def _launch_url(payload) -> str | None:
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except ValueError:
            return None
    return payload.get("game_launch_url") if isinstance(payload, dict) else None


# ------------------------------------------------------------ Demo-ID play

class LaunchIn(BaseModel):
    game_uid: str = Field(min_length=1, max_length=64)
    platform: Literal[1, 2] = 1


@router.post("/games/launch")
async def launch(body: LaunchIn, request: Request, user: dict = Depends(require_demo)):
    rate_limit(f"game-launch:{user['_id']}", 10, 60)
    c = await lobby_cfg()
    if not c or not c.get("aes_key_enc"):
        raise HTTPException(503, "Games are not available right now. Please try again later.")
    games = (lobby_cache.get("data") or {}).get("games") or []
    if games and not any(g["game_uid"] == body.game_uid for g in games):
        raise HTTPException(404, "This game is not available right now.")
    key, base, ts = decrypt(c["aes_key_enc"]), await _base(request), ms()
    balance = f"{await _balance(user['_id']):.2f}"
    payload = {"agency_uid": c["agency_uid"], "member_account": member_account(user, c.get("player_prefix")), "game_uid": body.game_uid,
               "credit_amount": balance, "currency_code": c.get("currency") or "INR", "language": c.get("lang") or "en",
               "home_url": base + "/play", "platform": body.platform, "callback_url": base + "/api/games/callback", "timestamp": ts}
    try:
        async with httpx.AsyncClient(timeout=15, follow_redirects=False) as client:
            r = await client.post(c["server_url"].rstrip("/") + "/game/v1",
                                  json={"agency_uid": c["agency_uid"], "timestamp": ts, "payload": aes_encrypt(key, json.dumps(payload))})
        res = r.json()
    except (httpx.HTTPError, ValueError) as exc:
        log.warning("game launch failed: %s", exc)
        raise HTTPException(502, "Could not open the game. Please try again.")
    code = int(res.get("code", -1)) if str(res.get("code", "")).lstrip("-").isdigit() else -1
    url = _launch_url(res.get("payload")) if code == 0 else None
    if not url or not url.startswith("https://"):
        log.warning("game launch rejected: code=%s msg=%s", res.get("code"), res.get("msg"))
        raise HTTPException(502, GAME_ERRORS.get(code, "Could not open the game. Please try again."))
    await db.game_sessions.insert_one({"_id": new_id(), "user_id": user["_id"], "member_account": payload["member_account"],
                                       "game_uid": body.game_uid, "credit_amount": balance, "created_at": now()})
    await audit(user, "game.launch", "game", body.game_uid, None, request)
    return {"url": url}


def _amt(value) -> Decimal:
    d = Decimal(str(value or "0").strip())
    if not d.is_finite():
        raise InvalidOperation
    return d.quantize(Decimal("0.01"))


async def _balance(user_id: str) -> Decimal:
    u = await db.users.find_one({"_id": user_id}, {"game_balance": 1})
    bal = (u or {}).get("game_balance")
    return bal.to_decimal() if bal else Decimal("0.00")


@router.get("/games/balance")
async def game_balance(user: dict = Depends(require_demo)):
    return {"balance": f"{await _balance(user['_id']):.2f}"}


@router.post("/games/callback")
async def game_callback(request: Request):
    """Provider seamless-wallet callback: balance = balance - bet + win, once per serial_number."""
    c = await lobby_cfg()
    try:
        body = await request.json()
        key = decrypt(c["aes_key_enc"])
        data = json.loads(aes_decrypt(key, body["payload"]))
        bet, win = _amt(data.get("bet_amount")), _amt(data.get("win_amount"))
        serial, member = str(data["serial_number"]), str(data["member_account"])
    except Exception:
        return {"code": 1, "msg": "invalid request", "payload": ""}
    if body.get("agency_uid") and body["agency_uid"] != c["agency_uid"]:
        return {"code": 1, "msg": "invalid agency", "payload": ""}
    sess = await db.game_sessions.find_one({"member_account": member})
    user = await db.users.find_one({"_id": sess["user_id"], "role": DEMO_ROLE}) if sess else None

    def reply(ok: bool, bal: Decimal, msg: str = ""):
        return {"code": 0 if ok else 1, "msg": msg, "payload": aes_encrypt(key, json.dumps({"credit_amount": f"{bal:.2f}", "timestamp": ms()}))}

    if not user:
        return reply(False, Decimal("0"), "Unknown player")
    uid = user["_id"]
    try:
        await db.game_callbacks.insert_one({"_id": serial, "user_id": uid, "member_account": member, "game_uid": data.get("game_uid"),
                                            "bet_amount": str(bet), "win_amount": str(win), "game_round": data.get("game_round"),
                                            "accepted": False, "applying": True, "created_at": now()})
    except DuplicateKeyError:
        prev = await db.game_callbacks.find_one({"_id": serial})
        if prev.get("accepted"):
            return reply(True, await _balance(uid))
        claim = await db.game_callbacks.update_one({"_id": serial, "accepted": False, "applying": {"$ne": True}}, {"$set": {"applying": True}})
        if not claim.modified_count:
            return reply(False, await _balance(uid), "Busy")
    delta = win - bet
    need = max(bet, -delta, Decimal("0"))
    ok = user.get("status") == "ACTIVE"
    if ok and (delta or need):
        res = await db.users.update_one({"_id": uid, "game_balance": {"$gte": d128(need)}} if need else {"_id": uid},
                                        {"$inc": {"game_balance": d128(delta)}})
        ok = bool(res.modified_count)
    bal = await _balance(uid)
    await db.game_callbacks.update_one({"_id": serial}, {"$set": {"accepted": ok, "applying": False, "balance_after": str(bal)}})
    return reply(ok, bal, "" if ok else "Insufficient balance")


# ------------------------------------------------------------ Featured games

DEFAULT_FEATURED = ["2fa9a84d096d6ff0bab53f81b79876c8", "1189baca156e1bbbecc3b26651a63565", "ba2adf72179e1ead9e3dae8f0a7d4c07",
                    "e794bf5717aca371152df192341fe68b", "9341a18d096ad901ef77338998f29098", "e333695bcff28acdbecc641ae6ee2b23",
                    "3d97f2073a05873b428be0ff20df724c", "46816b28e0fbcf25d3e01c389510af70", "af80e738b20ab5bbbd1853ffe96075ad"]


class FeaturedIn(BaseModel):
    game_uids: list[str] = Field(max_length=24)


@router.get("/games/featured")
async def featured_games():
    d = await db.system_settings.find_one({"_id": "featured_games"})
    return {"game_uids": d["game_uids"] if d else DEFAULT_FEATURED}


@router.put("/admin/games/featured")
async def set_featured_games(body: FeaturedIn, request: Request, admin: dict = Depends(require_admin)):
    uids = list(dict.fromkeys(u.strip() for u in body.game_uids if u.strip() and len(u) <= 64))
    await db.system_settings.update_one({"_id": "featured_games"}, {"$set": {"game_uids": uids, "updated_at": now()}}, upsert=True)
    await db.catalog_games.update_many({"_id": {"$in": uids}}, {"$set": {"featured": True}})
    await db.catalog_games.update_many({"_id": {"$nin": uids}, "featured": True}, {"$set": {"featured": False}})
    await audit(admin, "featured_games.update", "settings", "featured_games", {"count": len(uids)}, request)
    return {"game_uids": uids}


# ------------------------------------------------------------ Admin: Demo-ID accounts

class DemoUserIn(BaseModel):
    username: str = Field(min_length=3, max_length=32)
    email: EmailStr
    full_name: str | None = Field(default=None, max_length=100)
    password: str = Field(min_length=8, max_length=128)


class DemoStatusIn(BaseModel):
    status: Literal["ACTIVE", "INACTIVE"]


class DemoPasswordIn(BaseModel):
    password: str = Field(min_length=8, max_length=128)


def demo_out(u: dict) -> dict:
    return serialize(u, drop=DEMO_DROP)


async def _demo(user_id: str) -> dict:
    u = await db.users.find_one({"_id": user_id, "role": DEMO_ROLE})
    if not u:
        raise HTTPException(404, "Demo-ID not found")
    return u


@router.get("/admin/demo-users")
async def list_demo(admin: dict = Depends(require_admin)):
    docs = await db.users.find({"role": DEMO_ROLE}).sort("created_at", -1).to_list(500)
    return {"items": [demo_out(d) for d in docs]}


@router.post("/admin/demo-users")
async def create_demo(body: DemoUserIn, request: Request, admin: dict = Depends(require_admin)):
    username = body.username.strip().lower()
    if not USERNAME_RE.match(username):
        raise HTTPException(400, "Username: 3-32 chars, lowercase letters, numbers, . _ -")
    validate_password(body.password)
    email = body.email.lower()
    u = {"_id": new_id(), "full_name": (body.full_name or "").strip() or username, "username": username, "email": email, "mobile": "",
         "role": DEMO_ROLE, "status": "ACTIVE", "approval": "APPROVED", "signup_source": "admin", "approval_history": [],
         "password_hash": hash_password(body.password), "must_change_password": False, "mfa_enabled": False,
         "failed_logins": 0, "created_at": now(), "updated_at": now(), "last_login_at": None}
    if await db.users.find_one({"$or": [{"username": username}, {"email": email}]}):
        raise HTTPException(409, "Username or email is already in use")
    try:
        await db.users.insert_one(u)
    except DuplicateKeyError:
        raise HTTPException(409, "Username or email is already in use")
    await audit(admin, "demo_user.create", "user", u["_id"], {"username": username}, request)
    return demo_out(u)


@router.post("/admin/demo-users/{user_id}/status")
async def demo_status(user_id: str, body: DemoStatusIn, request: Request, admin: dict = Depends(require_admin)):
    await _demo(user_id)
    await db.users.update_one({"_id": user_id}, {"$set": {"status": body.status, "updated_at": now()}})
    if body.status != "ACTIVE":
        await db.sessions.update_many({"user_id": user_id}, {"$set": {"revoked": True}})
    await audit(admin, "demo_user.status", "user", user_id, {"status": body.status}, request)
    return demo_out(await _demo(user_id))


@router.get("/admin/demo-users/{user_id}/history")
async def demo_history(user_id: str, admin: dict = Depends(require_admin)):
    u = await _demo(user_id)
    dec = lambda f: {"$toDecimal": f}
    days = await db.game_callbacks.aggregate([
        {"$match": {"user_id": user_id, "accepted": True}},
        {"$group": {"_id": {"$dateToString": {"format": "%Y-%m-%d", "date": "$created_at", "timezone": "Asia/Kolkata"}},
                    "rounds": {"$sum": 1}, "bets": {"$sum": dec("$bet_amount")}, "wins": {"$sum": dec("$win_amount")}}},
        {"$sort": {"_id": -1}}, {"$limit": 60}]).to_list(60)
    names = {g["game_uid"]: g["game_name"] for g in (lobby_cache.get("data") or {}).get("games") or []}
    rows = await db.game_callbacks.find({"user_id": user_id}).sort("created_at", -1).to_list(100)
    money = lambda v: f"{v.to_decimal():.2f}"
    return {"balance": f"{await _balance(user_id):.2f}", "username": u["username"],
            "days": [{"date": d["_id"], "rounds": d["rounds"], "bets": money(d["bets"]), "wins": money(d["wins"]),
                      "net": f"{d['wins'].to_decimal() - d['bets'].to_decimal():.2f}"} for d in days],
            "rounds": [{"id": r["_id"], "game": names.get(r.get("game_uid")) or r.get("game_uid"), "bet": r["bet_amount"], "win": r["win_amount"],
                        "accepted": bool(r.get("accepted")), "balance_after": r.get("balance_after"), "created_at": iso(r["created_at"])} for r in rows]}


class DemoBalanceIn(BaseModel):
    amount: str = Field(max_length=12, pattern=r"^-?\d{1,7}(\.\d{1,2})?$")


@router.post("/admin/demo-users/{user_id}/balance")
async def demo_balance(user_id: str, body: DemoBalanceIn, request: Request, admin: dict = Depends(require_admin)):
    await _demo(user_id)
    delta = _amt(body.amount)
    if not delta:
        raise HTTPException(400, "Enter an amount other than zero")
    flt = {"_id": user_id} if delta > 0 else {"_id": user_id, "game_balance": {"$gte": d128(-delta)}}
    res = await db.users.update_one(flt, {"$inc": {"game_balance": d128(delta)}, "$set": {"updated_at": now()}})
    if not res.modified_count:
        raise HTTPException(400, "Cannot deduct more than the current balance")
    await audit(admin, "demo_user.balance", "user", user_id, {"change": str(delta)}, request)
    return demo_out(await _demo(user_id))


@router.post("/admin/demo-users/{user_id}/password")
async def demo_password(user_id: str, body: DemoPasswordIn, request: Request, admin: dict = Depends(require_admin)):
    await _demo(user_id)
    validate_password(body.password)
    await db.users.update_one({"_id": user_id}, {"$set": {"password_hash": hash_password(body.password), "failed_logins": 0,
                                                          "locked_until": None, "updated_at": now()}})
    await db.sessions.update_many({"user_id": user_id}, {"$set": {"revoked": True}})
    await audit(admin, "demo_user.password_reset", "user", user_id, None, request)
    return {"ok": True}
