"""TEST-ONLY local stand-in for the YLpay MerchantCenter Open API v2.

It verifies request signatures exactly as the real platform does and can push signed
notifications to the app, so the integration code path can be exercised without real money.
Never point production at this. Run: python /app/tests/mock_ylpay.py  (listens on 127.0.0.1:8765)
Configure gateway_1 with base_url http://127.0.0.1:8765, merchant_no TESTMERCHANT, api_key TESTKEY.
"""
import json
import secrets
import sys
import time

import httpx
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse

sys.path.insert(0, "/app/backend")
from gateways import stable_json, yl_sign  # noqa: E402

MERCHANT, KEY = "TESTMERCHANT", "TESTKEY"
app = FastAPI()
ORDERS: dict[str, dict] = {}
NONCES: set[str] = set()


def ok(data):
    return {"code": 1000, "message": "success", "data": data}


def check(request: Request, payload: dict):
    h = request.headers
    if h.get("x-merchant-no") != MERCHANT:
        return {"code": 40004, "message": "Merchant not found", "data": None}
    if h.get("x-nonce") in NONCES:
        return {"code": 40007, "message": "nonce used", "data": None}
    NONCES.add(h.get("x-nonce"))
    exp = yl_sign(request.method, request.url.path, MERCHANT, h.get("x-timestamp"), h.get("x-nonce"), payload, KEY)
    if exp != h.get("x-sign"):
        return {"code": 40003, "message": "Sign error", "data": None}
    return None


@app.get("/open/mc/merchantBalance/query")
async def balance(request: Request):
    p = dict(request.query_params)
    return check(request, p) or ok({"merchantNo": MERCHANT, "balances": [{"currency": "INR", "balance": "10000.00", "availableBalance": "9000.00", "frozenBalance": "1000.00"}]})


@app.post("/open/mc/merchantPayin/create")
async def payin_create(request: Request):
    p = await request.json()
    if err := check(request, p):
        return err
    if p["merchantOrderNo"] in ORDERS:
        return {"code": 40102, "message": "Duplicate", "data": None}
    no = "PI" + secrets.token_hex(6).upper()
    o = {**p, "orderNo": no, "status": "CREATED", "kind": "payin", "utr": None,
         "payUrl": f"http://127.0.0.1:8765/cashier/{no}"}
    ORDERS[p["merchantOrderNo"]] = o
    return ok({"orderNo": no, "merchantOrderNo": p["merchantOrderNo"], "amount": p["amount"], "currency": "INR", "status": "CREATED",
               "payUrl": o["payUrl"], "payinInterfaceStyle": "standard", "merchantFee": "0.00", "utr": None, "payee_upi": "test@upi", "cash_params": None})


@app.post("/open/mc/merchantPayout/create")
async def payout_create(request: Request):
    p = await request.json()
    if err := check(request, p):
        return err
    if p["merchantOrderNo"] in ORDERS:
        return {"code": 40102, "message": "Duplicate", "data": None}
    no = "PO" + secrets.token_hex(6).upper()
    ORDERS[p["merchantOrderNo"]] = {**p, "orderNo": no, "status": "CREATED", "kind": "payout", "utr": None}
    return ok({"orderNo": no, "merchantOrderNo": p["merchantOrderNo"], "amount": p["amount"], "merchantFee": "5.00", "currency": "INR",
               "status": "CREATED", "freezeAmount": str(float(p["amount"]) + 5), "utr": None})


def _query(request: Request, p: dict):
    if err := check(request, p):
        return err
    o = ORDERS.get(p.get("merchantOrderNo"))
    if not o:
        return {"code": 40201, "message": "Order not found", "data": None}
    return ok({"orderNo": o["orderNo"], "merchantOrderNo": o["merchantOrderNo"], "amount": o["amount"], "currency": "INR",
               "status": o["status"], "utr": o["utr"], "merchantFee": "0.00", "createTime": "2026-01-01T00:00:00.000Z", "updateTime": "2026-01-01T00:00:00.000Z"})


@app.get("/open/mc/merchantPayin/query")
async def payin_query(request: Request):
    return _query(request, dict(request.query_params))


@app.get("/open/mc/merchantPayout/query")
async def payout_query(request: Request):
    return _query(request, dict(request.query_params))


@app.get("/cashier/{no}", response_class=HTMLResponse)
async def cashier(no: str):
    return f"<html><body><h1>TEST cashier {no}</h1></body></html>"


@app.post("/__test/settle")
async def settle(body: dict):
    """Set an order's final status and (optionally) push a signed notification to notifyUrl."""
    o = ORDERS[body["merchantOrderNo"]]
    o["status"] = body["status"]
    o["utr"] = body.get("utr")
    if body.get("notify", True):
        payload = {"orderNo": o["orderNo"], "merchantOrderNo": o["merchantOrderNo"], "status": o["status"],
                   "amount": body.get("amount", o["amount"]), "currency": "INR", "utr": o["utr"]}
        target = body.get("notify_url") or o["notifyUrl"]
        path = httpx.URL(target).path
        ts, nonce = str(int(time.time())), body.get("nonce") or secrets.token_hex(16)
        sign = yl_sign("POST", path, MERCHANT, ts, nonce, payload, body.get("sign_key", KEY))
        r = httpx.post(target, content=stable_json(payload), headers={"Content-Type": "application/json", "x-merchant-no": MERCHANT,
                       "x-timestamp": ts, "x-nonce": nonce, "x-sign-version": "v2", "x-sign": sign}, timeout=15)
        return {"notified": True, "http": r.status_code, "body": r.text, "nonce": nonce}
    return {"notified": False}


@app.get("/__test/orders")
async def orders():
    return json.loads(json.dumps(ORDERS))


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8765, log_level="warning")
