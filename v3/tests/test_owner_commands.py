"""Verify owner-only slash commands ignore non-owners and work for OWNER_ID."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from spinify.bot_main.routers import admin as admin_router
from spinify.core.config import reset_settings_cache
from spinify.core.database import set_database_override


class _FakeMsg:
    def __init__(self, user_id: int):
        self.from_user = SimpleNamespace(id=user_id)
        self.replies = []

    async def answer(self, text: str, **kwargs):
        self.replies.append((text, kwargs))


class _FakeState:
    cleared = False

    async def clear(self):
        self.cleared = True


@pytest.fixture
def owner_env(monkeypatch):
    monkeypatch.setenv("OWNER_ID", "424242")
    reset_settings_cache()

    # minimal fake db with in-memory settings storage
    store = {}

    class _C:
        def __init__(self, name):
            self._name = name

        async def count_documents(self, q):
            return 0

        async def insert_one(self, doc):
            pass

        async def update_one(self, q, u, upsert=False):
            if self._name == "settings":
                doc = store.setdefault("global", {"key": "global"})
                doc.update(u.get("$setOnInsert", {}))
                doc.update(u.get("$set", {}))

        async def find_one(self, q):
            if self._name == "settings":
                return dict(store["global"]) if "global" in store else None
            return None

    class _DB:
        def __getattr__(self, name):
            return _C(name)

    set_database_override(_DB())
    yield
    set_database_override(None)
    reset_settings_cache()


async def test_non_owner_silently_ignored(owner_env):
    msg = _FakeMsg(user_id=999)
    st = _FakeState()
    await admin_router.cmd_admin(msg, st)
    await admin_router.cmd_stats(msg)
    await admin_router.cmd_generate(msg, SimpleNamespace(args="month 2"))
    await admin_router.cmd_upgrade(msg, SimpleNamespace(args="123 30"))
    await admin_router.cmd_nightmode(msg, SimpleNamespace(args="on"))
    await admin_router.cmd_maintenance(msg, SimpleNamespace(args="on"))
    await admin_router.cmd_setgrouplimit(msg, SimpleNamespace(args="500 50"))
    assert msg.replies == []
    assert st.cleared is False


async def test_owner_slash_commands_work(owner_env):
    from spinify.db.repositories import config as config_repo

    msg = _FakeMsg(user_id=424242)
    await admin_router.cmd_generate(msg, SimpleNamespace(args="month 2"))
    assert msg.replies and "Generated 2 code(s)" in msg.replies[-1][0]

    await admin_router.cmd_upgrade(msg, SimpleNamespace(args="555 15"))
    assert "+15" in msg.replies[-1][0]

    await admin_router.cmd_nightmode(msg, SimpleNamespace(args="on"))
    assert "on" in msg.replies[-1][0]

    await admin_router.cmd_maintenance(msg, SimpleNamespace(args="off"))
    assert "off" in msg.replies[-1][0]

    await admin_router.cmd_setgrouplimit(msg, SimpleNamespace(args="250 30"))
    assert "250" in msg.replies[-1][0] and "30" in msg.replies[-1][0]
    prem_cap, free_cap = await config_repo.get_effective_group_limits()
    assert (prem_cap, free_cap) == (250, 30)
