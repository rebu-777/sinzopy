"""Ensure an admin exists in a given DB with a known password.

Usage: python ensure_admin.py <db_name> <username> <email> <mobile> <full_name> <password>

Idempotent: if the username exists, resets its password; otherwise creates it
with a UUID string _id (matching what the app's login issues into the JWT).
"""
import asyncio
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from auth import hash_password  # noqa: E402
from core import client  # noqa: E402
from core import now, validate_password  # noqa: E402


async def main():
    db_name, username, email, mobile, full_name, password = sys.argv[1:7]
    validate_password(password)
    db = client[db_name]
    ident = username.strip().lower()
    existing = await db.users.find_one({"$or": [{"username": ident}, {"email": email}]})
    if existing:
        await db.users.update_one(
            {"_id": existing["_id"]},
            {"$set": {"password_hash": hash_password(password), "failed_logins": 0,
                      "locked_until": None, "status": "ACTIVE", "updated_at": now()}},
        )
        action = "password reset"
    else:
        await db.users.insert_one({
            "_id": str(uuid.uuid4()), "full_name": full_name, "username": ident,
            "email": email, "mobile": mobile, "role": "admin", "status": "ACTIVE",
            "password_hash": hash_password(password), "must_change_password": False,
            "mfa_enabled": False, "failed_logins": 0, "locked_until": None,
            "created_at": now(), "updated_at": now(),
        })
        action = "created"
    # revoke stale sessions for this identity
    uid = (existing or await db.users.find_one({"username": ident}))["_id"]
    await db.sessions.update_many({"user_id": uid}, {"$set": {"revoked": True}})
    print(f"{action}: {ident} in {db_name} (_id={uid}, _id type={type(uid).__name__})")


if __name__ == "__main__":
    asyncio.run(main())
