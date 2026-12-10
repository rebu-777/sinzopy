import logging
import re
from datetime import timedelta

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel, Field

from auth import require_admin, verify_password, verify_totp
from core import (ACCOUNT_RE, IFSC_RE, MOBILE_RE, audit, d128, db, decrypt, encrypt, gen_order_id, get_settings,
                  mask, money_str, new_id, now, rate_limit, record_status, serialize, sha256, to_money, gw_money)
from gateways import GatewayError, GatewayNotAvailable, adapter_for, gateway_amount_error
from queries import sort_spec, txn_filter
from transactions import payout_gateway, payout_gateways, public_base, refresh

log = logging.getLogger("paygate.payouts")
router = APIRouter(prefix="/api/admin", tags=["payouts"])

PAYOUT_DROP = ("account_no_enc", "account_hash", "idempotency_key")


class PayoutIn(BaseModel):
    beneficiary_id: str | None = None
    beneficiary_name: str | None = Field(default=None, max_length=100)
    account_no: str | None = Field(default=None, max_length=20)
    ifsc: str | None = Field(default=None, max_length=11)
    bank_name: str | None = Field(default=None, max_length=100)
    mobile: str | None = Field(default=None, max_length=16)
    amount: str = Field(min_length=1, max_length=20)
    remarks: str | None = Field(default=None, max_length=200)
    reference: str | None = Field(default=None, max_length=100)
    save_beneficiary: bool = False
    withdrawal_request_id: str | None = Field(default=None, max_length=40)
    method: str = Field(default="BANK", pattern="^(BANK|UPI)$")
    upi_id: str | None = Field(default=None, max_length=100)
    gateway_id: str | None = Field(default=None, max_length=40)
    confirm: bool = False
    password: str = Field(min_length=1, max_length=128)
    mfa_code: str | None = Field(default=None, max_length=10)


UPI_RE = re.compile(r"^[A-Za-z0-9._-]{2,64}@[A-Za-z][A-Za-z0-9.-]{1,64}$")
METHOD_LABEL = {"BANK": "bank", "UPI": "UPI"}


def mask_dest(method: str, value: str) -> str:
    if method != "UPI":
        return mask(value)
    name, _, handle = value.partition("@")
    return f"{name[:2]}•••@{handle}"


def payout_out(doc: dict) -> dict:
    return serialize(doc, drop=PAYOUT_DROP)


async def _resolve_beneficiary(body: PayoutIn) -> dict:
    if body.beneficiary_id:
        b = await db.beneficiaries.find_one({"_id": body.beneficiary_id, "active": True})
        if not b:
            raise HTTPException(404, "Saved beneficiary not found")
        return {"id": b["_id"], "name": b["name"], "account_no": decrypt(b["account_no_enc"]), "ifsc": b["ifsc"],
                "bank_name": b["bank_name"], "mobile": b.get("mobile"), "method": b.get("method") or "BANK"}
    name = (body.beneficiary_name or "").strip()
    acct = (body.account_no or "").strip()
    ifsc = (body.ifsc or "").strip().upper()
    bank = (body.bank_name or "").strip()
    mobile = (body.mobile or "").strip() or None
    if len(name) < 3:
        raise HTTPException(400, "Beneficiary name is required (min 3 characters)")
    if mobile and not MOBILE_RE.match(mobile):
        raise HTTPException(400, "Invalid mobile number")
    if body.method == "UPI":
        upi = (body.upi_id or "").strip()
        if not UPI_RE.match(upi):
            raise HTTPException(400, "Invalid UPI ID (format: name@bank)")
        return {"id": None, "name": name, "account_no": upi, "ifsc": "", "bank_name": "UPI", "mobile": mobile, "method": "UPI"}
    if not ACCOUNT_RE.match(acct):
        raise HTTPException(400, "Bank account number must be 6-20 digits")
    if not IFSC_RE.match(ifsc):
        raise HTTPException(400, "Invalid IFSC code (format: ABCD0123456)")
    if len(bank) < 2:
        raise HTTPException(400, "Bank name is required")
    return {"id": None, "name": name, "account_no": acct, "ifsc": ifsc, "bank_name": bank, "mobile": mobile, "method": "BANK"}


@router.post("/payouts/create")
async def create_payout(body: PayoutIn, request: Request, admin: dict = Depends(require_admin),
                        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key")):
    rate_limit(f"payout-create:{admin['_id']}", 10, 60)
    if not idempotency_key or not (8 <= len(idempotency_key) <= 100):
        raise HTTPException(400, "Missing Idempotency-Key header")
    existing = await db.payout_transactions.find_one({"idempotency_key": idempotency_key})
    if existing:
        return {"payout": payout_out(existing), "duplicate": True}
    if not body.confirm:
        raise HTTPException(400, "Explicit confirmation is required to submit a payout")
    if not verify_password(body.password, admin["password_hash"]):
        await audit(admin, "payout.auth_failed", "payout", None, {"reason": "password"}, request)
        raise HTTPException(403, "Password confirmation failed")
    if admin.get("mfa_enabled") and not verify_totp(admin, body.mfa_code):
        raise HTTPException(403, "Invalid authenticator code")

    amount = to_money(body.amount)
    s = await get_settings()
    mn, mx, daily = s["payout_min"].to_decimal(), s["payout_max"].to_decimal(), s["payout_daily_limit"].to_decimal()
    if amount <= 0 or amount < mn or amount > mx:
        raise HTTPException(400, f"Payout amount must be between ₹{mn} and ₹{mx}")
    day_start = now().replace(hour=0, minute=0, second=0, microsecond=0)
    agg = await db.payout_transactions.aggregate([
        {"$match": {"created_at": {"$gte": day_start}, "status": {"$nin": ["FAILED", "CANCELLED"]}}},
        {"$group": {"_id": None, "t": {"$sum": "$amount"}}}]).to_list(1)
    used = agg[0]["t"].to_decimal() if agg else 0
    if used + amount > daily:
        raise HTTPException(400, f"Daily payout limit of ₹{daily} would be exceeded (used ₹{money_str(used)})")

    wr = None
    if body.withdrawal_request_id:
        wr = await db.withdrawal_requests.find_one({"_id": body.withdrawal_request_id, "status": "APPROVED", "payout_id": None})
        if not wr:
            raise HTTPException(409, "Withdrawal request is not approved or already has a payout")
        if amount != wr["amount"].to_decimal():
            raise HTTPException(400, "Payout amount must equal the requested amount")
        b = wr["beneficiary"]
        ben = {"id": None, "name": b["name"], "account_no": decrypt(b["account_no_enc"]), "ifsc": b["ifsc"], "bank_name": b["bank_name"], "mobile": b.get("mobile"), "method": "BANK"}
    else:
        ben = await _resolve_beneficiary(body)
    acct_hash = sha256(ben["account_no"] + ben["ifsc"])
    recent = await db.payout_transactions.find_one({"account_hash": acct_hash, "amount": d128(amount),
                                                    "created_at": {"$gte": now() - timedelta(minutes=5)},
                                                    "status": {"$nin": ["FAILED", "CANCELLED"]}})
    if recent:
        raise HTTPException(409, f"A payout of ₹{money_str(amount)} to this account was already submitted in the last 5 minutes ({recent['order_id']}).")

    gw, adapter = await payout_gateway(body.gateway_id)
    if gateway_amount_error(gw, amount):
        raise HTTPException(400, gateway_amount_error(gw, amount))
    method = ben["method"]
    if method not in gw.get("payout_methods", []):
        raise HTTPException(400, f"{gw['name']} does not support {METHOD_LABEL[method]} payouts")

    if body.save_beneficiary and not ben["id"]:
        found = await db.beneficiaries.find_one({"account_hash": acct_hash, "active": True})
        if found:
            ben["id"] = found["_id"]
        else:
            ben["id"] = new_id()
            await db.beneficiaries.insert_one({"_id": ben["id"], "name": ben["name"], "account_no_enc": encrypt(ben["account_no"]),
                                               "account_masked": mask_dest(method, ben["account_no"]), "account_hash": acct_hash, "ifsc": ben["ifsc"],
                                               "method": method, "bank_name": ben["bank_name"], "mobile": ben["mobile"], "active": True,
                                               "created_by": admin["_id"], "created_at": now()})
            await audit(admin, "beneficiary.create", "beneficiary", ben["id"], {"name": ben["name"], "account": mask_dest(method, ben["account_no"])}, request)

    order_id = gen_order_id("PO")
    payout = {
        "_id": new_id(), "order_id": order_id, "idempotency_key": idempotency_key, "beneficiary_id": ben["id"],
        "beneficiary_name": ben["name"], "account_no_enc": encrypt(ben["account_no"]), "account_masked": mask_dest(method, ben["account_no"]),
        "account_hash": acct_hash, "ifsc": ben["ifsc"], "bank_name": ben["bank_name"], "mobile": ben["mobile"],
        "payout_method": method, "amount": d128(amount), "currency": "INR", "remarks": body.remarks, "reference": body.reference,
        "gateway_id": gw["_id"], "gateway_name": gw["name"], "gateway_provider": gw["provider"], "status": "CREATED",
        "gateway_order_no": None, "gateway_status": None, "utr": None, "created_by": admin["_id"],
        "created_by_username": admin["username"], "created_at": now(), "updated_at": now(), "last_checked_at": None,
    }
    if wr:
        payout["withdrawal_request_id"] = wr["_id"]
        claimed = await db.withdrawal_requests.update_one({"_id": wr["_id"], "payout_id": None}, {"$set": {"payout_id": payout["_id"], "updated_at": now()}})
        if not claimed.modified_count:
            raise HTTPException(409, "Withdrawal request already has a payout")
    await db.payout_transactions.insert_one(payout)
    await record_status("payout", payout["_id"], None, "CREATED", "api_create")
    await audit(admin, "payout.create", "payout", payout["_id"], {"order_id": order_id, "amount": money_str(amount), "gateway": gw["name"],
                                                                  "beneficiary": ben["name"], "account": mask_dest(method, ben["account_no"])}, request)

    notify_url = public_base(request, s) + gw["webhook_path"]
    try:
        res = await adapter.create_payout(order_id, money_str(amount), "INR", ben, notify_url)
    except GatewayError as exc:
        log.warning("payout create failed %s: %s %s", order_id, exc.code, exc.message)
        upd = {"gateway_response": {"code": exc.code, "message": exc.message, "data": exc.data}, "updated_at": now(), "last_check_error": exc.message}
        uncertain = exc.transient or str(exc.code) == "40102"
        if not uncertain:
            upd["status"] = "FAILED"
            await record_status("payout", payout["_id"], "CREATED", "FAILED", "api_create", None, f"{exc.code}: {exc.message}")
        await db.payout_transactions.update_one({"_id": payout["_id"]}, {"$set": upd})
        await audit(admin, "payout.gateway_error", "payout", payout["_id"], {"code": exc.code, "message": exc.message, "uncertain": uncertain}, request)
        doc = await db.payout_transactions.find_one({"_id": payout["_id"]})
        msg = "Gateway response unclear; the payout will be verified automatically" if uncertain else f"Gateway rejected payout: {exc.message}"
        return {"payout": payout_out(doc), "duplicate": False, "error": msg}

    upd = {"gateway_order_no": res["gateway_order_no"], "gateway_status": res["gateway_status"], "status": "INITIATED",
           "gateway_response": res["raw"], "updated_at": now()}
    if res.get("merchant_fee"):
        upd["merchant_fee"] = d128(gw_money(res["merchant_fee"]))
    if res.get("freeze_amount"):
        upd["freeze_amount"] = d128(gw_money(res["freeze_amount"]))
    await db.payout_transactions.update_one({"_id": payout["_id"], "status": "CREATED"}, {"$set": upd})
    await record_status("payout", payout["_id"], "CREATED", "INITIATED", "api_create", res["gateway_status"], "Accepted by gateway; awaiting final status")
    doc = await db.payout_transactions.find_one({"_id": payout["_id"]})
    return {"payout": payout_out(doc), "duplicate": False}


@router.get("/payout-gateways")
async def list_payout_gateways(admin: dict = Depends(require_admin)):
    active_id = (await get_settings()).get("active_gateway_id")
    return [{"id": g["_id"], "name": g["name"], "is_default": g["_id"] == active_id,
             "payout_methods": g.get("payout_methods") or ["BANK"]} for g in await payout_gateways()]


@router.get("/payout-gateways/{gw_id}/balance")
async def payout_gateway_balance(gw_id: str, admin: dict = Depends(require_admin)):
    rate_limit(f"gw-balance:{admin['_id']}", 30, 60)
    gw = await db.payment_gateways.find_one({"_id": gw_id})
    if not gw:
        raise HTTPException(404, "Gateway not found")
    try:
        bal = ((await adapter_for(gw).get_balance()).get("balances") or [{}])[0]
    except GatewayNotAvailable as exc:
        return {"ok": False, "error": str(exc)}
    except GatewayError as exc:
        return {"ok": False, "error": exc.message}
    return {"ok": True, "balance": bal.get("balance"), "available": bal.get("availableBalance"), "frozen": bal.get("frozenBalance")}


@router.get("/payouts")
async def list_payouts(admin: dict = Depends(require_admin), q: str | None = None, status: str | None = None,
                       gateway_id: str | None = None, date_from: str | None = None, date_to: str | None = None,
                       sort: str | None = None, order: str | None = None,
                       page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=200)):
    f = txn_filter(q, status, gateway_id, date_from, date_to)
    total = await db.payout_transactions.count_documents(f)
    docs = await db.payout_transactions.find(f).sort(sort_spec(sort, order)).skip((page - 1) * page_size).limit(page_size).to_list(page_size)
    return {"items": [payout_out(d) for d in docs], "total": total, "page": page, "page_size": page_size}


@router.get("/payouts/{payout_id}")
async def get_payout(payout_id: str, admin: dict = Depends(require_admin)):
    doc = await db.payout_transactions.find_one({"_id": payout_id})
    if not doc:
        raise HTTPException(404, "Payout not found")
    history = await db.transaction_status_history.find({"txn_type": "payout", "txn_id": payout_id}).sort("created_at", 1).to_list(200)
    return {"payout": payout_out(doc), "history": [serialize(h) for h in history]}


@router.get("/payouts/{payout_id}/status")
async def payout_status(payout_id: str, admin: dict = Depends(require_admin)):
    rate_limit(f"payout-status:{admin['_id']}", 30, 60)
    doc = await db.payout_transactions.find_one({"_id": payout_id})
    if not doc:
        raise HTTPException(404, "Payout not found")
    error = None
    if doc["status"] not in ("REVERSED", "CANCELLED"):
        doc, error = await refresh("payout", doc)
    return {"payout": payout_out(doc), "check_error": error}


@router.get("/beneficiaries")
async def list_beneficiaries(admin: dict = Depends(require_admin)):
    docs = await db.beneficiaries.find({"active": True}).sort("created_at", -1).to_list(500)
    return [serialize(d, drop=("account_no_enc", "account_hash")) for d in docs]


@router.delete("/beneficiaries/{ben_id}")
async def delete_beneficiary(ben_id: str, request: Request, admin: dict = Depends(require_admin)):
    res = await db.beneficiaries.update_one({"_id": ben_id}, {"$set": {"active": False}})
    if not res.matched_count:
        raise HTTPException(404, "Beneficiary not found")
    await audit(admin, "beneficiary.remove", "beneficiary", ben_id, None, request)
    return {"ok": True}
