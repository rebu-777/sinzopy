"""Game catalog: the admin-controlled list of games the lobby serves.

Games are seeded from the provider's game list (see scripts/seed_game_catalog.py)
and can then be enabled/disabled, categorised, or featured from the admin panel.
The public lobby reads this catalog instead of calling the provider on every visit.
"""
import math
import re
import time as _time

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from auth import require_admin
from core import audit, db, now, rate_limit
from lobby import _cfg as lobby_cfg

import logging

log = logging.getLogger("paygate.catalog")
router = APIRouter(prefix="/api", tags=["catalog"])

DEFAULT_CATEGORIES = [
    {"slug": "slots", "label": "Slots", "game_type": "slot", "order": 10},
    {"slug": "live-casino", "label": "Live Casino", "game_type": "casino live", "order": 20},
    {"slug": "fishing", "label": "Fishing", "game_type": "fish", "order": 30},
    {"slug": "sports", "label": "Sports", "game_type": "sports", "order": 40},
    {"slug": "table", "label": "Table Games", "game_type": "table", "order": 50},
    {"slug": "crash", "label": "Crash", "game_type": "crash", "order": 60},
    {"slug": "arcade", "label": "Arcade", "game_type": "arcade", "order": 70},
]

_cache = {"at": 0, "data": None}
CACHE_TTL = 60
SORTS = {"name": ("game_name", 1), "provider": ("provider", 1), "newest": ("created_at", -1)}

IMAGE_EXT = (".webp", ".png", ".jpg", ".jpeg")


TYPE_ALIASES = {
    "casinolive": "casino live", "live casino": "casino live", "live": "casino live", "live dealer": "casino live",
    "slots": "slot", "video slot": "slot", "video slots": "slot", "slot machine": "slot", "slot machines": "slot",
    "jackpot": "slot", "scratch card": "arcade", "lottery": "arcade", "instant win": "arcade",
    "sport": "sports", "sportsbook": "sports", "esports": "sports", "sport game": "sports",
    "fish game": "fish", "fishing": "fish", "fish hunter": "fish",
    "board": "table", "poker": "table", "blackjack": "table", "roulette": "table", "baccarat": "table",
    "dice": "table", "card": "table", "cards": "table", "table game": "table",
    "aviator": "crash", "crash game": "crash", "mini game": "arcade", "arcade game": "arcade",
}


def norm_type(value: str | None) -> str:
    """'Slot Game' -> 'slot', 'CasinoLive' -> 'casino live', 'Video Slots' -> 'slot'."""
    t = re.sub(r"[^a-z0-9]+", " ", str(value or "other").lower()).strip()
    t = re.sub(r"\b(game|games)\b", "", t).strip()
    t = re.sub(r"\s+", " ", t)
    return TYPE_ALIASES.get(t, TYPE_ALIASES.get(t.replace(" ", ""), t)) or "other"


def image_url(game_uid: str, has_image: bool) -> str | None:
    return f"/games/{game_uid}.webp" if has_image else None


def game_out(g: dict) -> dict:
    return {"game_uid": g["_id"], "game_name": g.get("game_name"), "game_type": g.get("game_type") or "other",
            "provider": g.get("provider"), "provider_name": g.get("provider_name") or g.get("provider"),
            "category": g.get("category"), "enabled": bool(g.get("enabled", True)), "featured": bool(g.get("featured")),
            "image": g.get("image") if g.get("has_image") else None, "has_image": bool(g.get("has_image")),
            "rtp": g.get("rtp")}


# ------------------------------------------------------------ Public lobby

async def public_lobby() -> dict:
    if _cache["data"] is not None and _time.time() - _cache["at"] < CACHE_TTL:
        return _cache["data"]
    games = await db.catalog_games.find({"enabled": True}, {"game_name": 1, "game_type": 1, "provider": 1, "provider_name": 1,
                                                           "category": 1, "has_image": 1, "image": 1, "featured": 1}).to_list(None)
    out = []
    for g in games:
        item = {"game_uid": g["_id"], "game_name": g.get("game_name"), "game_type": g.get("game_type") or "other",
                "provider": g.get("provider"), "provider_name": g.get("provider_name") or g.get("provider"),
                "category": g.get("category")}
        if g.get("has_image") and g.get("image"):
            item["image"] = g["image"]
        out.append(item)
    prov = {}
    for g in out:
        p = prov.setdefault(g["provider"], {"code": g["provider"], "name": g["provider_name"], "count": 0})
        p["count"] += 1
    cats = await db.catalog_categories.find({}).sort("order", 1).to_list(200)
    data = {"configured": True, "source": "catalog", "providers": sorted(prov.values(), key=lambda p: -p["count"]),
            "games": out, "categories": [{"slug": c["_id"], "label": c["label"], "count": sum(1 for g in out if g["category"] == c["_id"])} for c in cats],
            "total": len(out)}
    _cache.update(at=_time.time(), data=data)
    return data


def invalidate():
    _cache.update(at=0, data=None)


# ------------------------------------------------------------ Admin: catalog

async def _seed_categories():
    if await db.catalog_categories.count_documents({}):
        return
    for c in DEFAULT_CATEGORIES:
        await db.catalog_categories.update_one({"_id": c["slug"]}, {"$setOnInsert": {**c, "created_at": now()}}, upsert=True)


@router.get("/admin/catalog")
async def list_catalog(admin: dict = Depends(require_admin), q: str = "", provider: str = "", category: str = "",
                       game_type: str = "", enabled: str = "", page: int = 1, page_size: int = 50, sort: str = "name"):
    await _seed_categories()
    flt: dict = {}
    if q.strip():
        flt["$or"] = [{"game_name": {"$regex": re.escape(q.strip()), "$options": "i"}}, {"provider_name": {"$regex": re.escape(q.strip()), "$options": "i"}}]
    if provider:
        flt["provider"] = provider
    if category:
        flt["category"] = category
    if game_type:
        flt["game_type"] = game_type
    if enabled in ("0", "1"):
        flt["enabled"] = enabled == "1"
    page, page_size = max(1, int(page)), min(200, max(1, int(page_size)))
    field, direction = SORTS.get(sort, SORTS["name"])
    total = await db.catalog_games.count_documents(flt)
    rows = await db.catalog_games.find(flt).sort(field, direction).skip((page - 1) * page_size).limit(page_size).to_list(page_size)
    return {"items": [game_out(g) for g in rows], "total": total, "page": page, "page_size": page_size,
            "pages": max(1, math.ceil(total / page_size))}


class GamePatch(BaseModel):
    enabled: bool | None = None
    featured: bool | None = None
    category: str | None = Field(default=None, max_length=40)


async def _game(uid: str) -> dict:
    g = await db.catalog_games.find_one({"_id": uid})
    if not g:
        raise HTTPException(404, "Game not found")
    return g


@router.get("/admin/catalog/{game_uid}")
async def get_game(game_uid: str, admin: dict = Depends(require_admin)):
    return game_out(await _game(game_uid))


@router.patch("/admin/catalog/{game_uid}")
async def patch_game(game_uid: str, body: GamePatch, request: Request, admin: dict = Depends(require_admin)):
    g = await _game(game_uid)
    upd = {k: v for k, v in body.model_dump().items() if v is not None}
    if "category" in upd and upd["category"] and not await db.catalog_categories.find_one({"_id": upd["category"]}):
        raise HTTPException(400, "Unknown category")
    if upd:
        upd["updated_at"] = now()
        await db.catalog_games.update_one({"_id": game_uid}, {"$set": upd})
        if "featured" in upd:
            op = {"$addToSet": {"game_uids": game_uid}} if upd["featured"] else {"$pull": {"game_uids": game_uid}}
            await db.system_settings.update_one({"_id": "featured_games"}, {"$set": {"updated_at": now()}, **op}, upsert=True)
        invalidate()
        await audit(admin, "catalog.game_update", "game", game_uid, {**upd, "name": g.get("game_name")}, request)
    return game_out(await _game(game_uid))


class BulkIn(BaseModel):
    game_uids: list[str] = Field(default=[], max_length=500)
    provider: str | None = Field(default=None, max_length=60)
    enabled: bool | None = None
    category: str | None = Field(default=None, max_length=40)


@router.post("/admin/catalog/bulk")
async def bulk_update(body: BulkIn, request: Request, admin: dict = Depends(require_admin)):
    upd = {k: v for k, v in {"enabled": body.enabled, "category": body.category}.items() if v is not None}
    if not upd:
        raise HTTPException(400, "Nothing to change")
    if "category" in upd and upd["category"] and not await db.catalog_categories.find_one({"_id": upd["category"]}):
        raise HTTPException(400, "Unknown category")
    if body.provider:
        flt = {"provider": body.provider}
    elif body.game_uids:
        flt = {"_id": {"$in": body.game_uids}}
    else:
        raise HTTPException(400, "Select games or a provider")
    res = await db.catalog_games.update_many(flt, {"$set": {**upd, "updated_at": now()}})
    invalidate()
    await audit(admin, "catalog.bulk_update", "game", None, {"count": res.modified_count, "provider": body.provider, **upd}, request)
    return {"updated": res.modified_count}


@router.get("/admin/catalog-summary")
async def catalog_summary(admin: dict = Depends(require_admin)):
    total = await db.catalog_games.count_documents({})
    enabled = await db.catalog_games.count_documents({"enabled": True})
    with_img = await db.catalog_games.count_documents({"has_image": True})
    featured = await db.catalog_games.count_documents({"featured": True})
    by_provider = await db.catalog_games.aggregate([{"$group": {"_id": {"p": "$provider", "n": "$provider_name", "e": "$enabled"},
                                                               "count": {"$sum": 1}}},
                                                   {"$group": {"_id": {"p": "$_id.p", "n": "$_id.n"}, "total": {"$sum": "$count"},
                                                               "enabled": {"$sum": {"$cond": ["$_id.e", "$count", 0]}}}},
                                                   {"$sort": {"total": -1}}, {"$limit": 50}]).to_list(50)
    by_type = await db.catalog_games.aggregate([{"$group": {"_id": "$game_type", "count": {"$sum": 1}}},
                                              {"$sort": {"count": -1}}, {"$limit": 30}]).to_list(30)
    by_cat = await db.catalog_games.aggregate([{"$group": {"_id": "$category", "count": {"$sum": 1}}}]).to_list(100)
    cat_counts = {c["_id"]: c["count"] for c in by_cat if c["_id"]}
    categories = await db.catalog_categories.find({}).sort("order", 1).to_list(200)
    sessions_today = await db.game_sessions.count_documents({})
    return {"total": total, "enabled": enabled, "disabled": total - enabled, "with_image": with_img, "featured": featured,
            "providers": [{"code": p["_id"]["p"], "name": p["_id"].get("n") or p["_id"]["p"], "total": p["total"], "enabled": p["enabled"]} for p in by_provider],
            "types": [{"type": t["_id"], "count": t["count"]} for t in by_type],
            "categories": [{**{k: c.get(k) for k in ("label", "order", "game_type")}, "slug": c["_id"], "count": cat_counts.get(c["_id"], 0)} for c in categories],
            "sessions": sessions_today}


# ------------------------------------------------------------ Admin: categories

class CategoryIn(BaseModel):
    label: str = Field(min_length=1, max_length=40)
    game_type: str | None = Field(default=None, max_length=40)
    order: int | None = None


async def category_out(c: dict) -> dict:
    count = await db.catalog_games.count_documents({"category": c["_id"]})
    return {"slug": c["_id"], "label": c["label"], "game_type": c.get("game_type"), "order": c.get("order", 100), "count": count}


@router.get("/admin/categories")
async def list_categories(admin: dict = Depends(require_admin)):
    await _seed_categories()
    return {"items": [await category_out(c) for c in await db.catalog_categories.find({}).sort("order", 1).to_list(200)]}


@router.post("/admin/categories")
async def create_category(body: CategoryIn, request: Request, admin: dict = Depends(require_admin)):
    slug = re.sub(r"[^a-z0-9]+", "-", body.label.lower()).strip("-")[:40]
    if not slug:
        raise HTTPException(400, "Category name must contain letters or numbers")
    if await db.catalog_categories.find_one({"_id": slug}):
        raise HTTPException(409, "A category with that name already exists")
    order = body.order if body.order is not None else 100
    await db.catalog_categories.insert_one({"_id": slug, "label": body.label.strip(), "game_type": (body.game_type or "").strip().lower() or None,
                                            "order": order, "created_at": now()})
    invalidate()
    await audit(admin, "catalog.category_create", "category", slug, {"label": body.label}, request)
    return await category_out(await db.catalog_categories.find_one({"_id": slug}))


@router.patch("/admin/categories/{slug}")
async def update_category(slug: str, body: CategoryIn, request: Request, admin: dict = Depends(require_admin)):
    c = await db.catalog_categories.find_one({"_id": slug})
    if not c:
        raise HTTPException(404, "Category not found")
    upd = {"label": body.label.strip(), "game_type": (body.game_type or "").strip().lower() or None}
    if body.order is not None:
        upd["order"] = body.order
    upd["updated_at"] = now()
    await db.catalog_categories.update_one({"_id": slug}, {"$set": upd})
    invalidate()
    await audit(admin, "catalog.category_update", "category", slug, upd, request)
    return await category_out(await db.catalog_categories.find_one({"_id": slug}))


@router.delete("/admin/categories/{slug}")
async def delete_category(slug: str, request: Request, admin: dict = Depends(require_admin)):
    if not await db.catalog_categories.find_one({"_id": slug}):
        raise HTTPException(404, "Category not found")
    moved = await db.catalog_games.update_many({"category": slug}, {"$set": {"category": None}})
    await db.catalog_categories.delete_one({"_id": slug})
    invalidate()
    await audit(admin, "catalog.category_delete", "category", slug, {"games_moved": moved.modified_count}, request)
    return {"ok": True, "games_moved": moved.modified_count}


@router.post("/admin/catalog/auto-assign")
async def auto_assign(request: Request, admin: dict = Depends(require_admin)):
    """Assign each game to the category whose game_type matches."""
    await _seed_categories()
    cats = [c for c in await db.catalog_categories.find({}).to_list(200) if c.get("game_type")]
    assigned = 0
    for c in cats:
        res = await db.catalog_games.update_many({"game_type": c["game_type"], "$or": [{"category": None}, {"category": ""}]},
                                                 {"$set": {"category": c["_id"]}})
        assigned += res.modified_count
    invalidate()
    await audit(admin, "catalog.auto_assign", "category", None, {"assigned": assigned}, request)
    return {"assigned": assigned}


# ------------------------------------------------------------ Admin: sync from provider

@router.post("/admin/catalog/sync")
async def sync_from_provider(request: Request, admin: dict = Depends(require_admin)):
    """Refresh names/types for existing games and add new ones from the provider's live game list."""
    c = await lobby_cfg()
    if not c:
        raise HTTPException(400, "Save the Game API settings first")
    from lobby import _fetch
    data = await _fetch(c)
    added = updated = 0
    for g in data["games"]:
        t = norm_type(g.get("game_type"))
        res = await db.catalog_games.update_one({"_id": g["game_uid"]},
                                               {"$set": {"game_name": g.get("game_name"), "game_type": t,
                                                         "provider": g.get("provider"), "provider_name": g.get("provider_name") or g.get("provider"),
                                                         "updated_at": now()},
                                                "$setOnInsert": {"enabled": True, "featured": False, "category": None,
                                                                 "has_image": False, "image": None, "created_at": now()}},
                                               upsert=True)
        if res.upserted_id:
            added += 1
        elif res.modified_count:
            updated += 1
    invalidate()
    await audit(admin, "catalog.sync", "game", None, {"added": added, "updated": updated}, request)
    return {"added": added, "updated": updated, "provider_games": len(data["games"])}


@router.post("/admin/catalog/sync-images")
async def sync_images(request: Request, admin: dict = Depends(require_admin)):
    """Mark which games have an icon in the frontend's public/games folder."""
    import os
    base = os.path.join(os.path.dirname(__file__), "..", "frontend", "public", "games")
    have = {}
    if os.path.isdir(base):
        for f in os.listdir(base):
            stem, ext = os.path.splitext(f)
            if ext.lower() in IMAGE_EXT:
                have[stem] = f
    matched = 0
    if have:
        matched = (await db.catalog_games.update_many({"_id": {"$in": list(have)}}, {"$set": {"has_image": True}})).modified_count
    missing = await db.catalog_games.update_many({"_id": {"$nin": list(have)}}, {"$set": {"has_image": False}}) if have else None
    invalidate()
    await audit(admin, "catalog.sync_images", "game", None, {"icons_found": len(have), "matched": matched}, request)
    return {"icons_found": len(have), "matched": matched, "cleared": missing.modified_count if missing else 0}
