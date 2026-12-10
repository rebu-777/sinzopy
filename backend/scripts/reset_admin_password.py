"""Server-side admin recovery: python backend/scripts/reset_admin_password.py <username> <new-password>"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from auth import hash_password  # noqa: E402
from core import audit, db, now, validate_password  # noqa: E402


async def main(username: str, password: str):
    validate_password(password)
    res = await db.users.update_one({"username": username.lower(), "role": "admin"},
                                    {"$set": {"password_hash": hash_password(password), "failed_logins": 0, "locked_until": None, "updated_at": now()}})
    if not res.matched_count:
        sys.exit(f"Admin {username} not found")
    await db.sessions.update_many({}, {"$set": {"revoked": True}})
    await audit(None, "auth.admin_password_recovered", "user", username, {"via": "cli"})
    print("Password reset; all sessions revoked.")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1], sys.argv[2]))
