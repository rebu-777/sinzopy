import csv
import io
import ipaddress
import re
import time
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from pydantic import BaseModel, EmailStr, Field

from auth import hash_password, public_user, require_admin
from core import (MOBILE_RE, USERNAME_RE, audit, d128, db, encrypt, mask, money_str, new_id, now, serialize, to_money,
                  validate_password, decrypt)
from gateways import GatewayError, GatewayNotAvailable, adapter_for, callback_ips_of, credentials_of, rw_public_key, valid_base_url
from queries import parse_dt, sort_spec, txn_filter

router = APIRouter(prefix="/api/admin", tags=["admin"])
USER_STATUSES = ("ACTIVE", "INACTIVE", "SUSPENDED")
FAILED_SET = ["FAILED", "EXPIRED", "CANCELLED", "REVERSED"]
PENDING_SET = ["CREATED", "INITIATED", "PENDING", "PROCESSING"]


# ---------------------------------------------------------------- Users

class UserCreate(BaseModel):
    full_name: str = Field(min_length=2, max_length=100)
    username: str = Field(min_length=3, max_length=32)
    email: EmailStr
    mobile: str = Field(min_length=10, max_length=16)
    password: str = Field(min_length=8, max_length=128)
    status: Literal["ACTIVE", "INACTIVE", "SUSPENDED"] = "ACTIVE"
    must_change_password: bool = True


class UserUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=100)
    email: EmailStr | None = None
    mobile: str | None = Field(default=None, min_length=10, max_length=16)


class StatusIn(BaseModel):
    status: Literal["ACTIVE", "INACTIVE", "SUSPENDED"]
    reason: str | None = Field(default=None, max_length=200)


class ResetPasswordIn(BaseModel):
    new_password: str = Field(min_length=8, max_length=128)


async def _payin_stats(user_ids: list[str]) -> dict:
    rows = await db.payin_transactions.aggregate([
        {"$match": {"user_id": {"$in": user_ids}}},
        {"$group": {"_id": "$user_id", "total": {"$sum": 1},
                    "success": {"$sum": {"$cond": [{"$eq": ["$status", "SUCCESS"]}, 1, 0]}},
                    "success_amount": {"$sum": {"$cond": [{"$eq": ["$status", "SUCCESS"]}, "$amount", d128(to_money(0))]}}}},
    ]).to_list(None)
    return {r["_id"]: {"payin_total": r["total"], "payin_success": r["success"], "payin_success_amount": money_str(r["success_amount"])} for r in rows}


def _empty_stats():
    return {"payin_total": 0, "payin_success": 0, "payin_success_amount": "0.00"}


async def _get_normal_user(user_id: str) -> dict:
    user = await db.users.find_one({"_id": user_id, "role": "user"})
    if not user:
        raise HTTPException(404, "User not found")
    return user


@router.post("/users")
async def create_user(body: UserCreate, request: Request, admin: dict = Depends(require_admin)):
    username = body.username.strip().lower()
    if not USERNAME_RE.match(username):
        raise HTTPException(400, "Username: 3-32 chars, lowercase letters, numbers, . _ -")
    if not MOBILE_RE.match(body.mobile.strip()):
        raise HTTPException(400, "Invalid mobile number")
    validate_password(body.password)
    email = body.email.lower()
    if await db.users.find_one({"$or": [{"username": username}, {"email": email}]}):
        raise HTTPException(409, "Username or email already exists")
    user = {"_id": new_id(), "full_name": body.full_name.strip(), "username": username, "email": email,
            "mobile": body.mobile.strip(), "role": "user", "status": body.status, "password_hash": hash_password(body.password),
            "must_change_password": body.must_change_password, "mfa_enabled": False, "failed_logins": 0,
            "created_by": admin["_id"], "created_at": now(), "updated_at": now(), "last_login_at": None}
    await db.users.insert_one(user)
    await audit(admin, "user.create", "user", user["_id"], {"username": username, "status": body.status}, request)
    return public_user(user)


@router.get("/users")
async def list_users(admin: dict = Depends(require_admin), q: str | None = None, status: str | None = None, approval: str | None = None,
                     page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=200)):
    f: dict = {"role": "user"}
    if status:
        f["status"] = status.upper()
    if approval:
        f["approval"] = {"$in": ["APPROVED", None]} if approval.upper() == "APPROVED" else approval.upper()
    if q:
        rx = {"$regex": re.escape(q.strip()), "$options": "i"}
        f["$or"] = [{"username": rx}, {"full_name": rx}, {"email": rx}, {"mobile": rx}, {"_id": rx}]
    total = await db.users.count_documents(f)
    docs = await db.users.find(f).sort("created_at", -1).skip((page - 1) * page_size).limit(page_size).to_list(page_size)
    stats = await _payin_stats([d["_id"] for d in docs])
    items = [{**public_user(d), **stats.get(d["_id"], _empty_stats())} for d in docs]
    return {"items": items, "total": total, "page": page, "page_size": page_size}


@router.get("/users/{user_id}")
async def get_user(user_id: str, admin: dict = Depends(require_admin)):
    user = await _get_normal_user(user_id)
    stats = (await _payin_stats([user_id])).get(user_id, _empty_stats())
    recent = await db.payin_transactions.find({"user_id": user_id}).sort("created_at", -1).limit(10).to_list(10)
    return {**public_user(user), **stats, "recent_payins": [serialize(r, drop=("gateway_response", "idempotency_key")) for r in recent]}


@router.patch("/users/{user_id}")
async def update_user(user_id: str, body: UserUpdate, request: Request, admin: dict = Depends(require_admin)):
    user = await _get_normal_user(user_id)
    upd = {k: v for k, v in body.model_dump().items() if v is not None}
    if "email" in upd:
        upd["email"] = upd["email"].lower()
        if await db.users.find_one({"email": upd["email"], "_id": {"$ne": user_id}}):
            raise HTTPException(409, "Email already in use")
    if "mobile" in upd and not MOBILE_RE.match(upd["mobile"].strip()):
        raise HTTPException(400, "Invalid mobile number")
    if not upd:
        return public_user(user)
    upd["updated_at"] = now()
    await db.users.update_one({"_id": user_id}, {"$set": upd})
    await audit(admin, "user.update", "user", user_id, {k: v for k, v in upd.items() if k != "updated_at"}, request)
    return public_user(await db.users.find_one({"_id": user_id}))


@router.patch("/users/{user_id}/status")
async def set_user_status(user_id: str, body: StatusIn, request: Request, admin: dict = Depends(require_admin)):
    user = await _get_normal_user(user_id)
    await db.users.update_one({"_id": user_id}, {"$set": {"status": body.status, "status_reason": body.reason, "updated_at": now()}})
    if body.status != "ACTIVE":
        await db.sessions.update_many({"user_id": user_id}, {"$set": {"revoked": True}})
    await audit(admin, "user.status", "user", user_id, {"from": user["status"], "to": body.status, "reason": body.reason}, request)
    return public_user(await db.users.find_one({"_id": user_id}))


@router.post("/users/{user_id}/reset-password")
async def reset_user_password(user_id: str, body: ResetPasswordIn, request: Request, admin: dict = Depends(require_admin)):
    await _get_normal_user(user_id)
    validate_password(body.new_password)
    await db.users.update_one({"_id": user_id}, {"$set": {"password_hash": hash_password(body.new_password), "must_change_password": True,
                                                          "failed_logins": 0, "locked_until": None, "updated_at": now()}})
    await db.sessions.update_many({"user_id": user_id}, {"$set": {"revoked": True}})
    await audit(admin, "user.password_reset", "user", user_id, None, request)
    return {"ok": True}


# ---------------------------------------------------------------- Gateways

class GatewayStatusIn(BaseModel):
    enabled: bool | None = None
    payin_enabled: bool | None = None
    payout_enabled: bool | None = None


class GatewayConfigIn(BaseModel):
    merchant_no: str = Field(min_length=1, max_length=200)
    api_key: str | None = Field(default=None, max_length=4000)  # RWPayPro DSA-1024 private key is ~600 base64 chars
    sign_salt: str | None = Field(default=None, max_length=500)
    callback_pub_key: str | None = Field(default=None, max_length=4000)  # RWPayPro callback verification public key
    channel_no: str | None = Field(default=None, max_length=10)  # ArunPay collection channel (1111 on test) / YLpay payin channel (3021)
    channel_no_payout: str | None = Field(default=None, max_length=10)  # YLpay payout channel (3020)
    base_url: str | None = Field(default=None, max_length=300)
    callback_ips: str | None = Field(default=None, max_length=300)


class ActiveGatewayIn(BaseModel):
    gateway_id: str


def gateway_out(gw: dict, active_id: str | None) -> dict:
    creds = credentials_of(gw) or {}
    configured = bool(creds)
    out = serialize(gw, drop=("credentials_enc",))
    out.update({
        "is_active": gw["_id"] == active_id, "configured": configured,
        "config_status": "CONFIGURED" if configured else ("NOT_INTEGRATED" if not gw.get("integrated") else "NOT_CONFIGURED"),
        "merchant_no_masked": mask(creds["merchant_no"]) if configured else None,
        "base_url": creds.get("base_url") or None,
        "callback_ips": callback_ips_of(gw),
        "proxy_configured": bool(creds.get("proxy_url")),
        "env_prefix": f"GATEWAY_{gw.get('slot')}_",
        "stored_in_panel": bool((gw.get("credentials_enc") or {}).get("api_key")),
    })
    return out


async def _gateway(gw_id: str) -> dict:
    gw = await db.payment_gateways.find_one({"_id": gw_id})
    if not gw:
        raise HTTPException(404, "Gateway not found")
    return gw


@router.get("/gateways")
async def list_gateways(admin: dict = Depends(require_admin)):
    s = await db.system_settings.find_one({"_id": "global"})
    gws = await db.payment_gateways.find({}).sort("slot", 1).to_list(20)
    counts = {}
    for coll, key in (("payin_transactions", "payin"), ("payout_transactions", "payout")):
        for r in await db[coll].aggregate([{"$group": {"_id": "$gateway_id", "n": {"$sum": 1}}}]).to_list(None):
            counts.setdefault(r["_id"], {})[key] = r["n"]
    return [{**gateway_out(g, s.get("active_gateway_id")), "payin_count": counts.get(g["_id"], {}).get("payin", 0),
             "payout_count": counts.get(g["_id"], {}).get("payout", 0)} for g in gws]


@router.post("/gateways/{gw_id}/configure")
async def configure_gateway(gw_id: str, body: GatewayConfigIn, request: Request, admin: dict = Depends(require_admin)):
    gw = await _gateway(gw_id)
    if not gw.get("integrated"):
        raise HTTPException(400, f"{gw['name']} is not integrated yet")
    enc = dict(gw.get("credentials_enc") or {})
    base = (body.base_url or "").strip().rstrip("/") or gw.get("default_base_url") or (credentials_of(gw) or {}).get("base_url") or ""
    if not valid_base_url(base):
        raise HTTPException(400, "Base URL must be a valid https:// address")
    key = (body.api_key or "").strip()
    if not key and not enc.get("api_key"):
        raise HTTPException(400, "The secret/API key is required")
    salt = (body.sign_salt or "").strip()
    if gw.get("needs_sign_salt"):
        if not salt and not enc.get("sign_salt"):
            raise HTTPException(400, "The sign salt is required")
        if key and len(key) != 16:
            raise HTTPException(400, "The AES key must be exactly 16 characters")
        if salt:
            enc["sign_salt"] = encrypt(salt)
    cb = (body.callback_pub_key or "").strip()
    if gw.get("provider") == "rwpaypro":
        if not cb and not enc.get("callback_pub_key"):
            raise HTTPException(400, "The RWPayPro callback public key is required")
        if cb:
            try:
                rw_public_key(cb)
            except GatewayError:
                raise HTTPException(400, "The RWPayPro callback public key is invalid")
            enc["callback_pub_key"] = encrypt(cb)
    ch = (body.channel_no or "").strip()
    if gw.get("provider") == "arunpay":
        if not ch and not enc.get("channel_no"):
            raise HTTPException(400, "The collection channel number is required (1111 on test)")
        if ch and not ch.isdigit():
            raise HTTPException(400, "The channel number must be digits")
        if ch:
            enc["channel_no"] = encrypt(ch)
    if gw.get("provider") == "ylpayys":
        if not ch and not enc.get("channel_no"):
            raise HTTPException(400, "The collection (pay-in) channel ID is required, e.g. 3021")
        if ch and not ch.isdigit():
            raise HTTPException(400, "The channel ID must be digits")
        if ch:
            enc["channel_no"] = encrypt(ch)
        po_ch = (body.channel_no_payout or "").strip()
        if po_ch and not po_ch.isdigit():
            raise HTTPException(400, "The payout channel ID must be digits")
        if po_ch:
            enc["channel_no_payout"] = encrypt(po_ch)
    enc["merchant_no"] = encrypt(body.merchant_no.strip())
    enc["base_url"] = encrypt(base)
    if key:
        enc["api_key"] = encrypt(key)
    upd = {"credentials_enc": enc, "api_status": "UNKNOWN", "last_error": None, "updated_at": now()}
    if body.callback_ips is not None and gw.get("default_callback_ips"):
        ips = [i for i in re.split(r"[\s,]+", body.callback_ips.strip()) if i]
        try:
            upd["callback_ips"] = [str(ipaddress.ip_address(i)) for i in ips]
        except ValueError:
            raise HTTPException(400, "Callback IPs must be valid IP addresses separated by commas")
    await db.payment_gateways.update_one({"_id": gw_id}, {"$set": upd})
    await audit(admin, "gateway.configured", "gateway", gw_id, {"merchant": mask(body.merchant_no.strip()), "base_url": base, "key_changed": bool(key)}, request)
    s = await db.system_settings.find_one({"_id": "global"})
    return gateway_out(await _gateway(gw_id), s.get("active_gateway_id"))


@router.patch("/gateways/active")
async def set_active_gateway(body: ActiveGatewayIn, request: Request, admin: dict = Depends(require_admin)):
    gw = await _gateway(body.gateway_id)
    if not gw.get("integrated"):
        raise HTTPException(400, f"{gw['name']} is not integrated yet and cannot be activated")
    if not gw.get("enabled"):
        raise HTTPException(400, f"Enable {gw['name']} before selecting it as the active gateway")
    s = await db.system_settings.find_one({"_id": "global"})
    prev = s.get("active_gateway_id")
    await db.system_settings.update_one({"_id": "global"}, {"$set": {"active_gateway_id": gw["_id"], "updated_at": now()}})
    await audit(admin, "gateway.active_changed", "gateway", gw["_id"], {"from": prev, "to": gw["_id"]}, request)
    return {"active_gateway_id": gw["_id"]}


@router.patch("/gateways/{gw_id}/status")
async def set_gateway_status(gw_id: str, body: GatewayStatusIn, request: Request, admin: dict = Depends(require_admin)):
    gw = await _gateway(gw_id)
    upd = {k: v for k, v in body.model_dump().items() if v is not None}
    if upd.get("enabled") and not gw.get("integrated"):
        raise HTTPException(400, f"{gw['name']} is not integrated yet")
    if upd.get("enabled") and not credentials_of(gw):
        raise HTTPException(400, "Configure this gateway's credentials before enabling it")
    upd["updated_at"] = now()
    await db.payment_gateways.update_one({"_id": gw_id}, {"$set": upd})
    await audit(admin, "gateway.status", "gateway", gw_id, {k: v for k, v in upd.items() if k != "updated_at"}, request)
    s = await db.system_settings.find_one({"_id": "global"})
    return gateway_out(await _gateway(gw_id), s.get("active_gateway_id"))


@router.post("/gateways/{gw_id}/test")
async def test_gateway(gw_id: str, request: Request, admin: dict = Depends(require_admin)):
    gw = await _gateway(gw_id)
    try:
        adapter = adapter_for(gw)
    except GatewayNotAvailable as exc:
        raise HTTPException(400, str(exc))
    started = time.monotonic()
    upd = {"last_check_at": now()}
    result = {"ok": False}
    try:
        bal = await adapter.get_balance()
        upd.update({"api_status": "CONNECTED", "last_success_at": now(), "last_error": None})
        result = {"ok": True, "balance": bal}
    except GatewayError as exc:
        upd.update({"api_status": "ERROR", "last_error": f"{exc.code or ''} {exc.message}".strip()})
        result = {"ok": False, "error": upd["last_error"]}
    result["latency_ms"] = int((time.monotonic() - started) * 1000)
    upd["last_latency_ms"] = result["latency_ms"]
    await db.payment_gateways.update_one({"_id": gw_id}, {"$set": upd})
    await audit(admin, "gateway.test", "gateway", gw_id, {"ok": result["ok"], "error": result.get("error")}, request)
    return result


@router.get("/webhook-events")
async def webhook_events(admin: dict = Depends(require_admin), gateway_id: str | None = None,
                         page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100)):
    f = {"gateway_id": gateway_id} if gateway_id else {}
    total = await db.webhook_events.count_documents(f)
    docs = await db.webhook_events.find(f).sort("received_at", -1).skip((page - 1) * page_size).limit(page_size).to_list(page_size)
    return {"items": [serialize(d) for d in docs], "total": total}


# ---------------------------------------------------------------- Settings

class SettingsIn(BaseModel):
    payin_min: str | None = None
    payin_max: str | None = None
    payin_step: str | None = None
    payout_min: str | None = None
    payout_max: str | None = None
    payout_daily_limit: str | None = None
    public_base_url: str | None = Field(default=None, max_length=256)


def settings_out(s: dict) -> dict:
    out = serialize(s)
    out.pop("id", None)
    return out


@router.get("/settings")
async def get_settings_route(admin: dict = Depends(require_admin)):
    return settings_out(await db.system_settings.find_one({"_id": "global"}))


@router.patch("/settings")
async def update_settings(body: SettingsIn, request: Request, admin: dict = Depends(require_admin)):
    cur = await db.system_settings.find_one({"_id": "global"})
    upd = {}
    for k in ("payin_min", "payin_max", "payin_step", "payout_min", "payout_max", "payout_daily_limit"):
        v = getattr(body, k)
        if v is not None:
            m = to_money(v)
            if m <= 0:
                raise HTTPException(400, f"{k} must be greater than zero")
            upd[k] = d128(m)
    merged = {**cur, **upd}
    if merged["payin_min"].to_decimal() > merged["payin_max"].to_decimal():
        raise HTTPException(400, "Pay-In minimum cannot exceed maximum")
    if merged["payout_min"].to_decimal() > merged["payout_max"].to_decimal():
        raise HTTPException(400, "Payout minimum cannot exceed maximum")
    if body.public_base_url is not None:
        url = body.public_base_url.strip().rstrip("/")
        if url and not valid_base_url(url):
            raise HTTPException(400, "Public URL must start with https://")
        upd["public_base_url"] = url or None
    upd["updated_at"] = now()
    await db.system_settings.update_one({"_id": "global"}, {"$set": upd})
    await audit(admin, "settings.update", "settings", "global", {k: money_str(v) if k not in ("updated_at", "public_base_url") else v
                                                                 for k, v in upd.items() if k != "updated_at"}, request)
    return settings_out(await db.system_settings.find_one({"_id": "global"}))


# ---------------------------------------------------------------- Dashboard & reports

def _range(date_from, date_to) -> dict:
    start, end = parse_dt(date_from), parse_dt(date_to)
    f = {}
    if start or end:
        f["created_at"] = {}
        if start:
            f["created_at"]["$gte"] = start
        if end:
            f["created_at"]["$lte"] = end
    return f


ZERO = d128(to_money(0))


def _sum_if(cond):
    return {"$sum": {"$cond": [cond, "$amount", ZERO]}}


@router.get("/dashboard")
async def dashboard(admin: dict = Depends(require_admin), date_from: str | None = None, date_to: str | None = None,
                    tz: str = "Asia/Kolkata"):
    f = _range(date_from, date_to)
    out = {}
    for kind, coll in (("payin", "payin_transactions"), ("payout", "payout_transactions")):
        rows = await db[coll].aggregate([{"$match": f}, {"$group": {"_id": "$status", "n": {"$sum": 1}, "amt": {"$sum": "$amount"}}}]).to_list(None)
        by = {r["_id"]: r for r in rows}
        total_amt = sum((r["amt"].to_decimal() for r in rows), to_money(0))
        out[kind] = {
            "count": sum(r["n"] for r in rows), "amount": money_str(total_amt),
            "success_count": by.get("SUCCESS", {}).get("n", 0),
            "success_amount": money_str(by["SUCCESS"]["amt"]) if "SUCCESS" in by else "0.00",
            "failed_count": sum(r["n"] for s, r in by.items() if s in FAILED_SET),
            "pending_count": sum(r["n"] for s, r in by.items() if s in PENDING_SET),
            "by_status": {s: r["n"] for s, r in by.items()},
        }
        daily = await db[coll].aggregate([
            {"$match": f},
            {"$group": {"_id": {"$dateToString": {"format": "%Y-%m-%d", "date": "$created_at", "timezone": tz}},
                        "n": {"$sum": 1}, "amt": {"$sum": "$amount"}, "success_amt": _sum_if({"$eq": ["$status", "SUCCESS"]}),
                        "success": {"$sum": {"$cond": [{"$eq": ["$status", "SUCCESS"]}, 1, 0]}},
                        "failed": {"$sum": {"$cond": [{"$in": ["$status", FAILED_SET]}, 1, 0]}}}},
            {"$sort": {"_id": 1}}]).to_list(None)
        out[f"{kind}_daily"] = [{"date": d["_id"], "count": d["n"], "amount": money_str(d["amt"]), "success_amount": money_str(d["success_amt"]),
                                 "success": d["success"], "failed": d["failed"]} for d in daily]
        gws = await db[coll].aggregate([{"$match": f}, {"$group": {"_id": "$gateway_name", "n": {"$sum": 1}, "amt": {"$sum": "$amount"}}}]).to_list(None)
        out[f"{kind}_by_gateway"] = [{"gateway": g["_id"], "count": g["n"], "amount": money_str(g["amt"])} for g in gws]
    pi, po = out["payin"], out["payout"]
    out["summary"] = {
        "total_transactions": pi["count"] + po["count"], "successful_transactions": pi["success_count"] + po["success_count"],
        "failed_transactions": pi["failed_count"] + po["failed_count"], "pending_transactions": pi["pending_count"] + po["pending_count"],
        "total_payin_amount": pi["amount"], "successful_payin_amount": pi["success_amount"],
        "total_payout_amount": po["amount"], "successful_payout_amount": po["success_amount"],
        "registered_users": await db.users.count_documents({"role": "user"}),
        "active_users": await db.users.count_documents({"role": "user", "status": "ACTIVE"}),
    }
    return out


@router.get("/reports")
async def reports(admin: dict = Depends(require_admin), group: Literal["gateway", "user"] = "gateway",
                  date_from: str | None = None, date_to: str | None = None):
    f = _range(date_from, date_to)
    key = "$gateway_name" if group == "gateway" else "$user_id"
    stage = {"$group": {"_id": key, "count": {"$sum": 1}, "amount": {"$sum": "$amount"},
                        "success": {"$sum": {"$cond": [{"$eq": ["$status", "SUCCESS"]}, 1, 0]}},
                        "failed": {"$sum": {"$cond": [{"$in": ["$status", FAILED_SET]}, 1, 0]}},
                        "pending": {"$sum": {"$cond": [{"$in": ["$status", PENDING_SET]}, 1, 0]}},
                        "success_amount": _sum_if({"$eq": ["$status", "SUCCESS"]}), "username": {"$first": "$username"}}}

    def fmt(r):
        return {"key": r["_id"], "username": r.get("username"), "count": r["count"], "amount": money_str(r["amount"]), "success": r["success"],
                "failed": r["failed"], "pending": r["pending"], "success_amount": money_str(r["success_amount"]),
                "success_rate": round(r["success"] * 100 / r["count"], 1) if r["count"] else 0}

    payin = [fmt(r) for r in await db.payin_transactions.aggregate([{"$match": f}, stage, {"$sort": {"count": -1}}]).to_list(None)]
    payout = [] if group == "user" else [fmt(r) for r in await db.payout_transactions.aggregate([{"$match": f}, stage, {"$sort": {"count": -1}}]).to_list(None)]
    if group == "user":
        users = {u["_id"]: u for u in await db.users.find({"_id": {"$in": [p["key"] for p in payin]}}).to_list(None)}
        for p in payin:
            u = users.get(p["key"])
            p["full_name"] = u["full_name"] if u else None
            p["user_status"] = u["status"] if u else None
    return {"group": group, "payin": payin, "payout": payout}


UNION_PROJECT = {"_id": 1, "order_id": 1, "amount": 1, "currency": 1, "status": 1, "gateway_id": 1, "gateway_name": 1,
                 "gateway_order_no": 1, "utr": 1, "username": 1, "beneficiary_name": 1, "account_masked": 1,
                 "payment_method": 1, "payout_method": 1, "created_at": 1, "updated_at": 1, "user_id": 1, "reference": 1}


def _union_pipeline(f: dict, sort, skip: int | None = None, limit: int | None = None):
    pipe = [{"$match": f}, {"$project": UNION_PROJECT}, {"$addFields": {"type": "PAYIN"}},
            {"$unionWith": {"coll": "payout_transactions", "pipeline": [{"$match": f}, {"$project": UNION_PROJECT}, {"$addFields": {"type": "PAYOUT"}}]}},
            {"$sort": dict(sort)}]
    if skip is not None:
        pipe += [{"$skip": skip}, {"$limit": limit}]
    return pipe


@router.get("/transactions")
async def all_transactions(admin: dict = Depends(require_admin), q: str | None = None, status: str | None = None,
                           gateway_id: str | None = None, type: str | None = None, date_from: str | None = None,
                           date_to: str | None = None, sort: str | None = None, order: str | None = None,
                           page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=200)):
    f = txn_filter(q, status, gateway_id, date_from, date_to)
    s = sort_spec(sort, order)
    if type in ("PAYIN", "PAYOUT"):
        coll = db.payin_transactions if type == "PAYIN" else db.payout_transactions
        total = await coll.count_documents(f)
        docs = await coll.find(f, UNION_PROJECT).sort(s).skip((page - 1) * page_size).limit(page_size).to_list(page_size)
        items = [{**serialize(d), "type": type} for d in docs]
    else:
        total = await db.payin_transactions.count_documents(f) + await db.payout_transactions.count_documents(f)
        docs = await db.payin_transactions.aggregate(_union_pipeline(f, s, (page - 1) * page_size, page_size)).to_list(page_size)
        items = [serialize(d) for d in docs]
    return {"items": items, "total": total, "page": page, "page_size": page_size}


EXPORT_COLS = [("type", "Type"), ("id", "Transaction ID"), ("order_id", "Order ID"), ("username", "Username"), ("user_id", "User ID"),
               ("beneficiary_name", "Beneficiary"), ("account_masked", "Account"), ("amount", "Amount"), ("currency", "Currency"),
               ("gateway_name", "Gateway"), ("method", "Method"), ("status", "Status"), ("gateway_order_no", "Gateway Reference"),
               ("utr", "UTR"), ("reference", "Reference"), ("created_at", "Created (UTC)"), ("updated_at", "Updated (UTC)")]


@router.get("/export")
async def export(request: Request, admin: dict = Depends(require_admin), kind: Literal["payin", "payout", "all"] = "all",
                 fmt: Literal["csv", "xlsx"] = "csv", q: str | None = None, status: str | None = None, gateway_id: str | None = None,
                 user_id: str | None = None, date_from: str | None = None, date_to: str | None = None):
    f = txn_filter(q, status, gateway_id, date_from, date_to, user_id)
    s = [("created_at", -1)]
    if kind == "all":
        docs = await db.payin_transactions.aggregate(_union_pipeline(f, s, 0, 50000)).to_list(50000)
    else:
        coll = db.payin_transactions if kind == "payin" else db.payout_transactions
        docs = [{**d, "type": kind.upper()} for d in await coll.find(f, UNION_PROJECT).sort(s).limit(50000).to_list(50000)]
    rows = []
    for d in docs:
        sd = serialize(d)
        sd["method"] = sd.get("payment_method") or sd.get("payout_method")
        rows.append([sd.get(k) or "" for k, _ in EXPORT_COLS])
    await audit(admin, "report.export", "report", kind, {"format": fmt, "rows": len(rows)}, request)
    stamp = now().strftime("%Y%m%d_%H%M%S")
    if fmt == "csv":
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow([h for _, h in EXPORT_COLS])
        w.writerows(rows)
        return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                                 headers={"Content-Disposition": f'attachment; filename="{kind}_transactions_{stamp}.csv"'})
    wb = Workbook()
    ws = wb.active
    ws.title = "Transactions"
    ws.append([h for _, h in EXPORT_COLS])
    amt_idx = [k for k, _ in EXPORT_COLS].index("amount")
    for r in rows:
        r = list(r)
        r[amt_idx] = float(r[amt_idx]) if r[amt_idx] else 0.0
        ws.append([str(v) if i != amt_idx else v for i, v in enumerate(r)])
    out = io.BytesIO()
    wb.save(out)
    out.seek(0)
    return StreamingResponse(out, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition": f'attachment; filename="{kind}_transactions_{stamp}.xlsx"'})


@router.get("/audit-logs")
async def audit_logs(admin: dict = Depends(require_admin), q: str | None = None, action: str | None = None,
                     date_from: str | None = None, date_to: str | None = None,
                     page: int = Query(1, ge=1), page_size: int = Query(30, ge=1, le=200)):
    f = _range(date_from, date_to)
    if action:
        f["action"] = {"$regex": "^" + re.escape(action)}
    if q:
        rx = {"$regex": re.escape(q.strip()), "$options": "i"}
        f["$or"] = [{"actor_username": rx}, {"target_id": rx}, {"action": rx}]
    total = await db.admin_audit_logs.count_documents(f)
    docs = await db.admin_audit_logs.find(f).sort("created_at", -1).skip((page - 1) * page_size).limit(page_size).to_list(page_size)
    return {"items": [serialize(d) for d in docs], "total": total, "page": page, "page_size": page_size}


@router.get("/sessions")
async def active_sessions(admin: dict = Depends(require_admin)):
    docs = await db.sessions.find({"revoked": False, "expires_at": {"$gt": now()}}).sort("created_at", -1).limit(100).to_list(100)
    return [serialize(d) for d in docs]

