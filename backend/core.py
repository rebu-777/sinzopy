import os
import re
import time
import uuid
import hashlib
import logging
import secrets
from collections import defaultdict, deque
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP, InvalidOperation
from pathlib import Path

from bson.decimal128 import Decimal128
from cryptography.fernet import Fernet
from dotenv import load_dotenv
from fastapi import HTTPException, Request
from motor.motor_asyncio import AsyncIOMotorClient

load_dotenv(Path(__file__).parent / ".env")

logger = logging.getLogger("paygate")

client = AsyncIOMotorClient(os.environ["MONGO_URL"])
db = client[os.environ["DB_NAME"]]

JWT_SECRET = os.environ["JWT_SECRET"]
APP_ENV = os.environ.get("APP_ENV", "development")
_fernet = Fernet(os.environ["ENCRYPTION_KEY"].encode())

PAYIN_STATUSES = ["CREATED", "INITIATED", "PENDING", "SUCCESS", "FAILED", "EXPIRED", "CANCELLED", "REFUNDED"]
PAYOUT_STATUSES = ["CREATED", "INITIATED", "PROCESSING", "SUCCESS", "FAILED", "REVERSED", "CANCELLED"]
PAYIN_OPEN = ["CREATED", "INITIATED", "PENDING"]
PAYOUT_OPEN = ["CREATED", "INITIATED", "PROCESSING"]


def now() -> datetime:
    return datetime.now(timezone.utc)


def new_id() -> str:
    return str(uuid.uuid4())


def gen_order_id(prefix: str) -> str:
    return f"{prefix}{now().strftime('%Y%m%d%H%M%S')}{secrets.token_hex(4).upper()}"


def to_money(value) -> Decimal:
    try:
        d = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        raise HTTPException(400, "Invalid amount")
    if not d.is_finite():
        raise HTTPException(400, "Invalid amount")
    if d.as_tuple().exponent < -2:
        raise HTTPException(400, "Amount can have at most two decimal places")
    return d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def gw_money(value) -> Decimal:
    """Amount reported by a gateway (may carry extra decimals, e.g. 35.0000)."""
    return Decimal(str(value).strip()).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def d128(value: Decimal) -> Decimal128:
    return Decimal128(value.quantize(Decimal("0.01")))


def money_str(value) -> str:
    if value is None:
        return "0.00"
    if isinstance(value, Decimal128):
        value = value.to_decimal()
    return str(Decimal(str(value)).quantize(Decimal("0.01")))


def iso(dt):
    if isinstance(dt, datetime):
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.isoformat()
    return dt


def serialize(doc: dict | None, drop: tuple = ()) -> dict | None:
    """Convert a Mongo document to JSON-safe dict (_id -> id)."""
    if doc is None:
        return None
    out = {}
    for k, v in doc.items():
        if k in drop:
            continue
        key = "id" if k == "_id" else k
        if isinstance(v, Decimal128):
            out[key] = money_str(v)
        elif isinstance(v, datetime):
            out[key] = iso(v)
        elif isinstance(v, dict):
            out[key] = serialize(v)
        elif isinstance(v, list):
            out[key] = [serialize(i) if isinstance(i, dict) else iso(i) for i in v]
        else:
            out[key] = v
    return out


def encrypt(value: str) -> str:
    return _fernet.encrypt(value.encode()).decode()


def decrypt(token: str) -> str:
    return _fernet.decrypt(token.encode()).decode()


def mask(value: str, keep: int = 4) -> str:
    if not value:
        return ""
    return "•" * max(len(value) - keep, 2) + value[-keep:]


def sha256(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[-1].strip()
    return request.client.host if request.client else "unknown"


_hits: dict[str, deque] = defaultdict(deque)


def rate_limit(key: str, limit: int, window: int) -> None:
    t = time.monotonic()
    q = _hits[key]
    while q and q[0] <= t - window:
        q.popleft()
    if len(q) >= limit:
        raise HTTPException(429, "Too many requests. Please wait a moment and try again.")
    q.append(t)


async def audit(actor: dict | None, action: str, target_type: str, target_id: str | None, details: dict | None = None, request: Request | None = None):
    await db.admin_audit_logs.insert_one({
        "_id": new_id(),
        "actor_id": actor.get("_id") if actor else None,
        "actor_username": actor.get("username") if actor else "system",
        "actor_role": actor.get("role") if actor else "system",
        "action": action,
        "target_type": target_type,
        "target_id": target_id,
        "details": details or {},
        "ip": client_ip(request) if request else None,
        "created_at": now(),
    })


async def record_status(txn_type: str, txn_id: str, from_status: str | None, to_status: str, source: str, gateway_status: str | None = None, note: str | None = None):
    await db.transaction_status_history.insert_one({
        "_id": new_id(),
        "txn_type": txn_type,
        "txn_id": txn_id,
        "from_status": from_status,
        "to_status": to_status,
        "gateway_status": gateway_status,
        "source": source,
        "note": note,
        "created_at": now(),
    })


async def get_settings() -> dict:
    return await db.system_settings.find_one({"_id": "global"}) or {}


USERNAME_RE = re.compile(r"^[a-z0-9_.-]{3,32}$")
MOBILE_RE = re.compile(r"^\+?[0-9]{10,15}$")
IFSC_RE = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")
ACCOUNT_RE = re.compile(r"^[0-9]{6,20}$")


def validate_password(pw: str) -> None:
    if len(pw) < 8 or not re.search(r"[A-Za-z]", pw) or not re.search(r"[0-9]", pw):
        raise HTTPException(400, "Password must be at least 8 characters and contain letters and numbers")
