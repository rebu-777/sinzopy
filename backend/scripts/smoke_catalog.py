"""Verify the game catalog routes in-process, without credentials.

Builds the real FastAPI app and calls it over an ASGI transport, overriding the
admin dependency so no login is needed. Uses the same Mongo database as the app.

Usage: python smoke_catalog.py   (from backend/, with .env present)
"""
import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

import server  # noqa: E402
from auth import require_admin  # noqa: E402


async def main():
    server.app.dependency_overrides[require_admin] = lambda: {"_id": "smoke-admin", "username": "smoke", "role": "admin"}
    transport = httpx.ASGITransport(app=server.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        s = (await c.get("/api/admin/catalog-summary")).json()
        print("summary:", {k: s[k] for k in ("total", "enabled", "disabled", "with_image", "featured")})
        print("  providers:", len(s["providers"]), s["providers"][:3])
        print("  types:", s["types"][:5])
        print("  categories:", [(x["slug"], x["count"]) for x in s["categories"]])

        d = (await c.get("/api/admin/catalog", params={"q": "mahjong", "page_size": 3})).json()
        print("search 'mahjong':", d["total"], "results,", d["pages"], "pages")
        for g in d["items"]:
            print("  ", g["game_uid"], g["game_name"], g["provider"], g["game_type"], g["category"], "enabled" if g["enabled"] else "disabled")

        before = d["items"][0]
        p = (await c.patch(f"/api/admin/catalog/{before['game_uid']}", json={"enabled": False, "category": "slots"})).json()
        print("patch:", p["game_name"], "enabled=", p["enabled"], "category=", p["category"])
        await c.patch(f"/api/admin/catalog/{before['game_uid']}", json={"enabled": before["enabled"], "category": before["category"] or ""})

        lob = (await c.get("/api/lobby")).json()
        print("lobby:", lob.get("source"), "total", lob.get("total"), "providers", len(lob.get("providers", [])),
              "categories", [(x["slug"], x["count"]) for x in lob.get("categories", [])])

        new = await c.post("/api/admin/categories", json={"label": "Smoke Test Cat", "order": 999})
        print("create category:", new.status_code)
        if new.status_code == 200:
            slug = new.json()["slug"]
            print("  update:", (await c.patch(f"/api/admin/categories/{slug}", json={"label": "Smoke Test Cat 2"})).status_code)
            print("  delete:", (await c.delete(f"/api/admin/categories/{slug}")).json())

        bulk = (await c.post("/api/admin/catalog/bulk", json={"provider": s["providers"][0]["code"], "enabled": True})).json()
        print("bulk enable provider:", bulk)
        sync = (await c.post("/api/admin/catalog/sync-images")).json()
        print("sync images:", sync)


asyncio.run(main())
