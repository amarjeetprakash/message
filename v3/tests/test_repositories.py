"""Repository tests using a minimal in-memory fake MongoDB."""

from __future__ import annotations

from copy import deepcopy
from typing import Any, Dict, List

import pytest

from spinify.core.database import set_database_override
from spinify.db.repositories import actions, drafts, groups, plans, tickets, users
from spinify.services import payments as payment_svc
from spinify.services import referrals


class _FakeResult:
    def __init__(self, modified: int = 0, deleted: int = 0):
        self.modified_count = modified
        self.deleted_count = deleted


class _FakeCursor:
    def __init__(self, docs: List[Dict[str, Any]]):
        self._docs = docs

    def sort(self, key: str, direction: int = 1):
        self._docs.sort(key=lambda d: d.get(key) or 0, reverse=(direction == -1))
        return self

    def skip(self, n: int):
        self._docs = self._docs[n:]
        return self

    def limit(self, n: int):
        if n:
            self._docs = self._docs[:n]
        return self

    async def to_list(self, length=None):
        return [deepcopy(d) for d in (self._docs if length is None else self._docs[:length])]


def _match(doc: Dict[str, Any], query: Dict[str, Any]) -> bool:
    for k, v in query.items():
        if k == "$or":
            if not any(_match(doc, sub) for sub in v):
                return False
            continue
        actual = doc.get(k)
        if isinstance(v, dict):
            for op, target in v.items():
                if op == "$exists":
                    if (k in doc) != target:
                        return False
                elif op == "$ne":
                    if actual == target:
                        return False
                elif op == "$gte":
                    if actual is None or actual < target:
                        return False
                elif op == "$lte":
                    if actual is None or actual > target:
                        return False
                elif op == "$gt":
                    if actual is None or actual <= target:
                        return False
                elif op == "$in":
                    if actual not in target:
                        return False
        else:
            if actual != v:
                return False
    return True


def _apply_update(doc: Dict[str, Any], update: Dict[str, Any], is_insert: bool) -> None:
    if is_insert:
        for k, v in (update.get("$setOnInsert") or {}).items():
            doc[k] = deepcopy(v)
    for k, v in (update.get("$set") or {}).items():
        doc[k] = deepcopy(v)
    for k in (update.get("$unset") or {}).keys():
        doc.pop(k, None)
    for k, v in (update.get("$inc") or {}).items():
        doc[k] = (doc.get(k) or 0) + v
    for k, v in (update.get("$push") or {}).items():
        doc.setdefault(k, []).append(deepcopy(v))


class _FakeCollection:
    def __init__(self):
        self.docs: List[Dict[str, Any]] = []
        self._seq = 0

    async def insert_one(self, doc: Dict[str, Any]):
        copy = deepcopy(doc)
        self._seq += 1
        copy.setdefault("_id", self._seq)
        self.docs.append(copy)

    async def find_one(self, query: Dict[str, Any], sort=None):
        matches = [d for d in self.docs if _match(d, query)]
        if sort and matches:
            for key, direction in reversed(sort):
                matches.sort(key=lambda d: d.get(key) or 0, reverse=(direction == -1))
        return deepcopy(matches[0]) if matches else None

    def find(self, query: Dict[str, Any]):
        return _FakeCursor([deepcopy(d) for d in self.docs if _match(d, query)])

    async def count_documents(self, query: Dict[str, Any]) -> int:
        return sum(1 for d in self.docs if _match(d, query))

    async def update_one(self, query: Dict[str, Any], update: Dict[str, Any], upsert: bool = False):
        for d in self.docs:
            if _match(d, query):
                _apply_update(d, update, is_insert=False)
                return _FakeResult(modified=1)
        if upsert:
            base = {k: v for k, v in query.items() if not isinstance(v, dict)}
            _apply_update(base, update, is_insert=True)
            self._seq += 1
            base["_id"] = self._seq
            self.docs.append(base)
            return _FakeResult(modified=1)
        return _FakeResult(modified=0)

    async def update_many(self, query: Dict[str, Any], update: Dict[str, Any]):
        n = 0
        for d in self.docs:
            if _match(d, query):
                _apply_update(d, update, is_insert=False)
                n += 1
        return _FakeResult(modified=n)

    async def find_one_and_update(self, query: Dict[str, Any], update: Dict[str, Any], upsert: bool = False, sort=None, return_document=True):
        for d in self.docs:
            if _match(d, query):
                _apply_update(d, update, is_insert=False)
                return deepcopy(d)
        if upsert:
            base = {k: v for k, v in query.items() if not isinstance(v, dict)}
            _apply_update(base, update, is_insert=True)
            self._seq += 1
            base["_id"] = self._seq
            self.docs.append(base)
            return deepcopy(base)
        return None

    async def delete_one(self, query: Dict[str, Any]):
        for i, d in enumerate(self.docs):
            if _match(d, query):
                self.docs.pop(i)
                return _FakeResult(deleted=1)
        return _FakeResult(deleted=0)

    async def delete_many(self, query: Dict[str, Any]):
        before = len(self.docs)
        self.docs = [d for d in self.docs if not _match(d, query)]
        return _FakeResult(deleted=before - len(self.docs))


class _FakeDB:
    def __init__(self):
        self._colls: Dict[str, _FakeCollection] = {}

    def __getattr__(self, name: str) -> _FakeCollection:
        return self._colls.setdefault(name, _FakeCollection())


@pytest.fixture(autouse=True)
def fake_db():
    db = _FakeDB()
    set_database_override(db)
    yield db
    set_database_override(None)


async def test_referral_flow_end_to_end():
    referrer, is_new1 = await users.ensure_user(100, username="alice")
    assert is_new1 is True
    code = referrer["referral_code"]

    ref_id = await referrals.resolve_referrer_id(f"ref_{code}", new_user_id=200)
    assert ref_id == 100
    assert await referrals.resolve_referrer_id(f"ref_{code}", new_user_id=100) is None

    await users.ensure_user(200, username="bob", referred_by=ref_id)
    reward = await referrals.grant_signup_or_connect_reward(200)
    assert reward is not None and reward[0] == 100
    # Second call must be idempotent (no double reward)
    assert await referrals.grant_signup_or_connect_reward(200) is None

    stats = await users.get_referral_stats(100)
    assert stats["invited"] == 1
    assert stats["rewarded"] == 1


async def test_redeem_code_atomic_single_use():
    doc = await plans.generate_redeem_code("week", days=7)
    ok1, _, _ = await plans.redeem_code(101, doc["code"])
    ok2, msg2, _ = await plans.redeem_code(102, doc["code"])
    assert ok1 is True
    assert ok2 is False
    assert "already" in msg2.lower()


async def test_payment_approval_grants_plan_and_referral_bonus():
    referrer, _ = await users.ensure_user(10, username="ref")
    await users.ensure_user(20, username="buyer", referred_by=10)
    order, _ = await payment_svc.create_order(20, "month")
    ok, _, rec = await payment_svc.approve_order(order["record_id"], admin_id=999)
    assert ok is True and rec["status"] == "verified"
    assert await plans.is_plan_active(20) is True
    # Referrer also receives upgrade bonus days
    stats = await users.get_referral_stats(10)
    assert stats["bonus_days"] >= 1


async def test_group_failure_classification_preserves_account_pauses():
    ok, _, _ = await groups.add_group(5, -1001, "Test Group", account_phone="+111")
    assert ok is True
    scope1 = await groups.mark_group_failing(5, -1001, "PEER_FLOOD", phone="+111")
    assert scope1 == "account"
    re_enabled = await groups.resume_account_paused_groups(5, phone="+111")
    assert re_enabled == 1

    scope2 = await groups.mark_group_failing(5, -1001, "PERMISSION_DENIED", phone="+111")
    assert scope2 == "group"
    scope3 = await groups.mark_group_failing(5, -1001, "TOPIC_CLOSED", phone="+111")
    assert scope3 == "group"
    scope4 = await groups.mark_group_failing(5, -1001, "DISCUSSION_GROUP_REQUIRED", phone="+111")
    assert scope4 == "removed"
    assert await groups.get_group(5, -1001, phone="+111") is None


async def test_actions_drafts_tickets_lifecycle():
    a = await actions.enqueue(7, "show_ads", phone="+1")
    claimed = await actions.claim_next(7, "+1")
    assert claimed and claimed["action_id"] == a["action_id"]
    await actions.complete(a["action_id"], "Synced 3 ads")
    recent = await actions.get_recent(7)
    assert recent[0]["status"] == "completed"

    d = await drafts.create_draft(7, "Buy now!", title="Promo")
    assert (await drafts.get_draft(7, d["draft_id"]))["title"] == "Promo"
    assert await drafts.delete_draft(7, d["draft_id"]) is True

    t = await tickets.create_ticket(7, "Help", "Cannot connect")
    await tickets.add_reply(t["ticket_id"], "admin", 999, "Fixed!")
    await tickets.update_status(t["ticket_id"], "resolved")
    fetched = await tickets.get_ticket(t["ticket_id"], user_id=7)
    assert fetched["status"] == "resolved" and len(fetched["replies"]) == 1
