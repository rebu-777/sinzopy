from fastapi.responses import RedirectResponse
from urllib.parse import parse_qs
import logging

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from pydantic import BaseModel, Field

from auth import get_current_user, require_approved
from core import (client_ip, d128, db, gen_order_id, get_settings, money_str, new_id, now, rate_limit, record_status,
                  serialize, to_money, gw_money)
from gateways import GatewayError, GatewayNotAvailable, adapter_for, callback_ips_of, gateway_amount_error
from queries import sort_spec, txn_filter
from transactions import apply_gateway_result, payin_gateway, payin_gateways, public_base, refresh

log = logging.getLogger("paygate.payments")
router = APIRouter(prefix="/api", tags=["payments"])

PAYIN_DROP = ("gateway_response", "idempotency_key")


class CreatePaymentIn(BaseModel):
    amount: str = Field(min_length=1, max_length=20)
    gateway_id: str | None = Field(default=None, max_length=40)


def payin_out(txn: dict, admin: bool) -> dict:
    out = serialize(txn, drop=PAYIN_DROP if not admin else ("idempotency_key",))
    if not admin:
        for k in ("gateway_status", "merchant_fee", "gateway_order_no", "last_check_error", "amount_mismatch", "gateway_amount"):
            out.pop(k, None)
    return out


@router.get("/payments/config")
async def payment_config(user: dict = Depends(get_current_user)):
    s = await get_settings()
    return {"payin_min": money_str(s.get("payin_min")), "payin_max": money_str(s.get("payin_max")),
            "payin_step": money_str(s.get("payin_step")), "currency": "INR",
            "gateways": [{"id": g["_id"], "name": g.get("user_label") or g["name"]} for g in await payin_gateways()]}


@router.post("/payments/create")
async def create_payment(body: CreatePaymentIn, request: Request, user: dict = Depends(require_approved),
                         idempotency_key: str | None = Header(default=None, alias="Idempotency-Key")):
    rate_limit(f"payin-create:{user['_id']}", 10, 60)
    if not idempotency_key or not (8 <= len(idempotency_key) <= 100):
        raise HTTPException(400, "Missing Idempotency-Key header")
    existing = await db.payin_transactions.find_one({"user_id": user["_id"], "idempotency_key": idempotency_key})
    if existing:
        return {"transaction": payin_out(existing, False), "pay_url": existing.get("pay_url"), "duplicate": True}

    amount = to_money(body.amount)
    s = await get_settings()
    mn, mx = s["payin_min"].to_decimal(), s["payin_max"].to_decimal()
    if amount <= 0:
        raise HTTPException(400, "Amount must be greater than zero")
    if amount < mn or amount > mx:
        raise HTTPException(400, f"Amount must be between ₹{mn} and ₹{mx}")

    gw, adapter = await payin_gateway(body.gateway_id)
    if gateway_amount_error(gw, amount):
        raise HTTPException(400, gateway_amount_error(gw, amount))
    order_id = gen_order_id("PI")
    txn = {
        "_id": new_id(), "order_id": order_id, "user_id": user["_id"], "username": user["username"],
        "amount": d128(amount), "currency": "INR", "gateway_id": gw["_id"], "gateway_name": gw["name"],
        "gateway_provider": gw["provider"], "payment_method": "UPI", "status": "CREATED",
        "gateway_order_no": None, "gateway_status": None, "utr": None, "pay_url": None,
        "idempotency_key": idempotency_key, "created_at": now(), "updated_at": now(), "last_checked_at": None,
        "ip": request.headers.get("x-forwarded-for", "")[:100],
    }
    await db.payin_transactions.insert_one(txn)
    await record_status("payin", txn["_id"], None, "CREATED", "api_create")

    base = public_base(request, s)
    notify_url = base + gw["webhook_path"]
    return_url = f"{base}/payment/result?txn={txn['_id']}"
    try:
        res = await adapter.create_payin(order_id, money_str(amount), "INR", notify_url, return_url,
                                         {"name": user.get("full_name") or user["username"], "phone": user.get("mobile") or None, "email": user.get("email")})
    except GatewayError as exc:
        log.warning("payin create failed %s: %s %s", order_id, exc.code, exc.message)
        upd = {"gateway_response": {"code": exc.code, "message": exc.message, "data": exc.data}, "updated_at": now(), "last_check_error": exc.message}
        if not exc.transient:
            upd["status"] = "FAILED"
            await record_status("payin", txn["_id"], "CREATED", "FAILED", "api_create", None, f"{exc.code}: {exc.message}")
        await db.payin_transactions.update_one({"_id": txn["_id"]}, {"$set": upd})
        raise HTTPException(502, "We could not start this payment. Please try again.")

    if res.get("status") in ("FAILED", "CANCELLED", "EXPIRED"):
        # The gateway accepted the request but refused the order (e.g. pay-ins paused).
        # Record it honestly so /status and the bot report a failure, never a dead live link.
        upd = {"gateway_order_no": res.get("gateway_order_no"), "gateway_status": res.get("gateway_status"),
               "gateway_response": res["raw"], "last_check_error": "Gateway refused the order",
               "status": res["status"], "updated_at": now()}
        await db.payin_transactions.update_one({"_id": txn["_id"], "status": "CREATED"}, {"$set": upd})
        await record_status("payin", txn["_id"], "CREATED", res["status"], "api_create", res.get("gateway_status"))
        raise HTTPException(502, "We could not start this payment. Please try again.")
    if not res.get("pay_url"):
        await db.payin_transactions.update_one({"_id": txn["_id"]}, {"$set": {"gateway_order_no": res["gateway_order_no"], "gateway_response": res["raw"], "updated_at": now()}})
        raise HTTPException(502, "We could not open the payment page. Please contact support.")
    upd = {"gateway_order_no": res["gateway_order_no"], "gateway_status": res["gateway_status"], "pay_url": res["pay_url"],
           "payee_upi": res.get("payee_upi"), "gateway_response": res["raw"], "status": "INITIATED", "updated_at": now()}
    if res.get("merchant_fee"):
        upd["merchant_fee"] = d128(gw_money(res["merchant_fee"]))
    await db.payin_transactions.update_one({"_id": txn["_id"], "status": "CREATED"}, {"$set": upd})
    await record_status("payin", txn["_id"], "CREATED", "INITIATED", "api_create", res["gateway_status"])
    txn = await db.payin_transactions.find_one({"_id": txn["_id"]})
    return {"transaction": payin_out(txn, False), "pay_url": res["pay_url"], "duplicate": False}


@router.get("/payments")
async def list_payments(user: dict = Depends(get_current_user), q: str | None = None, status: str | None = None,
                        gateway_id: str | None = None, user_id: str | None = None, date_from: str | None = None,
                        date_to: str | None = None, sort: str | None = None, order: str | None = None,
                        page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=200)):
    admin = user["role"] == "admin"
    f = txn_filter(q, status, gateway_id if admin else None, date_from, date_to, user_id if admin else user["_id"])
    total = await db.payin_transactions.count_documents(f)
    docs = await db.payin_transactions.find(f).sort(sort_spec(sort, order)).skip((page - 1) * page_size).limit(page_size).to_list(page_size)
    return {"items": [payin_out(d, admin) for d in docs], "total": total, "page": page, "page_size": page_size}


async def _owned_payin(txn_id: str, user: dict) -> dict:
    txn = await db.payin_transactions.find_one({"_id": txn_id})
    if not txn or (user["role"] != "admin" and txn["user_id"] != user["_id"]):
        raise HTTPException(404, "Transaction not found")
    return txn


@router.get("/payments/{txn_id}")
async def get_payment(txn_id: str, user: dict = Depends(get_current_user)):
    txn = await _owned_payin(txn_id, user)
    history = await db.transaction_status_history.find({"txn_type": "payin", "txn_id": txn_id}).sort("created_at", 1).to_list(200)
    return {"transaction": payin_out(txn, user["role"] == "admin"), "history": [serialize(h) for h in history]}


@router.get("/payments/{txn_id}/status")
async def payment_status(txn_id: str, user: dict = Depends(get_current_user)):
    rate_limit(f"payin-status:{user['_id']}", 30, 60)
    txn = await _owned_payin(txn_id, user)
    error = None
    if txn["status"] not in ("SUCCESS", "REFUNDED", "FAILED", "CANCELLED"):
        txn, error = await refresh("payin", txn)
    return {"transaction": payin_out(txn, user["role"] == "admin"), "check_error": error if user["role"] == "admin" else (None if not error else "Could not reach the gateway right now")}


# ---------------------------------------------------------------- Webhooks

def _ack(ack: str):
    return Response(ack, media_type="application/json") if ack.startswith("{") else PlainTextResponse(ack)


def _form_payload(raw: bytes) -> dict:
    """Decode an application/x-www-form-urlencoded body the way the sender built it (last value wins)."""
    return {k: v[-1] for k, v in parse_qs(raw.decode("utf-8", "replace"), keep_blank_values=True).items()}


async def _handle_webhook(slot_id: str, request: Request):
    raw = await request.body()
    headers = dict(request.headers)
    event = {"_id": new_id(), "gateway_id": slot_id, "received_at": now(), "ip": request.headers.get("x-forwarded-for"),
             "nonce": headers.get("x-nonce"), "raw_body": raw.decode("utf-8", "replace")[:10000],
             "signature_valid": False, "processed": False, "result": None}
    gw = await db.payment_gateways.find_one({"_id": slot_id})
    allowed_ips = callback_ips_of(gw or {})
    if allowed_ips and client_ip(request) not in allowed_ips:
        event.update({"ip": client_ip(request), "result": "ip_not_allowed"})
        await db.webhook_events.insert_one(event)
        log.warning("Rejected webhook on %s from IP %s", slot_id, client_ip(request))
        return JSONResponse({"code": 40301, "message": "source ip not allowed"}, status_code=403)
    try:
        payload = await request.json()
        if not isinstance(payload, dict):
            raise ValueError
    except ValueError:
        is_form = "application/x-www-form-urlencoded" in (request.headers.get("content-type") or "").lower()
        if is_form and raw:
            # CollaPay POSTs its signed notification as a form body
            payload = _form_payload(raw)
        else:
            # some gateways (ArunPay) POST an empty body and put every parameter in the query string
            payload = dict(request.query_params)
        if payload:
            event["raw_body"] = raw.decode("utf-8", "replace")[:10000] if is_form else request.url.query[:10000]
        else:
            event["result"] = "invalid_json"
            await db.webhook_events.insert_one(event)
            return JSONResponse({"code": 40100, "message": "invalid body"}, status_code=400)
    try:
        adapter = adapter_for(gw) if gw else None
    except GatewayNotAvailable:
        adapter = None
    if not adapter:
        event["result"] = "gateway_not_configured"
        await db.webhook_events.insert_one(event)
        return JSONResponse({"code": 40004, "message": "gateway not configured"}, status_code=503)

    ack = adapter.webhook_ack
    adapter.raw_body = raw
    ok, reason = adapter.verify_webhook("POST", request.url.path, headers, payload)
    event["payload"] = payload
    if not ok:
        event["result"] = reason
        await db.webhook_events.insert_one(event)
        log.warning("Rejected webhook on %s: %s", slot_id, reason)
        return JSONResponse({"code": 40003, "message": "signature verification failed"}, status_code=401)
    event["signature_valid"] = True
    event["nonce"] = adapter.webhook_nonce(headers, payload)
    event["dedupe_key"] = f"{slot_id}:{event['nonce']}"
    try:
        await db.webhook_events.insert_one(event)
    except Exception:  # duplicate nonce -> replay
        log.warning("Replayed webhook nonce on %s", slot_id)
        return _ack(ack)

    data = adapter.process_webhook(payload)
    order_id = data.get("order_id") or ""
    kind = "payout" if order_id.startswith("PO") else "payin"
    coll = db.payout_transactions if kind == "payout" else db.payin_transactions
    txn = await coll.find_one({"order_id": order_id, "gateway_id": slot_id})
    if not txn:
        await db.webhook_events.update_one({"_id": event["_id"]}, {"$set": {"result": "unknown_order"}})
        return _ack(ack)
    if data.get("currency") and data["currency"] != txn["currency"]:
        await db.webhook_events.update_one({"_id": event["_id"]}, {"$set": {"result": "currency_mismatch"}})
        return _ack(ack)
    if data.get("confirm_by_query"):
        updated, err = await refresh(kind, txn, "webhook")
        if err:  # no acknowledgement -> the gateway retries later
            await db.webhook_events.update_one({"_id": event["_id"]}, {"$set": {"result": "query_failed"}, "$unset": {"dedupe_key": ""}})
            return JSONResponse({"message": "retry"}, status_code=503)
    else:
        data["status"] = type(adapter).map_status(kind, data.get("gateway_status"))
        updated = await apply_gateway_result(kind, txn, data, "webhook")
    await db.webhook_events.update_one({"_id": event["_id"]}, {"$set": {"processed": True, "txn_type": kind, "txn_id": txn["_id"],
                                                                         "result": f"{txn['status']}->{updated['status']}"}})
    return _ack(ack)


@router.get("/webhooks/gateway-9")
async def webhook_gateway_9_get(request: Request):
    # YLpay (ylpayys) sends payment notifications as GET with all fields in the query string
    return await _handle_webhook("gateway_9", request)


@router.post("/webhooks/gateway-9")
async def webhook_gateway_9(request: Request):
    return await _handle_webhook("gateway_9", request)


@router.get("/webhooks/{slot}")
async def webhook_browser_return(slot: str):
    """Some hosted checkout pages send the customer's browser to the callback URL after payment."""
    return RedirectResponse("/payment/result", status_code=302)


@router.post("/webhooks/gateway-1")
async def webhook_gateway_1(request: Request):
    return await _handle_webhook("gateway_1", request)


@router.post("/webhooks/gateway-2")
async def webhook_gateway_2(request: Request):
    return await _handle_webhook("gateway_2", request)


@router.post("/webhooks/gateway-3")
async def webhook_gateway_3(request: Request):
    return await _handle_webhook("gateway_3", request)


@router.post("/webhooks/gateway-4")
async def webhook_gateway_4(request: Request):
    return await _handle_webhook("gateway_4", request)


@router.post("/webhooks/gateway-5")
async def webhook_gateway_5(request: Request):
    return await _handle_webhook("gateway_5", request)


@router.post("/webhooks/gateway-6")
async def webhook_gateway_6(request: Request):
    return await _handle_webhook("gateway_6", request)


@router.post("/webhooks/gateway-7")
async def webhook_gateway_7(request: Request):
    return await _handle_webhook("gateway_7", request)


@router.post("/webhooks/gateway-10")
async def webhook_gateway_10(request: Request):
    # xfnnn sends payment and payout notifications as POST JSON and expects the body "success"
    return await _handle_webhook("gateway_10", request)


@router.post("/webhooks/gateway-8")
async def webhook_gateway_8(request: Request):
    return await _handle_webhook("gateway_8", request)


@router.post("/webhooks/gateway-11")
async def webhook_gateway_11(request: Request):
    # AmberPay sends collect and payout notifications as POST JSON and expects the body "success"
    return await _handle_webhook("gateway_11", request)


@router.post("/webhooks/gateway-12")
async def webhook_gateway_12(request: Request):
    # CollaPay sends collect and payout notifications as POST form-urlencoded and expects the body "success"
    return await _handle_webhook("gateway_12", request)
