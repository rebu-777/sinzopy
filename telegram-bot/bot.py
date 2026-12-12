"""PayGate Telegram bot service: /create-order, /status, /help."""
import asyncio
import logging
import os
import time
import uuid

from dotenv import load_dotenv
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (Application, CallbackQueryHandler, CommandHandler, ContextTypes,
                          MessageHandler, filters)

from paygate import (TERMINAL, PayGate, PayGateError, final_message, order_message, parse_amount,
                     pick_gateway, watch_interval)

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("paygate-bot")

PG = PayGate(os.environ.get("PAYGATE_BASE_URL", "http://127.0.0.1:8001"), os.environ["BOT_API_KEY"],
             os.environ["BOT_USERNAME"], os.environ["BOT_PASSWORD"])

PENDING: dict[int, dict] = {}    # chat_id -> {"step": "amount"|"gateway", "amount": str, "idem": uuid}
ORDER_TXNS: dict[str, str] = {}  # order_id -> transaction id
WATCHING: set[asyncio.Task] = set()

HELP = ("PayGate bot\n\n"
        "/create-order - create a Pay-In order\n"
        "/status <order_id> - check an order\n"
        "/help - this message")


def cfg(context) -> dict:
    return context.application.bot_data.get("cfg") or {}


def allowed(update, context) -> bool:
    """bot_enabled and the Telegram user/chat must be allowed; otherwise stay SILENT."""
    c = cfg(context)
    if not c.get("enabled"):
        return False
    user, chat = update.effective_user, update.effective_chat
    if user is None or str(user.id) not in {str(i) for i in c.get("allowed_user_ids") or []}:
        return False
    chats = {str(i) for i in c.get("allowed_chat_ids") or []}
    return not chats or str(chat.id) in chats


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


# ---------------------------------------------------------------- Commands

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
    PENDING[update.effective_chat.id] = {"step": "amount", "idem": str(uuid.uuid4())}
    await update.message.reply_text(f"Amount? (₹{c.get('payin_min')} – ₹{c.get('payin_max')})")


async def on_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not allowed(update, context):
        return
    st = PENDING.get(update.effective_chat.id)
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
    await q.edit_message_text(order_message(order_id, st["amount"], txn, data.get("pay_url")))
    await alog(update, "/create-order", "CREATED", order_id=order_id, txn_id=txn["id"],
               gateway_id=gw, amount=st["amount"])
    task = asyncio.create_task(watch(context.application, chat_id, order_id, txn["id"], st["amount"],
                                    txn.get("payee_upi"), data.get("pay_url")))
    WATCHING.add(task)
    task.add_done_callback(WATCHING.discard)


async def watch(app: Application, chat_id: int, order_id: str, txn_id: str, amount: str,
                payee: str | None, pay_url: str | None):
    deadline = time.monotonic() + 600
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
            await app.bot.send_message(chat_id, final_message(order_id, amount, txn, payee, pay_url))
            await PG.log(chat_id=str(chat_id), command="/create-order", order_id=order_id, txn_id=txn_id,
                         amount=amount, result="SUCCESS" if status == "SUCCESS" else "FAILED",
                         error=None if status == "SUCCESS" else status)
            return
    await app.bot.send_message(chat_id, f"Still pending - use /status {order_id}")


async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not allowed(update, context):
        return
    if not context.args:
        await update.message.reply_text("Usage: /status <order_id>")
        return
    q = context.args[0].strip()
    txn_id = ORDER_TXNS.get(q)
    if not txn_id:
        try:  # maybe it already is a transaction id
            data = await PG.payment_status(q)
            await reply_status(update, data["transaction"])
            return
        except PayGateError as exc:
            if exc.status != 404:
                await update.message.reply_text(exc.message)
                return
        found = await PG.find_payment(q)
        if not found:
            await update.message.reply_text(f"No order found for {q}")
            await alog(update, "/status", "ERROR", error="not found")
            return
        txn_id = found["id"]
    try:
        data = await PG.payment_status(txn_id)
    except PayGateError as exc:
        await update.message.reply_text(exc.message)
        return
    await reply_status(update, data["transaction"])


async def reply_status(update: Update, txn: dict):
    status = (txn.get("status") or "").upper()
    lines = [f"Order {txn.get('order_id')}: {status}", f"Amount: Rs {txn.get('amount')}"]
    if txn.get("payee_upi"):
        lines.append(f"UPI: {txn['payee_upi']}")
    if txn.get("utr"):
        lines.append(f"UTR: {txn['utr']}")
    await update.message.reply_text("\n".join(lines))
    result = "SUCCESS" if status == "SUCCESS" else ("FAILED" if status in TERMINAL else "CREATED")
    await alog(update, "/status", result, order_id=txn.get("order_id"), txn_id=txn.get("id"))


# ---------------------------------------------------------------- App

async def post_init(app: Application):
    try:
        await PG.login()
    except Exception as exc:
        log.warning("login failed: %s", exc)
    await fetch_config(app)
    app.bot_data["config_task"] = asyncio.create_task(config_loop(app))


async def post_shutdown(app: Application):
    task = app.bot_data.get("config_task")
    if task:
        task.cancel()
    await PG.close()


def main():
    app = (Application.builder().token(os.environ["BOT_TOKEN"])
           .post_init(post_init).post_shutdown(post_shutdown).build())
    # Telegram command names allow no hyphen: "/create-order" arrives as command "create".
    app.add_handler(CommandHandler(["start", "help"], cmd_help))
    app.add_handler(CommandHandler(["create", "create_order"], cmd_create))
    app.add_handler(CommandHandler("status", cmd_status))
    app.add_handler(CallbackQueryHandler(on_gateway, pattern=r"^gw:"))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_message))
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
