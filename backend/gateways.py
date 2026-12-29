"""Payment gateway abstraction and provider implementations."""
import base64
import hashlib
import hmac
import json
import math
import os
import re
import secrets
import time
from abc import ABC, abstractmethod
from urllib.parse import parse_qs, urlparse

import httpx


class GatewayError(Exception):
    def __init__(self, message: str, code=None, data=None, transient: bool = False):
        super().__init__(message)
        self.message = message
        self.code = code
        self.data = data
        self.transient = transient  # True when the outcome at the gateway is unknown (timeout/network)


class GatewayNotAvailable(Exception):
    pass


class PaymentGateway(ABC):
    provider = ""
    supports_payin = True
    supports_payout = True
    payout_methods: list[str] = []

    def __init__(self, credentials: dict):
        self.credentials = credentials

    @abstractmethod
    async def create_payin(self, order_id: str, amount: str, currency: str, notify_url: str, return_url: str | None,
                           customer: dict | None = None) -> dict: ...

    @abstractmethod
    async def create_payout(self, payout_id: str, amount: str, currency: str, beneficiary: dict, notify_url: str) -> dict: ...

    @abstractmethod
    async def get_transaction_status(self, order_id: str) -> dict: ...

    @abstractmethod
    async def get_payout_status(self, payout_id: str) -> dict: ...

    @abstractmethod
    def verify_webhook(self, method: str, path: str, headers: dict, payload: dict) -> tuple[bool, str]: ...

    @abstractmethod
    def process_webhook(self, payload: dict) -> dict: ...

    async def get_balance(self) -> dict:
        raise GatewayError("Balance not supported")

    not_found_codes: tuple = ()
    webhook_ack = "success"

    def webhook_nonce(self, headers: dict, payload: dict) -> str | None:
        return {k.lower(): v for k, v in headers.items()}.get("x-nonce")


# ---------------------------------------------------------------- YLpay (MerchantCenter Open API v2)

YL_PAYIN_MAP = {"CREATED": "INITIATED", "PENDING": "PENDING", "PAYING": "PENDING", "SUCCESS": "SUCCESS",
                "REJECTED": "FAILED", "FAILED": "FAILED", "EXPIRED": "EXPIRED", "CLOSED": "CANCELLED"}
YL_PAYOUT_MAP = {"CREATED": "INITIATED", "PENDING": "PROCESSING", "PAYING": "PROCESSING", "SUCCESS": "SUCCESS",
                 "REJECTED": "FAILED", "FAILED": "FAILED"}
NONCE_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
SIGN_TOLERANCE = 300


def _clean(value):
    if value is None:
        return None
    if isinstance(value, str) and value.strip() == "":
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, list):
        return [c for c in (_clean(v) for v in value) if c is not None]
    if isinstance(value, dict):
        out = {}
        for k in sorted(value.keys()):
            c = _clean(value[k])
            if c is not None:
                out[k] = c
        return out
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def stable_json(payload: dict | None) -> str:
    cleaned = _clean(payload or {})
    return json.dumps(cleaned if cleaned is not None else {}, separators=(",", ":"), ensure_ascii=False)


def yl_sign(method: str, path: str, merchant_no: str, timestamp: str, nonce: str, payload: dict | None, api_key: str) -> str:
    digest = hashlib.sha256(stable_json(payload).encode("utf-8")).hexdigest()
    canonical = "\n".join(["MCV2-HMAC-SHA256", "v2", method.upper(), path, merchant_no, str(timestamp), nonce, digest])
    return hmac.new(api_key.encode("utf-8"), canonical.encode("utf-8"), hashlib.sha256).hexdigest()


class YLPayGateway(PaymentGateway):
    provider = "ylpay"
    payout_methods = ["BANK"]
    not_found_codes = ("40201",)

    @property
    def base_url(self) -> str:
        return self.credentials["base_url"].rstrip("/")

    @staticmethod
    def _decode(resp) -> dict:
        try:
            return resp.json()
        except ValueError:
            raise GatewayError(f"Gateway returned HTTP {resp.status_code} with a non-JSON body", code=resp.status_code,
                               transient=resp.status_code >= 500)

    async def _send(self, method: str, path: str, payload: dict | None = None) -> dict:
        """One signed request. A fresh timestamp+nonce per attempt, as the platform requires."""
        merchant_no = self.credentials["merchant_no"]
        api_key = self.credentials["api_key"]
        payload = _clean(payload or {})
        ts = str(int(time.time()))
        nonce = secrets.token_hex(16)
        headers = {
            "x-merchant-no": merchant_no, "x-timestamp": ts, "x-nonce": nonce, "x-sign-version": "v2",
            "x-sign": yl_sign(method, path, merchant_no, ts, nonce, payload, api_key), "Accept": "application/json",
        }
        kwargs = {"headers": headers}
        if method == "GET":
            kwargs["params"] = payload
        else:
            headers["Content-Type"] = "application/json"
            kwargs["content"] = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        proxy = self.credentials.get("proxy_url") or None
        try:
            async with httpx.AsyncClient(timeout=20.0, proxy=proxy) as http:
                resp = await http.request(method, self.base_url + path, **kwargs)
        except (httpx.TimeoutException, httpx.NetworkError, httpx.ProxyError) as exc:
            raise GatewayError(f"Gateway unreachable: {exc.__class__.__name__}", transient=True)
        body = self._decode(resp)
        code = body.get("code")
        if str(code) != "1000":
            msg = body.get("message") or "Gateway error"
            if str(code) == "40102":
                msg = "This order already exists at the gateway"
            elif str(code) == "40201":
                msg = "Order not found at the gateway"
            data = body.get("data") if isinstance(body.get("data"), dict) else {}
            # 4xx = the request was refused (bad key, IP, duplicate, params) -> not transient.
            # 5xx = outcome unknown -> transient, so the caller verifies instead of marking FAILED.
            transient = resp.status_code >= 500 and str(code) not in ("40102", "40201")
            raise GatewayError(msg, code=code, data=data, transient=transient)
        return body.get("data") or {}

    async def _call(self, method: str, path: str, payload: dict | None = None) -> dict:
        return await self._send(method, path, payload)

    async def get_balance(self) -> dict:
        return await self._call("GET", "/open/mc/merchantBalance/query", {"currency": "INR"})

    @staticmethod
    def _payee_upi(data: dict) -> str | None:
        """The collection VPA is top-level in 'standard'; 'extended' also carries it in cash_params."""
        cash = data.get("cash_params") or {}
        return data.get("payee_upi") or (cash.get("payee_upi") if isinstance(cash, dict) else None)

    async def create_payin(self, order_id, amount, currency, notify_url, return_url, customer=None):
        payload = {
            "merchantOrderNo": order_id, "amount": amount, "currency": currency,
            "payinInterfaceStyle": "standard", "notifyUrl": notify_url,
            "attach": order_id,  # the callback echoes it; the order id is all we need back
            "returnUrl": return_url if return_url and return_url.startswith("https://") else None,
        }
        try:
            data = await self._call("POST", "/open/mc/merchantPayin/create", payload)
        except GatewayError as exc:
            # A send can time out after the platform created the order. Re-posting that
            # merchantOrderNo answers 40102 "Duplicate" with no order data, so read the
            # existing order back instead: the order id is the idempotency key.
            if str(exc.code) != "40102":
                raise
            data = await self._call("GET", "/open/mc/merchantPayin/query", {"merchantOrderNo": order_id})
        # A create can come back accepted-but-FAILED (e.g. the account cannot take payins now).
        # Report that honest status so the caller never shows an unusable order as INITIATED.
        status = str(data.get("status") or "").upper()
        return {"gateway_order_no": data.get("orderNo"), "gateway_status": data.get("status"),
                "status": YL_PAYIN_MAP.get(status, "INITIATED") if status else "INITIATED",
                "pay_url": data.get("payUrl"), "payee_upi": self._payee_upi(data),
                "merchant_fee": data.get("merchantFee"), "amount": data.get("amount"),
                "utr": data.get("utr"), "raw": data}

    async def get_transaction_status(self, order_id):
        data = await self._call("GET", "/open/mc/merchantPayin/query", {"merchantOrderNo": order_id})
        return {"gateway_order_no": data.get("orderNo"), "gateway_status": data.get("status"),
                "status": YL_PAYIN_MAP.get(data.get("status")), "amount": data.get("amount"),
                "currency": data.get("currency"), "utr": data.get("utr"), "pay_url": data.get("payUrl"),
                # the query returns the collection VPA too: lets an existing order backfill it
                "payee_upi": self._payee_upi(data), "merchant_fee": data.get("merchantFee"), "raw": data}

    async def create_payout(self, payout_id, amount, currency, beneficiary, notify_url):
        data = await self._call("POST", "/open/mc/merchantPayout/create", {
            "merchantOrderNo": payout_id, "amount": amount, "currency": currency,
            "accountName": beneficiary["name"], "accountNo": beneficiary["account_no"], "payMethod": "BANK",
            "platformName": beneficiary["bank_name"], "ifscOrBankCode": beneficiary["ifsc"], "notifyUrl": notify_url,
        })
        return {"gateway_order_no": data.get("orderNo"), "gateway_status": data.get("status"),
                "status": YL_PAYOUT_MAP.get(data.get("status"), "INITIATED"), "merchant_fee": data.get("merchantFee"),
                "freeze_amount": data.get("freezeAmount"), "utr": data.get("utr"), "raw": data}

    async def get_payout_status(self, payout_id):
        data = await self._call("GET", "/open/mc/merchantPayout/query", {"merchantOrderNo": payout_id})
        return {"gateway_order_no": data.get("orderNo"), "gateway_status": data.get("status"),
                "status": YL_PAYOUT_MAP.get(data.get("status")), "amount": data.get("amount"),
                "currency": data.get("currency"), "utr": data.get("utr"), "merchant_fee": data.get("merchantFee"), "raw": data}

    def verify_webhook(self, method, path, headers, payload):
        h = {k.lower(): v for k, v in headers.items()}
        merchant_no, ts, nonce = h.get("x-merchant-no"), h.get("x-timestamp", ""), h.get("x-nonce", "")
        version, sign = h.get("x-sign-version"), h.get("x-sign", "")
        if not all([merchant_no, ts, nonce, version, sign]):
            return False, "missing_auth_headers"
        if version != "v2":
            return False, "bad_sign_version"
        if merchant_no != self.credentials["merchant_no"]:
            return False, "merchant_mismatch"
        if not ts.isdigit() or abs(int(time.time()) - int(ts)) > SIGN_TOLERANCE:
            return False, "timestamp_out_of_window"
        if not NONCE_RE.match(nonce):
            return False, "bad_nonce"
        expected = yl_sign(method, path, merchant_no, ts, nonce, payload, self.credentials["api_key"])
        if not hmac.compare_digest(expected, sign.lower()):
            return False, "bad_signature"
        return True, "ok"

    def process_webhook(self, payload):
        return {"order_id": payload.get("merchantOrderNo"), "gateway_order_no": payload.get("orderNo"),
                "gateway_status": payload.get("status"), "amount": payload.get("amount"),
                "currency": payload.get("currency"), "utr": payload.get("utr"), "merchant_fee": payload.get("merchantFee")}

    @staticmethod
    def map_status(kind: str, gateway_status: str | None) -> str | None:
        return (YL_PAYIN_MAP if kind == "payin" else YL_PAYOUT_MAP).get(gateway_status or "")


# ---------------------------------------------------------------- AstroPay / GPay (api.gpay.one)

AP_PAYIN_MAP = {"1": "PENDING", "9": "FAILED", "10": "SUCCESS"}
AP_PAYOUT_MAP = {"1": "PROCESSING", "9": "FAILED", "10": "SUCCESS"}
AP_SIGN_FIELDS = ("orderId", "amount", "commission", "status", "utr")


def ap_sign(params: dict, secret: str) -> str:
    parts = "".join(f"{k}={params[k]}&" for k in sorted(params) if params[k] is not None and params[k] != "")
    return hashlib.md5(f"{parts}secret={secret}".encode("utf-8")).hexdigest().upper()


class AstroPayGateway(PaymentGateway):
    provider = "astropay"
    payout_methods = ["BANK", "UPI"]
    not_found_codes = ("404",)

    async def _call(self, path: str, payload: dict | None = None) -> dict:
        body = {"merchantKey": self.credentials["merchant_no"], "secretKey": self.credentials["api_key"], **(payload or {})}
        try:
            async with httpx.AsyncClient(timeout=25.0, proxy=self.credentials.get("proxy_url") or None) as http:
                resp = await http.post(self.credentials["base_url"].rstrip("/") + path, json=body)
        except (httpx.TimeoutException, httpx.NetworkError, httpx.ProxyError) as exc:
            raise GatewayError(f"Gateway unreachable: {exc.__class__.__name__}", transient=True)
        try:
            out = resp.json()
        except ValueError:
            raise GatewayError(f"Gateway returned HTTP {resp.status_code} with a non-JSON body", code=resp.status_code, transient=resp.status_code >= 500)
        code = out.get("code") if isinstance(out, dict) else None
        if str(code) != "1000":
            msg = (out.get("msg") if isinstance(out, dict) else None) or "Gateway error"
            if str(code) == "403":
                msg = "Request IP is not whitelisted at the gateway"
            # 500 = outcome unknown (retry/verify); 503 = method unavailable, no order created
            raise GatewayError(msg, code=code, transient=str(code) == "500" or (resp.status_code >= 500 and str(code) != "503"))
        return out.get("data") or {}

    async def get_balance(self) -> dict:
        d = await self._call("/v1/account/balance")
        return {"balances": [{"currency": "INR", "balance": d.get("Balance"), "availableBalance": d.get("Balance"),
                              "frozenBalance": d.get("FreezeBalance")}]}

    async def create_payin(self, order_id, amount, currency, notify_url, return_url, customer=None):
        c = customer or {}
        data = await self._call("/v1/payins/create", {
            "orderId": order_id, "amount": amount, "callbackUrl": notify_url,
            "name": c.get("name"), "phone": c.get("phone"), "email": c.get("email")})
        return {"gateway_order_no": data.get("order_id") or order_id, "gateway_status": "1", "status": "INITIATED",
                "pay_url": data.get("pay_url"), "raw": data}

    def _result(self, kind: str, data: dict) -> dict:
        st = str(data.get("status")) if data.get("status") is not None else None
        return {"gateway_order_no": data.get("orderId"), "gateway_status": st, "status": self.map_status(kind, st),
                "amount": data.get("amount"), "utr": data.get("utr") or None, "merchant_fee": data.get("commission"), "raw": data}

    async def get_transaction_status(self, order_id):
        return self._result("payin", await self._call("/v1/payins/query", {"orderId": order_id}))

    async def create_payout(self, payout_id, amount, currency, beneficiary, notify_url):
        data = await self._call("/v1/payouts/create", {
            "orderId": payout_id, "amount": amount, "callbackUrl": notify_url, "accountType": beneficiary.get("method") or "BANK",
            "account": beneficiary["account_no"], "bank_code": beneficiary["ifsc"],
            "accountPhone": beneficiary.get("mobile") or "", "personName": beneficiary["name"]})
        return {"gateway_order_no": data.get("orderId") or payout_id, "gateway_status": str(data.get("status", "1")),
                "status": "INITIATED", "merchant_fee": data.get("commission"), "freeze_amount": data.get("netAmount"),
                "utr": data.get("utr") or None, "raw": data}

    async def get_payout_status(self, payout_id):
        return self._result("payout", await self._call("/v1/payouts/query", {"orderId": payout_id}))

    def verify_webhook(self, method, path, headers, payload):
        sign = payload.get("sign")
        if not isinstance(sign, str) or not payload.get("orderId"):
            return False, "missing_signature"
        expected = ap_sign({k: payload.get(k) for k in AP_SIGN_FIELDS}, self.credentials["api_key"])
        return (True, "ok") if hmac.compare_digest(expected, sign) else (False, "bad_signature")

    def webhook_nonce(self, headers, payload):
        return f"{payload.get('orderId')}:{payload.get('status')}:{payload.get('sign')}"

    def process_webhook(self, payload):
        return {"order_id": payload.get("orderId"), "gateway_order_no": payload.get("orderId"),
                "gateway_status": str(payload.get("status")), "amount": payload.get("amount"),
                "utr": payload.get("utr") or None, "merchant_fee": payload.get("commission")}

    @staticmethod
    def map_status(kind: str, gateway_status: str | None) -> str | None:
        return (AP_PAYIN_MAP if kind == "payin" else AP_PAYOUT_MAP).get(str(gateway_status or ""))


# ---------------------------------------------------------------- SilkPay (api.silkpay.ai)

SP_PAYIN_MAP = {"0": "PENDING", "1": "SUCCESS", "2": "FAILED", "3": "SUCCESS"}  # 3 = paid with amount mismatch (flagged on apply)
SP_PAYOUT_MAP = {"0": "PROCESSING", "1": "PROCESSING", "2": "SUCCESS", "3": "FAILED"}
SP_UNKNOWN_OUTCOME = ("418", "509", "510", "515", "500")


def sp_sign(secret: str, *values) -> str:
    return hashlib.md5(("".join(str(v) for v in values) + secret).encode("utf-8")).hexdigest()


class SilkPayGateway(PaymentGateway):
    provider = "silkpay"
    payout_methods = ["BANK", "UPI"]
    not_found_codes = ("501",)
    webhook_ack = "OK"

    @property
    def _mid(self) -> str:
        return self.credentials["merchant_no"]

    def _sig(self, *values) -> str:
        return sp_sign(self.credentials["api_key"], *values)

    def _result_sig(self, kind: str, d: dict) -> str:
        order = (d.get("amount"), d.get("mId"), d.get("mOrderId")) if kind == "payin" else (d.get("mId"), d.get("mOrderId"), d.get("amount"))
        return self._sig(*order, d.get("timestamp"))

    async def _call(self, path: str, payload: dict) -> dict:
        try:
            async with httpx.AsyncClient(timeout=25.0, proxy=self.credentials.get("proxy_url") or None) as http:
                resp = await http.post(self.credentials["base_url"].rstrip("/") + path, json=payload)
        except (httpx.TimeoutException, httpx.NetworkError, httpx.ProxyError) as exc:
            raise GatewayError(f"Gateway unreachable: {exc.__class__.__name__}", transient=True)
        try:
            out = resp.json()
        except ValueError:
            raise GatewayError(f"Gateway returned HTTP {resp.status_code} with a non-JSON body", code=resp.status_code, transient=resp.status_code >= 500)
        code = str(out.get("status")) if isinstance(out, dict) else None
        if code != "200":
            msg = (out.get("message") if isinstance(out, dict) else None) or "Gateway error"
            raise GatewayError(str(msg), code=code, transient=code in SP_UNKNOWN_OUTCOME or resp.status_code >= 500)
        return out.get("data") or {}

    @staticmethod
    def _ts() -> int:
        return int(time.time() * 1000)

    async def get_balance(self) -> dict:
        ts = self._ts()
        d = await self._call("/transaction/balance", {"mId": self._mid, "timestamp": ts, "sign": self._sig(self._mid, ts)})
        return {"balances": [{"currency": "INR", "balance": d.get("totalAmount"), "availableBalance": d.get("availableAmount"),
                              "frozenBalance": d.get("pendingAmount")}]}

    async def create_payin(self, order_id, amount, currency, notify_url, return_url, customer=None):
        ts = self._ts()
        body = {"mId": self._mid, "mOrderId": order_id, "amount": amount, "timestamp": ts, "notifyUrl": notify_url,
                "sign": self._sig(self._mid, order_id, amount, ts)}
        if return_url and return_url.startswith("https://"):
            body["returnUrl"] = return_url
        data = await self._call("/transaction/payin/v2", body)
        return {"gateway_order_no": data.get("payOrderId"), "gateway_status": "0", "status": "INITIATED",
                "pay_url": data.get("paymentUrl"), "payee_upi": data.get("upi"), "raw": data}

    async def _query(self, kind: str, order_id: str) -> dict:
        ts = self._ts()
        d = await self._call(f"/transaction/{kind}/query", {"mId": self._mid, "mOrderId": order_id, "timestamp": ts,
                                                            "sign": self._sig(self._mid, order_id, ts)})
        if d.get("mOrderId") != order_id or not isinstance(d.get("sign"), str) or not hmac.compare_digest(self._result_sig(kind, d), d["sign"]):
            raise GatewayError("Gateway query response failed signature verification", transient=True)
        st = str(d.get("status"))
        return {"gateway_order_no": d.get("payOrderId"), "gateway_status": st, "status": self.map_status(kind, st),
                "amount": d.get("amount"), "utr": d.get("utr") or None, "merchant_fee": d.get("merchantFee"), "raw": d}

    async def get_transaction_status(self, order_id):
        return await self._query("payin", order_id)

    async def create_payout(self, payout_id, amount, currency, beneficiary, notify_url):
        ts = self._ts()
        dest = ({"upi": beneficiary["account_no"]} if beneficiary.get("method") == "UPI"
                else {"bankNo": beneficiary["account_no"], "ifsc": beneficiary["ifsc"]})
        data = await self._call("/transaction/payout", {
            "mId": self._mid, "mOrderId": payout_id, "amount": amount, "timestamp": ts, "notifyUrl": notify_url,
            "name": beneficiary["name"], **dest, "sign": self._sig(self._mid, payout_id, amount, ts)})
        return {"gateway_order_no": data.get("payOrderId"), "gateway_status": "0", "status": "INITIATED", "raw": data}

    async def get_payout_status(self, payout_id):
        return await self._query("payout", payout_id)

    def verify_webhook(self, method, path, headers, payload):
        sign, order = payload.get("sign"), payload.get("mOrderId")
        if not isinstance(sign, str) or not isinstance(order, str):
            return False, "missing_signature"
        if payload.get("mId") != self._mid:
            return False, "merchant_mismatch"
        kind = "payout" if order.startswith("PO") else "payin"
        return (True, "ok") if hmac.compare_digest(self._result_sig(kind, payload), sign) else (False, "bad_signature")

    def webhook_nonce(self, headers, payload):
        return f"{payload.get('mOrderId')}:{payload.get('status')}:{payload.get('sign')}"

    def process_webhook(self, payload):
        # the callback signature does not cover `status`, so the outcome is always confirmed by a signed query
        return {"order_id": payload.get("mOrderId"), "gateway_order_no": payload.get("payOrderId"),
                "gateway_status": str(payload.get("status")), "confirm_by_query": True}

    @staticmethod
    def map_status(kind: str, gateway_status: str | None) -> str | None:
        return (SP_PAYIN_MAP if kind == "payin" else SP_PAYOUT_MAP).get(str(gateway_status or ""))


# ---------------------------------------------------------------- InPay (seabird.world)

IP_PAYIN_MAP = {"pending": "PENDING", "success": "SUCCESS"}
IP_PAYOUT_MAP = {"pending": "PROCESSING", "success": "SUCCESS", "failed": "FAILED"}


def ip_sign(fields: dict, timestamp: str, key: str) -> str:
    kept = {k: v for k, v in fields.items() if isinstance(v, str) and v != "" and "&" not in v and "=" not in v}
    canonical = "&".join([f"{k}={kept[k]}" for k in sorted(kept)] + [f"timestamp={timestamp}"])
    return hmac.new(key.encode("utf-8"), canonical.encode("utf-8"), hashlib.sha256).hexdigest()


def _ip_text(value, fallback: str) -> str:
    return re.sub(r"[&=]", " ", str(value or "")).strip() or fallback


class InPayGateway(PaymentGateway):
    provider = "inpay"
    payout_methods = ["BANK", "UPI"]
    not_found_codes = ("4007",)
    webhook_ack = "success"

    async def _call(self, path: str, payload: dict | None = None) -> dict:
        body = {"merchantCode": self.credentials["merchant_no"], **{k: str(v) for k, v in (payload or {}).items() if v not in (None, "")}}
        ts = str(int(time.time() * 1000))
        headers = {"X-Inpay-Timestamp": ts, "X-Inpay-Signature": ip_sign(body, ts, self.credentials["api_key"]),
                   "Content-Type": "application/json"}
        try:
            async with httpx.AsyncClient(timeout=25.0, proxy=self.credentials.get("proxy_url") or None) as http:
                resp = await http.post(self.credentials["base_url"].rstrip("/") + path, headers=headers,
                                       content=json.dumps(body, ensure_ascii=False).encode("utf-8"))
        except (httpx.TimeoutException, httpx.NetworkError, httpx.ProxyError) as exc:
            raise GatewayError(f"Gateway unreachable: {exc.__class__.__name__}", transient=True)
        try:
            out = resp.json()
        except ValueError:
            raise GatewayError(f"Gateway returned HTTP {resp.status_code} with a non-JSON body", code=resp.status_code, transient=True)
        code = str(out.get("code")) if isinstance(out, dict) else None
        if code != "0":
            msg = (out.get("message") if isinstance(out, dict) else None) or "Gateway error"
            if code == "4010":
                msg = "Server IP is not registered at the gateway"
            # 4001 = an order with this reference already exists, so its outcome must be verified by query
            raise GatewayError(str(msg), code=code, transient=code == "4001" or resp.status_code >= 500)
        return out

    async def get_balance(self) -> dict:
        d = await self._call("/inpay/v1/balance")
        frozen = str(gw_dec(d.get("balance")) - gw_dec(d.get("available")))
        return {"balances": [{"currency": "INR", "balance": d.get("balance"), "availableBalance": d.get("available"), "frozenBalance": frozen}]}

    @staticmethod
    def _contact(person: dict, notify_url: str) -> tuple[str, str]:
        email = str(person.get("email") or "")
        if not re.match(r"^[^@\s&=]+@[^@\s&=.]+(\.[^@\s&=.]+)+$", email):
            email = f"payments@{urlparse(notify_url).hostname}"
        mobile = re.sub(r"\D", "", str(person.get("phone") or person.get("mobile") or ""))[-10:] or "9000000000"
        return email, mobile

    async def create_payin(self, order_id, amount, currency, notify_url, return_url, customer=None):
        c = customer or {}
        email, mobile = self._contact(c, notify_url)
        d = await self._call("/inpay/v1/collections", {
            "merchantRef": order_id, "amount": amount, "checkout": "cashier", "notifyTo": notify_url,
            "payerName": _ip_text(c.get("name"), "Customer"), "payerEmail": email, "payerMobile": mobile})
        return {"gateway_order_no": d.get("platformRef"), "gateway_status": d.get("status"), "status": "INITIATED",
                "pay_url": d.get("checkoutUrl"), "raw": d}

    def _result(self, kind: str, d: dict) -> dict:
        return {"gateway_order_no": d.get("platformRef"), "gateway_status": d.get("status"), "status": self.map_status(kind, d.get("status")),
                "amount": d.get("amount"), "utr": d.get("utr") or None, "merchant_fee": d.get("fee"), "raw": d}

    async def get_transaction_status(self, order_id):
        return self._result("payin", await self._call("/inpay/v1/collections/query", {"merchantRef": order_id}))

    async def create_payout(self, payout_id, amount, currency, beneficiary, notify_url):
        email, mobile = self._contact(beneficiary, notify_url)
        d = await self._call("/inpay/v1/payouts", {
            "merchantRef": payout_id, "amount": amount, "method": "upi" if beneficiary.get("method") == "UPI" else "bank",
            "accountNo": beneficiary["account_no"], "ifsc": beneficiary["ifsc"], "beneficiaryName": _ip_text(beneficiary["name"], "Beneficiary"),
            "beneficiaryMobile": mobile, "beneficiaryEmail": email, "notifyTo": notify_url})
        return {"gateway_order_no": d.get("platformRef"), "gateway_status": d.get("status"), "status": "INITIATED", "raw": d}

    async def get_payout_status(self, payout_id):
        return self._result("payout", await self._call("/inpay/v1/payouts/query", {"merchantRef": payout_id}))

    def verify_webhook(self, method, path, headers, payload):
        h = {k.lower(): v for k, v in headers.items()}
        ts, sign = h.get("x-inpay-timestamp", ""), h.get("x-inpay-signature", "")
        if not ts or not sign or not payload.get("merchantRef"):
            return False, "missing_auth_headers"
        if payload.get("merchantCode") != self.credentials["merchant_no"]:
            return False, "merchant_mismatch"
        if not ts.isdigit() or len(ts) > 16 or abs(int(time.time() * 1000) - int(ts)) > SIGN_TOLERANCE * 1000:
            return False, "timestamp_out_of_window"
        expected = ip_sign(payload, ts, self.credentials["api_key"])
        return (True, "ok") if hmac.compare_digest(expected, sign) else (False, "bad_signature")

    def webhook_nonce(self, headers, payload):
        ts = {k.lower(): v for k, v in headers.items()}.get("x-inpay-timestamp")
        return f"{payload.get('merchantRef')}:{payload.get('status')}:{ts}"

    def process_webhook(self, payload):
        return {"order_id": payload.get("merchantRef"), "gateway_order_no": payload.get("platformRef"),
                "gateway_status": payload.get("status"), "amount": payload.get("amount"),
                "utr": payload.get("utr") or None, "merchant_fee": payload.get("fee")}

    @staticmethod
    def map_status(kind: str, gateway_status: str | None) -> str | None:
        return (IP_PAYIN_MAP if kind == "payin" else IP_PAYOUT_MAP).get(str(gateway_status or ""))


# ---------------------------------------------------------------- TaraX (open.tarax.in)

TX_PAYIN_MAP = {"PENDING": "PENDING", "UNPAID": "PENDING", "SUCCESS": "SUCCESS", "AMOUNT_MISMATCH": "SUCCESS",
                "FAILED": "FAILED", "EXPIRED": "EXPIRED"}
TX_PAYOUT_MAP = {"CREATED": "PROCESSING", "PENDING": "PROCESSING", "PROCESSING": "PROCESSING", "SUCCESS": "SUCCESS",
                 "FAILED": "FAILED", "RETURNED": "FAILED"}


def tx_sign(method: str, path: str, timestamp: str, nonce: str, raw_body: bytes, key: str) -> str:
    canonical = "\n".join([method.upper(), path, timestamp, nonce, hashlib.sha256(raw_body).hexdigest()])
    return hmac.new(key.encode("utf-8"), canonical.encode("utf-8"), hashlib.sha256).hexdigest()


def _tx_cents(amount) -> int:
    return int((gw_dec(amount) * 100).to_integral_value())


def _tx_money(cents) -> str | None:
    return None if cents is None else f"{gw_dec(cents) / 100:.2f}"


class TaraXGateway(PaymentGateway):
    provider = "tarax"
    payout_methods = ["BANK"]
    not_found_codes = ("ORDER_NOT_FOUND",)
    webhook_ack = "success"
    raw_body: bytes = b""

    async def _call(self, path: str, payload: dict) -> dict:
        raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        ts, nonce = str(int(time.time())), secrets.token_hex(16)
        headers = {"Merchant-No": self.credentials["merchant_no"], "Timestamp": ts, "Nonce": nonce,
                   "Signature": tx_sign("POST", path, ts, nonce, raw, self.credentials["api_key"]),
                   "Content-Type": "application/json"}
        try:
            async with httpx.AsyncClient(timeout=25.0, proxy=self.credentials.get("proxy_url") or None) as http:
                resp = await http.post(self.credentials["base_url"].rstrip("/") + path, headers=headers, content=raw)
        except (httpx.TimeoutException, httpx.NetworkError, httpx.ProxyError) as exc:
            raise GatewayError(f"Gateway unreachable: {exc.__class__.__name__}", transient=True)
        try:
            out = resp.json()
        except ValueError:
            raise GatewayError(f"Gateway returned HTTP {resp.status_code} with a non-JSON body", code=resp.status_code, transient=True)
        code = str(out.get("code")) if isinstance(out, dict) else None
        if code != "OK" or not isinstance(out.get("data"), dict):
            msg = (out.get("message") if isinstance(out, dict) else None) or "Gateway error"
            if code == "IP_NOT_ALLOWED":
                msg = "Server IP is not on the gateway's whitelist"
            raise GatewayError(str(msg), code=code, transient=code in ("INTERNAL", "NONCE_REPLAYED", "OK") or resp.status_code >= 500)
        return out["data"]

    async def get_balance(self) -> dict:
        d = await self._call("/v1/balance/query", {})
        return {"mode": d.get("mode"), "balances": [{"currency": "INR", "balance": _tx_money(d.get("balance")),
                                                     "availableBalance": _tx_money(d.get("available")),
                                                     "frozenBalance": _tx_money(d.get("frozen"))}]}

    async def create_payin(self, order_id, amount, currency, notify_url, return_url, customer=None):
        body = {"merchantOrderNo": order_id, "amount": _tx_cents(amount), "notifyUrl": notify_url}
        if return_url:
            body["returnUrl"] = return_url
        d = await self._call("/v1/collect/create", body)
        return {"gateway_order_no": d.get("platformOrderNo"), "gateway_status": d.get("status"), "status": "INITIATED",
                "pay_url": d.get("cashierUrl") or None, "raw": d}

    def _result(self, kind: str, d: dict) -> dict:
        status = d.get("status")
        paid = d.get("paidAmount")
        cents = paid if kind == "payin" and status in ("SUCCESS", "AMOUNT_MISMATCH") and paid else d.get("amount")
        return {"order_id": d.get("merchantOrderNo"), "gateway_order_no": d.get("platformOrderNo"), "gateway_status": status,
                "status": self.map_status(kind, status), "amount": _tx_money(cents), "utr": d.get("utr") or None,
                "currency": d.get("currency"), "raw": d}

    async def get_transaction_status(self, order_id):
        return self._result("payin", await self._call("/v1/order/query", {"kind": "collect", "merchantOrderNo": order_id}))

    async def create_payout(self, payout_id, amount, currency, beneficiary, notify_url):
        d = await self._call("/v1/payout/create", {
            "merchantOrderNo": payout_id, "amount": _tx_cents(amount), "ifsc": beneficiary["ifsc"],
            "holder": str(beneficiary["name"]).strip()[:64], "cardNo": beneficiary["account_no"], "notifyUrl": notify_url})
        return {"gateway_order_no": d.get("platformOrderNo"), "gateway_status": d.get("status"), "status": "INITIATED", "raw": d}

    async def get_payout_status(self, payout_id):
        return self._result("payout", await self._call("/v1/order/query", {"kind": "payout", "merchantOrderNo": payout_id}))

    def verify_webhook(self, method, path, headers, payload):
        h = {k.lower(): v for k, v in headers.items()}
        ts, nonce, sign = h.get("timestamp", ""), h.get("nonce", ""), h.get("signature", "")
        if not ts or not nonce or not sign or not payload.get("merchantOrderNo"):
            return False, "missing_auth_headers"
        if h.get("merchant-no") != self.credentials["merchant_no"] or str(payload.get("merchantNo")) != self.credentials["merchant_no"]:
            return False, "merchant_mismatch"
        if not ts.isdigit() or len(ts) > 12 or abs(int(time.time()) - int(ts)) > SIGN_TOLERANCE:
            return False, "timestamp_out_of_window"
        expected = tx_sign(method, path, ts, nonce, self.raw_body, self.credentials["api_key"])
        return (True, "ok") if hmac.compare_digest(expected, sign) else (False, "bad_signature")

    def webhook_nonce(self, headers, payload):
        nonce = {k.lower(): v for k, v in headers.items()}.get("nonce")
        return f"{payload.get('platformOrderNo')}:{payload.get('status')}:{nonce}"

    def process_webhook(self, payload):
        kind = "payout" if payload.get("kind") == "payout" else "payin"
        out = self._result(kind, payload)
        out.pop("status")
        out.pop("raw")
        return out

    @staticmethod
    def map_status(kind: str, gateway_status: str | None) -> str | None:
        return (TX_PAYIN_MAP if kind == "payin" else TX_PAYOUT_MAP).get(str(gateway_status or ""))


# ---------------------------------------------------------------- AmberPay (in-open.amberpay.in)

AP_PAYIN_MAP = {"PENDING": "PENDING", "UNPAID": "PENDING", "SUCCESS": "SUCCESS", "AMOUNT_MISMATCH": "SUCCESS",
                "FAILED": "FAILED", "EXPIRED": "EXPIRED"}
AP_PAYOUT_MAP = {"CREATED": "PROCESSING", "PENDING": "PROCESSING", "PROCESSING": "PROCESSING", "SUCCESS": "SUCCESS",
                 "FAILED": "FAILED", "RETURNED": "FAILED"}


def amberpay_sign(method: str, path: str, timestamp: str, nonce: str, raw_body: bytes, key: str) -> str:
    """Lowercase hex HMAC-SHA256 over METHOD\\nPATH\\nTIMESTAMP\\nNONCE\\nSHA256_HEX(rawBody) (no trailing newline)."""
    canonical = "\n".join([method.upper(), path, timestamp, nonce, hashlib.sha256(raw_body).hexdigest()])
    return hmac.new(key.encode("utf-8"), canonical.encode("utf-8"), hashlib.sha256).hexdigest()


def _ap_nonce() -> str:
    """16 random bytes as 32 hex characters: inside the vendor's 8-64 limit, and only [0-9a-f]."""
    return secrets.token_hex(16)


class AmberPayGateway(PaymentGateway):
    """AmberPay (in-open.amberpay.in) open API.

    Every request is a JSON POST signed with lowercase-hex HMAC-SHA256 over five lines
    (method, path, timestamp, nonce, SHA256 of the exact body bytes). One API key serves both
    modes: AmberPay switches the merchant between integration (test orders, test balance) and
    production. Amounts are integers in paise. Collect and payout queries share /v1/order/query
    and are told apart by "kind". Payouts are BANK only: the payout API takes ifsc/holder/cardNo
    and has no UPI ID field.
    """
    provider = "amberpay"
    payout_methods = ["BANK"]
    webhook_ack = "success"  # the platform compares the stripped body to its configured ack text
    raw_body: bytes = b""

    def _http(self):
        """The HTTP client factory — a seam for tests (httpx.AsyncClient by default)."""
        return httpx.AsyncClient(timeout=25.0, proxy=self.credentials.get("proxy_url") or None)

    async def _call(self, path: str, payload: dict) -> dict:
        raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        ts, nonce = str(int(time.time())), _ap_nonce()
        headers = {"Merchant-No": self.credentials["merchant_no"], "Timestamp": ts, "Nonce": nonce,
                   "Signature": amberpay_sign("POST", path, ts, nonce, raw, self.credentials["api_key"]),
                   # must start with application/json, else the platform answers BAD_REQUEST
                   "Content-Type": "application/json; charset=UTF-8"}
        try:
            async with self._http() as http:
                resp = await http.post(self.credentials["base_url"].rstrip("/") + path, headers=headers, content=raw)
        except (httpx.TimeoutException, httpx.NetworkError, httpx.ProxyError) as exc:
            raise GatewayError(f"Gateway unreachable: {exc.__class__.__name__}", transient=True)
        try:
            out = resp.json()
        except ValueError:
            raise GatewayError(f"Gateway returned HTTP {resp.status_code} with a non-JSON body",
                               code=resp.status_code, transient=resp.status_code >= 500)
        if not isinstance(out, dict):
            raise GatewayError("Gateway returned an unexpected response", transient=True)
        code = str(out.get("code")) if out.get("code") is not None else None
        if code != "OK" or not isinstance(out.get("data"), dict):
            msg = str(out.get("message") or "Gateway error")
            # Each of these has one obvious cause, so say it plainly: the raw vendor text would
            # leave the admin guessing what to change in Configure.
            if code == "UNAUTHORIZED":
                msg = "AmberPay rejected the merchant number or the signature: check the Merchant ID and API key"
            elif code == "IP_NOT_ALLOWED":
                msg = "Server IP is not on the AmberPay whitelist"
            elif code == "TIMESTAMP_EXPIRED":
                msg = "The server clock is more than 300 seconds away from AmberPay's"
            elif code == "MERCHANT_DISABLED":
                msg = "The AmberPay merchant is disabled"
            elif code == "BALANCE_NOT_FOUND":
                msg = "The AmberPay test account has not been opened yet"
            elif code == "MODE_FORBIDDEN":
                msg = "This call only works while the AmberPay merchant is in integration mode"
            elif code == "order_finished":
                msg = "This order number has already finished at AmberPay"
            # 5xx or SYSTEM_BUSY: the outcome is unknown, so the caller verifies instead of failing.
            # NONCE_REPLAYED is retryable too: the next attempt draws a fresh nonce.
            transient = resp.status_code >= 500 or code in ("SYSTEM_BUSY", "NONCE_REPLAYED")
            raise GatewayError(msg, code=code, transient=transient)
        return out["data"]

    @staticmethod
    def _utr(value) -> str | None:
        return str(value) if value not in (None, "") else None

    def _result(self, kind: str, d: dict) -> dict:
        raw_status = d.get("status")
        status = "" if raw_status is None else str(raw_status)
        # A collect reports paidAmount (what the payer actually sent) and the ordered amount.
        # The ordered figure is what apply_gateway_result compares against, so it is what we
        # report; AMOUNT_MISMATCH is already AmberPay's own signal that the two differ.
        cents = d.get("amount")
        return {"order_id": d.get("merchantOrderNo"), "gateway_order_no": d.get("platformOrderNo"),
                "gateway_status": status, "status": self.map_status(kind, status),
                "amount": _ar_rupees(cents) if cents is not None else None, "utr": self._utr(d.get("utr")),
                "payee_upi": d.get("upi") or None, "currency": d.get("currency"), "raw": d}

    async def get_balance(self) -> dict:
        d = await self._call("/v1/balance/query", {})
        return {"mode": d.get("mode"), "balances": [{"currency": "INR", "balance": _ar_rupees(d.get("balance")),
                                                     "availableBalance": _ar_rupees(d.get("available")),
                                                     "frozenBalance": _ar_rupees(d.get("frozen"))}]}

    async def create_payin(self, order_id, amount, currency, notify_url, return_url, customer=None):
        body = {"merchantOrderNo": order_id, "amount": _ar_cents(amount), "notifyUrl": notify_url}
        if return_url:
            body["returnUrl"] = return_url
        # The merchant order number is AmberPay's idempotency key: a replayed create answers with
        # the original body (plus Idempotent-Replayed), so a timed-out attempt must keep the id.
        d = await self._call("/v1/collect/create", body)
        return {"gateway_order_no": d.get("platformOrderNo"), "gateway_status": d.get("status"),
                "status": self.map_status("payin", d.get("status")) or "INITIATED",
                "pay_url": d.get("cashierUrl") or None, "payee_upi": d.get("upi") or None, "raw": d}

    async def create_payout(self, payout_id, amount, currency, beneficiary, notify_url):
        d = await self._call("/v1/payout/create", {
            "merchantOrderNo": payout_id, "amount": _ar_cents(amount), "ifsc": beneficiary["ifsc"],
            "holder": str(beneficiary["name"]).strip()[:64], "cardNo": beneficiary["account_no"], "notifyUrl": notify_url})
        return {"gateway_order_no": d.get("platformOrderNo"), "gateway_status": d.get("status"),
                "status": self.map_status("payout", d.get("status")) or "INITIATED", "raw": d}

    async def get_transaction_status(self, order_id):
        return self._result("payin", await self._call("/v1/order/query", {"kind": "collect", "merchantOrderNo": order_id}))

    async def get_payout_status(self, payout_id):
        return self._result("payout", await self._call("/v1/order/query", {"kind": "payout", "merchantOrderNo": payout_id}))

    def verify_webhook(self, method, path, headers, payload):
        h = {k.lower(): v for k, v in headers.items()}
        ts, nonce, sign = h.get("timestamp", ""), h.get("nonce", ""), h.get("signature", "")
        if not ts or not nonce or not sign or not payload.get("merchantOrderNo"):
            return False, "missing_auth_headers"
        if h.get("merchant-no") != self.credentials["merchant_no"] or str(payload.get("merchantNo")) != self.credentials["merchant_no"]:
            return False, "merchant_mismatch"
        if not ts.isdigit() or len(ts) > 12 or abs(int(time.time()) - int(ts)) > SIGN_TOLERANCE:
            return False, "timestamp_out_of_window"
        expected = amberpay_sign(method, path, ts, nonce, self.raw_body, self.credentials["api_key"])
        return (True, "ok") if hmac.compare_digest(expected, sign) else (False, "bad_signature")

    def webhook_nonce(self, headers, payload):
        # platformOrderNo:status plus the vendor nonce. The nonce alone cannot dedupe: AmberPay
        # may legitimately send two callbacks for one order (an AMOUNT_MISMATCH then SUCCESS).
        nonce = {k.lower(): v for k, v in headers.items()}.get("nonce")
        return f"{payload.get('platformOrderNo')}:{payload.get('status')}:{nonce}"

    def process_webhook(self, payload):
        kind = "payout" if payload.get("kind") == "payout" else "payin"
        out = self._result(kind, payload)
        out.pop("status")
        out.pop("raw")
        return out

    @staticmethod
    def map_status(kind: str, gateway_status: str | None) -> str | None:
        return (AP_PAYIN_MAP if kind == "payin" else AP_PAYOUT_MAP).get(str(gateway_status or ""))


# ---------------------------------------------------------------- HelloPay (api.hellopay.money)

HP_PAYIN_MAP = {"1": "PENDING", "100": "SUCCESS", "99": "FAILED", "101": "EXPIRED"}
HP_PAYOUT_MAP = {"1": "PROCESSING", "100": "SUCCESS", "99": "FAILED"}


def hp_encrypt(plaintext: str, aes_key: str) -> str:
    from cryptography.hazmat.primitives import padding
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    padder = padding.PKCS7(128).padder()
    data = padder.update(plaintext.encode("utf-8")) + padder.finalize()
    enc = Cipher(algorithms.AES(aes_key.encode("utf-8")), modes.ECB()).encryptor()
    return base64.b64encode(enc.update(data) + enc.finalize()).decode()


def hp_decrypt(ciphertext: str, aes_key: str) -> str:
    from cryptography.hazmat.primitives import padding
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    dec = Cipher(algorithms.AES(aes_key.encode("utf-8")), modes.ECB()).decryptor()
    data = dec.update(base64.b64decode(ciphertext)) + dec.finalize()
    unpadder = padding.PKCS7(128).unpadder()
    return (unpadder.update(data) + unpadder.finalize()).decode("utf-8")


def hp_sign(params: dict, salt: str) -> str:
    kept = {k: str(v) for k, v in params.items() if k != "sign" and v is not None and str(v) != ""}
    content = "&".join(f"{k}={kept[k]}" for k in sorted(kept))
    return hashlib.md5((content + salt).encode("utf-8")).hexdigest()


class HelloPayGateway(PaymentGateway):
    provider = "hellopay"
    payout_methods = ["BANK"]
    webhook_ack = '{"code":200,"msg":"success"}'

    def _open(self, data) -> dict:
        try:
            out = json.loads(hp_decrypt(data, self.credentials["api_key"])) if data else {}
        except Exception:
            raise GatewayError("Gateway data could not be decrypted (check the AES key)")
        return out if isinstance(out, dict) else {}

    async def _call(self, path: str, payload: dict) -> dict:
        c = self.credentials
        ts = str(int(time.time() * 1000))
        try:
            data = hp_encrypt(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), c["api_key"])
        except ValueError:
            raise GatewayError("The AES key must be exactly 16 characters")
        body = {"merchant_code": c["merchant_no"], "timestamp": ts, "data": data}
        body["sign"] = hp_sign(body, c["sign_salt"])
        try:
            async with httpx.AsyncClient(timeout=25.0, proxy=c.get("proxy_url") or None) as http:
                resp = await http.post(c["base_url"].rstrip("/") + path, json=body)
        except (httpx.TimeoutException, httpx.NetworkError, httpx.ProxyError) as exc:
            raise GatewayError(f"Gateway unreachable: {exc.__class__.__name__}", transient=True)
        try:
            out = resp.json()
            if not isinstance(out, dict):
                raise ValueError
        except ValueError:
            raise GatewayError(f"Gateway returned HTTP {resp.status_code} with a non-JSON body", code=resp.status_code, transient=True)
        code = str(out.get("code"))
        if code != "200":
            raise GatewayError(str(out.get("msg") or out.get("message") or "Gateway error"), code=code, transient=resp.status_code >= 500)
        sign = str(out.get("sign") or "").lower()
        expected = hp_sign({"code": out.get("code"), "msg": out.get("msg"), "data": out.get("data")}, c["sign_salt"])
        if not hmac.compare_digest(expected, sign):
            raise GatewayError("Gateway response signature is invalid (check the sign salt)", transient=True)
        return self._open(out.get("data"))

    async def get_balance(self) -> dict:
        d = await self._call("/gw/mch/balance", {"currency": "INR"})
        return {"balances": [{"currency": d.get("currency") or "INR", "balance": d.get("balance"),
                              "availableBalance": d.get("balance"), "frozenBalance": "0.00"}]}

    async def create_payin(self, order_id, amount, currency, notify_url, return_url, customer=None):
        c = customer or {}
        email, mobile = InPayGateway._contact(c, notify_url)
        d = await self._call("/gw/payment/unifiedOrder", {
            "mchOrderNo": order_id, "phone": mobile, "name": str(c.get("name") or "").strip() or "Customer", "email": email,
            "amount": str(amount), "currency": "INR", "returnUrl": return_url, "notifyUrl": notify_url})
        return {"gateway_order_no": d.get("orderNo"), "gateway_status": "1", "status": "INITIATED",
                "pay_url": d.get("jumpUrl") or None, "payee_upi": d.get("receiveAccount") or None,
                "merchant_fee": d.get("fee"), "raw": d}

    def _result(self, kind: str, d: dict) -> dict:
        status = str(d.get("status") if d.get("status") is not None else "")
        # HelloPay settles on the order amount; payAmount may differ by a few paise and is informational only.
        amount = d.get("amount")
        return {"order_id": d.get("mchOrderNo") or d.get("outTradeNo"), "gateway_order_no": d.get("orderNo"),
                "gateway_status": status, "status": self.map_status(kind, status), "amount": amount,
                "utr": d.get("utr") or None, "failure_reason": d.get("failMsg") or None, "raw": d}

    async def get_transaction_status(self, order_id):
        return self._result("payin", await self._call("/gw/payment/queryOrder", {"mchOrderNo": order_id}))

    async def create_payout(self, payout_id, amount, currency, beneficiary, notify_url):
        email, mobile = InPayGateway._contact(beneficiary, notify_url)
        d = await self._call("/gw/payout/unifiedOrder", {
            "outTradeNo": payout_id, "phone": mobile, "name": str(beneficiary["name"]).strip(), "email": email,
            "ifsc": beneficiary["ifsc"], "amount": str(amount), "accountNum": beneficiary["account_no"],
            "channel": "banks", "currency": "INR", "notifyUrl": notify_url})
        return {"gateway_order_no": d.get("orderNo"), "gateway_status": "1", "status": "INITIATED",
                "merchant_fee": d.get("fees"), "raw": d}

    async def get_payout_status(self, payout_id):
        return self._result("payout", await self._call("/gw/payout/queryOrder", {"outTradeNo": payout_id}))

    def verify_webhook(self, method, path, headers, payload):
        sign = str(payload.get("sign") or "").lower()
        if not sign or not payload.get("data"):
            return False, "missing_signature"
        if str(payload.get("merchant_code")) != self.credentials["merchant_no"]:
            return False, "merchant_mismatch"
        expected = hp_sign({k: payload.get(k) for k in ("merchant_code", "timestamp", "data")}, self.credentials["sign_salt"])
        if not hmac.compare_digest(expected, sign):
            return False, "bad_signature"
        try:
            self._event = self._open(payload["data"])
        except GatewayError:
            return False, "undecryptable_data"
        return True, "ok"

    def webhook_nonce(self, headers, payload):
        return str(payload.get("sign") or "").lower()

    def process_webhook(self, payload):
        d = self._event
        out = self._result("payout" if d.get("outTradeNo") else "payin", d)
        out.pop("status")
        out.pop("raw")
        return out

    @staticmethod
    def map_status(kind: str, gateway_status: str | None) -> str | None:
        return (HP_PAYIN_MAP if kind == "payin" else HP_PAYOUT_MAP).get(str(gateway_status or ""))


# ---------------------------------------------------------------- RWPayPro (/open/nax, DSA-SHA1)

RW_PAYIN_MAP = {"0": "PENDING", "1": "PENDING", "2": "SUCCESS", "3": "FAILED", "4": "FAILED", "5": "CANCELLED"}
RW_PAYOUT_MAP = {"0": "PROCESSING", "1": "PROCESSING", "2": "SUCCESS", "3": "FAILED", "4": "FAILED", "5": "CANCELLED"}


def rw_message(*parts) -> str:
    """Signing content is plain concatenation, exactly as the reference examples do it."""
    return "".join("" if p is None else str(p) for p in parts)


def rw_nonce() -> str:
    return secrets.token_hex(3)  # 6 characters, as required


def rw_private_key(b64: str):
    from cryptography.hazmat.primitives import serialization
    try:
        return serialization.load_der_private_key(base64.b64decode((b64 or "").strip()), None)
    except Exception:
        raise GatewayError("DSA private key is invalid (paste the base64 PKCS8 key you generated for signing)")


def rw_public_key(b64: str):
    from cryptography.hazmat.primitives import serialization
    try:
        return serialization.load_der_public_key(base64.b64decode((b64 or "").strip()))
    except Exception:
        raise GatewayError("DSA public key is invalid (paste the base64 X.509 key RWPayPro issued for callback verification)")


def rw_sign(key, message: str) -> str:
    from cryptography.hazmat.primitives import hashes
    return base64.b64encode(key.sign(message.encode("utf-8"), hashes.SHA1())).decode()


def rw_verify(pub_key, message: str, signature: str) -> bool:
    from cryptography.hazmat.primitives import hashes
    try:
        pub_key.verify(base64.b64decode(signature), message.encode("utf-8"), hashes.SHA1())
        return True
    except Exception:
        return False


def _rw_amount(amount) -> str:
    return f"{gw_dec(amount):.2f}".rstrip("0").rstrip(".") or "0"


def _rw_name(value, fallback: str = "Customer") -> str:
    text = re.sub(r"[^A-Za-z ]", "", str(value or "")).strip()[:20]
    return text if len(text) >= 5 else fallback


def _rw_vpa(d: dict) -> str | None:
    """RWPayPro has no VPA field: it only appears as `pa=` inside the UPI deep link (data.pay_url)."""
    link = str(d.get("pay_url") or "")
    if link.lower().startswith("upi://"):
        return (parse_qs(urlparse(link).query).get("pa") or [None])[0]
    return None


def _rw_phone(value) -> str:
    """RWPayPro answers 'phone number format error' for placeholders/short numbers, so refuse before signing."""
    digits = re.sub(r"\D", "", str(value or ""))
    digits = digits[-10:] if len(digits) > 10 else digits
    if not re.fullmatch(r"[6-9]\d{9}", digits) or digits == "9000000000":
        raise GatewayError("RWPayPro needs a real 10-digit Indian mobile for the payer; add one to the account profile")
    return digits


# Payer identities RWPayPro and CollaPay see instead of our users' details. Only the
# gateway's own checkout form uses them; nothing is ever delivered to them.
_RW_FIRST = ("Aarav", "Vivaan", "Aditya", "Rohan", "Arjun", "Karthik", "Rahul", "Siddharth",
             "Ananya", "Priya", "Ishita", "Neha", "Kavya", "Meera", "Vikram", "Pooja", "Nikhil", "Amit")
_RW_LAST = ("Sharma", "Verma", "Patel", "Reddy", "Nair", "Iyer", "Gupta", "Singh", "Kumar",
            "Mehta", "Joshi", "Das", "Chopra", "Rao", "Bose")
_RW_MAIL = ("gmail.com", "outlook.com", "yahoo.in", "hotmail.com")


def _rw_identity(order_id: str) -> dict:
    """A realistic-looking payer identity derived deterministically from the order id.

    The name, email and mobile always match each other, and the same order id
    always yields the same identity, so RWPayPro's records stay consistent
    across retries while our user's real details are never forwarded.
    """
    n = int.from_bytes(hashlib.sha256(str(order_id).encode("utf-8")).digest(), "big")
    first, last = _RW_FIRST[n % len(_RW_FIRST)], _RW_LAST[(n // 7) % len(_RW_LAST)]
    phone = f"{6 + (n // 17) % 4}{(n // 19) % 10**9:09d}"
    if phone == "9000000000":  # the one number RWPayPro treats as a placeholder
        phone = "9876543210"
    return {
        "name": f"{first} {last}",
        "email": f"{first.lower()}.{last.lower()}{(n // 23) % 90 + 10}@{_RW_MAIL[(n // 13) % len(_RW_MAIL)]}",
        "phone": phone,
    }


class RWPayProGateway(PaymentGateway):
    provider = "rwpaypro"
    payout_methods = ["BANK", "UPI"]
    not_found_codes = ("AO-000105",)
    webhook_ack = "success"

    @property
    def _mid(self):
        mid = self.credentials["merchant_no"]
        return int(mid) if mid.isdigit() else mid

    def _key(self):
        if not hasattr(self, "_dsa"):
            self._dsa = rw_private_key(self.credentials["api_key"])
        return self._dsa

    def _cb_key(self):
        if not hasattr(self, "_cb_pub"):
            self._cb_pub = rw_public_key(self.credentials["callback_pub_key"])
        return self._cb_pub

    async def _call(self, path: str, payload: dict) -> dict:
        try:
            async with httpx.AsyncClient(timeout=25.0, proxy=self.credentials.get("proxy_url") or None) as http:
                resp = await http.post(self.credentials["base_url"].rstrip("/") + path, json=payload)
        except (httpx.TimeoutException, httpx.NetworkError, httpx.ProxyError) as exc:
            raise GatewayError(f"Gateway unreachable: {exc.__class__.__name__}", transient=True)
        try:
            out = resp.json()
        except ValueError:
            raise GatewayError(f"Gateway returned HTTP {resp.status_code} with a non-JSON body", code=resp.status_code, transient=True)
        if not isinstance(out, dict):
            raise GatewayError("Gateway returned an unexpected response", transient=True)
        # the failure code lives in `msg` (e.g. AO-000105) and its explanation in `data`
        if str(out.get("code")) != "200":
            raise self._error(out, resp.status_code)
        return out.get("data") or {}

    @staticmethod
    def _error(out: dict, status_code: int) -> GatewayError:
        """Keep the code in `.code` (not_found_codes match on it) and show the vendor's reason too:
        `msg` is only "SV-000000"; the human-readable cause is the plain string in `data`."""
        msg = str(out.get("msg") or "Gateway error")
        detail = out.get("data")
        message = f"{msg}: {detail}" if isinstance(detail, str) and detail.strip() else msg
        return GatewayError(message, code=msg, data=detail, transient=status_code >= 500)

    def _signed(self, order_id: str, amount: str, action: str, extra: dict) -> dict:
        stamp, nonce = str(int(time.time() * 1000)), rw_nonce()
        body = {"merchant_id": self._mid, "merchant_order_no": order_id, "order_amount": amount,
                "noncestr": nonce, "timestamp": stamp, "action": action, **extra}
        body["sign"] = rw_sign(self._key(), rw_message(self._mid, order_id, amount, nonce, stamp, action))
        return body

    async def get_balance(self) -> dict:
        d = await self._call("/open/nax/merchant/getBalance",
                             {"merchant_id": self._mid, "sign": rw_sign(self._key(), rw_message(self._mid))})
        return {"balances": [{"currency": "INR", "balance": d.get("balance"), "availableBalance": d.get("balance"),
                              "frozenBalance": d.get("pendingSettlementAmount")}]}

    async def create_payin(self, order_id, amount, currency, notify_url, return_url, customer=None):
        # RWPayPro only needs these for its checkout form, so send a derived
        # identity instead of our user's real name, email and mobile.
        ident = _rw_identity(order_id)
        d = await self._call("/open/nax/payin", self._signed(order_id, _rw_amount(amount), "payin", {
            "email": ident["email"], "name": _rw_name(ident["name"]), "phone": _rw_phone(ident["phone"]),
            "deeplink_switch": "1", "notify_url": notify_url}))
        return {"gateway_order_no": d.get("order_no"), "gateway_status": "0", "status": "INITIATED",
                "pay_url": d.get("pay_url_H5") or d.get("pay_url"), "payee_upi": _rw_vpa(d), "raw": d}

    def _result(self, kind: str, d: dict) -> dict:
        status = str(d.get("status") if d.get("status") is not None else "")
        return {"order_id": d.get("merchant_order_no"), "gateway_order_no": d.get("order_no"),
                "gateway_status": status, "status": self.map_status(kind, status),
                "amount": d.get("payment_amount") or d.get("order_amount"),
                "utr": d.get("utr") or None, "payee_upi": _rw_vpa(d), "raw": d}

    async def _query(self, kind: str, order_id: str) -> dict:
        d = await self._call(f"/open/nax/{kind}/findByNo",
                             {"merchant_id": self._mid, "merchant_order_no": order_id,
                              "sign": rw_sign(self._key(), rw_message(self._mid, order_id))})
        return self._result(kind, d)

    async def get_transaction_status(self, order_id):
        return await self._query("payin", order_id)

    async def create_payout(self, payout_id, amount, currency, beneficiary, notify_url):
        # Contact details are derived, like the payin identity. The account
        # number, IFSC/VPA and holder name stay real: that is where the money
        # goes and the bank checks the holder name against the account.
        ident = _rw_identity(payout_id)
        upi = beneficiary.get("method") == "UPI"
        # doc04 marks account/ifsc as bank-only fields ("required when type=BANK")
        # and its BANK example sends "vpa": "". The UPI payout that was refused
        # ("SV-000000: Policy configuration exception") sent account and ifsc as
        # empty strings, so leave the other type's fields out of the body.
        dest = {"type": "UPI", "vpa": beneficiary["account_no"]} if upi else {
            "type": "BANK", "vpa": "", "account": beneficiary["account_no"], "ifsc": beneficiary["ifsc"]}
        d = await self._call("/open/nax/payout", self._signed(payout_id, _rw_amount(amount), "payout", {
            **dest,
            "name": _rw_name(beneficiary.get("name"), "Beneficiary"), "email": ident["email"], "phone": ident["phone"],
            "notify_url": notify_url}))
        return {"gateway_order_no": d.get("order_no"), "gateway_status": str(d.get("status") or "1"),
                "status": "INITIATED", "raw": d}

    async def get_payout_status(self, payout_id):
        return await self._query("payout", payout_id)

    def verify_webhook(self, method, path, headers, payload):
        sign, order = payload.get("sign"), payload.get("merchant_order_no")
        if not isinstance(sign, str) or not sign or not isinstance(order, str):
            return False, "missing_signature"
        content = rw_message(order, payload.get("order_no") or "", payload.get("order_amount") or "",
                             payload.get("noncestr") or "", payload.get("timestamp") or "")
        try:
            ok = rw_verify(self._cb_key(), content, sign)
        except GatewayError:
            return False, "bad_callback_public_key"
        return (True, "ok") if ok else (False, "bad_signature")

    def webhook_nonce(self, headers, payload):
        return f"{payload.get('merchant_order_no')}:{payload.get('status')}:{payload.get('noncestr')}"

    def process_webhook(self, payload):
        return {"order_id": payload.get("merchant_order_no"), "gateway_order_no": payload.get("order_no"),
                "gateway_status": str(payload.get("status")), "amount": payload.get("order_amount"),
                "utr": payload.get("utr") or None, "failure_reason": payload.get("message") or None}

    @staticmethod
    def map_status(kind: str, gateway_status: str | None) -> str | None:
        return (RW_PAYIN_MAP if kind == "payin" else RW_PAYOUT_MAP).get(str(gateway_status or ""))


# ---------------------------------------------------------------- ArunPay (/api/india, MD5, amounts in paise)

AR_PAYIN_MAP = {"1": "PENDING", "2": "SUCCESS", "3": "FAILED"}


def ar_sign(params: dict, key: str) -> str:
    """sign = upper(MD5(stringA + "&key=" + secret)); stringA = ASCII-sorted k=v joined by &."""
    kept = {k: str(v) for k, v in params.items() if k != "sign" and v is not None and str(v) != ""}
    string_a = "&".join(f"{k}={kept[k]}" for k in sorted(kept))
    return hashlib.md5((string_a + "&key=" + key).encode("utf-8")).hexdigest().upper()


def _ar_cents(amount) -> int:
    return int((gw_dec(amount) * 100).to_integral_value())


def _ar_rupees(cents) -> str:
    return f"{gw_dec(cents) / 100:.2f}"


class ArunPayGateway(PaymentGateway):
    provider = "arunpay"
    payout_methods = []  # payout docs not provided yet
    webhook_ack = "success"

    def _sig(self, body: dict) -> str:
        return ar_sign(body, self.credentials["api_key"])

    async def _call(self, path: str, payload: dict) -> dict:
        body = {"mchNo": self.credentials["merchant_no"], **payload}
        body["sign"] = self._sig(body)
        try:
            async with httpx.AsyncClient(timeout=25.0, proxy=self.credentials.get("proxy_url") or None) as http:
                resp = await http.post(self.credentials["base_url"].rstrip("/") + path, json=body)
        except (httpx.TimeoutException, httpx.NetworkError, httpx.ProxyError) as exc:
            raise GatewayError(f"Gateway unreachable: {exc.__class__.__name__}", transient=True)
        try:
            out = resp.json()
        except ValueError:
            raise GatewayError(f"Gateway returned HTTP {resp.status_code} with a non-JSON body", code=resp.status_code, transient=resp.status_code >= 500)
        if not isinstance(out, dict):
            raise GatewayError("Gateway returned an unexpected response", transient=True)
        if str(out.get("code")) != "0":
            raise GatewayError(str(out.get("msg") or "Gateway error"), code=out.get("code"), transient=resp.status_code >= 500)
        data = out.get("data") or {}
        if out.get("sign") and not any(isinstance(v, (dict, list)) for v in data.values()):
            # nested objects (channelExtInfo) have no documented canonical form, so only flat data can be re-signed
            expected = self._sig(data)
            if not hmac.compare_digest(expected, str(out["sign"]).upper()):
                raise GatewayError("Gateway response signature is invalid (check the merchant key)", transient=True)
        return data

    @property
    def _channel(self) -> str:
        return self.credentials["channel_no"]

    def _result(self, d: dict) -> dict:
        status = str(d.get("orderState") if d.get("orderState") is not None else "")
        # compare against orderAmount (what we submitted); payAmount is what the payer actually paid
        return {"order_id": d.get("mchOrderNo"), "gateway_order_no": d.get("orderNo"), "gateway_status": status,
                "status": self.map_status("payin", status), "amount": _ar_rupees(d.get("orderAmount") or d.get("payAmount")),
                "utr": d.get("utr") or None, "raw": d}

    async def get_balance(self) -> dict:
        # the Balance page was not supplied; a signed query of a reference that cannot exist proves
        # network reach + signature acceptance, which is what the Test connection button checks
        try:
            await self._call("/api/india/order/query", {"mchOrderNo": "CREDENTIALCHECK"})
        except GatewayError as exc:
            text = f"{exc.code or ''} {exc.message}".lower()
            if exc.transient or any(w in text for w in ("sign", "签名", "mch")):
                raise
        return {"balances": [], "note": "Credentials accepted by the gateway (balance endpoint not documented)"}

    async def create_payin(self, order_id, amount, currency, notify_url, return_url, customer=None):
        d = await self._call("/api/india/order/payIn", {
            "channelNo": self._channel, "mchOrderNo": order_id, "orderAmount": _ar_cents(amount),
            "notifyUrl": notify_url, "reqTime": str(int(time.time() * 1000))})
        return {"gateway_order_no": d.get("orderNo"), "gateway_status": str(d.get("orderState") or "1"), "status": "INITIATED",
                "pay_url": d.get("payLink") or None, "payee_upi": (d.get("channelExtInfo") or {}).get("payeeAddress"), "raw": d}

    async def get_transaction_status(self, order_id):
        return self._result(await self._call("/api/india/order/query", {"mchOrderNo": order_id}))

    async def create_payout(self, payout_id, amount, currency, beneficiary, notify_url):
        raise GatewayError("Payouts are not supported by this gateway yet")

    async def get_payout_status(self, payout_id):
        raise GatewayError("Payouts are not supported by this gateway yet")

    def verify_webhook(self, method, path, headers, payload):
        sign = payload.get("sign")
        if not isinstance(sign, str) or not sign:
            return False, "missing_signature"
        if payload.get("mchNo") != self.credentials["merchant_no"]:
            return False, "merchant_mismatch"
        # the callback carries no timestamp; freshness is bounded by the nonce de-duplication in the handler
        return (True, "ok") if hmac.compare_digest(self._sig(payload), sign.upper()) else (False, "bad_signature")

    def webhook_nonce(self, headers, payload):
        return f"{payload.get('mchOrderNo')}:{payload.get('orderState')}:{payload.get('utr')}"

    def process_webhook(self, payload):
        # the callback's `msg` carries the failure reason on state 3 ("success" on state 2)
        out = self._result(payload)
        out["failure_reason"] = payload.get("msg") or None
        return out

    @staticmethod
    def map_status(kind: str, gateway_status: str | None) -> str | None:
        return AR_PAYIN_MAP.get(str(gateway_status or ""))


# ---------------------------------------------------------------- YLpay (ylpayys.com /v1.0/api/order, MD5, amounts in paise)

# payin: 0 paying, 1 success, 2 failed, 3 timed out (may still become success later), 10 created, 11 create failed
YLYS_PAYIN_MAP = {"0": "PENDING", "1": "SUCCESS", "2": "FAILED", "3": "EXPIRED", "10": "PENDING", "11": "FAILED"}
# payout: 0 processing, 1 success, 5/7 rejected ("驳回中"/"已驳回", both count as failed), 9 reversed, 10 created, 11 create failed
YLYS_PAYOUT_MAP = {"0": "PROCESSING", "1": "SUCCESS", "3": "FAILED", "5": "FAILED", "7": "FAILED", "9": "REVERSED",
                   "10": "PROCESSING", "11": "FAILED"}
YLYS_DEFAULT_PAYOUT_CHANNEL = "3020"


def ylpayys_sign(params: dict, key: str) -> str:
    """upper(MD5("a=1&b=2&...&secretKey=" + KEY.upper())); ASCII-sorted k=v, empty/"null" values and sign skipped."""
    kept = {k: str(v) for k, v in params.items()
            if k != "sign" and v is not None and str(v) not in ("", "null")}
    raw = "&".join(f"{k}={kept[k]}" for k in sorted(kept)) + "&secretKey=" + key.upper()
    return hashlib.md5(raw.encode("utf-8")).hexdigest().upper()


class YLPayYSGateway(PaymentGateway):
    provider = "ylpayys"
    payout_methods = ["BANK", "UPI"]
    webhook_ack = "SUCCESS"  # vendor accepts SUCCESS / OK / RIGHT; anything else is retried

    def _sig(self, params: dict) -> str:
        return ylpayys_sign(params, self.credentials["api_key"])

    @property
    def _payin_channel(self) -> str:
        return str(self.credentials["channel_no"])

    @property
    def _payout_channel(self) -> str:
        return str(self.credentials.get("channel_no_payout") or YLYS_DEFAULT_PAYOUT_CHANNEL)

    async def _post(self, path: str, payload: dict) -> tuple[dict, int]:
        body = {"mchId": self.credentials["merchant_no"], **payload}
        body["sign"] = self._sig(body)
        try:
            async with httpx.AsyncClient(timeout=25.0, proxy=self.credentials.get("proxy_url") or None) as http:
                resp = await http.post(self.credentials["base_url"].rstrip("/") + path, json=body)
        except (httpx.TimeoutException, httpx.NetworkError, httpx.ProxyError) as exc:
            raise GatewayError(f"Gateway unreachable: {exc.__class__.__name__}", transient=True)
        try:
            out = resp.json()
        except ValueError:
            raise GatewayError(f"Gateway returned HTTP {resp.status_code} with a non-JSON body", code=resp.status_code, transient=resp.status_code >= 500)
        if not isinstance(out, dict):
            raise GatewayError("Gateway returned an unexpected response", transient=True)
        return out, resp.status_code

    async def _call(self, path: str, payload: dict) -> dict:
        out, http_status = await self._post(path, payload)
        code = out.get("retCode")
        if str(code) != "SUCCESS":
            # retCode FAIL is a definite refusal (e.g. merchant balance too low); a missing retCode on a 5xx is retryable
            raise GatewayError(str(out.get("retMsg") or out.get("msg") or "Gateway rejected the request"),
                               code=code if code is not None else out.get("code"), transient=code is None and http_status >= 500)
        return out

    async def get_balance(self) -> dict:
        out, _ = await self._post("/v1.0/api/order/queryMerchantBalance", {})
        if str(out.get("code")) != "200":
            raise GatewayError(str(out.get("msg") or "Gateway error"), code=out.get("code"))
        fen = out.get("data")
        if isinstance(fen, dict):
            fen = fen.get("balance", fen.get("amount"))
        if isinstance(fen, bool) or not isinstance(fen, (int, float, str)):
            raise GatewayError("Gateway returned an unexpected balance", transient=True)
        try:
            balance = _ar_rupees(fen)
        except Exception:
            raise GatewayError("Gateway returned an unexpected balance", transient=True)
        return {"balances": [{"currency": "INR", "balance": balance, "availableBalance": balance, "frozenBalance": "0.00"}]}

    @staticmethod
    def _pay_url(out: dict) -> str | None:
        if out.get("payUrl"):
            return out["payUrl"]
        params = out.get("payParams")
        if isinstance(params, str):
            try:
                params = json.loads(params)
            except ValueError:
                params = None
        if isinstance(params, dict):
            link = params.get("link") or params.get("payUrl")
            # a upi:// intent is not a web page: Telegram/React can only open http(s), and the VPA
            # from it is reported separately as payee_upi
            return link if isinstance(link, str) and link.lower().startswith(("http://", "https://")) else None
        return None

    @staticmethod
    def _as_dict(value) -> dict:
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except ValueError:
                return {}
        return value if isinstance(value, dict) else {}

    @classmethod
    def _upi_vpa(cls, value) -> str | None:
        """A VPA, either bare ("name@bank") or as `pa=` inside a `upi://pay?...` intent (cardInfo.link)."""
        if isinstance(value, dict):
            for key in ("link", "upi", "vpa", "upiId", "payeeAddress", "receiveAccount", "payUrl"):
                found = cls._upi_vpa(value.get(key))
                if found:
                    return found
            return None
        if not isinstance(value, str):
            return None
        v = value.strip()
        if v.lower().startswith("upi://"):
            return (parse_qs(urlparse(v).query).get("pa") or [None])[0] or None
        return v if "@" in v and " " not in v and "://" not in v and len(v) <= 100 else None

    @classmethod
    def _payee_upi(cls, out: dict) -> str | None:
        """YLpay has no top-level VPA field: the collection UPI only comes back in `cardInfo`
        (requestCardInfo=TRUE) as the payer's UPI intent, or under a plain VPA field on some channels.
        """
        for key in ("cardInfo", "CardInfo", "payParams"):
            found = cls._upi_vpa(cls._as_dict(out.get(key)))
            if found:
                return found
        for key in ("vpa", "upi", "upiId", "payeeUpi", "payee_upi", "receiveAccount"):
            found = cls._upi_vpa(out.get(key))
            if found:
                return found
        return None

    async def create_payin(self, order_id, amount, currency, notify_url, return_url, customer=None):
        payload = {"productId": self._payin_channel, "mchOrderNo": order_id, "amount": _ar_cents(amount),
                   "clientIp": "0.0.0.0", "notifyUrl": notify_url,
                   # string, not boolean: the vendor signs the value as received, and a JSON boolean
                   # would be signed here as "True" but at the vendor as "true"
                   "requestCardInfo": "TRUE"}
        if return_url:
            payload["returnUrl"] = return_url
        try:
            out = await self._call("/v1.0/api/order/create", payload)
        except GatewayError as exc:
            # a non-transient error (retCode != SUCCESS) is a definite refusal: no order exists at the
            # vendor, so one retry without the optional card-info flag is safe and keeps pay-ins working
            # on accounts that reject the flag with any error code. A transient error is unknown outcome.
            if exc.transient:
                raise
            payload.pop("requestCardInfo", None)
            out = await self._call("/v1.0/api/order/create", payload)
        return {"gateway_order_no": out.get("payOrderId"), "gateway_status": "10", "status": "INITIATED",
                "pay_url": self._pay_url(out), "payee_upi": self._payee_upi(out), "raw": out}

    async def create_payout(self, payout_id, amount, currency, beneficiary, notify_url):
        is_upi = beneficiary.get("method") == "UPI"
        payload = {"productId": self._payout_channel, "mchOrderNo": payout_id, "amount": _ar_cents(amount),
                   "clientIp": "0.0.0.0", "notifyUrl": notify_url,
                   "userName": beneficiary.get("name") or "",
                   "cardNumber": beneficiary.get("account_no") or "",
                   "accountType": "upi" if is_upi else "bank"}
        if not is_upi:  # bank-only fields; for a UPI payout a blank ifscCode is refused ("ifscCode cannot be null.")
            payload["ifscCode"] = beneficiary.get("ifsc") or ""
            payload["bankName"] = beneficiary.get("bank_name") or ""
        out = await self._call("/v1.0/api/order/create", payload)
        return {"gateway_order_no": out.get("payOrderId"), "gateway_status": "10", "raw": out}

    def _result(self, kind: str, out: dict) -> dict:
        raw_status = out.get("status")
        status = "" if raw_status is None else str(raw_status)
        amount_fen, income_fen = out.get("amount"), out.get("income")
        fee = None
        if amount_fen is not None and income_fen is not None:
            try:
                if gw_dec(amount_fen) >= gw_dec(income_fen):
                    fee = _ar_rupees(gw_dec(amount_fen) - gw_dec(income_fen))
            except Exception:
                fee = None
        # `amount` is the order amount we submitted; realAmount/paidAmount/income are float-adjusted payer figures
        return {"order_id": out.get("mchOrderNo"), "gateway_order_no": out.get("payOrderId"), "gateway_status": status,
                "status": self.map_status(kind, status),
                "amount": _ar_rupees(amount_fen) if amount_fen is not None else None,
                "utr": out.get("utr") or None, "merchant_fee": fee,
                # query/callback payloads carry no UPI today, but a vendor extension field is copied
                # onto existing orders by apply_gateway_result when one is present
                "payee_upi": self._payee_upi(out), "raw": out}

    async def _query(self, kind: str, order_id: str) -> dict:
        out = await self._call("/v1.0/api/order/query", {"mchOrderNo": order_id})
        if out.get("mchOrderNo") and str(out.get("mchOrderNo")) != order_id:
            raise GatewayError("Gateway returned a different order", transient=True)
        return self._result(kind, out)

    async def get_transaction_status(self, order_id):
        return await self._query("payin", order_id)

    async def get_payout_status(self, payout_id):
        return await self._query("payout", payout_id)

    def verify_webhook(self, method, path, headers, payload):
        sign = payload.get("sign")
        if not isinstance(sign, str) or not sign:
            return False, "missing_signature"
        if str(payload.get("mchId")) != self.credentials["merchant_no"]:
            return False, "merchant_mismatch"
        # callbacks arrive as GET query parameters: every field (including vendor extension fields) is signed
        return (True, "ok") if hmac.compare_digest(self._sig(payload), sign.upper()) else (False, "bad_signature")

    def webhook_nonce(self, headers, payload):
        return f"{payload.get('mchOrderNo')}:{payload.get('status')}:{payload.get('payOrderId')}:{payload.get('paySuccessTime')}"

    def process_webhook(self, payload):
        out = self._result("payin", payload)
        out["currency"] = "INR"
        out["failure_reason"] = payload.get("rejectReason") or None
        return out

    @staticmethod
    def map_status(kind: str, gateway_status: str | None) -> str | None:
        return (YLYS_PAYIN_MAP if kind == "payin" else YLYS_PAYOUT_MAP).get(str(gateway_status or ""))


def gw_dec(value):
    from decimal import Decimal
    return Decimal(str(value or "0"))


# ---------------------------------------------------------------- xfnnn (openapi.xfnnn.com, HMAC-SHA256 base64, amounts in paise)

# payin: Paying, Success (the query doc lists no failure status; the create error carries the reason)
XFNNN_PAYIN_MAP = {"PAYING": "PENDING", "SUCCESS": "SUCCESS", "FAILED": "FAILED", "FAILURE": "FAILED",
                   "CLOSED": "CANCELLED", "EXPIRED": "EXPIRED"}
# payout: Paying, Success, Failed, Revoke (the callback also spells the failure "Failure")
XFNNN_PAYOUT_MAP = {"PAYING": "PROCESSING", "SUCCESS": "SUCCESS", "FAILED": "FAILED", "FAILURE": "FAILED",
                    "REVOKE": "REVERSED", "REVERSED": "REVERSED"}


def xfnnn_sign(params: dict, key: str) -> str:
    """Base64(HMAC-SHA256(ASCII-sorted k=v joined by &, merchant key)); sign, null and empty-string values skipped."""
    kept = {k: str(v) for k, v in params.items() if k != "sign" and v is not None and str(v) != ""}
    string_a = "&".join(f"{k}={kept[k]}" for k in sorted(kept))
    return base64.b64encode(hmac.new(key.encode("utf-8"), string_a.encode("utf-8"), hashlib.sha256).digest()).decode()


class XfnnnGateway(PaymentGateway):
    """xfnnn (merchant.xfnnn.com) open API.

    Every request is a JSON POST to {base_url}/api/v1/openapi/... signed with Base64(HMAC-SHA256).
    Amounts are integers in paise. Callbacks are POST JSON and must be answered with "success".
    Payouts are BANK only: the vendor's payout/create requires ifsc, name and account (no UPI ID field).
    """
    provider = "xfnnn"
    payout_methods = ["BANK"]
    webhook_ack = "success"  # vendor retries up to 3 times unless the body is exactly "success"
    # no not_found code is documented: 400 is used for every error (bad sign, bad request, missing
    # order), so treating it as "not found" would fail live orders whenever the key was misconfigured
    not_found_codes = ()

    def _sig(self, params: dict) -> str:
        return xfnnn_sign(params, self.credentials["api_key"])

    @staticmethod
    def _ts() -> int:
        return int(time.time() * 1000)

    def _http(self):
        """The HTTP client factory — a seam for tests (httpx.AsyncClient by default)."""
        return httpx.AsyncClient(timeout=25.0, proxy=self.credentials.get("proxy_url") or None)

    async def _call(self, path: str, payload: dict) -> dict:
        body = {"merchantId": self.credentials["merchant_no"], **payload, "timestamp": self._ts()}
        body["sign"] = self._sig(body)
        try:
            async with self._http() as http:
                resp = await http.post(self.credentials["base_url"].rstrip("/") + path, json=body,
                                       headers={"Content-Type": "application/json; charset=UTF-8"})
        except (httpx.TimeoutException, httpx.NetworkError, httpx.ProxyError) as exc:
            raise GatewayError(f"Gateway unreachable: {exc.__class__.__name__}", transient=True)
        try:
            out = resp.json()
        except ValueError:
            raise GatewayError(f"Gateway returned HTTP {resp.status_code} with a non-JSON body",
                               code=resp.status_code, transient=resp.status_code >= 500)
        if not isinstance(out, dict):
            raise GatewayError("Gateway returned an unexpected response", transient=True)
        code = out.get("code")
        if str(code) != "200":
            # code 400 covers both a definite refusal (bad request, bad sign) and a missing order;
            # a missing code on a 5xx is retryable
            raise GatewayError(str(out.get("msg") or "Gateway error"), code=code,
                               transient=code is None and resp.status_code >= 500)
        data = out.get("data")
        return data if isinstance(data, dict) else {}

    @staticmethod
    def _vpa(value) -> str | None:
        """A VPA, either bare ("name@bank") or as `pa=` inside a `upi://pay?...` intent."""
        if not isinstance(value, str):
            return None
        v = value.strip()
        if v.lower().startswith("upi://"):
            return (parse_qs(urlparse(v).query).get("pa") or [None])[0] or None
        return v if "@" in v and " " not in v and "://" not in v and len(v) <= 100 else None

    def _result(self, kind: str, d: dict) -> dict:
        raw_status = d.get("status")
        status = "" if raw_status is None else str(raw_status)
        amount_cents = d.get("amount")
        # amount is the ordered figure and realAmount is what the payer actually paid (the doc's
        # upiLink shows am=99.98 for a 100 order). apply_gateway_result compares our amount against
        # result["amount"], so the ordered figure is reported: a paid figure would flag every
        # rounded payment as a mismatch and freeze it. No merchant-fee field is documented.
        return {"order_id": d.get("outOrderNo"), "gateway_order_no": d.get("outOrderNo"),
                "gateway_status": status, "status": self.map_status(kind, status),
                "amount": _ar_rupees(amount_cents) if amount_cents is not None else None,
                "utr": str(d["utr"]) if d.get("utr") not in (None, "") else None,
                "payee_upi": self._vpa(d.get("upi")) or self._vpa(d.get("upiLink")), "raw": d}

    async def get_balance(self) -> dict:
        d = await self._call("/api/v1/openapi/balance", {})
        cents = d.get("availBalance", d.get("balance"))
        if isinstance(cents, bool) or not isinstance(cents, (int, float, str)):
            raise GatewayError("Gateway returned an unexpected balance", transient=True)
        try:
            available = gw_dec(_ar_rupees(cents))
            total = gw_dec(_ar_rupees(d.get("balance", cents)))
        except Exception:
            raise GatewayError("Gateway returned an unexpected balance", transient=True)
        frozen = total - available
        return {"balances": [{"currency": "INR", "balance": f"{total:.2f}", "availableBalance": f"{available:.2f}",
                              "frozenBalance": f"{frozen if frozen > 0 else gw_dec(0):.2f}"}]}

    async def create_payin(self, order_id, amount, currency, notify_url, return_url, customer=None):
        payload = {"outOrderNo": order_id, "amount": _ar_cents(amount)}
        if notify_url:
            payload["notifyUrl"] = notify_url
        if return_url:
            payload["returnUrl"] = return_url
        d = await self._call("/api/v1/openapi/payin/create", payload)
        pay_url = d.get("payUrl") if isinstance(d.get("payUrl"), str) else None
        return {"gateway_order_no": d.get("outOrderNo") or order_id, "gateway_status": "PAYING",
                "status": "INITIATED", "pay_url": pay_url,
                "payee_upi": self._vpa(d.get("upi")) or self._vpa(d.get("upiLink")), "raw": d}

    async def get_transaction_status(self, order_id):
        d = await self._call("/api/v1/openapi/payin/query", {"outOrderNo": order_id})
        if d.get("outOrderNo") and str(d["outOrderNo"]) != order_id:
            raise GatewayError("Gateway returned a different order", transient=True)
        return self._result("payin", d)

    async def create_payout(self, payout_id, amount, currency, beneficiary, notify_url):
        if beneficiary.get("method") == "UPI":
            raise GatewayError("xfnnn supports BANK payouts only (no UPI ID field in the payout API)")
        payload = {"outOrderNo": payout_id, "ifsc": (beneficiary.get("ifsc") or "").strip().upper(),
                   "name": beneficiary.get("name") or "", "account": beneficiary.get("account_no") or "",
                   "amount": _ar_cents(amount)}
        if notify_url:
            payload["notifyUrl"] = notify_url
        d = await self._call("/api/v1/openapi/payout/create", payload)
        return {"gateway_order_no": d.get("outOrderNo") or payout_id, "gateway_status": "PAYING", "raw": d}

    async def get_payout_status(self, payout_id):
        d = await self._call("/api/v1/openapi/payout/query", {"outOrderNo": payout_id})
        if d.get("outOrderNo") and str(d["outOrderNo"]) != payout_id:
            raise GatewayError("Gateway returned a different order", transient=True)
        return self._result("payout", d)

    def verify_webhook(self, method, path, headers, payload):
        sign = payload.get("sign")
        if not isinstance(sign, str) or not sign:
            return False, "missing_signature"
        if str(payload.get("merchantId")) != str(self.credentials["merchant_no"]):
            return False, "merchant_mismatch"
        return (True, "ok") if hmac.compare_digest(self._sig(payload), sign) else (False, "bad_signature")

    def webhook_nonce(self, headers, payload):
        # identity of the order state, NOT the status label: the vendor spells a failed payout both
        # "Failed" (query) and "Failure" (callback), so a retried callback with a different spelling
        # must still dedupe. utr is set on success; until then the outOrderNo+status pair stands.
        return f"{payload.get('outOrderNo')}:{payload.get('utr') or payload.get('status')}"

    def process_webhook(self, payload):
        # the callback carries no kind; _handle_webhook infers it from the order id prefix (PI/PO),
        # so the raw status is mapped once the kind is known. We still confirm by a signed query
        # so a replayed or spoofed callback cannot flip a transaction by itself.
        out = self._result("payin", payload)  # placeholder; overwritten by map_status in _handle_webhook
        out["confirm_by_query"] = True
        return out

    @staticmethod
    def map_status(kind: str, gateway_status: str | None) -> str | None:
        table = XFNNN_PAYIN_MAP if kind == "payin" else XFNNN_PAYOUT_MAP
        return table.get(str(gateway_status or "").strip().upper())


# ---------------------------------------------------------------- CollaPay (api.collapay.cc, MD5 sign, amounts in rupees)

CP_PAYIN_MAP = {"1": "SUCCESS", "-1": "PENDING", "2": "FAILED"}
CP_PAYOUT_MAP = {"1": "SUCCESS", "-1": "PROCESSING", "2": "FAILED"}
CP_ERRORS = {"1004": "Server IP is not on the CollaPay whitelist",
             "2001": "CollaPay balance is insufficient",
             "2002": "Amount is outside the pay-in limit set for this merchant",
             "2003": "This CollaPay merchant has no pay-in authority (or no channel is open)",
             "3001": "This order number already exists at CollaPay",
             "3003": "Amount is outside the payout limit set for this merchant",
             "3005": "This CollaPay merchant has no payout authority",
             "3006": "The CollaPay payout channel is closed",
             "10400": "Order not found"}


def collapay_sign(params: dict, key: str) -> str:
    """32-char lowercase MD5 of the ASCII-sorted `k=v` pairs joined by `&`, plus `&key=<apiSecret>`.

    `sign` itself, null/empty values and objects/arrays are skipped; values are used as the raw
    strings they were sent/received as (amounts and times are never re-formatted).
    """
    kept = {k: str(v) for k, v in params.items()
            if k != "sign" and v is not None and not isinstance(v, (dict, list)) and str(v) != ""}
    raw = "&".join(f"{k}={kept[k]}" for k in sorted(kept)) + "&key=" + key
    return hashlib.md5(raw.encode("utf-8")).hexdigest().lower()


class CollaPayGateway(PaymentGateway):
    """CollaPay (api.collapay.cc) merchant API.

    Every request is a JSON POST to {base_url}/api/... carrying app_id (the merchant apiKey) and
    sign = collapay_sign over the request fields. Amounts are rupee strings ("100" / "100.00");
    payouts must be whole rupees. Callbacks are POST application/x-www-form-urlencoded signed with
    the same rule and must be answered with the plain text "success". Pay-in orders return only a
    hosted checkout link (no trade_no); the platform order number is learnt from the first query or
    callback. Payout responses are signed in data.sign and are checked before being trusted.
    """
    provider = "collapay"
    payout_methods = ["BANK", "UPI"]
    webhook_ack = "success"  # the platform retries unless the body is exactly lowercase "success"
    # only the payout query has its own not-found code; the pay-in query answers 400 "订单不存在"
    # with the same code it uses for a bad signature, so 400 must never mean "not found"
    not_found_codes = ("10400",)

    def _sig(self, params: dict) -> str:
        return collapay_sign(params, self.credentials["api_key"])

    def _http(self):
        """The HTTP client factory — a seam for tests (httpx.AsyncClient by default)."""
        return httpx.AsyncClient(timeout=25.0, proxy=self.credentials.get("proxy_url") or None)

    async def _call(self, path: str, payload: dict) -> dict:
        body = {"app_id": self.credentials["merchant_no"], **payload}
        body["sign"] = self._sig(body)
        try:
            async with self._http() as http:
                resp = await http.post(self.credentials["base_url"].rstrip("/") + path, json=body,
                                       headers={"Content-Type": "application/json; charset=UTF-8"})
        except (httpx.TimeoutException, httpx.NetworkError, httpx.ProxyError) as exc:
            raise GatewayError(f"Gateway unreachable: {exc.__class__.__name__}", transient=True)
        try:
            out = resp.json()
        except ValueError:
            raise GatewayError(f"Gateway returned HTTP {resp.status_code} with a non-JSON body",
                               code=resp.status_code, transient=resp.status_code >= 500)
        if not isinstance(out, dict):
            raise GatewayError("Gateway returned an unexpected response", transient=True)
        code = str(out.get("code")) if out.get("code") is not None else None
        if code != "200":
            msg = str(out.get("message") or "Gateway error")
            if code == "400" and "签名" in msg:
                msg = "CollaPay rejected the signature: check the Merchant ID (app_id) and the Merchant secret"
            elif code in CP_ERRORS:
                msg = CP_ERRORS[code]
            # 500 = system exception and 3001 = duplicate order number: the outcome is unknown, so
            # the caller keeps the transaction open and verifies it by query instead of failing it
            raise GatewayError(msg, code=code, transient=code in ("500", "3001") or (code is None and resp.status_code >= 500))
        data = out.get("data")
        return data if isinstance(data, dict) else {}

    @staticmethod
    def _payout_utr(status: str, message) -> tuple[str | None, str | None]:
        """Payouts report the UTR in `message` on success and the failure reason otherwise ("-" = none)."""
        text = str(message).strip() if message not in (None, "") else ""
        if status == "1":
            return (text if re.fullmatch(r"\d{12}", text) else None), None
        return None, (text if text and text != "-" else None)

    def _result(self, kind: str, d: dict) -> dict:
        status = "" if d.get("trade_status") is None else str(d.get("trade_status"))
        utr = str(d["utr"]) if d.get("utr") not in (None, "") else None
        reason = None
        if kind == "payout":
            utr, reason = self._payout_utr(status, d.get("message"))
        out = {"order_id": d.get("out_trade_no"), "gateway_order_no": d.get("trade_no"),
               "gateway_status": status, "status": self.map_status(kind, status),
               # the ordered figure (not real_amount): apply_gateway_result compares it with ours
               "amount": d.get("amount"), "utr": utr, "raw": d}
        if reason:
            out["failure_reason"] = reason
        return out

    async def get_balance(self) -> dict:
        d = await self._call("/api/account", {})
        vals = []
        for k in ("account", "frozen_account", "total_account"):
            v = d.get(k)
            if isinstance(v, bool) or not isinstance(v, (int, float, str)):
                raise GatewayError("Gateway returned an unexpected balance", transient=True)
            try:
                vals.append(gw_dec(v))
            except Exception:
                raise GatewayError("Gateway returned an unexpected balance", transient=True)
        account, frozen, total = vals
        return {"balances": [{"currency": "INR", "balance": f"{total:.2f}", "availableBalance": f"{account:.2f}",
                              "frozenBalance": f"{frozen:.2f}"}]}

    async def create_payin(self, order_id, amount, currency, notify_url, return_url, customer=None):
        # CollaPay insists on a payer name, mobile, email and IP, but there is no reason to hand our
        # users' real details to the gateway: a per-order identity and a placeholder IP are sent.
        who = _rw_identity(order_id)
        d = await self._call("/api/order", {"out_trade_no": order_id, "notify_url": notify_url,
                                            "amount": _rw_amount(amount), "ip": "0.0.0.0", "phone": who["phone"],
                                            "name": who["name"], "email": who["email"]})
        link = d.get("url")
        return {"gateway_order_no": d.get("trade_no") or None, "gateway_status": "-1", "status": "INITIATED",
                "pay_url": link if isinstance(link, str) and link.startswith(("http://", "https://")) else None,
                "payee_upi": XfnnnGateway._vpa(d.get("upiLink")), "raw": d}

    async def get_transaction_status(self, order_id):
        d = await self._call("/api/order/status", {"out_trade_no": order_id})
        if d.get("out_trade_no") and str(d["out_trade_no"]) != order_id:
            raise GatewayError("Gateway returned a different order", transient=True)
        return self._result("payin", d)

    async def create_payout(self, payout_id, amount, currency, beneficiary, notify_url):
        if gw_dec(amount) != gw_dec(amount).to_integral_value():
            raise GatewayError("CollaPay payouts must be a whole-rupee amount (no paise)")
        payload = {"out_trade_no": payout_id, "amount": _rw_amount(amount), "desc": f"Payout {payout_id}"[:200],
                   "accountName": str(beneficiary.get("name") or "").strip(),
                   "accountNumber": beneficiary.get("account_no") or "",
                   "bankName": (beneficiary.get("bank_name") or "").strip() or "UPI"}
        if beneficiary.get("method") == "UPI":
            # bankName is still required; the @ in accountNumber is what selects the UPI channel
            payload["bankName"] = "UPI"
        else:
            payload["ifsc"] = (beneficiary.get("ifsc") or "").strip().upper()
        if beneficiary.get("mobile"):
            payload["phone"] = beneficiary["mobile"]
        if notify_url:
            payload["notify_url"] = notify_url
        d = await self._call("/api/payment", payload)
        if not isinstance(d.get("sign"), str) or not hmac.compare_digest(self._sig(d), d["sign"].strip().lower()):
            raise GatewayError("CollaPay payout response failed signature verification (check the Merchant secret)",
                               transient=True)
        return {"gateway_order_no": d.get("trade_no") or payout_id,
                "gateway_status": str(d.get("trade_status")), "raw": d}

    async def get_payout_status(self, payout_id):
        d = await self._call("/api/payment/status", {"out_trade_no": payout_id})
        if d.get("out_trade_no") and str(d["out_trade_no"]) != payout_id:
            raise GatewayError("Gateway returned a different order", transient=True)
        return self._result("payout", d)

    def verify_webhook(self, method, path, headers, payload):
        sign = payload.get("sign")
        if not isinstance(sign, str) or not sign.strip():
            return False, "missing_signature"
        if str(payload.get("app_id")) != str(self.credentials["merchant_no"]):
            return False, "merchant_mismatch"
        return (True, "ok") if hmac.compare_digest(self._sig(payload), sign.strip().lower()) else (False, "bad_signature")

    def webhook_nonce(self, headers, payload):
        # identity of the order state: a retried callback for the same state dedupes, while a later
        # transition (or a UTR attached by a backfill) carries a different value
        return (f"{payload.get('out_trade_no')}:{payload.get('trade_status')}:"
                f"{payload.get('utr') or payload.get('message') or ''}")

    def process_webhook(self, payload):
        order_id = str(payload.get("out_trade_no") or "")
        # the callback is signed with the shared secret and only accepted from the listed callback
        # IPs, while the query APIs are unsigned, so the callback itself is the trusted result
        return self._result("payout" if order_id.startswith("PO") else "payin", payload)

    @staticmethod
    def map_status(kind, gateway_status):
        table = CP_PAYIN_MAP if kind == "payin" else CP_PAYOUT_MAP
        return table.get(str(gateway_status or "").strip())


PROVIDERS = {"ylpay": YLPayGateway, "astropay": AstroPayGateway, "silkpay": SilkPayGateway, "inpay": InPayGateway,
             "tarax": TaraXGateway, "hellopay": HelloPayGateway, "rwpaypro": RWPayProGateway, "arunpay": ArunPayGateway,
             "ylpayys": YLPayYSGateway, "xfnnn": XfnnnGateway, "amberpay": AmberPayGateway, "collapay": CollaPayGateway}

GATEWAY_SEED = [
    {"_id": "gateway_1", "slot": 1, "provider": "ylpay", "name": "YLpay", "user_label": "Ypay", "integrated": True,
     "docs_url": "https://api.YLpay.site/merchant-guide.html", "webhook_path": "/api/webhooks/gateway-1",
     "payin_methods": ["UPI"], "payout_methods": ["BANK"],
     "notes": "Pay-In via hosted UPI checkout. Payouts: BANK only (UPI payouts not yet opened by YLpay). Calls must originate from a whitelisted IP."},
    {"_id": "gateway_2", "slot": 2, "provider": "astropay", "name": "AstroPay (GPay)", "user_label": "Apay", "integrated": True,
     "docs_url": "https://www.showdoc.cc/AstroPay/", "default_base_url": "https://api.gpay.one",
     "webhook_path": "/api/webhooks/gateway-2", "payin_methods": ["UPI"], "payout_methods": ["BANK", "UPI"],
     "notes": "Pay-In via hosted checkout page. Payouts: BANK (account + IFSC) or UPI ID (UPI depends on the gateway having UPI payout channels open). Calls must originate from a whitelisted IP. Webhooks are not retried by the gateway; open orders are re-checked automatically."},
    {"_id": "gateway_3", "slot": 3, "provider": "silkpay", "name": "SilkPay", "integrated": True,
     "docs_url": "https://silkpay.stoplight.io/docs/silkpay/branches/main/30sk57lgvy7qx-guide", "default_base_url": "https://api.silkpay.ai",
     "webhook_path": "/api/webhooks/gateway-3", "payin_methods": ["UPI"], "payout_methods": ["BANK", "UPI"],
     "notes": "Pay-In via hosted checkout page. Payouts: BANK (account + IFSC) or UPI ID. Add the server IP to the allowlist in the SilkPay merchant console. Every callback is confirmed with a signed order query."},
    {"_id": "gateway_4", "slot": 4, "provider": "inpay", "name": "InPay", "user_label": "Ipay", "integrated": True,
     "docs_url": "https://inpay.seabird.world/", "default_base_url": "https://seabird.world",
     "webhook_path": "/api/webhooks/gateway-4", "payin_methods": ["UPI"], "payout_methods": ["BANK", "UPI"],
     "default_callback_ips": ["15.207.54.144"],
     "notes": "Pay-In via hosted cashier page. Payouts: BANK (account + IFSC) or UPI ID. The server IP must be registered with InPay for payouts. Callbacks are accepted only from the listed callback IPs and must carry a valid signature."},
]

GATEWAY_SEED.append(
    {"_id": "gateway_5", "slot": 5, "provider": "tarax", "name": "TaraX", "user_label": "Tpay", "integrated": True,
     "docs_url": "https://open.tarax.in/", "default_base_url": "https://open.tarax.in",
     "webhook_path": "/api/webhooks/gateway-5", "payin_methods": ["UPI"], "payout_methods": ["BANK"],
     "default_callback_ips": ["13.206.71.165"],
     "notes": "Pay-In via hosted cashier page. Payouts: BANK (account + IFSC) only. One API key for both modes: TaraX switches the merchant between sandbox (test orders and test balance) and production. Callbacks are accepted only from the listed callback IPs and must carry a valid signature."})

GATEWAY_SEED.append(
    {"_id": "gateway_6", "slot": 6, "provider": "hellopay", "name": "HelloPay", "user_label": "Hpay", "integrated": True,
     "docs_url": "https://showdoc.hellopay.money/", "default_base_url": "https://api.hellopay.money",
     "webhook_path": "/api/webhooks/gateway-6", "payin_methods": ["UPI"], "payout_methods": ["BANK"],
     "needs_sign_salt": True, "amount_min": "100", "amount_max": "50000",
     "notes": "Pay-In via hosted checkout page. Payouts: BANK (account + IFSC) only. Needs merchant code, 16-character AES key and 32-character sign salt. Amounts must be between 100 and 50,000 INR. The server IP must be whitelisted by HelloPay. Callbacks are encrypted and must carry a valid signature."})

GATEWAY_SEED.append(
    {"_id": "gateway_7", "slot": 7, "provider": "rwpaypro", "name": "RWPayPro", "user_label": "C-Pay", "integrated": True,
     "docs_url": "https://showdoc.rwpaypro.com/",
     "webhook_path": "/api/webhooks/gateway-7", "payin_methods": ["UPI"], "payout_methods": ["BANK", "UPI"],
     "default_callback_ips": ["3.7.70.140", "43.204.230.170", "3.108.6.58"],
     "notes": "Pay-In via hosted H5 checkout page (UPI). Payouts: BANK (account + IFSC) or UPI ID. "
              "Needs a 1024-bit DSA private key (base64 PKCS8, issued by RWPayPro) for request signing and callback verification; "
              "the matching public key must be registered with RWPayPro. Server IPs must be whitelisted and callbacks are accepted "
              "only from the listed callback IPs. The API base URL is provided by the account manager. The payer needs a real "
              "10-digit Indian mobile on their profile: RWPayPro rejects missing/placeholder numbers, so pay-in creation refuses them."})

GATEWAY_SEED.append(
    {"_id": "gateway_8", "slot": 8, "provider": "arunpay", "name": "ArunPay", "user_label": "Arpay", "integrated": True,
     "docs_url": "https://www.showdoc.com.cn/2598853592013333", "default_base_url": "https://pay.arunxx.com",
     "webhook_path": "/api/webhooks/gateway-8", "payin_methods": ["UPI"], "payout_methods": [],
     "notes": "Pay-In only (UPI) via the H5 pay link returned by the order. Needs merchant number, merchant secret key "
              "(MD5 signing, uppercase hex) and the collection channel number (1111 on test). Amounts are sent in paise. "
              "The server IP must be whitelisted by ArunPay. Callbacks arrive as URL query parameters with an empty body "
              "and must be answered with 'success'. The payout, balance and UTR pages were not supplied."})

GATEWAY_SEED.append(
    {"_id": "gateway_9", "slot": 9, "provider": "ylpayys", "name": "YLpay (ylpayys)", "user_label": "Ypay2", "integrated": True,
     "docs_url": "https://apifox.com/apidoc/shared-3707cf68-fd2d-4286-8708-889a5087b92a/api-226548639",
     "default_base_url": "https://api.ylpayys.com",
     "webhook_path": "/api/webhooks/gateway-9", "payin_methods": ["UPI"], "payout_methods": ["BANK", "UPI"],
     "default_callback_ips": ["13.232.167.96", "43.204.178.44", "13.207.207.35", "13.207.246.238", "3.108.153.52",
                              "15.206.138.175", "13.232.110.252"],
     "notes": "Pay-In (UPI) and Payout (BANK or UPI ID) via https://api.ylpayys.com/v1.0/api/order. Needs the merchant ID "
              "(10), the merchant key (MD5 signing, uppercase hex) and the channel IDs: collection 3021, payout 3020. "
              "Amounts are sent in paise. The server IP must be whitelisted by YLpay. Callbacks are GET requests with query "
              "parameters and must be answered with the plain text SUCCESS. Payouts need the caller IP whitelisted too."})


GATEWAY_SEED.append(
    {"_id": "gateway_10", "slot": 10, "provider": "xfnnn", "name": "xfnnn (openapi)", "user_label": "Xpay",
     "integrated": True,
     "docs_url": "https://showdoc.xfnnn.com", "default_base_url": "https://openapi.xfnnn.com",
     "webhook_path": "/api/webhooks/gateway-10", "payin_methods": ["UPI"], "payout_methods": ["BANK"],
     "notes": "Pay-In (UPI) and Payout (BANK account + IFSC) via https://openapi.xfnnn.com/api/v1/openapi. "
              "Needs the merchant ID and the merchant key (signing: Base64(HMAC-SHA256) over ASCII-sorted k=v). "
              "Amounts are sent in paise. The server IP must be whitelisted by xfnnn. Callbacks are POST JSON "
              "and must be answered with the plain text success; the vendor retries up to 3 times. Payouts are "
              "BANK only: the payout API has no UPI ID field. The merchant console is https://merchant.xfnnn.com."})


GATEWAY_SEED.append(
    {"_id": "gateway_11", "slot": 11, "provider": "amberpay", "name": "AmberPay", "user_label": "Apay2",
     "integrated": True,
     "docs_url": "https://in-open.amberpay.in/?service=ark", "default_base_url": "https://in-open.amberpay.in",
     "webhook_path": "/api/webhooks/gateway-11", "payin_methods": ["UPI"], "payout_methods": ["BANK"],
     "default_callback_ips": ["13.206.175.102"],
     "notes": "Pay-In (UPI) and Payout (BANK account + IFSC) via https://in-open.amberpay.in. Needs the merchant "
              "number (Merchant-No) and the API key (signing: lowercase-hex HMAC-SHA256 over "
              "method\\npath\\ntimestamp\\nnonce\\nSHA256(body)). Amounts are sent in paise. The server IP must be "
              "whitelisted by AmberPay and callbacks are accepted only from the listed callback IPs. Callbacks are "
              "POST JSON and must be answered with the plain text success. One API key for both modes: AmberPay "
              "switches the merchant between integration (test orders and test balance) and production. Payouts are "
              "BANK only: the payout API has no UPI ID field. The merchant console is https://in-console.amberpay.in/."})

GATEWAY_SEED.append(
    {"_id": "gateway_12", "slot": 12, "provider": "collapay", "name": "CollaPay", "user_label": "Cpay",
     "integrated": True,
     "docs_url": "https://api.collaPay.cc/help", "default_base_url": "https://api.collapay.cc",
     "webhook_path": "/api/webhooks/gateway-12", "payin_methods": ["UPI"], "payout_methods": ["BANK", "UPI"],
     "default_callback_ips": ["15.207.202.223"],
     "notes": "Pay-In (UPI) and Payout (BANK account + IFSC, or UPI ID) via https://api.collapay.cc/api. Needs the "
              "Merchant ID (app_id) and the Merchant secret (apiSecret); signing is lowercase MD5 over ASCII-sorted "
              "k=v joined by & plus &key=<secret>. Amounts are in rupees; payouts must be whole rupees (no paise). "
              "The server IP must be whitelisted by CollaPay and callbacks are accepted only from the listed callback "
              "IPs. Callbacks are POST form-urlencoded and must be answered with the plain text success. Pay-in needs "
              "payer name, phone, email and IP (a derived identity is sent). The merchant console is "
              "https://admin.collaPay.cc/."})


def gateway_amount_error(gw: dict, amount) -> str | None:
    lo, hi = gw.get("amount_min"), gw.get("amount_max")
    if (lo and amount < gw_dec(lo)) or (hi and amount > gw_dec(hi)):
        return f"{gw.get('user_label') or gw['name']} accepts amounts between ₹{lo} and ₹{hi}"
    return None


def callback_ips_of(gw: dict) -> list[str]:
    return gw.get("callback_ips") or gw.get("default_callback_ips") or []


def credentials_of(gw: dict) -> dict | None:
    from core import decrypt
    prefix = f"GATEWAY_{gw.get('slot')}_"
    enc = gw.get("credentials_enc") or {}
    creds = {k: (decrypt(enc[k]) if enc.get(k) else (os.environ.get(prefix + k.upper()) or "")).strip()
             for k in ("merchant_no", "api_key", "sign_salt", "base_url", "proxy_url", "callback_pub_key", "channel_no", "channel_no_payout")}
    creds["base_url"] = (creds["base_url"] or gw.get("default_base_url") or "").rstrip("/")
    if gw.get("needs_sign_salt") and not creds["sign_salt"]:
        return None
    if gw.get("provider") == "rwpaypro" and not creds["callback_pub_key"]:
        return None
    if gw.get("provider") in ("arunpay", "ylpayys") and not creds["channel_no"]:
        return None
    return creds if creds["merchant_no"] and creds["api_key"] and valid_base_url(creds["base_url"]) else None


def adapter_for(gw: dict) -> PaymentGateway:
    if not gw.get("integrated") or gw.get("provider") not in PROVIDERS:
        raise GatewayNotAvailable(f"{gw.get('name')} is not integrated yet")
    creds = credentials_of(gw)
    if not creds:
        raise GatewayNotAvailable(f"{gw.get('name')} credentials are not configured")
    return PROVIDERS[gw["provider"]](creds)


def valid_base_url(url: str) -> bool:
    import os
    p = urlparse(url)
    if p.hostname in ("localhost", "127.0.0.1", "0.0.0.0", "::1") and os.environ.get("ALLOW_LOCAL_MOCK_GATEWAY") != "1":
        return False
    if p.scheme == "http" and p.hostname in ("localhost", "127.0.0.1"):
        return True  # local sandbox/test harness only
    return p.scheme == "https" and bool(p.netloc)
