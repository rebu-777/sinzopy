"""Telegram bot support: admin configuration, bot-facing config/log API."""
import csv
import hmac
import html
import io
import os
import re
from datetime import timedelta
from typing import Literal
from urllib.parse import parse_qs, urlparse

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from auth import require_admin
from core import audit, d128, db, decrypt, encrypt, get_settings, money_str, new_id, now, rate_limit, serialize, to_money
from queries import parse_dt
from transactions import _payin_ready, payin_gateways

router = APIRouter(prefix="/api/bot", tags=["bot"])
admin_router = APIRouter(prefix="/api/admin/bot", tags=["admin-bot"])

LOG_RESULTS = ("CREATED", "SUCCESS", "FAILED", "ERROR", "REJECTED")
DEFAULT_ORDER_TEMPLATE = (
    "<tg-emoji emoji-id=\"5409163361126476007\">🛡</tg-emoji> <b>ORDER CREATED</b>\n"
    "\n"
    "<tg-emoji emoji-id=\"5238132025323444613\">🏦</tg-emoji> Pay to UPI\n"
    "<b><code>{upi}</code></b>\n"
    "\n"
    "Rs : <b>{amount}</b>\n"
    "\n"
    "<tg-emoji emoji-id=\"5116159438062879454\">🙏</tg-emoji> ORDER ID\n"
    "<code>{order_id}</code>\n"
    "\n"
    "<tg-emoji emoji-id=\"5350695039318114023\">🔗</tg-emoji> <a href=\"{pay_url}\">Open payment page</a>\n"
    "<tg-emoji emoji-id=\"5204242830687494041\">🧾</tg-emoji> Paid? Tap the button and send your UTR."
)
DEFAULT_EXPIRED_TEMPLATE = (
    "<tg-emoji emoji-id=\"5224607267797606837\">☄️</tg-emoji>  Order ID :\n"
    "\n"
    "{order_id}\n"
    "\n"
    " <tg-emoji emoji-id=\"5872780869999005788\">❌</tg-emoji>  EXPIRED <tg-emoji emoji-id=\"5872780869999005788\">💰</tg-emoji>\n"
    "\n"
    "Amount: Rs {amount}\n"
    "\n"
    "Paid to UPI: {upi}\n"
    "{pay_url}"
)
DEFAULT_STATUS_TEMPLATE = (
    "<tg-emoji emoji-id=\"5231012545799666522\">🔍</tg-emoji> {status}\n"
    "\n"
    "<tg-emoji emoji-id=\"5386367538735104399\">⌛</tg-emoji> check /status\n"
    "\n"
    "{order_id}\n"
    "\n"
    "{pay_url}"
)
DEFAULT_FINAL_TEMPLATE = (
    "<tg-emoji emoji-id=\"5409248629112199474\">☄️</tg-emoji> Order ID :\n"
    "\n"
    "{order_id} : <tg-emoji emoji-id=\"5206607081334906820\">✔️</tg-emoji> {status} <tg-emoji emoji-id=\"5271994436543324680\">💰</tg-emoji>\n"
    "\n"
    "Amount: Rs {amount}\n"
    "\n"
    "Paid to UPI: {upi}\n"
    "{pay_url}\n"
    "UTR: {utr}"
)
TEMPLATE_PLACEHOLDERS = ("amount", "upi", "order_id", "pay_url")
STATUS_PLACEHOLDERS = TEMPLATE_PLACEHOLDERS + ("status", "utr")
_TEMPLATE_TAGS = {"b", "strong", "i", "em", "u", "ins", "s", "strike", "del", "code", "pre", "a", "tg-emoji", "blockquote", "span"}
_TEMPLATE_TAG_RE = re.compile(r"</?([a-zA-Z][a-zA-Z0-9-]*)")
_TEMPLATE_PLACEHOLDER_RE = re.compile(r"\{(amount|upi|order_id|pay_url|status|utr)\}")
BOT_DEFAULTS = {
    "bot_enabled": False,
    "bot_active_gateway_id": None,
    "bot_default_gateway_id": None,
    "bot_allowed_user_ids": [],
    "bot_allowed_chat_ids": [],
    "bot_hidden_gateway_ids": [],
    "bot_poll_seconds": 30,
    "bot_msg_order_template": DEFAULT_ORDER_TEMPLATE,
    "bot_msg_expired_template": DEFAULT_EXPIRED_TEMPLATE,
    "bot_msg_status_template": DEFAULT_STATUS_TEMPLATE,
    "bot_msg_final_template": DEFAULT_FINAL_TEMPLATE,
}
EXPORT_COLS = [("created_at", "Time"), ("chat_id", "Chat ID"), ("chat_title", "Group"), ("telegram_user_id", "Telegram User ID"),
               ("telegram_username", "User"), ("command", "Command"), ("amount", "Amount"), ("gateway_id", "Gateway"),
               ("result", "Result"), ("order_id", "Order ID"), ("txn_id", "Transaction ID"), ("error", "Error")]


def _bot_block(s: dict) -> dict:
    out = {k: s.get(k, v) for k, v in BOT_DEFAULTS.items()}
    out["bot_telegram_token_set"] = bool(s.get("bot_telegram_token_enc"))
    return out


def _telegram_token(s: dict) -> str | None:
    enc = s.get("bot_telegram_token_enc")
    if enc:
        try:
            return decrypt(enc)
        except Exception:
            pass
    return os.environ.get("TELEGRAM_BOT_TOKEN") or None


def _aware(dt):
    return dt.replace(tzinfo=now().tzinfo) if dt and dt.tzinfo is None else dt


def _is_online(s: dict) -> bool:
    seen = _aware(s.get("bot_last_seen_at"))
    if not seen:
        return False
    poll = int(s.get("bot_poll_seconds") or 30)
    return seen + timedelta(seconds=2 * poll) >= now()


def _gateway_name(gw: dict) -> str:
    return gw.get("user_label") or gw["name"]


async def _check_gateway(gw_id: str | None) -> None:
    if gw_id is None:
        return
    gw = await db.payment_gateways.find_one({"_id": gw_id})
    if not gw or not _payin_ready(gw):
        raise HTTPException(400, "This gateway is not ready for Pay-In")


def _clean_ids(values: list[str] | None) -> list[str]:
    return [str(v).strip() for v in (values or []) if str(v).strip()]


def validate_template(t: str, allowed=TEMPLATE_PLACEHOLDERS, required=("order_id", "amount")) -> str:
    """Check an admin-edited message template: known placeholders, balanced allowed tags, real fields.

    A bad template would make Telegram reject every order message, so it is
    rejected here at save time instead of failing silently in the bot.
    """
    unknown = set(re.findall(r"\{([a-zA-Z_]+)\}", t)) - set(allowed)
    if unknown:
        raise HTTPException(400, "Unknown placeholder(s): " + ", ".join(sorted("{" + u + "}" for u in unknown))
                            + ". Use " + ", ".join("{" + p + "}" for p in allowed) + ".")
    missing = [p for p in required if "{" + p + "}" not in t]
    if missing:
        raise HTTPException(400, "The template must include " + " and ".join("{" + p + "}" for p in missing))
    stack = []
    for m in _TEMPLATE_TAG_RE.finditer(t):
        whole, name = m.group(0), m.group(1).lower()
        if name not in _TEMPLATE_TAGS:
            raise HTTPException(400, f"Unsupported HTML tag <{name}>")
        if whole.startswith("</"):
            if not stack or stack.pop() != name:
                raise HTTPException(400, f"Unbalanced </{name}> tag")
        else:
            stack.append(name)
    if stack:
        raise HTTPException(400, f"Unclosed <{stack[-1]}> tag")
    if len(t) > 3800:  # Telegram caps a message at 4096; leave room for long values
        raise HTTPException(400, "Template is too long (max 3800 characters)")
    return t


def _vpa(value) -> str | None:
    """'upi://pay?pa=x@y&pn=..' -> 'x@y'. A plain VPA passes through (same as the bot's upi_vpa)."""
    if not value:
        return None
    v = str(value).strip()
    if v.lower().startswith("upi://"):
        return (parse_qs(urlparse(v).query).get("pa") or [None])[0]
    return v if "@" in v and " " not in v else None


def _inside(tag: str, line: str, pos: int) -> bool:
    """True when position `pos` of `line` sits inside an open <tag>...</tag>."""
    head = line[:pos].lower()
    return head.count(f"<{tag}") > head.count(f"</{tag}>")


def _fill(m: re.Match, line: str, vals: dict) -> str:
    """Substitute one placeholder, keeping a UPI from becoming an email link."""
    name, val = m.group(1), vals[m.group(1)]
    if name == "upi" and val and not any(_inside(t, line, m.start()) for t in ("code", "pre", "a")):
        return f"<b><code>{val}</code></b>"
    return val


def render_template(template: str, values: dict, line_names=("upi", "pay_url")) -> str:
    """Fill a template with escaped values.

    A line using a placeholder from line_names that has no value is dropped,
    together with a plain label line directly above it, instead of leaving an
    empty label or a dead link. A {upi} left bare is wrapped in <b><code> so
    Telegram shows the VPA as text instead of auto-linking it as an email.
    """
    vals = {k: html.escape(str(v)) if v else "" for k, v in values.items()}
    vals = {k: (vals[k] or "https://t.me") if k == "pay_url" else vals[k] for k in vals}
    missing = {k for k in line_names if not values.get(k)}
    lines = template.split("\n")
    out = []
    for i, line in enumerate(lines):
        names = set(_TEMPLATE_PLACEHOLDER_RE.findall(line))
        if any(name in missing for name in names):
            if i > 0 and out and out[-1] == lines[i - 1] and out[-1].strip() \
                    and not _TEMPLATE_PLACEHOLDER_RE.search(out[-1]):
                out.pop()
            continue
        out.append(_TEMPLATE_PLACEHOLDER_RE.sub(lambda m: _fill(m, line, vals), line))
    return "\n".join(out).strip()


def render_order_template(template: str, amount: str, upi: str | None, order_id: str, pay_url: str | None) -> str:
    """Fill the order template (same semantics as the bot's render_order_template)."""
    text = render_template(template, {"amount": amount, "upi": upi, "order_id": order_id, "pay_url": pay_url})
    return text if text else f"Order {html.escape(str(order_id))} created · Rs {html.escape(str(amount))}"


def render_status_template(template: str, txn: dict, pay_url: str | None = None, status: str | None = None) -> str:
    """Fill the status template: {order_id} {status} {amount} {upi} {utr} {pay_url}."""
    values = {"order_id": txn.get("order_id") or "", "status": status or (txn.get("status") or "").upper(),
              "amount": txn.get("amount") or "", "upi": _vpa(txn.get("payee_upi")),
              "utr": txn.get("utr"), "pay_url": pay_url or txn.get("pay_url")}
    text = render_template(template, values, line_names=("upi", "utr", "pay_url"))
    return text if text else f"Order {html.escape(str(values['order_id']))}: {html.escape(str(values['status']))}"


def _log_filter(q: str | None, chat_id: str | None, result: str | None, date_from: str | None, date_to: str | None) -> dict:
    f: dict = {}
    if chat_id:
        f["chat_id"] = chat_id
    if result:
        f["result"] = result.upper()
    start, end = parse_dt(date_from), parse_dt(date_to)
    if start or end:
        f["created_at"] = {}
        if start:
            f["created_at"]["$gte"] = start
        if end:
            f["created_at"]["$lte"] = end
    if q:
        rx = {"$regex": re.escape(q.strip()), "$options": "i"}
        f["$or"] = [{"order_id": rx}, {"txn_id": rx}, {"command": rx}, {"chat_id": rx}, {"chat_title": rx},
                    {"telegram_username": rx}, {"error": rx}]
    return f


# ---------------------------------------------------------------- Admin

class BotConfigIn(BaseModel):
    bot_enabled: bool | None = None
    bot_active_gateway_id: str | None = Field(default=None, max_length=40)
    bot_default_gateway_id: str | None = Field(default=None, max_length=40)
    bot_allowed_user_ids: list[str] | None = None
    bot_allowed_chat_ids: list[str] | None = None
    bot_hidden_gateway_ids: list[str] | None = None
    bot_poll_seconds: int | None = Field(default=None, ge=5, le=3600)
    bot_msg_order_template: str | None = Field(default=None, max_length=3800)
    bot_msg_expired_template: str | None = Field(default=None, max_length=3800)
    bot_msg_status_template: str | None = Field(default=None, max_length=3800)
    bot_msg_final_template: str | None = Field(default=None, max_length=3800)
    bot_telegram_token: str | None = Field(default=None, max_length=200)


class BotTestIn(BaseModel):
    chat_id: str = Field(min_length=1, max_length=64)
    message: str = Field(min_length=1, max_length=4096)


@admin_router.get("/config")
async def admin_bot_config(admin: dict = Depends(require_admin)):
    s = await get_settings()
    return {**_bot_block(s), "bot_online": _is_online(s)}


@admin_router.patch("/config")
async def admin_bot_config_update(body: BotConfigIn, request: Request, admin: dict = Depends(require_admin)):
    cur = await get_settings()
    upd = body.model_dump(exclude_unset=True)
    changes = {}
    if "bot_telegram_token" in upd:
        raw = (upd.pop("bot_telegram_token") or "").strip()
        new_enc = encrypt(raw) if raw else None
        changes["bot_telegram_token"] = {"from": bool(cur.get("bot_telegram_token_enc")), "to": bool(new_enc)}
        upd["bot_telegram_token_enc"] = new_enc
    for key in ("bot_active_gateway_id", "bot_default_gateway_id"):
        if key in upd:
            await _check_gateway(upd[key])
    for key in ("bot_allowed_user_ids", "bot_allowed_chat_ids", "bot_hidden_gateway_ids"):
        if key in upd:
            upd[key] = _clean_ids(upd[key])
    if "bot_msg_order_template" in upd:
        upd["bot_msg_order_template"] = validate_template((upd["bot_msg_order_template"] or "").strip()
                                                          or DEFAULT_ORDER_TEMPLATE)
    if "bot_msg_expired_template" in upd:
        upd["bot_msg_expired_template"] = validate_template((upd["bot_msg_expired_template"] or "").strip()
                                                            or DEFAULT_EXPIRED_TEMPLATE,
                                                            STATUS_PLACEHOLDERS, required=("order_id",))
    if "bot_msg_status_template" in upd:
        upd["bot_msg_status_template"] = validate_template((upd["bot_msg_status_template"] or "").strip()
                                                           or DEFAULT_STATUS_TEMPLATE,
                                                           STATUS_PLACEHOLDERS, required=("order_id",))
    if "bot_msg_final_template" in upd:
        upd["bot_msg_final_template"] = validate_template((upd["bot_msg_final_template"] or "").strip()
                                                          or DEFAULT_FINAL_TEMPLATE,
                                                          STATUS_PLACEHOLDERS, required=("order_id", "status"))
    if upd:
        generic = {k: v for k, v in upd.items() if k != "bot_telegram_token_enc"}
        changes.update({k: {"from": cur.get(k, BOT_DEFAULTS[k]), "to": v} for k, v in generic.items()})
        upd["updated_at"] = now()
        await db.system_settings.update_one({"_id": "global"}, {"$set": upd})
        await audit(admin, "bot.config.update", "settings", "global", changes, request)
    s = await get_settings()
    return {**_bot_block(s), "bot_online": _is_online(s)}


@admin_router.get("/logs")
async def admin_bot_logs(admin: dict = Depends(require_admin), q: str | None = None, chat_id: str | None = None,
                         result: str | None = None, date_from: str | None = None, date_to: str | None = None,
                         page: int = Query(1, ge=1), page_size: int = Query(30, ge=1, le=200)):
    f = _log_filter(q, chat_id, result, date_from, date_to)
    total = await db.bot_logs.count_documents(f)
    docs = await db.bot_logs.find(f).sort("created_at", -1).skip((page - 1) * page_size).limit(page_size).to_list(page_size)
    return {"items": [serialize(d) for d in docs], "total": total, "page": page, "page_size": page_size}


@admin_router.get("/logs/export")
async def admin_bot_logs_export(admin: dict = Depends(require_admin), q: str | None = None, chat_id: str | None = None,
                                result: str | None = None, date_from: str | None = None, date_to: str | None = None):
    f = _log_filter(q, chat_id, result, date_from, date_to)
    docs = await db.bot_logs.find(f).sort("created_at", -1).limit(50000).to_list(50000)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([h for _, h in EXPORT_COLS])
    for d in docs:
        sd = serialize(d)
        w.writerow([sd.get(k) or "" for k, _ in EXPORT_COLS])
    stamp = now().strftime("%Y%m%d_%H%M%S")
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="bot_logs_{stamp}.csv"'})


@admin_router.post("/test")
async def admin_bot_test(body: BotTestIn, request: Request, admin: dict = Depends(require_admin)):
    token = _telegram_token(await get_settings())
    if not token:
        raise HTTPException(400, "Telegram bot token is not configured on the server")
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.post(f"https://api.telegram.org/bot{token}/sendMessage",
                                  json={"chat_id": body.chat_id, "text": body.message})
        data = r.json()
    except (httpx.HTTPError, ValueError) as exc:
        await audit(admin, "bot.test_message", "bot", body.chat_id, {"ok": False, "error": str(exc)}, request)
        raise HTTPException(502, "Could not reach Telegram")
    await audit(admin, "bot.test_message", "bot", body.chat_id,
                {"ok": bool(data.get("ok")), "error": data.get("description")}, request)
    return data


# ---------------------------------------------------------------- Bot-facing

def require_bot_key(x_bot_key: str | None = Header(default=None, alias="X-Bot-Key")) -> bool:
    expected = os.environ.get("BOT_API_KEY")
    if not expected or not x_bot_key or not hmac.compare_digest(expected, x_bot_key):
        raise HTTPException(401, "Invalid bot key")
    return True


class BotLogIn(BaseModel):
    chat_id: str = Field(min_length=1, max_length=64)
    chat_title: str | None = Field(default=None, max_length=200)
    telegram_user_id: str | None = Field(default=None, max_length=64)
    telegram_username: str | None = Field(default=None, max_length=64)
    command: str | None = Field(default=None, max_length=100)
    order_id: str | None = Field(default=None, max_length=64)
    txn_id: str | None = Field(default=None, max_length=64)
    amount: str | None = Field(default=None, max_length=20)
    gateway_id: str | None = Field(default=None, max_length=40)
    result: Literal["CREATED", "SUCCESS", "FAILED", "ERROR", "REJECTED"]
    error: str | None = Field(default=None, max_length=500)


@router.get("/config")
async def bot_config_feed(_: bool = Depends(require_bot_key)):
    rate_limit("bot-config", 120, 60)
    await db.system_settings.update_one({"_id": "global"}, {"$set": {"bot_last_seen_at": now()}})
    s = await get_settings()
    b = _bot_block(s)
    return {"enabled": b["bot_enabled"], "active_gateway_id": b["bot_active_gateway_id"],
            # The bot prefers this token (Admin -> Telegram Bot, else TELEGRAM_BOT_TOKEN)
            # over its own BOT_TOKEN env, so the panel can rotate it without touching files.
            "telegram_token": _telegram_token(s),
            "default_gateway_id": b["bot_default_gateway_id"], "allowed_user_ids": b["bot_allowed_user_ids"],
            "allowed_chat_ids": b["bot_allowed_chat_ids"], "poll_seconds": b["bot_poll_seconds"],
            "order_template": b["bot_msg_order_template"],
            "expired_template": b["bot_msg_expired_template"],
            "status_template": b["bot_msg_status_template"],
            "final_template": b["bot_msg_final_template"],
            "payin_min": money_str(s.get("payin_min")), "payin_max": money_str(s.get("payin_max")),
            "gateways": [{"id": g["_id"], "name": _gateway_name(g)} for g in await payin_gateways()
                         if g["_id"] not in (b["bot_hidden_gateway_ids"] or [])]}


@router.post("/log")
async def bot_log(body: BotLogIn, _: bool = Depends(require_bot_key)):
    rate_limit("bot-log", 300, 60)
    doc = body.model_dump()
    doc["amount"] = d128(to_money(doc["amount"])) if doc.get("amount") else None
    doc.update({"_id": new_id(), "created_at": now()})
    await db.bot_logs.insert_one(doc)
    return {"ok": True}
