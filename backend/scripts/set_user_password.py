"""Set a known password on an existing user (local dev only). Usage: set_user_password.py <username> <password>"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from auth import hash_password  # noqa: E402
from core import db, now, validate_password  # noqa: E402


async def main(username: str, password: str):
    validate_password(password)
    res = await db.users.update_one(
        {"username": username.lower()},
        {"$set": {"password_hash": hash_password(password), "failed_logins": 0,
                  "locked_until": None, "status": "ACTIVE", "updated_at": now()}},
    )
    if not res.matched_count:
        sys.exit(f"User {username} not found")
    await db.sessions.update_many({"user_id": {"$exists": True}}, {"$set": {"revoked": True}})
    print(f"Password set for {username}; user sessions revoked.")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1], sys.argv[2]))
