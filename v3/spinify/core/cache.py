"""
Optional Redis cache with circuit breaker and in-memory TTL fallback.

Works cleanly with zero Redis installed/running (single-node VPS or dev),
and automatically accelerates multi-process deployments when REDIS_URL is set.
"""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime
from typing import Any, Optional

from .config import get_settings

logger = logging.getLogger(__name__)


def _json_default(obj: Any) -> Any:
    if isinstance(obj, datetime):
        return {"__dt__": obj.isoformat()}
    return str(obj)


def _json_hook(dct: dict) -> Any:
    if "__dt__" in dct and len(dct) == 1:
        try:
            return datetime.fromisoformat(dct["__dt__"])
        except ValueError:
            return dct["__dt__"]
    return dct


class CacheClient:
    CIRCUIT_COOLDOWN_SEC = 60.0

    def __init__(self) -> None:
        self._redis = None
        self._redis_disabled_until = 0.0
        self._memory: dict[str, tuple[float, Any]] = {}

    async def _get_redis(self):
        url = get_settings().redis_url
        if not url:
            return None
        now = time.monotonic()
        if now < self._redis_disabled_until:
            return None
        if self._redis is None:
            try:
                import redis.asyncio as aioredis

                self._redis = aioredis.from_url(
                    url,
                    encoding="utf-8",
                    decode_responses=True,
                    socket_connect_timeout=2,
                    socket_timeout=2,
                )
            except Exception as exc:
                logger.warning(f"Redis unavailable, falling back to memory cache: {exc}")
                self._redis_disabled_until = now + self.CIRCUIT_COOLDOWN_SEC
                self._redis = None
                return None
        return self._redis

    def _trip_circuit(self, exc: Exception) -> None:
        logger.debug(f"Redis cache error (circuit opened for {self.CIRCUIT_COOLDOWN_SEC}s): {exc}")
        self._redis_disabled_until = time.monotonic() + self.CIRCUIT_COOLDOWN_SEC
        self._redis = None

    async def get(self, key: str) -> Optional[Any]:
        r = await self._get_redis()
        if r is not None:
            try:
                raw = await r.get(key)
                if raw is None:
                    return None
                return json.loads(raw, object_hook=_json_hook)
            except Exception as exc:
                self._trip_circuit(exc)

        entry = self._memory.get(key)
        if not entry:
            return None
        expires_at, val = entry
        if expires_at < time.monotonic():
            self._memory.pop(key, None)
            return None
        return val

    async def set(self, key: str, value: Any, ttl_seconds: int = 120) -> None:
        r = await self._get_redis()
        if r is not None:
            try:
                payload = json.dumps(value, default=_json_default)
                await r.set(key, payload, ex=ttl_seconds)
                return
            except Exception as exc:
                self._trip_circuit(exc)

        # Bound memory map size defensively
        if len(self._memory) > 5000:
            now = time.monotonic()
            expired = [k for k, (exp, _) in self._memory.items() if exp < now]
            for k in expired[:2000]:
                self._memory.pop(k, None)
        self._memory[key] = (time.monotonic() + ttl_seconds, value)

    async def delete(self, key: str) -> None:
        self._memory.pop(key, None)
        r = await self._get_redis()
        if r is not None:
            try:
                await r.delete(key)
            except Exception as exc:
                self._trip_circuit(exc)

    async def ping(self) -> tuple[bool, str]:
        url = get_settings().redis_url
        if not url:
            return False, "not configured (memory fallback active)"
        r = await self._get_redis()
        if r is None:
            return False, "circuit open (memory fallback active)"
        try:
            await r.ping()
            return True, "connected"
        except Exception as exc:
            self._trip_circuit(exc)
            return False, str(exc)

    async def close(self) -> None:
        if self._redis is not None:
            try:
                await self._redis.close()
            except Exception:
                pass
            self._redis = None


_cache = CacheClient()


def get_cache() -> CacheClient:
    return _cache
