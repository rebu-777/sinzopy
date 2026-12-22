import asyncio
import logging
import os
from contextlib import suppress

from fastapi import FastAPI, Request
from pymongo import ASCENDING, DESCENDING, IndexModel
from starlette.middleware.cors import CORSMiddleware

from core import d128, db, client, new_id, now, to_money
from auth import hash_password, router as auth_router
from payments import router as payments_router
from payouts import router as payouts_router
from admin import router as admin_router
from members import router as members_router
from lobby import router as lobby_router
from catalog import router as catalog_router
from gaming import router as gaming_router
from bot import router as bot_router, admin_router as admin_bot_router
from gateways import GATEWAY_SEED
from transactions import reconcile_loop

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger("paygate")

INDEXES: dict[str, list[IndexModel]] = {
    "users": [
        IndexModel([("username", ASCENDING)], name="username_uq", unique=True),
        IndexModel([("email", ASCENDING)], name="email_uq", unique=True),
        IndexModel([("role", ASCENDING), ("status", ASCENDING)], name="role_status"),
        IndexModel([("created_at", DESCENDING)], name="created_desc"),
    ],
    "catalog_games": [
        IndexModel([("enabled", ASCENDING), ("provider", ASCENDING)], name="enabled_provider"),
        IndexModel([("game_type", ASCENDING)], name="game_type"),
        IndexModel([("category", ASCENDING)], name="category"),
        IndexModel([("game_name", ASCENDING)], name="game_name"),
    ],
    "withdrawal_requests": [
        IndexModel([("user_id", ASCENDING), ("created_at", DESCENDING)], name="user_created"),
        IndexModel([("status", ASCENDING), ("created_at", DESCENDING)], name="status_created"),
    ],
    "sessions": [
        IndexModel([("user_id", ASCENDING)], name="user"),
        IndexModel([("expires_at", ASCENDING)], name="ttl", expireAfterSeconds=7 * 86400),
    ],
    "payin_transactions": [
        IndexModel([("order_id", ASCENDING)], name="order_uq", unique=True),
        IndexModel([("gateway_id", ASCENDING), ("gateway_order_no", ASCENDING)], name="gw_ref_uq", unique=True,
                   partialFilterExpression={"gateway_order_no": {"$type": "string"}}),
        IndexModel([("user_id", ASCENDING), ("idempotency_key", ASCENDING)], name="idem_uq", unique=True),
        IndexModel([("user_id", ASCENDING), ("created_at", DESCENDING)], name="user_created"),
        IndexModel([("status", ASCENDING), ("created_at", DESCENDING)], name="status_created"),
        IndexModel([("gateway_id", ASCENDING), ("created_at", DESCENDING)], name="gw_created"),
        IndexModel([("created_at", DESCENDING)], name="created_desc"),
    ],
    "payout_transactions": [
        IndexModel([("order_id", ASCENDING)], name="order_uq", unique=True),
        IndexModel([("idempotency_key", ASCENDING)], name="idem_uq", unique=True),
        IndexModel([("gateway_id", ASCENDING), ("gateway_order_no", ASCENDING)], name="gw_ref_uq", unique=True,
                   partialFilterExpression={"gateway_order_no": {"$type": "string"}}),
        IndexModel([("status", ASCENDING), ("created_at", DESCENDING)], name="status_created"),
        IndexModel([("account_hash", ASCENDING), ("created_at", DESCENDING)], name="acct_created"),
        IndexModel([("created_at", DESCENDING)], name="created_desc"),
    ],
    "beneficiaries": [IndexModel([("account_hash", ASCENDING)], name="acct")],
    "webhook_events": [
        IndexModel([("dedupe_key", ASCENDING)], name="dedupe_uq", unique=True,
                   partialFilterExpression={"dedupe_key": {"$type": "string"}}),
        IndexModel([("gateway_id", ASCENDING), ("received_at", DESCENDING)], name="gw_received"),
    ],
    "transaction_status_history": [IndexModel([("txn_type", ASCENDING), ("txn_id", ASCENDING), ("created_at", ASCENDING)], name="txn")],
    "admin_audit_logs": [
        IndexModel([("created_at", DESCENDING)], name="created_desc"),
        IndexModel([("action", ASCENDING)], name="action"),
    ],
    "bot_logs": [
        IndexModel([("created_at", DESCENDING)], name="created_desc"),
        IndexModel([("chat_id", ASCENDING)], name="chat"),
        IndexModel([("result", ASCENDING)], name="result"),
    ],
}


async def ensure_indexes() -> None:
    for collection, models in INDEXES.items():
        for model in models:
            try:
                await db[collection].create_indexes([model])
            except Exception as exc:
                logger.error("ensure_indexes(%s.%s): %s", collection, model.document["name"], exc)


async def seed() -> None:
    for gw in GATEWAY_SEED:
        await db.payment_gateways.update_one({"_id": gw["_id"]}, {
            "$set": {k: v for k, v in gw.items() if k != "_id"},
            "$setOnInsert": {"enabled": False, "payin_enabled": gw["integrated"], "payout_enabled": gw["integrated"],
                             "api_status": "UNKNOWN", "last_check_at": None, "last_success_at": None,
                             "created_at": now()}}, upsert=True)
    await db.system_settings.update_one({"_id": "global"}, {"$setOnInsert": {
        "active_gateway_id": "gateway_1", "payin_min": d128(to_money("1")), "payin_max": d128(to_money("100000")),
        "payin_step": d128(to_money("100")), "payout_min": d128(to_money("100")), "payout_max": d128(to_money("200000")),
        "payout_daily_limit": d128(to_money("1000000")), "public_base_url": None, "currency": "INR", "created_at": now(),
        "bot_enabled": False, "bot_active_gateway_id": None, "bot_default_gateway_id": None,
        "bot_allowed_user_ids": [], "bot_allowed_chat_ids": [], "bot_poll_seconds": 30, "bot_last_seen_at": None}}, upsert=True)
    username = os.environ["ADMIN_USERNAME"].strip().lower()
    if not await db.users.find_one({"username": username}):
        await db.users.insert_one({
            "_id": new_id(), "full_name": "Administrator", "username": username, "email": os.environ["ADMIN_EMAIL"].lower(),
            "mobile": "", "role": "admin", "status": "ACTIVE", "password_hash": hash_password(os.environ["ADMIN_PASSWORD"]),
            "must_change_password": False, "mfa_enabled": False, "failed_logins": 0, "created_at": now(), "updated_at": now()})
        logger.info("Seeded admin user %s", username)


app = FastAPI(title="PayGate - Pay-In & Payout Management API", version="1.0.0")


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


for r in (auth_router, payments_router, payouts_router, admin_router, members_router, lobby_router, catalog_router, gaming_router,
          bot_router, admin_bot_router):
    app.include_router(r)


@app.get("/api/health")
async def health():
    await db.command("ping")
    return {"status": "ok", "time": now().isoformat()}


app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=os.environ.get("CORS_ORIGINS", "*").split(","),
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
async def startup():
    await seed()
    app.state.index_task = asyncio.create_task(ensure_indexes())
    app.state.reconcile_task = asyncio.create_task(reconcile_loop())


@app.on_event("shutdown")
async def shutdown():
    for t in (app.state.index_task, app.state.reconcile_task):
        t.cancel()
        with suppress(asyncio.CancelledError):
            await t
    client.close()
