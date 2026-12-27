"""Single async MongoDB connection factory (strict TLS via certifi)."""

from __future__ import annotations

import logging
from typing import Optional

import certifi
from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorDatabase

from .config import get_settings

logger = logging.getLogger(__name__)

_client: Optional[AsyncIOMotorClient] = None
_db: Optional[AsyncIOMotorDatabase] = None


def set_database_override(db: Optional[AsyncIOMotorDatabase]) -> None:
    """Allow unit tests to inject an in-memory fake database cleanly."""
    global _db
    _db = db


def get_database() -> AsyncIOMotorDatabase:
    global _client, _db
    if _db is not None:
        return _db

    settings = get_settings()
    if not settings.mongodb_uri:
        raise RuntimeError("MONGODB_URI is not configured.")

    kwargs = dict(
        serverSelectionTimeoutMS=20_000,
        connectTimeoutMS=20_000,
        maxPoolSize=50,
        minPoolSize=2,
    )
    # Only enforce TLS CA bundle for SRV or explicit TLS URIs so local mongodb:// works cleanly
    uri_lower = settings.mongodb_uri.lower()
    if uri_lower.startswith("mongodb+srv://") or "tls=true" in uri_lower or "ssl=true" in uri_lower:
        kwargs["tlsCAFile"] = certifi.where()

    _client = AsyncIOMotorClient(settings.mongodb_uri, **kwargs)
    _db = _client[settings.mongodb_db_name]
    logger.info(f"MongoDB pool initialized for database '{settings.mongodb_db_name}'")
    return _db


async def init_database() -> AsyncIOMotorDatabase:
    db = get_database()
    await db.command("ping")
    from .indexes import ensure_indexes

    await ensure_indexes(db)
    return db


async def close_database() -> None:
    global _client, _db
    if _client is not None:
        _client.close()
        _client = None
    _db = None
    logger.info("MongoDB connection closed.")
