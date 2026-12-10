import io
import base64
import secrets
from datetime import timedelta

import bcrypt
import jwt
import pyotp
import qrcode
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from core import (APP_ENV, JWT_SECRET, audit, client_ip, db, decrypt, encrypt, new_id, now, rate_limit,
                  serialize, validate_password)

router = APIRouter(prefix="/api/auth", tags=["auth"])

SESSION_COOKIE = "pg_session"
CSRF_COOKIE = "pg_csrf"
SESSION_HOURS = {"admin": 8, "user": 12}
MAX_FAILED = 5
LOCK_MINUTES = 15
USER_PUBLIC_DROP = ("password_hash", "mfa_secret_enc", "mfa_pending_secret_enc", "failed_logins", "locked_until")


def hash_password(pw: str) -> str:
    return bcrypt.hashpw(pw.encode(), bcrypt.gensalt(rounds=12)).decode()


def verify_password(pw: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(pw.encode(), hashed.encode())
    except ValueError:
        return False


APPROVAL_MSG = {
    "PENDING_APPROVAL": "Your account is waiting for administrator approval.",
    "REJECTED": "Your registration was not approved. Contact support for help.",
    "SUSPENDED": "Your account is suspended. Contact support for help.",
}


def approval_of(user: dict) -> str:
    return user.get("approval") or "APPROVED"


def public_user(user: dict) -> dict:
    out = serialize(user, drop=USER_PUBLIC_DROP)
    out["approval"] = approval_of(user)
    out["signup_source"] = user.get("signup_source", "admin")
    out.pop("approval_history", None)
    return out


def _set_cookies(response: Response, token: str, hours: int):
    secure = True
    response.set_cookie(SESSION_COOKIE, token, max_age=hours * 3600, httponly=True, secure=secure, samesite="lax", path="/")



async def _load_session(request: Request) -> tuple[dict, dict]:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        auth = request.headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            token = auth[7:]
    if not token:
        raise HTTPException(401, "Not authenticated")
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(401, "Session expired. Please sign in again.")
    session = await db.sessions.find_one({"_id": payload.get("jti"), "revoked": False})
    if not session or session["expires_at"].replace(tzinfo=now().tzinfo) < now():
        raise HTTPException(401, "Session expired. Please sign in again.")
    user = await db.users.find_one({"_id": payload.get("sub")})
    if not user:
        raise HTTPException(401, "Not authenticated")
    if user["status"] != "ACTIVE":
        await db.sessions.update_many({"user_id": user["_id"]}, {"$set": {"revoked": True}})
        raise HTTPException(403, f"Your account is {user['status'].lower()}. Contact your administrator.")
    if approval_of(user) in ("REJECTED", "SUSPENDED"):
        await db.sessions.update_many({"user_id": user["_id"]}, {"$set": {"revoked": True}})
        raise HTTPException(403, APPROVAL_MSG[approval_of(user)])
    return user, session


def _check_csrf(request: Request, expected: str):
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    if request.cookies.get(SESSION_COOKIE) is None:
        return  # bearer-token clients are not CSRF-exposed
    header = request.headers.get("x-csrf-token")
    if not header or not secrets.compare_digest(expected, header):
        raise HTTPException(403, "CSRF validation failed. Refresh the page and try again.")


async def get_current_user(request: Request) -> dict:
    user, session = await _load_session(request)
    csrf = session.get("csrf")
    if not csrf:
        csrf = secrets.token_urlsafe(32)
        await db.sessions.update_one({"_id": session["_id"]}, {"$set": {"csrf": csrf}})
    _check_csrf(request, csrf)
    request.state.csrf = csrf
    request.state.session_id = session["_id"]
    return user


async def require_admin(user: dict = Depends(get_current_user)) -> dict:
    if user.get("role") != "admin":
        raise HTTPException(403, "Administrator access required")
    return user


async def require_user(user: dict = Depends(get_current_user)) -> dict:
    if user.get("role") != "user":
        raise HTTPException(403, "This action is only available to normal users")
    return user


async def require_approved(user: dict = Depends(require_user)) -> dict:
    ap = approval_of(user)
    if ap != "APPROVED":
        raise HTTPException(403, APPROVAL_MSG[ap])
    return user


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)
    mfa_code: str | None = Field(default=None, max_length=10)


class ChangePasswordIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class MfaCodeIn(BaseModel):
    code: str = Field(min_length=6, max_length=10)


class MfaDisableIn(BaseModel):
    password: str = Field(min_length=1, max_length=128)
    code: str = Field(min_length=6, max_length=10)


def verify_totp(user: dict, code: str | None) -> bool:
    if not code or not user.get("mfa_secret_enc"):
        return False
    return pyotp.TOTP(decrypt(user["mfa_secret_enc"])).verify(code.strip(), valid_window=1)


@router.post("/login")
async def login(body: LoginIn, request: Request, response: Response):
    ident = body.username.strip().lower()
    ip = client_ip(request)
    rate_limit(f"login-ip:{ip}", 20, 60)
    rate_limit(f"login-user:{ident}", 10, 60)
    user = await db.users.find_one({"$or": [{"username": ident}, {"email": ident}]})
    generic = HTTPException(401, "Invalid username or password")
    if not user:
        verify_password(body.password, "$2b$12$" + "x" * 53)
        raise generic
    locked = user.get("locked_until")
    if locked and locked.replace(tzinfo=now().tzinfo) > now():
        raise HTTPException(423, "Too many failed attempts. Try again in a few minutes.")
    if not verify_password(body.password, user["password_hash"]):
        fails = user.get("failed_logins", 0) + 1
        upd = {"failed_logins": fails}
        if fails >= MAX_FAILED:
            upd = {"failed_logins": 0, "locked_until": now() + timedelta(minutes=LOCK_MINUTES)}
        await db.users.update_one({"_id": user["_id"]}, {"$set": upd})
        await audit(user, "auth.login_failed", "user", user["_id"], {"reason": "bad_password"}, request)
        raise generic
    if user["status"] != "ACTIVE":
        raise HTTPException(403, f"Your account is {user['status'].lower()}. Contact your administrator.")
    if approval_of(user) in ("REJECTED", "SUSPENDED"):
        raise HTTPException(403, APPROVAL_MSG[approval_of(user)])
    if user.get("mfa_enabled"):
        if not body.mfa_code:
            return {"mfa_required": True}
        if not verify_totp(user, body.mfa_code):
            await audit(user, "auth.mfa_failed", "user", user["_id"], None, request)
            raise HTTPException(401, "Invalid authentication code")
    hours = SESSION_HOURS.get(user["role"], 8)
    jti = new_id()
    csrf = secrets.token_urlsafe(32)
    await db.sessions.insert_one({
        "_id": jti, "user_id": user["_id"], "role": user["role"], "ip": ip, "csrf": csrf,
        "user_agent": request.headers.get("user-agent", "")[:300], "created_at": now(),
        "expires_at": now() + timedelta(hours=hours), "revoked": False,
    })
    token = jwt.encode({"sub": user["_id"], "jti": jti, "role": user["role"], "exp": now() + timedelta(hours=hours)}, JWT_SECRET, algorithm="HS256")
    await db.users.update_one({"_id": user["_id"]}, {"$set": {"failed_logins": 0, "locked_until": None, "last_login_at": now()}})
    _set_cookies(response, token, hours)
    await audit(user, "auth.login", "user", user["_id"], None, request)
    return {"user": public_user(user), "csrf_token": csrf, "token": token if APP_ENV != "production" else None}


@router.post("/logout")
async def logout(request: Request, response: Response):
    try:
        user, session = await _load_session(request)
        await db.sessions.update_one({"_id": session["_id"]}, {"$set": {"revoked": True}})
        await audit(user, "auth.logout", "user", user["_id"], None, request)
    except HTTPException:
        pass
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")
    return {"ok": True}


@router.get("/me")
async def me(request: Request, user: dict = Depends(get_current_user)):
    return {**public_user(user), "csrf_token": request.state.csrf}


@router.post("/change-password")
async def change_password(body: ChangePasswordIn, request: Request, user: dict = Depends(get_current_user)):
    rate_limit(f"chpw:{user['_id']}", 5, 60)
    if not verify_password(body.current_password, user["password_hash"]):
        raise HTTPException(400, "Current password is incorrect")
    validate_password(body.new_password)
    if body.new_password == body.current_password:
        raise HTTPException(400, "New password must be different")
    await db.users.update_one({"_id": user["_id"]}, {"$set": {"password_hash": hash_password(body.new_password), "must_change_password": False, "updated_at": now()}})
    await db.sessions.update_many({"user_id": user["_id"], "_id": {"$ne": request.state.session_id}}, {"$set": {"revoked": True}})
    await audit(user, "auth.password_changed", "user", user["_id"], None, request)
    return {"ok": True}


@router.post("/mfa/setup")
async def mfa_setup(request: Request, user: dict = Depends(require_admin)):
    if user.get("mfa_enabled"):
        raise HTTPException(400, "MFA is already enabled")
    secret = pyotp.random_base32()
    await db.users.update_one({"_id": user["_id"]}, {"$set": {"mfa_pending_secret_enc": encrypt(secret)}})
    uri = pyotp.TOTP(secret).provisioning_uri(name=user["username"], issuer_name="PayGate Admin")
    buf = io.BytesIO()
    qrcode.make(uri).save(buf, format="PNG")
    return {"secret": secret, "otpauth_uri": uri, "qr": "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()}


@router.post("/mfa/enable")
async def mfa_enable(body: MfaCodeIn, request: Request, user: dict = Depends(require_admin)):
    pending = user.get("mfa_pending_secret_enc")
    if not pending or not pyotp.TOTP(decrypt(pending)).verify(body.code.strip(), valid_window=1):
        raise HTTPException(400, "Invalid code. Scan the QR again and retry.")
    await db.users.update_one({"_id": user["_id"]}, {"$set": {"mfa_enabled": True, "mfa_secret_enc": pending, "mfa_pending_secret_enc": None, "updated_at": now()}})
    await audit(user, "auth.mfa_enabled", "user", user["_id"], None, request)
    return {"ok": True}


@router.post("/mfa/disable")
async def mfa_disable(body: MfaDisableIn, request: Request, user: dict = Depends(require_admin)):
    if not verify_password(body.password, user["password_hash"]) or not verify_totp(user, body.code):
        raise HTTPException(400, "Password or code is incorrect")
    await db.users.update_one({"_id": user["_id"]}, {"$set": {"mfa_enabled": False, "mfa_secret_enc": None, "updated_at": now()}})
    await audit(user, "auth.mfa_disabled", "user", user["_id"], None, request)
    return {"ok": True}
