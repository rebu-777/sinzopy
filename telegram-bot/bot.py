"""PayGate Telegram bot service: /create-order, /status, /help."""
import asyncio
import logging
import os
import re
import sys
import time
import uuid

import httpx
from dotenv import load_dotenv
from telegram import (BotCommand, InlineKeyboardButton, InlineKeyboardMarkup, LinkPreviewOptions,
                      Update)
from telegram.error import BadRequest
from telegram.ext import (Application, CallbackQueryHandler, CommandHandler, ContextTypes,
                          MessageHandler, filters)

from paygate import (TERMINAL, PayGate, PayGateError, final_message, order_message, parse_amount,
                     pick_gateway, status_message, utr_link, watch_interval)

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("paygate-bot")

PG = PayGate(os.environ.get("PAYGATE_BASE_URL", "http://127.0.0.1:8001"), os.environ["BOT_API_KEY"],
             os.environ["BOT_USERNAME"], os.environ["BOT_PASSWORD"])

PENDING: dict[int, dict] = {}    # chat_id -> {"step": "amount"|"gateway", "amount": str, "idem": uuid}
ORDER_TXNS: dict[str, str] = {}  # order_id -> transaction id
UTR_LINKS: dict[str, str] = {}   # order_id -> payment link (callback_data is capped at 64 bytes)
WATCHING: set[asyncio.Task] = set()

HELP = ("PayGate bot\n\n"
        "/create-order - create a Pay-In order\n"
        "/status - check an order (by Order ID or UTR)\n"
        "/help - this message")


def cfg(context) -> dict:
    return context.application.bot_data.get("cfg") or {}


def allowed(update, context) -> bool:
    """bot_enabled and the Telegram user/chat must be allowed; otherwise stay SILENT."""
    c = cfg(context)
    user, chat = update.effective_user, update.effective_chat
    ok = bool(c.get("enabled")) and user is not None
    if ok:
        ok = str(user.id) in {str(i) for i in c.get("allowed_user_ids") or []}
    if ok:
        chats = {str(i) for i in c.get("allowed_chat_ids") or []}
        ok = not chats or str(chat.id) in chats
    if not ok:
        log.info("ignored: enabled=%s user=%s chat=%s allowed_users=%s allowed_chats=%s",
                 c.get("enabled"), getattr(user, "id", None), getattr(chat, "id", None),
                 c.get("allowed_user_ids"), c.get("allowed_chat_ids"))
    return ok


async def alog(update, command: str, result: str, **fields):
    chat, user = update.effective_chat, update.effective_user
    try:
        await PG.log(chat_id=str(chat.id), chat_title=chat.title or getattr(chat, "full_name", None),
                     telegram_user_id=str(user.id) if user else None,
                     telegram_username=user.username if user else None,
                     command=command, result=result, **fields)
    except Exception:
        log.exception("bot log failed")


async def fetch_config(app: Application):
    try:
        c = await PG.config()
        app.bot_data.update(cfg=c, cfg_at=time.monotonic())
    except Exception as exc:
        log.warning("config refresh failed: %s", exc)


async def config_loop(app: Application):
    while True:
        c = app.bot_data.get("cfg") or {}
        await asyncio.sleep(int(c.get("poll_seconds") or 30))
        await fetch_config(app)
        maybe_restart_for_token(app)


def token_rejected(token: str) -> bool:
    """True only when Telegram says the token is bad; an unreachable API is not a verdict."""
    head, sep, tail = token.partition(":")
    if not sep or not head.isdigit() or not tail:
        return True  # not a token shape: no point asking Telegram
    try:
        r = httpx.get(f"https://api.telegram.org/bot{token}/getMe", timeout=10)
        return r.status_code == 401 or not r.json().get("ok")
    except (httpx.HTTPError, ValueError):
        return False


def maybe_restart_for_token(app: Application):
    """A token saved in Admin -> Telegram Bot takes effect without touching the server files."""
    want = ((app.bot_data.get("cfg") or {}).get("telegram_token") or "").strip()
    if not want or want == app.bot_data.get("token") or want == app.bot_data.get("rejected_token"):
        return
    if token_rejected(want):
        app.bot_data["rejected_token"] = want
        log.warning("the token saved in Admin -> Telegram Bot is not accepted by Telegram; keeping the current one")
        return
    log.info("bot token changed in Admin -> Telegram Bot; restarting")
    os.execv(sys.executable, [sys.executable, *sys.argv])


def resolve_token() -> str:
    """Panel token wins so it can be rotated from the admin panel; BOT_TOKEN is the fallback."""
    panel = PG.fetch_panel_token()
    if panel and not token_rejected(panel):
        log.info("Telegram token: Admin -> Telegram Bot")
        return panel
    if panel:
        log.warning("the token saved in Admin -> Telegram Bot is not accepted by Telegram")
    env = (os.environ.get("BOT_TOKEN") or "").strip()
    if env:
        log.info("Telegram token: BOT_TOKEN env")
        return env
    raise SystemExit("No Telegram bot token: save one in Admin -> Telegram Bot (or set BOT_TOKEN in .env)")


# ---------------------------------------------------------------- Commands

async def send_html(app: Application, chat_id: int, text: str, fallback: str):
    """Send an HTML message; if Telegram rejects it (bad admin template), send the plain fallback."""
    try:
        await app.bot.send_message(chat_id, text, parse_mode="HTML",
                                   link_preview_options=LinkPreviewOptions(is_disabled=True))
    except BadRequest as exc:
        log.warning("message rejected (%s); sending the built-in one", exc)
        await app.bot.send_message(chat_id, fallback)


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not allowed(update, context):
        return
    await update.message.reply_text(HELP)
    await alog(update, "/help", "SUCCESS")


async def cmd_create(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not allowed(update, context):
        return
    c = cfg(context)
    if not c.get("gateways"):
        await update.message.reply_text("No payment gateway is available right now.")
        await alog(update, "/create-order", "REJECTED", error="no gateway")
        return
    # Allow an inline amount: "/create-order 111" (CommandHandler args or regex text).
    parts = list(context.args or [])
    if not parts:
        m = re.match(r"^/\S+\s+(.+)$", (update.message.text or "").strip())
        if m:
            parts = [m.group(1)]
    if parts:
        try:
            amt = parse_amount(" ".join(parts), c.get("payin_min") or 0, c.get("payin_max") or 10**9)
        except ValueError as exc:
            await update.message.reply_text(str(exc))
            return
        PENDING[update.effective_chat.id] = {"step": "gateway", "amount": str(amt), "idem": str(uuid.uuid4())}
        await ask_gateway(update, c)
        return
    PENDING[update.effective_chat.id] = {"step": "amount", "idem": str(uuid.uuid4())}
    await update.message.reply_text(f"Amount? (₹{c.get('payin_min')} – ₹{c.get('payin_max')})")


async def ask_gateway(update, c):
    rows = [[InlineKeyboardButton(g["name"], callback_data=f"gw:{g['id']}")] for g in c["gateways"]]
    rows.append([InlineKeyboardButton("Default", callback_data="gw:default")])
    await update.message.reply_text("Gateway?", reply_markup=InlineKeyboardMarkup(rows))


async def on_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not allowed(update, context):
        return
    st = PENDING.get(update.effective_chat.id)
    if st and st["step"] == "status":
        PENDING.pop(update.effective_chat.id, None)
        await status_lookup(update, (update.message.text or "").strip(), st.get("kind"), cfg(context))
        return
    if not st or st["step"] != "amount":
        return
    c = cfg(context)
    try:
        amt = parse_amount(update.message.text or "", c.get("payin_min") or 0, c.get("payin_max") or 10**9)
    except ValueError as exc:
        await update.message.reply_text(str(exc))
        return
    st.update(step="gateway", amount=str(amt))
    rows = [[InlineKeyboardButton(g["name"], callback_data=f"gw:{g['id']}")] for g in c["gateways"]]
    rows.append([InlineKeyboardButton("Default", callback_data="gw:default")])
    await update.message.reply_text("Gateway?", reply_markup=InlineKeyboardMarkup(rows))


async def on_gateway(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if not allowed(update, context):
        return
    chat_id = update.effective_chat.id
    st = PENDING.get(chat_id)
    if not st or st["step"] != "gateway":
        return
    PENDING.pop(chat_id, None)
    choice = (q.data or "").split(":", 1)[1]
    gw = pick_gateway(cfg(context), None if choice == "default" else choice)
    if not gw:
        await q.edit_message_text("No payment gateway is configured for the bot.")
        await alog(update, "/create-order", "REJECTED", error="no gateway")
        return
    await q.edit_message_text("Creating order…")
    try:
        data = await PG.create_payment(st["amount"], gw, st["idem"])
    except PayGateError as exc:
        if exc.status == 403 and "approval" in exc.message.lower():
            text, result = "Payment creation is not available for this account.", "REJECTED"
        else:
            text, result = exc.message, "ERROR"
        await q.edit_message_text(text)
        await alog(update, "/create-order", result, gateway_id=gw, amount=st["amount"], error=exc.message)
        return
    txn = data["transaction"]
    order_id = txn["order_id"]
    ORDER_TXNS[order_id] = txn["id"]
    pay_url = data.get("pay_url")
    markup = None
    if pay_url:
        UTR_LINKS[order_id] = pay_url
        markup = InlineKeyboardMarkup([[InlineKeyboardButton("UTR submission", callback_data=f"utr:{order_id}")]])
    bot_cfg = cfg(context)
    text = order_message(order_id, st["amount"], txn, pay_url, bot_cfg.get("order_template"))
    try:
        await q.edit_message_text(text, parse_mode="HTML", reply_markup=markup,
                                  link_preview_options=LinkPreviewOptions(is_disabled=True))
    except BadRequest as exc:  # e.g. an admin template with invalid HTML: never lose the order message
        log.warning("order message rejected (%s); sending the built-in one", exc)
        await q.edit_message_text(order_message(order_id, st["amount"], txn, pay_url),
                                  parse_mode="HTML", reply_markup=markup,
                                  link_preview_options=LinkPreviewOptions(is_disabled=True))
    await alog(update, "/create-order", "CREATED", order_id=order_id, txn_id=txn["id"],
               gateway_id=gw, amount=st["amount"])
    task = asyncio.create_task(watch(context.application, chat_id, order_id, txn["id"], st["amount"],
                                    txn.get("payee_upi"), data.get("pay_url"), bot_cfg))
    WATCHING.add(task)
    task.add_done_callback(WATCHING.discard)


async def on_status_kind(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if not allowed(update, context):
        return
    chat_id = update.effective_chat.id
    st = PENDING.get(chat_id)
    if not st or st["step"] != "status":
        await q.edit_message_text("That menu has expired. Send /status again.")
        return
    choice = (q.data or "").split(":", 1)[1]
    if choice == "cancel":
        PENDING.pop(chat_id, None)
        await q.edit_message_text("Cancelled.")
        return
    st["kind"] = choice
    label = "Order ID" if choice == "order" else "UTR"
    await q.edit_message_text(f"Send me the {label}:",
                              reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Cancel", callback_data="st:cancel")]]))


async def on_utr(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """'UTR submission' button: just re-sends this order's payment link (the gateway page has the UTR field)."""
    q = update.callback_query
    await q.answer()
    if not allowed(update, context):
        return
    order_id = (q.data or "").split(":", 1)[1]
    pay_url = utr_link(UTR_LINKS, q.data)
    if not pay_url:
        await q.message.reply_text("That payment link is no longer cached. Send /status <order_id> to get it again.")
        return
    await q.message.reply_text(f"UTR submission for {order_id}:\n{pay_url}")


async def watch(app: Application, chat_id: int, order_id: str, txn_id: str, amount: str,
                payee: str | None, pay_url: str | None, bot_cfg: dict | None = None):
    deadline = time.monotonic() + 600
    bot_cfg = bot_cfg or app.bot_data.get("cfg") or {}
    while time.monotonic() < deadline:
        await asyncio.sleep(watch_interval(len(WATCHING)))
        try:
            data = await PG.payment_status(txn_id)
        except PayGateError as exc:
            if exc.status == 429:
                await asyncio.sleep(60)
            continue
        except Exception:
            log.exception("status poll failed")
            continue
        txn = data["transaction"]
        status = (txn.get("status") or "").upper()
        if status in TERMINAL:
            text = final_message(order_id, amount, txn, payee, pay_url,
                                 bot_cfg.get("final_template") or bot_cfg.get("status_template"))
            await send_html(app, chat_id, text, final_message(order_id, amount, txn, payee, pay_url))
            await PG.log(chat_id=str(chat_id), command="/create-order", order_id=order_id, txn_id=txn_id,
                         amount=amount, result="SUCCESS" if status == "SUCCESS" else "FAILED",
                         error=None if status == "SUCCESS" else status)
            return
    text = status_message({"order_id": order_id, "status": "PENDING", "amount": amount, "pay_url": pay_url,
                           "payee_upi": payee}, pay_url, TERMINAL,
                          bot_cfg.get("expired_template") or bot_cfg.get("status_template"))
    await send_html(app, chat_id, text, f"Still pending - check /status {order_id}"
                     + (f"\nPayment link: {pay_url}" if pay_url else ""))


async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not allowed(update, context):
        return
    if context.args:  # direct form stays: /status <order_id|utr|txn_id>
        await status_lookup(update, context.args[0].strip(), None, cfg(context))
        return
    PENDING[update.effective_chat.id] = {"step": "status", "kind": None}
    rows = [[InlineKeyboardButton("Order ID", callback_data="st:order"),
             InlineKeyboardButton("UTR", callback_data="st:utr")],
            [InlineKeyboardButton("Cancel", callback_data="st:cancel")]]
    await update.message.reply_text("Search by what?", reply_markup=InlineKeyboardMarkup(rows))


async def status_lookup(update, q: str, kind: str | None = None, bot_cfg: dict | None = None):
    bot_cfg = bot_cfg or {}
    if not q:
        return
    txn_id = ORDER_TXNS.get(q) if kind != "utr" else None
    if not txn_id and kind != "utr":
        try:  # maybe it already is a transaction id
            data = await PG.payment_status(q)
            await reply_status(update, data["transaction"], bot_cfg=bot_cfg)
            return
        except PayGateError as exc:
            if exc.status != 404:
                await update.message.reply_text(exc.message)
                return
    if not txn_id:
        found = await PG.find_payment(q)
        if not found:
            hint = " (UTR search works once the gateway has confirmed the payment)" if kind == "utr" else ""
            await update.message.reply_text(f"No order found for {q}{hint}")
            await alog(update, "/status", "ERROR", error="not found")
            return
        txn_id = found["id"]
    try:
        data = await PG.payment_status(txn_id)
    except PayGateError as exc:
        await update.message.reply_text(exc.message)
        return
    await reply_status(update, data["transaction"], bot_cfg=bot_cfg)


async def reply_status(update: Update, txn: dict, pay_url: str | None = None, bot_cfg: dict | None = None):
    bot_cfg = bot_cfg or {}
    markup = None
    link = pay_url or txn.get("pay_url")
    order_id = txn.get("order_id") or ""
    if link and (txn.get("status") or "").upper() not in TERMINAL:
        UTR_LINKS[order_id] = link
        markup = InlineKeyboardMarkup([[InlineKeyboardButton("UTR submission", callback_data=f"utr:{order_id}")]])
    text = status_message(txn, pay_url, TERMINAL, bot_cfg.get("status_template"))
    try:
        await update.message.reply_text(text, parse_mode="HTML", reply_markup=markup,
                                        link_preview_options=LinkPreviewOptions(is_disabled=True))
    except BadRequest as exc:  # an admin template with invalid HTML: never lose the reply
        log.warning("status message rejected (%s); sending the built-in one", exc)
        await update.message.reply_text(status_message(txn, pay_url, TERMINAL), parse_mode="HTML",
                                        reply_markup=markup)
    status = (txn.get("status") or "").upper()
    result = "SUCCESS" if status == "SUCCESS" else ("FAILED" if status in TERMINAL else "CREATED")
    await alog(update, "/status", result, order_id=txn.get("order_id"), txn_id=txn.get("id"))


# ---------------------------------------------------------------- App

async def post_init(app: Application):
    try:
        await PG.login()
    except Exception as exc:
        log.warning("login failed: %s", exc)
    await fetch_config(app)
    # "/create_order" in the menu (underscore: Telegram forbids hyphens in menu commands).
    try:
        await app.bot.set_my_commands([
            BotCommand("create_order", "Create a Pay-In order"),
            BotCommand("status", "Check an order by ID"),
            BotCommand("help", "Show help"),
        ])
    except Exception as exc:
        log.warning("set_my_commands failed: %s", exc)
    app.bot_data["config_task"] = asyncio.create_task(config_loop(app))


async def post_shutdown(app: Application):
    task = app.bot_data.get("config_task")
    if task:
        task.cancel()
    await PG.close()


def main():
    token = resolve_token()
    app = (Application.builder().token(token)
           .post_init(post_init).post_shutdown(post_shutdown).build())
    app.bot_data["token"] = token
    # Telegram command names allow no hyphen, so "/create-order" is caught by the
    # Regex MessageHandler below; CommandHandler only registers the valid spellings.
    app.add_handler(CommandHandler(["start", "help"], cmd_help))
    app.add_handler(CommandHandler(["create", "create_order"], cmd_create))
    app.add_handler(MessageHandler(filters.Regex(r"^/(?:create-order|create_order|create)(?:@[A-Za-z0-9_]+)?(?:\s|$)"), cmd_create))
    app.add_handler(CommandHandler("status", cmd_status))
    app.add_handler(CallbackQueryHandler(on_gateway, pattern=r"^gw:"))
    app.add_handler(CallbackQueryHandler(on_status_kind, pattern=r"^st:"))
    app.add_handler(CallbackQueryHandler(on_utr, pattern=r"^utr:"))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_message))
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
