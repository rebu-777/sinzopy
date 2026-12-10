import re
from datetime import datetime

from fastapi import HTTPException

SORTABLE = {"created_at", "updated_at", "amount", "status", "order_id", "username"}


def parse_dt(value: str | None):
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(400, f"Invalid date: {value}")


def txn_filter(q: str | None = None, status: str | None = None, gateway_id: str | None = None,
               date_from: str | None = None, date_to: str | None = None, user_id: str | None = None) -> dict:
    f: dict = {}
    if user_id:
        f["user_id"] = user_id
    if status:
        f["status"] = {"$in": [s.strip().upper() for s in status.split(",") if s.strip()]}
    if gateway_id:
        f["gateway_id"] = gateway_id
    start, end = parse_dt(date_from), parse_dt(date_to)
    if start or end:
        f["created_at"] = {}
        if start:
            f["created_at"]["$gte"] = start
        if end:
            f["created_at"]["$lte"] = end
    if q:
        rx = {"$regex": re.escape(q.strip()), "$options": "i"}
        f["$or"] = [{"_id": rx}, {"order_id": rx}, {"username": rx}, {"gateway_order_no": rx}, {"utr": rx},
                    {"beneficiary_name": rx}, {"reference": rx}]
    return f


def sort_spec(sort: str | None, order: str | None):
    field = sort if sort in SORTABLE else "created_at"
    return [(field, 1 if order == "asc" else -1)]
