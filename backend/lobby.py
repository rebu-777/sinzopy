import asyncio
import logging
import time

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from auth import require_admin
from core import audit, client_ip, db, decrypt, encrypt, mask, now, rate_limit
from gateways import valid_base_url

log = logging.getLogger("paygate.lobby")
router = APIRouter(prefix="/api", tags=["lobby"])

CACHE_TTL = 300
MAX_PROVIDERS = 12
MAX_PER_PROVIDER = 60
_cache: dict = {"at": 0, "data": None}
IMG_KEYS = ("image", "img", "icon", "game_icon", "thumbnail", "cover")


class GameApiIn(BaseModel):
    server_url: str | None = Field(default=None, max_length=200)
    agency_uid: str | None = Field(default=None, max_length=100)
    aes_key: str | None = Field(default=None, max_length=100)
    currency: str | None = Field(default=None, max_length=8)
    lang: str | None = Field(default=None, max_length=8)
    player_prefix: str | None = Field(default=None, max_length=12, pattern=r"^[a-z0-9]*$")


async def _cfg() -> dict | None:
    c = await db.system_settings.find_one({"_id": "game_api"})
    return c if c and c.get("server_url") and c.get("agency_uid") else None


def _cfg_out(c: dict | None) -> dict:
    c = c or {}
    return {"configured": bool(c.get("server_url") and c.get("agency_uid")), "server_url": c.get("server_url"),
            "agency_uid_masked": mask(c["agency_uid"]) if c.get("agency_uid") else None,
            "aes_key_set": bool(c.get("aes_key_enc")), "currency": c.get("currency") or "", "lang": c.get("lang") or "en", "player_prefix": c.get("player_prefix") or ""}


async def _get(client: httpx.AsyncClient, c: dict, path: str, extra: dict | None = None) -> list:
    params = {"agency_uid": c["agency_uid"], "lang": c.get("lang") or "en", **(extra or {})}
    if c.get("currency"):
        params["currency"] = c["currency"]
    r = await client.get(c["server_url"].rstrip("/") + path, params=params)
    r.raise_for_status()
    body = r.json()
    if body.get("code") not in (0, "0"):
        raise ValueError(body.get("msg") or f"code {body.get('code')}")
    return body.get("data") or []


async def _fetch(c: dict) -> dict:
    async with httpx.AsyncClient(timeout=12, follow_redirects=False) as client:
        provs = [p for p in await _get(client, c, "/game/providers") if p.get("status", 1) in (1, "1")][:MAX_PROVIDERS]
        results = await asyncio.gather(*[_get(client, c, "/game/list", {"code": p["code"]}) for p in provs], return_exceptions=True)
    games = []
    for p, res in zip(provs, results):
        if isinstance(res, Exception):
            log.warning("game list failed for %s: %s", p.get("code"), res)
            continue
        for g in [x for x in res if x.get("status", 1) in (1, "1")][:MAX_PER_PROVIDER]:
            item = {"game_uid": str(g.get("game_uid")), "game_name": g.get("game_name"), "game_type": (g.get("game_type") or "other").lower(),
                    "provider": p["code"], "provider_name": p.get("name") or p["code"]}
            img = next((g[k] for k in IMG_KEYS if isinstance(g.get(k), str) and g[k].startswith("https://")), None)
            if img:
                item["image"] = img
            games.append(item)
    return {"configured": True, "providers": [{"code": p["code"], "name": p.get("name") or p["code"]} for p in provs], "games": games}


@router.get("/lobby")
async def lobby(request: Request):
    rate_limit(f"lobby:{client_ip(request)}", 60, 60)
    from catalog import public_lobby
    if await db.catalog_games.count_documents({}, limit=1):
        return await public_lobby()
    c = await _cfg()
    if not c:
        return {"configured": False, "providers": [], "games": []}
    if _cache["data"] and time.time() - _cache["at"] < CACHE_TTL:
        return _cache["data"]
    try:
        data = await _fetch(c)
    except Exception as exc:
        log.warning("lobby fetch failed: %s", exc)
        if _cache["data"]:
            return _cache["data"]
        _cache.update(at=time.time() - CACHE_TTL + 45, data={"configured": True, "providers": [], "games": [], "error": True})
        return _cache["data"]
    _cache.update(at=time.time(), data=data)
    return data


@router.get("/admin/game-api")
async def get_game_api(admin: dict = Depends(require_admin)):
    return _cfg_out(await db.system_settings.find_one({"_id": "game_api"}))


@router.put("/admin/game-api")
async def set_game_api(body: GameApiIn, request: Request, admin: dict = Depends(require_admin)):
    upd = {}
    if body.server_url is not None:
        url = body.server_url.strip().rstrip("/")
        if url and (not valid_base_url(url) or not url.startswith("https://")):
            raise HTTPException(400, "Server URL must start with https://")
        upd["server_url"] = url or None
    if body.agency_uid is not None and body.agency_uid.strip():
        upd["agency_uid"] = body.agency_uid.strip()
    if body.aes_key is not None and body.aes_key.strip():
        upd["aes_key_enc"] = encrypt(body.aes_key.strip())
    if body.currency is not None:
        upd["currency"] = body.currency.strip().upper()
    if body.lang is not None:
        upd["lang"] = body.lang.strip().lower() or "en"
    if body.player_prefix is not None:
        upd["player_prefix"] = body.player_prefix.strip()
    upd["updated_at"] = now()
    await db.system_settings.update_one({"_id": "game_api"}, {"$set": upd}, upsert=True)
    _cache.update(at=0, data=None)
    await audit(admin, "game_api.update", "settings", "game_api", {k: ("set" if k in ("agency_uid", "aes_key_enc") else v) for k, v in upd.items() if k != "updated_at"}, request)
    return _cfg_out(await db.system_settings.find_one({"_id": "game_api"}))


@router.post("/admin/game-api/test")
async def test_game_api(request: Request, admin: dict = Depends(require_admin)):
    c = await _cfg()
    if not c:
        raise HTTPException(400, "Save the server URL and agency ID first")
    try:
        data = await _fetch(c)
    except Exception as exc:
        return {"ok": False, "message": "Could not reach the game server or it rejected the credentials"}
    _cache.update(at=time.time(), data=data)
    return {"ok": True, "providers": len(data["providers"]), "games": len(data["games"])}
