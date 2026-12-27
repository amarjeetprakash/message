"""Tests for anti-ban AdaptiveDelayController and scheduling logic."""

from __future__ import annotations

from datetime import datetime, timedelta

from spinify.engine.antiban import AdaptiveDelayController
from spinify.engine.scheduling import (
    compute_cycle_interval_seconds,
    is_night_mode,
    order_groups,
    select_ad_for_step,
)


def test_antiban_flood_wait_and_decay():
    ctrl = AdaptiveDelayController(base_gap=20, jitter_min=1.0, jitter_max=1.0)
    t0 = datetime(2026, 1, 1, 12, 0, 0)
    assert ctrl.next_delay(t0) == 20.0

    padded = ctrl.on_flood_wait(60, now=t0)
    assert padded >= 63
    assert ctrl.is_in_cooldown(t0 + timedelta(seconds=10))
    assert not ctrl.is_in_cooldown(t0 + timedelta(seconds=padded + 5))
    assert ctrl.multiplier > 1.0

    # After 40 minutes of rest, multiplier decays back toward 1.0
    after_rest = ctrl.next_delay(t0 + timedelta(minutes=40))
    assert after_rest < 35.0


def test_antiban_peer_flood_and_warmup():
    ctrl = AdaptiveDelayController(base_gap=20, jitter_min=1.0, jitter_max=1.0, warmup_multiplier=1.6)
    assert ctrl.next_delay() == 32.0

    t0 = datetime(2026, 1, 1, 12, 0, 0)
    ctrl.on_peer_flood(cooldown_hours=2, now=t0)
    assert ctrl.is_in_cooldown(t0 + timedelta(hours=1))
    assert not ctrl.is_in_cooldown(t0 + timedelta(hours=2, minutes=1))


def test_night_mode_overrides():
    assert is_night_mode({"night_mode_force": "on"}) is True
    assert is_night_mode({"night_mode_force": "off"}) is False
    # 21:00 UTC = 02:30 IST (inside 00:00–06:00 IST night window)
    assert is_night_mode({"night_mode_force": "auto"}, now_utc=datetime(2026, 1, 1, 21, 0)) is True
    # 12:00 UTC = 17:30 IST (daytime)
    assert is_night_mode({"night_mode_force": "auto"}, now_utc=datetime(2026, 1, 1, 12, 0)) is False


def test_order_groups_smart_mode():
    groups = [
        {"chat_title": "Zulu", "fail_reason": "TIMEOUT"},
        {"chat_title": "Bravo"},
        {"chat_title": "Alpha"},
    ]
    ordered = order_groups(groups, mode="smart")
    assert [g["chat_title"] for g in ordered] == ["Alpha", "Bravo", "Zulu"]


def test_select_ad_round_robin():
    ads = ["A", "B", "C"]
    m1, i1 = select_ad_for_step(ads, "round_robin", 0)
    m2, i2 = select_ad_for_step(ads, "round_robin", i1)
    m3, i3 = select_ad_for_step(ads, "round_robin", i2)
    assert (m1, m2, m3, i3) == ("A", "B", "C", 0)


def test_cycle_interval_respects_plan_tier_and_night_slowdown():
    assert compute_cycle_interval_seconds({"interval_min": 15}, is_premium=False) == 20 * 60
    assert compute_cycle_interval_seconds({"interval_min": 30}, is_premium=True) == 30 * 60
    assert compute_cycle_interval_seconds({"interval_min": 2}, is_premium=True) >= 15 * 60
    # Night mode slows down interval (2.5x) instead of pausing completely
    assert compute_cycle_interval_seconds({"interval_min": 20}, is_premium=True, night_mode=True) == 50 * 60
