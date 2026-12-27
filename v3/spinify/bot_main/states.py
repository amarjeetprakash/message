"""Main Bot FSM states."""

from aiogram.fsm.state import State, StatesGroup


class GroupStates(StatesGroup):
    add_single = State()
    bulk_import = State()
    search = State()


class AdStates(StatesGroup):
    create_content = State()
    create_draft = State()


class AccountStates(StatesGroup):
    set_proxy = State()
    upload_pfp = State()


class SettingsStates(StatesGroup):
    custom_interval = State()
    custom_gaps = State()
    auto_reply_text = State()


class BillingStates(StatesGroup):
    redeem_code = State()
    payment_utr = State()


class SupportStates(StatesGroup):
    ticket_subject = State()
    ticket_message = State()
    ticket_reply = State()


class AdminStates(StatesGroup):
    user_search = State()
    grant_days = State()
    broadcast = State()
    ticket_reply = State()
    set_group_limit = State()
