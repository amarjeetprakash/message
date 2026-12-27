"""Login Bot FSM states."""

from aiogram.fsm.state import State, StatesGroup


class LoginStates(StatesGroup):
    waiting_phone = State()
    waiting_api_id = State()
    waiting_api_hash = State()
    waiting_otp = State()
    waiting_2fa = State()
