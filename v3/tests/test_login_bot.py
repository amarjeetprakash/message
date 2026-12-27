"""End-to-end tests for V3 Login Bot (phone, custom API, OTP keypad, 2FA, manage/disconnect)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from telethon.errors import FloodWaitError, SessionPasswordNeededError

from spinify.bot_login import routers as login_router
from spinify.core.config import reset_settings_cache
from spinify.core.database import set_database_override


class _FakeState:
    def __init__(self):
        self.data = {}
        self.state = None

    async def clear(self):
        self.data = {}
        self.state = None

    async def set_state(self, st):
        self.state = st

    async def update_data(self, **kwargs):
        self.data.update(kwargs)

    async def get_data(self):
        return dict(self.data)


class _FakeMessage:
    def __init__(self, user_id: int, text: str = ""):
        self.from_user = SimpleNamespace(id=user_id, username="u", first_name="A", last_name="B")
        self.text = text
        self.replies = []
        self.edits = []
        self.deleted = False

    async def answer(self, text: str, **kwargs):
        self.replies.append((text, kwargs))

    async def edit_text(self, text: str, **kwargs):
        self.edits.append((text, kwargs))

    async def delete(self):
        self.deleted = True


class _FakeCall:
    def __init__(self, user_id: int, data: str):
        self.from_user = SimpleNamespace(id=user_id, username="u", first_name="A", last_name="B")
        self.data = data
        self.message = _FakeMessage(user_id)
        self.answers = []

    async def answer(self, text: str = "", show_alert: bool = False):
        self.answers.append((text, show_alert))


class _FakeSession:
    def save(self):
        return "FAKE_STRING_SESSION_V3"


class _FakeTelethonClient:
    def __init__(self, *, require_2fa: bool = False, send_err=None):
        self.session = _FakeSession()
        self.connected = False
        self.disconnected = False
        self.require_2fa = require_2fa
        self.send_err = send_err

    async def connect(self):
        self.connected = True

    async def disconnect(self):
        self.disconnected = True

    async def send_code_request(self, phone: str):
        if self.send_err:
            raise self.send_err
        return SimpleNamespace(phone_code_hash="HASH123")

    async def sign_in(self, phone=None, code=None, phone_code_hash=None, password=None):
        if password is not None:
            return True
        if self.require_2fa:
            raise SessionPasswordNeededError(request=None)
        return True


class _FakeColl:
    def __init__(self):
        self.docs = []

    async def find_one(self, q):
        for d in self.docs:
            if all(d.get(k) == v for k, v in q.items()):
                return dict(d)
        return None

    async def insert_one(self, doc):
        self.docs.append(dict(doc))

    async def update_one(self, q, u, upsert=False):
        for d in self.docs:
            if all(d.get(k) == v for k, v in q.items()):
                d.update(u.get("$set", {}))
                return
        if upsert:
            nd = dict(q)
            nd.update(u.get("$setOnInsert", {}))
            nd.update(u.get("$set", {}))
            self.docs.append(nd)

    async def update_many(self, q, u):
        n = 0
        for d in self.docs:
            if all(d.get(k) == v for k, v in q.items()):
                d.update(u.get("$set", {}))
                n += 1
        return SimpleNamespace(modified_count=n)

    def find(self, q):
        matched = [dict(d) for d in self.docs if all(d.get(k) == v for k, v in q.items())]

        class _Cur:
            def sort(self, *a, **kw):
                return self

            async def to_list(self, length=None):
                return matched

        return _Cur()


class _FakeDB:
    def __init__(self):
        self._c = {}

    def __getattr__(self, name):
        return self._c.setdefault(name, _FakeColl())


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("API_ID", "12345")
    monkeypatch.setenv("API_HASH", "abcdef1234567890abcdef1234567890")
    reset_settings_cache()
    db = _FakeDB()
    set_database_override(db)
    login_router._pending_clients.clear()
    yield db
    login_router._pending_clients.clear()
    set_database_override(None)
    reset_settings_cache()


async def test_login_phone_otp_keypad_and_finalize(env, monkeypatch):
    fake_client = _FakeTelethonClient(require_2fa=False)
    monkeypatch.setattr(login_router, "_build_auth_client", lambda api_id, api_hash: fake_client)

    st = _FakeState()
    msg_start = _FakeMessage(10)
    await login_router.cmd_start(msg_start, st)
    assert "Account Login" in msg_start.replies[0][0]

    # Invalid phone shows warning + cancel button
    bad_phone = _FakeMessage(10, "not-a-phone")
    await login_router.msg_phone(bad_phone, st)
    assert "Invalid" in bad_phone.replies[0][0]
    assert bad_phone.replies[0][1]["reply_markup"] is not None

    # Valid phone
    good_phone = _FakeMessage(10, "+91 98765-43210")
    await login_router.msg_phone(good_phone, st)
    assert st.data["phone"] == "+919876543210"

    # Send OTP
    call_send = _FakeCall(10, "login:send_otp")
    await login_router.cb_send_otp(call_send, st)
    assert st.data["phone_code_hash"] == "HASH123"

    # Empty backspace must NOT trigger edit_text
    call_bs = _FakeCall(10, "otp:back")
    await login_router.cb_otp_keypad(call_bs, st)
    assert call_bs.message.edits == []

    # Enter 5 digits and submit
    for d in "12345":
        await login_router.cb_otp_keypad(_FakeCall(10, f"otp:{d}"), st)
    submit_call = _FakeCall(10, "otp:submit")
    await login_router.cb_otp_keypad(submit_call, st)

    assert len(env.sessions.docs) == 1
    assert env.sessions.docs[0]["session_string"] == "FAKE_STRING_SESSION_V3"
    assert fake_client.disconnected is True


async def test_login_2fa_deletes_password_message(env, monkeypatch):
    fake_client = _FakeTelethonClient(require_2fa=True)
    monkeypatch.setattr(login_router, "_build_auth_client", lambda api_id, api_hash: fake_client)

    st = _FakeState()
    await login_router.msg_phone(_FakeMessage(20, "+919876500001"), st)
    await login_router.cb_send_otp(_FakeCall(20, "login:send_otp"), st)
    await login_router.msg_otp_text(_FakeMessage(20, "12345"), st)
    assert st.state == login_router.LoginStates.waiting_2fa

    pw_msg = _FakeMessage(20, "MySecret2FA!")
    await login_router.msg_2fa(pw_msg, st)
    assert pw_msg.deleted is True
    assert env.sessions.docs[0]["phone"] == "+919876500001"


async def test_send_otp_disconnects_client_on_floodwait(env, monkeypatch):
    fake_client = _FakeTelethonClient(send_err=FloodWaitError(request=None, capture=30))
    monkeypatch.setattr(login_router, "_build_auth_client", lambda api_id, api_hash: fake_client)

    st = _FakeState()
    await login_router.msg_phone(_FakeMessage(30, "+919876500002"), st)
    await login_router.cb_send_otp(_FakeCall(30, "login:send_otp"), st)
    assert fake_client.disconnected is True
    assert 30 not in login_router._pending_clients


async def test_missing_api_creds_alerts_cleanly(env, monkeypatch):
    monkeypatch.setenv("API_ID", "0")
    monkeypatch.setenv("API_HASH", "")
    reset_settings_cache()

    st = _FakeState()
    await login_router.msg_phone(_FakeMessage(40, "+919876500003"), st)
    call = _FakeCall(40, "login:send_otp")
    await login_router.cb_send_otp(call, st)
    assert call.answers and call.answers[0][1] is True  # show_alert=True


async def test_disconnect_answers_callback_once(env):
    env.sessions.docs.append({"user_id": 50, "phone": "+919876500004", "connected": True})
    call = _FakeCall(50, "login:disc_yes:0")
    await login_router.cb_disc_yes(call)
    assert len(call.answers) == 1
    assert env.sessions.docs[0]["connected"] is False
