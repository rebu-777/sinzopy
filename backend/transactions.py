"""Shared transaction services: gateway resolution, verified status transitions, reconciliation."""
import asyncio
import logging
from datetime import timedelta
from decimal import Decimal

from fastapi import HTTPException, Request

from core import PAYIN_OPEN, PAYOUT_OPEN, audit, d128, db, get_settings, now, record_status, gw_money
from gateways import GatewayError, GatewayNotAvailable, adapter_for, credentials_of

log = logging.getLogger("paygate.txn")

OPEN_RANK = {"CREATED": 0, "INITIATED": 1, "PENDING": 2, "PROCESSING": 2}
COLL = {"payin": "payin_transactions", "payout": "payout_transactions"}


async def active_gateway(kind: str) -> tuple[dict, object]:
    """Return (gateway_doc, adapter) for the admin-selected gateway. Never falls back to another gateway."""
    settings = await get_settings()
    gw_id = settings.get("active_gateway_id")
    if not gw_id:
        raise HTTPException(503, "No active payment gateway is selected. An administrator must select one.")
    gw = await db.payment_gateways.find_one({"_id": gw_id})
    label = "Pay-In" if kind == "payin" else "Payout"
    if not gw or not gw.get("enabled"):
        raise HTTPException(503, f"The active payment gateway is disabled. {label} is temporarily unavailable.")
    if not gw.get(f"{kind}_enabled"):
        raise HTTPException(503, f"{label} is disabled on the active gateway ({gw['name']}).")
    try:
        return gw, adapter_for(gw)
    except GatewayNotAvailable as exc:
        raise HTTPException(503, f"Active gateway unavailable: {exc}")


def _payin_ready(gw: dict) -> bool:
    return bool(gw.get("integrated") and gw.get("enabled") and gw.get("payin_enabled") and credentials_of(gw))


async def payin_gateways() -> list[dict]:
    """Every gateway the admin has enabled for Pay-In."""
    return [g for g in await db.payment_gateways.find().sort("slot", 1).to_list(20) if _payin_ready(g)]


async def payin_gateway(gw_id: str | None) -> tuple[dict, object]:
    if not gw_id:
        return await active_gateway("payin")
    gw = await db.payment_gateways.find_one({"_id": gw_id})
    if not gw or not _payin_ready(gw):
        raise HTTPException(503, "This payment option is currently unavailable.")
    return gw, adapter_for(gw)


def _payout_ready(gw: dict) -> bool:
    return bool(gw.get("integrated") and gw.get("enabled") and gw.get("payout_enabled") and credentials_of(gw))


async def payout_gateways() -> list[dict]:
    """Every gateway the admin has enabled for Payout."""
    return [g for g in await db.payment_gateways.find().sort("slot", 1).to_list(20) if _payout_ready(g)]


async def payout_gateway(gw_id: str | None) -> tuple[dict, object]:
    if not gw_id:
        return await active_gateway("payout")
    gw = await db.payment_gateways.find_one({"_id": gw_id})
    if not gw or not _payout_ready(gw):
        raise HTTPException(503, "The selected gateway is not available for payouts.")
    return gw, adapter_for(gw)


async def gateway_of(txn: dict):
    gw = await db.payment_gateways.find_one({"_id": txn["gateway_id"]})
    if not gw:
        raise GatewayNotAvailable("Gateway record missing")
    return adapter_for(gw)


def public_base(request: Request, settings: dict) -> str:
    if settings.get("public_base_url"):
        return settings["public_base_url"].rstrip("/")
    host = request.headers.get("x-forwarded-host") or request.headers.get("host")
    return f"https://{host}"


def _allowed(kind: str, current: str, new: str) -> str | None:
    """Return the status to apply, or None if the transition must be ignored."""
    if not new or new == current:
        return None
    if kind == "payin":
        if current in ("SUCCESS", "REFUNDED"):
            return "REFUNDED" if new == "REFUNDED" and current == "SUCCESS" else None
    else:
        if current == "SUCCESS":
            return "REVERSED" if new in ("FAILED", "REVERSED") else None
        if current in ("REVERSED", "CANCELLED"):
            return None
    if current in OPEN_RANK and new in OPEN_RANK and OPEN_RANK[new] < OPEN_RANK[current]:
        return None
    return new


async def apply_gateway_result(kind: str, txn: dict, result: dict, source: str) -> dict:
    """Apply a verified gateway result (status query or authenticated webhook) to a transaction."""
    coll = db[COLL[kind]]
    new_status = result.get("status")
    extra = {"gateway_status": result.get("gateway_status"), "updated_at": now(), "last_checked_at": now()}
    for key in ("gateway_order_no", "utr", "pay_url", "payee_upi"):
        if result.get(key) and not txn.get(key):
            extra[key] = result[key]
    if result.get("utr"):
        extra["utr"] = result["utr"]
    if result.get("merchant_fee"):
        extra["merchant_fee"] = d128(gw_money(result["merchant_fee"]))
    if new_status == "SUCCESS" and result.get("amount") is not None:
        if Decimal(str(result["amount"])) != txn["amount"].to_decimal():
            log.error("Amount mismatch on %s %s: gateway=%s ours=%s", kind, txn["_id"], result["amount"], txn["amount"])
            await coll.update_one({"_id": txn["_id"]}, {"$set": {"amount_mismatch": True, "gateway_amount": str(result["amount"]), **extra}})
            await audit(None, f"{kind}.amount_mismatch", kind, txn["_id"], {"gateway_amount": str(result["amount"])})
            return await coll.find_one({"_id": txn["_id"]})
    target = _allowed(kind, txn["status"], new_status)
    if target:
        extra["status"] = target
        if target == "SUCCESS":
            extra["completed_at"] = now()
            if txn.get("amount_mismatch"):
                extra["amount_mismatch"] = False
        res = await coll.update_one({"_id": txn["_id"], "status": txn["status"]}, {"$set": extra})
        if res.modified_count:
            await record_status(kind, txn["_id"], txn["status"], target, source, result.get("gateway_status"))
        else:
            fresh = await coll.find_one({"_id": txn["_id"]})
            return await apply_gateway_result(kind, fresh, result, source) if fresh["status"] != txn["status"] else fresh
    else:
        await coll.update_one({"_id": txn["_id"]}, {"$set": extra})
    return await coll.find_one({"_id": txn["_id"]})


async def refresh(kind: str, txn: dict, source: str = "status_check") -> tuple[dict, str | None]:
    """Query the gateway that owns the transaction. Returns (txn, error_message)."""
    adapter = None
    try:
        adapter = await gateway_of(txn)
        fn = adapter.get_transaction_status if kind == "payin" else adapter.get_payout_status
        result = await fn(txn["order_id"])
    except GatewayNotAvailable as exc:
        return txn, str(exc)
    except GatewayError as exc:
        await db[COLL[kind]].update_one({"_id": txn["_id"]}, {"$set": {"last_checked_at": now(), "last_check_error": f"{exc.code}: {exc.message}"}})
        if str(exc.code) in getattr(adapter, "not_found_codes", ()) and txn["status"] == "CREATED" and txn["created_at"].replace(tzinfo=now().tzinfo) < now() - timedelta(minutes=10):
            txn = await apply_gateway_result(kind, txn, {"status": "FAILED", "gateway_status": "NOT_FOUND"}, source)
        return txn, exc.message
    if not result.get("status"):
        return txn, f"Unknown gateway status {result.get('gateway_status')}"
    return await apply_gateway_result(kind, txn, result, source), None


async def reconcile_loop():
    """Periodically re-verify open transactions with their gateway."""
    while True:
        try:
            cutoff = now() - timedelta(days=3)
            stale = now() - timedelta(seconds=90)
            for kind, open_states in (("payin", PAYIN_OPEN), ("payout", PAYOUT_OPEN)):
                cursor = db[COLL[kind]].find({
                    "status": {"$in": open_states}, "created_at": {"$gte": cutoff},
                    "$or": [{"last_checked_at": None}, {"last_checked_at": {"$lt": stale}}],
                }).limit(50)
                for txn in await cursor.to_list(50):
                    try:
                        await refresh(kind, txn, "reconcile")
                    except Exception as exc:
                        log.error("reconcile failed for %s %s: %s", kind, txn["_id"], exc)
        except Exception as exc:  # keep the loop alive
            log.exception("reconcile loop error: %s", exc)
        await asyncio.sleep(60)
