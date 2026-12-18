"""
Idempotent Database Migration — Spinify Ads Bot V2.

Safely prepares V2 collections, indexes, and default global settings
without modifying or deleting any existing user data or subscriptions.

Usage:
  python scripts/migrate_v2.py           # Dry run (read-only summary)
  python scripts/migrate_v2.py --apply   # Apply indexes and defaults
"""

import sys
import os
import asyncio
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


async def run_migration(apply: bool = False):
    from db.database import get_database, close_connection
    from models.indexes import ensure_indexes

    db = get_database()
    await db.command("ping")

    print(f"Spinify Ads Bot V2 Migration — mode={'APPLY' if apply else 'DRY-RUN'}")
    print("-" * 50)

    for coll in ["users", "sessions", "plans", "groups", "send_logs", "redeem_codes",
                 "bot_actions", "saved_ads_cache", "activity_events", "support_tickets",
                 "payment_records", "ad_drafts"]:
        count = await db[coll].count_documents({})
        print(f"  Collection {coll:20s}: {count} document(s)")

    settings = await db.settings.find_one({"key": "global"})
    needs_settings = not settings or "maintenance_mode" not in settings
    print(f"  Global settings maintenance_mode default missing: {needs_settings}")

    if not apply:
        print("\nDry run complete. Re-run with --apply to create indexes and defaults.")
        await close_connection()
        return

    print("\nApplying indexes...")
    await ensure_indexes(db)

    if needs_settings:
        await db.settings.update_one(
            {"key": "global"},
            {"$setOnInsert": {"key": "global", "night_mode_force": "auto"},
             "$set": {"maintenance_mode": False, "maintenance_message": "Spinify Ads is undergoing brief maintenance. Please try again shortly.", "updated_at": datetime.utcnow()}},
            upsert=True,
        )
        print("  Initialized global maintenance_mode=False default.")

    await db.schema_migrations.update_one(
        {"version": "v2.0.0"},
        {"$set": {"version": "v2.0.0", "applied_at": datetime.utcnow()}},
        upsert=True,
    )
    print("\nMigration v2.0.0 applied cleanly.")
    await close_connection()


if __name__ == "__main__":
    asyncio.run(run_migration(apply=("--apply" in sys.argv)))
