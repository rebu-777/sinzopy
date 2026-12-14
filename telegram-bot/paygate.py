"""PayGate API client and pure helpers used by the Telegram bot."""
import asyncio
import math
import re
import urllib.parse
from decimal import Decimal

import httpx

TERMINAL = {"SUCCESS", "FAILED", "CANCELLED", "EXPIRED", "REFUNDED"}
AMOUNT_RE = re.compile(r"^\d{1,9}(\.\d{1,2})?$")


class PayGateError(Exception):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.message = message
        self.status = status


def map_error(status: int | None, detail: str | None) -> str:
    """Backend status -> user-facing message (see the Phase 3 error mapping)."""
    detail = detail or "Something went wrong. Please try again."
    if status == 400:
        return "Not supported: " + detail
    if status == 503:
        return "This payment option is currently unavailable."
    return detail  # 403, 502 and anything else: show the backend message


def parse_amount(text: str, mn, mx) -> Decimal:
    """'₹1,234.50' -> Decimal('1234.50'). Raises ValueError with a user message."""
    raw = (text or "").strip().replace("₹", "").replace("Rs", "").replace(",", "").strip()
    if not AMOUNT_RE.match(raw):
        raise ValueError("Send the amount as a number, e.g. 500 or 500.50")
    amt = Decimal(raw)
    if amt <= 0:
        raise ValueError("Amount must be greater than zero")
    lo, hi = Decimal(str(mn)), Decimal(str(mx))
    if amt < lo or amt > hi:
        raise ValueError(f"Amount must be between ₹{lo} and ₹{hi}")
    return amt


def pick_gateway(cfg: dict, choice: str | None) -> str | None:
    """Explicit pick wins; Default = active gateway, then default gateway."""
    ids = {g["id"] for g in cfg.get("gateways") or []}
    if choice and choice in ids:
        return choice
    for key in ("active_gateway_id", "default_gateway_id"):
        if cfg.get(key) in ids:
            return cfg[key]
    return None


def upi_vpa(value: str | None) -> str | None:
    """'upi://pay?pa=x@y&pn=..' -> 'x@y'. A plain VPA passes through."""
    if not value:
        return None
    v = value.strip()
    if v.lower().startswith("upi://"):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(v).query)
        return (q.get("pa") or [None])[0]
    return v if "@" in v and " " not in v else None


def pay_text(order_id: str, amount: str, txn: dict, pay_url: str | None) -> str:
    """Order created: show the UPI when the gateway sent one (VPA or upi:// intent), plus the link.

    The payment link is always included when present: it is the gateway's hosted page
    for this order, where a stuck payment can be re-attempted or its UTR submitted.
    """
    upi = upi_vpa(txn.get("payee_upi"))
    if upi:
        msg = f"Order {order_id} created. Amount: Rs {amount}. Pay to UPI: {upi}"
    elif txn.get("payee_upi"):
        msg = f"Order {order_id} created. Amount: Rs {amount}. Pay here: {txn['payee_upi']}"
    else:
        msg = f"Direct UPI is not supported by this gateway. Use this payment link instead: {pay_url}"
    if pay_url and str(pay_url) not in msg:
        msg += f"\nPayment link: {pay_url}"
    return msg


def order_message(order_id: str, amount: str, txn: dict, pay_url: str | None) -> str:
    return pay_text(order_id, amount, txn, pay_url)


def final_message(order_id: str, amount: str, txn: dict, payee: str | None = None, pay_url: str | None = None) -> str:
    """Terminal status message: result, amount, the UPI paid to (or link), UTR.

    The payment link is also shown for non-SUCCESS results, so a failed or expired
    order still has a way forward (re-attempt / submit UTR on the gateway page).
    """
    status = (txn.get("status") or "").upper()
    lines = [f"Order {order_id}: {status}", f"Amount: Rs {amount}"]
    upi = upi_vpa(txn.get("payee_upi")) or upi_vpa(payee)
    if upi:
        lines.append(f"Paid to UPI: {upi}")
    if pay_url and (not upi or status != "SUCCESS"):
        lines.append(f"Payment link: {pay_url}")
    if txn.get("utr"):
        lines.append(f"UTR: {txn['utr']}")
    return "\n".join(lines)


def status_message(txn: dict, pay_url: str | None = None, terminal=("SUCCESS", "FAILED", "EXPIRED")) -> str:
    """/status reply: order, amount, clean UPI (never the raw upi:// intent), UTR, open-order link."""
    status = (txn.get("status") or "").upper()
    lines = [f"Order {txn.get('order_id')}: {status}", f"Amount: Rs {txn.get('amount')}"]
    upi = upi_vpa(txn.get("payee_upi"))
    if upi:
        lines.append(f"UPI: {upi}")
    if txn.get("utr"):
        lines.append(f"UTR: {txn['utr']}")
    link = pay_url or txn.get("pay_url")
    if link and status not in terminal:
        lines.append(f"Payment link: {link}")
    return "\n".join(lines)


def utr_link(links: dict, callback_data: str | None) -> str | None:
    """Callback data 'utr:<order_id>' -> the cached payment link (Telegram caps callback_data at 64 bytes)."""
    if not callback_data or not callback_data.startswith("utr:"):
        return None
    return links.get(callback_data.split(":", 1)[1])


def watch_interval(watched: int) -> int:
    """Seconds between status polls; all orders share one bot account (30/min limit)."""
    return max(5, math.ceil(60 * max(1, watched) / 25))


class PayGate:
    def __init__(self, base_url: str, bot_key: str, username: str, password: str, transport=None):
        self.http = httpx.AsyncClient(base_url=base_url.rstrip("/"), timeout=20, transport=transport)
        self.bot_key = bot_key
        self.username, self.password = username, password
        self.token: str | None = None
        self.csrf: str | None = None

    async def close(self):
        await self.http.aclose()

    async def login(self):
        r = await self.http.post("/api/auth/login", json={"username": self.username, "password": self.password})
        data = r.json()
        if r.status_code != 200:
            raise PayGateError(map_error(r.status_code, data.get("detail")), r.status_code)
        if data.get("mfa_required"):
            raise PayGateError("The bot account has MFA enabled. Disable MFA for the bot account.", 401)
        self.token = data.get("token")
        self.csrf = data.get("csrf_token")

    def _auth_headers(self, method: str) -> dict:
        if self.token:
            return {"Authorization": f"Bearer {self.token}"}
        if self.csrf and method.upper() not in ("GET", "HEAD", "OPTIONS"):
            return {"X-CSRF-Token": self.csrf}
        return {}

    async def _user(self, method: str, path: str, **kw):
        if self.token is None and self.csrf is None:
            await self.login()
        extra = kw.pop("headers", {})
        r = await self.http.request(method, path, headers={**self._auth_headers(method), **extra}, **kw)
        if r.status_code == 401:  # session expired (12 h): re-login once
            await self.login()
            r = await self.http.request(method, path, headers={**self._auth_headers(method), **extra}, **kw)
        return r

    async def config(self) -> dict:
        r = await self.http.get("/api/bot/config", headers={"X-Bot-Key": self.bot_key})
        if r.status_code != 200:
            raise PayGateError(map_error(r.status_code, r.json().get("detail")), r.status_code)
        return r.json()

    async def log(self, **fields):
        try:
            await self.http.post("/api/bot/log", json=fields, headers={"X-Bot-Key": self.bot_key})
        except httpx.HTTPError:
            pass  # logging must never break the bot

    async def create_payment(self, amount, gateway_id: str, idempotency_key: str) -> dict:
        body = {"amount": f"{Decimal(str(amount)):.2f}", "gateway_id": gateway_id}
        headers = {"Idempotency-Key": idempotency_key}
        retried_429 = False
        net_fail = 0
        while True:
            try:
                r = await self._user("POST", "/api/payments/create", json=body, headers=headers)
            except httpx.HTTPError:
                net_fail += 1
                if net_fail >= 3:
                    raise PayGateError("Could not reach the payment server. Please try again later.")
                await asyncio.sleep(2 ** net_fail)
                continue
            if r.status_code == 429 and not retried_429:
                retried_429 = True
                await asyncio.sleep(5)
                continue
            data = r.json()
            if r.status_code != 200:
                raise PayGateError(map_error(r.status_code, data.get("detail")), r.status_code)
            return data

    async def payment_status(self, txn_id: str) -> dict:
        r = await self._user("GET", f"/api/payments/{txn_id}/status")
        data = r.json()
        if r.status_code != 200:
            raise PayGateError(map_error(r.status_code, data.get("detail")), r.status_code)
        return data

    async def find_payment(self, q: str) -> dict | None:
        r = await self._user("GET", "/api/payments", params={"q": q, "page_size": 1})
        if r.status_code != 200:
            return None
        items = r.json().get("items") or []
        return items[0] if items else None
