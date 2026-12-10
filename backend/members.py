import re
from typing import Literal

from pymongo.errors import DuplicateKeyError
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, EmailStr, Field

from auth import approval_of, hash_password, public_user, require_admin, require_approved, require_user
from core import (ACCOUNT_RE, IFSC_RE, MOBILE_RE, USERNAME_RE, audit, client_ip, d128, db, decrypt, encrypt, get_settings,
                  mask, money_str, new_id, now, rate_limit, serialize, sha256, to_money, validate_password)

router = APIRouter(prefix="/api", tags=["members"])

TRANSITIONS = {
    "approve": ("PENDING_APPROVAL", "APPROVED"),
    "reject": ("PENDING_APPROVAL", "REJECTED"),
    "suspend": ("APPROVED", "SUSPENDED"),
    "reactivate": ("SUSPENDED", "APPROVED"),
}
WR_DROP = ("beneficiary",)


class RegisterIn(BaseModel):
    username: str = Field(min_length=3, max_length=32)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


@router.post("/auth/register")
async def register(body: RegisterIn, request: Request):
    rate_limit(f"register-ip:{client_ip(request)}", 5, 600)
    username = body.username.strip().lower()
    if not USERNAME_RE.match(username):
        raise HTTPException(400, "Username: 3-32 chars, lowercase letters, numbers, . _ -")
    validate_password(body.password)
    email = body.email.lower()
    if await db.users.find_one({"$or": [{"username": username}, {"email": email}]}):
        raise HTTPException(409, "Username or email is already registered")
    user = {"_id": new_id(), "full_name": username, "username": username, "email": email, "mobile": "", "role": "user",
            "status": "ACTIVE", "approval": "PENDING_APPROVAL", "signup_source": "self", "approval_history": [],
            "password_hash": hash_password(body.password), "must_change_password": False, "mfa_enabled": False,
            "failed_logins": 0, "created_at": now(), "updated_at": now(), "last_login_at": None}
    try:
        await db.users.insert_one(user)
    except DuplicateKeyError:
        raise HTTPException(409, "Username or email is already registered")
    await audit(None, "user.register", "user", user["_id"], {"username": username}, request)
    return {"ok": True, "message": "Your account has been created successfully. Please wait for administrator approval before accessing deposit and withdrawal services."}


# ------------------------------------------------------------ Admin: approvals

class DecisionIn(BaseModel):
    reason: str | None = Field(default=None, max_length=200)


async def _decide(action: str, user_id: str, body: DecisionIn, request: Request, admin: dict):
    user = await db.users.find_one({"_id": user_id, "role": "user"})
    if not user:
        raise HTTPException(404, "User not found")
    if user.get("signup_source") != "self":
        raise HTTPException(400, "This account was created by an administrator and has no approval workflow")
    src, dst = TRANSITIONS[action]
    cur = approval_of(user)
    if cur != src:
        raise HTTPException(409, f"Cannot {action} an account that is {cur.replace('_', ' ').lower()}")
    entry = {"from": cur, "to": dst, "action": action, "by": admin["username"], "at": now(), "reason": body.reason}
    res = await db.users.update_one({"_id": user_id, "approval": cur}, {"$set": {"approval": dst, "updated_at": now()}, "$push": {"approval_history": entry}})
    if not res.modified_count:
        raise HTTPException(409, "Account status changed. Refresh and retry.")
    if dst in ("REJECTED", "SUSPENDED"):
        await db.sessions.update_many({"user_id": user_id}, {"$set": {"revoked": True}})
    await audit(admin, f"user.{action}", "user", user_id, {"from": cur, "to": dst, "reason": body.reason}, request)
    return public_user(await db.users.find_one({"_id": user_id}))


def _decision_route(action: str):
    async def handler(user_id: str, request: Request, body: DecisionIn = DecisionIn(), admin: dict = Depends(require_admin)):
        return await _decide(action, user_id, body, request, admin)
    router.post(f"/admin/users/{{user_id}}/{action}")(handler)


for _a in TRANSITIONS:
    _decision_route(_a)


@router.get("/admin/user-counts")
async def user_counts(admin: dict = Depends(require_admin)):
    base = {"role": "user"}
    out = {"total": await db.users.count_documents(base),
           "approved": await db.users.count_documents({**base, "approval": {"$in": ["APPROVED", None]}})}
    for k in ("PENDING_APPROVAL", "REJECTED", "SUSPENDED"):
        out[k.split("_")[0].lower()] = await db.users.count_documents({**base, "approval": k})
    return out


@router.get("/admin/users/{user_id}/history")
async def approval_history(user_id: str, admin: dict = Depends(require_admin)):
    user = await db.users.find_one({"_id": user_id, "role": "user"})
    if not user:
        raise HTTPException(404, "User not found")
    hist = [{**h, "at": h["at"].isoformat()} for h in user.get("approval_history", [])]
    return {"registered_at": user["created_at"].isoformat(), "signup_source": user.get("signup_source", "admin"),
            "approval": approval_of(user), "history": hist[::-1]}


# ------------------------------------------------------------ Withdrawal requests

class WithdrawalIn(BaseModel):
    amount: str = Field(min_length=1, max_length=20)
    beneficiary_name: str = Field(min_length=3, max_length=100)
    account_no: str = Field(min_length=6, max_length=20)
    ifsc: str = Field(min_length=11, max_length=11)
    bank_name: str = Field(min_length=2, max_length=100)
    mobile: str | None = Field(default=None, max_length=16)


def _effective(wr: dict, payout: dict | None) -> str:
    return payout["status"] if payout else wr["status"]


def wr_out(wr: dict, payout: dict | None, admin: bool = False) -> dict:
    out = serialize(wr, drop=WR_DROP + ("payout_id",))
    b = wr["beneficiary"]
    out["beneficiary"] = {"name": b["name"], "account_masked": b["account_masked"], "ifsc": b["ifsc"], "bank_name": b["bank_name"]}
    out["status"] = _effective(wr, payout)
    if admin:
        out["payout_id"] = wr.get("payout_id")
        out["payout_order_id"] = payout["order_id"] if payout else None
    return out


async def _payouts_for(items: list[dict]) -> dict:
    ids = [w["payout_id"] for w in items if w.get("payout_id")]
    docs = await db.payout_transactions.find({"_id": {"$in": ids}}, {"status": 1, "order_id": 1}).to_list(len(ids) or 1) if ids else []
    return {d["_id"]: d for d in docs}


@router.post("/user/withdrawal-requests")
async def create_withdrawal(body: WithdrawalIn, request: Request, user: dict = Depends(require_approved)):
    if user.get("signup_source") != "self":
        raise HTTPException(403, "Withdrawal requests are not available for this account")
    rate_limit(f"wr-create:{user['_id']}", 5, 60)
    amount = to_money(body.amount)
    s = await get_settings()
    mn, mx = s["payout_min"].to_decimal(), s["payout_max"].to_decimal()
    if amount < mn or amount > mx:
        raise HTTPException(400, f"Amount must be between ₹{mn} and ₹{mx}")
    acct, ifsc = body.account_no.strip(), body.ifsc.strip().upper()
    mobile = (body.mobile or "").strip() or None
    if not ACCOUNT_RE.match(acct):
        raise HTTPException(400, "Bank account number must be 6-20 digits")
    if not IFSC_RE.match(ifsc):
        raise HTTPException(400, "Invalid IFSC code (format: ABCD0123456)")
    if mobile and not MOBILE_RE.match(mobile):
        raise HTTPException(400, "Invalid mobile number")
    if await db.withdrawal_requests.count_documents({"user_id": user["_id"], "status": {"$in": ["REQUESTED", "UNDER_REVIEW", "APPROVED"]}, "payout_id": None}) >= 3:
        raise HTTPException(409, "You already have open withdrawal requests. Please wait for them to be processed.")
    wr = {"_id": new_id(), "reference": "WR" + new_id()[:10].upper(), "user_id": user["_id"], "username": user["username"],
          "amount": d128(amount), "currency": "INR", "status": "REQUESTED", "payout_id": None, "reject_reason": None,
          "beneficiary": {"name": body.beneficiary_name.strip(), "account_no_enc": encrypt(acct), "account_masked": mask(acct),
                          "account_hash": sha256(acct + ifsc), "ifsc": ifsc, "bank_name": body.bank_name.strip(), "mobile": mobile},
          "created_at": now(), "updated_at": now()}
    await db.withdrawal_requests.insert_one(wr)
    await audit(user, "withdrawal.request", "withdrawal_request", wr["_id"], {"amount": money_str(amount)}, request)
    return wr_out(wr, None)


@router.get("/user/withdrawal-requests")
async def my_withdrawals(user: dict = Depends(require_user), page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100)):
    f = {"user_id": user["_id"]}
    docs = await db.withdrawal_requests.find(f).sort("created_at", -1).skip((page - 1) * page_size).limit(page_size).to_list(page_size)
    pm = await _payouts_for(docs)
    return {"items": [wr_out(d, pm.get(d.get("payout_id"))) for d in docs], "total": await db.withdrawal_requests.count_documents(f)}


@router.get("/admin/withdrawal-requests")
async def admin_withdrawals(admin: dict = Depends(require_admin), status: str | None = None, q: str | None = None,
                            page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100)):
    f: dict = {}
    if q:
        rx = {"$regex": re.escape(q.strip()), "$options": "i"}
        f["$or"] = [{"username": rx}, {"reference": rx}]
    if status in ("REQUESTED", "APPROVED", "REJECTED"):
        f["status"] = status
        f["payout_id"] = None
    docs = await db.withdrawal_requests.find(f).sort("created_at", -1).skip((page - 1) * page_size).limit(page_size).to_list(page_size)
    pm = await _payouts_for(docs)
    return {"items": [wr_out(d, pm.get(d.get("payout_id")), True) for d in docs], "total": await db.withdrawal_requests.count_documents(f)}


async def _wr_decide(wr_id: str, to: str, body: DecisionIn, request: Request, admin: dict):
    res = await db.withdrawal_requests.update_one({"_id": wr_id, "status": "REQUESTED", "payout_id": None},
                                                  {"$set": {"status": to, "reject_reason": body.reason if to == "REJECTED" else None,
                                                            "reviewed_by": admin["username"], "updated_at": now()}})
    if not res.modified_count:
        raise HTTPException(409, "Request is not awaiting review")
    await audit(admin, f"withdrawal.{to.lower()}", "withdrawal_request", wr_id, {"reason": body.reason}, request)
    wr = await db.withdrawal_requests.find_one({"_id": wr_id})
    return wr_out(wr, None, True)


@router.post("/admin/withdrawal-requests/{wr_id}/approve")
async def approve_wr(wr_id: str, request: Request, body: DecisionIn = DecisionIn(), admin: dict = Depends(require_admin)):
    return await _wr_decide(wr_id, "APPROVED", body, request, admin)


@router.post("/admin/withdrawal-requests/{wr_id}/reject")
async def reject_wr(wr_id: str, request: Request, body: DecisionIn = DecisionIn(), admin: dict = Depends(require_admin)):
    return await _wr_decide(wr_id, "REJECTED", body, request, admin)


@router.post("/admin/withdrawal-requests/{wr_id}/reopen")
async def reopen_wr(wr_id: str, request: Request, admin: dict = Depends(require_admin)):
    wr = await db.withdrawal_requests.find_one({"_id": wr_id})
    payout = await db.payout_transactions.find_one({"_id": wr.get("payout_id")}) if wr and wr.get("payout_id") else None
    if not payout or payout["status"] not in ("FAILED", "CANCELLED"):
        raise HTTPException(409, "Only requests whose payout failed can be reopened")
    await db.withdrawal_requests.update_one({"_id": wr_id, "payout_id": payout["_id"]}, {"$set": {"payout_id": None, "status": "APPROVED", "updated_at": now()}})
    await audit(admin, "withdrawal.reopen", "withdrawal_request", wr_id, {"failed_payout": payout["order_id"]}, request)
    return wr_out(await db.withdrawal_requests.find_one({"_id": wr_id}), None, True)


@router.get("/admin/withdrawal-requests/{wr_id}/beneficiary")
async def wr_beneficiary(wr_id: str, request: Request, admin: dict = Depends(require_admin)):
    wr = await db.withdrawal_requests.find_one({"_id": wr_id})
    if not wr:
        raise HTTPException(404, "Request not found")
    b = wr["beneficiary"]
    await audit(admin, "withdrawal.view_beneficiary", "withdrawal_request", wr_id, None, request)
    return {"name": b["name"], "account_no": decrypt(b["account_no_enc"]), "ifsc": b["ifsc"], "bank_name": b["bank_name"], "mobile": b.get("mobile")}
