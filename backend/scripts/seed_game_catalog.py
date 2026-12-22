"""Seed the game catalog from the provider's game list spreadsheet.

Usage: python seed_game_catalog.py <path/to/game-list.xlsx> [--dry-run]

Each provider sheet has its own column layout (and may repeat tables), so the
parser locates the header row that contains a Game UID column, maps the columns
around it, and reads rows until that table ends. Games are upserted by their
32-hex-char UID; existing enable/category/featured choices are never overwritten.
"""
import asyncio
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import openpyxl  # noqa: E402
from pymongo import UpdateOne  # noqa: E402

from core import db, now, client  # noqa: E402
from catalog import DEFAULT_CATEGORIES, norm_type  # noqa: E402

UID_RE = re.compile(r"^[0-9a-f]{32}$")
SKIP_SHEETS = {"currency", "language"}
SKIP_MARK = "不用看"  # "don't look" sheets


def cell(v):
    if v is None:
        return None
    if isinstance(v, float) and v.is_integer():
        return None  # sheet codes (1.0, 65.0) are not names
    return str(v).strip() or None


def column_map(header: tuple) -> dict | None:
    m = {}
    for i, h in enumerate(header):
        if not isinstance(h, str):
            continue
        h = h.lower()
        if "game uid" in h and "uid" not in m:
            m["uid"] = i
        elif "game name" in h and "name" not in m:
            m["name"] = i
        elif "game type" in h and "type" not in m:
            m["type"] = i
        elif h.strip() == "rtp" and "rtp" not in m:
            m["rtp"] = i
    return m if "uid" in m else None


def parse_sheet(ws) -> list[dict]:
    rows = ws.iter_rows(values_only=True)
    games, cols = [], None
    for row in rows:
        if cols is None:
            cols = column_map(tuple(row))
            continue
        uid = cell(row[cols["uid"]]) if cols["uid"] < len(row) else None
        if not uid or not UID_RE.match(uid.lower()):
            if any(c is not None for c in row):
                cols = column_map(tuple(row)) or cols  # maybe a new table header
            continue
        name = cell(row[cols["name"]]) if "name" in cols and cols["name"] < len(row) else None
        gtype = cell(row[cols["type"]]) if "type" in cols and cols["type"] < len(row) else None
        rtp = row[cols["rtp"]] if "rtp" in cols and cols["rtp"] < len(row) else None
        games.append({"uid": uid.lower(), "name": name or uid, "type": gtype, "rtp": float(rtp) if isinstance(rtp, (int, float)) else None})
    return games


async def main():
    path = sys.argv[1]
    dry = "--dry-run" in sys.argv
    started = time.time()
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    seen: dict[str, dict] = {}
    for sheet in wb.sheetnames:
        if sheet in SKIP_SHEETS or SKIP_MARK in sheet:
            continue
        for g in parse_sheet(wb[sheet]):
            if g["uid"] not in seen:
                seen[g["uid"]] = {**g, "provider": sheet}
    print(f"parsed {len(seen)} unique games from {len(wb.sheetnames)} sheets in {time.time() - started:.0f}s")
    if dry:
        for g in list(seen.values())[:5]:
            print(g)
        return
    for c in DEFAULT_CATEGORIES:
        await db.catalog_categories.update_one({"_id": c["slug"]}, {"$setOnInsert": {**c, "created_at": now()}}, upsert=True)
    cats = {c["game_type"]: c["slug"] async for c in db.catalog_categories.find({"game_type": {"$ne": None}})}
    stamp = now()
    ops = []
    for g in seen.values():
        t = norm_type(g["type"])
        ops.append(UpdateOne({"_id": g["uid"]},
                             {"$set": {"game_name": g["name"], "game_type": t, "provider": g["provider"], "provider_name": g["provider"],
                                       "rtp": g["rtp"], "updated_at": stamp},
                              "$setOnInsert": {"enabled": True, "featured": False, "category": cats.get(t), "has_image": False,
                                               "image": None, "created_at": stamp}}, upsert=True))
    total = 0
    for i in range(0, len(ops), 1000):
        res = await db.catalog_games.bulk_write(ops[i:i + 1000], ordered=False)
        total += res.upserted_count
        print(f"  {min(i + 1000, len(ops))}/{len(ops)} processed ({total} new)")
    providers = len({g["provider"] for g in seen.values()})
    print(f"done: {total} new games, {providers} providers, {len(ops) - total} already existed")
    client.close()


if __name__ == "__main__":
    asyncio.run(main())
