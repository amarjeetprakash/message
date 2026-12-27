"""Scheduling logic: night mode, 5 send modes, and safe target ordering."""

from __future__ import annotations

import random
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

import pytz

from spinify.core.config import get_settings

SEND_MODES = (
    "sequential",   # Orderly 1 -> N through groups
    "round_robin",  # Rotate ad messages per group evenly
    "random",       # Randomize group order each cycle
    "batch",        # Small bursts with longer pauses
    "smart",        # Prioritize historically reliable groups first
)


def is_night_mode(global_settings: Optional[Dict[str, Any]] = None, now_utc: Optional[datetime] = None) -> bool:
    force = ((global_settings or {}).get("night_mode_force") or "auto").lower()
    if force == "on":
        return True
    if force == "off":
        return False

    s = get_settings()
    start_h = s.night_mode_start_hour
    end_h = s.night_mode_end_hour
    if start_h == end_h:
        return False

    try:
        tz = pytz.timezone(s.timezone)
    except Exception:
        tz = pytz.timezone("Asia/Kolkata")
    ref = now_utc or datetime.utcnow()
    aware = ref if ref.tzinfo else pytz.utc.localize(ref)
    hour = aware.astimezone(tz).hour

    if start_h < end_h:
        return start_h <= hour < end_h
    return hour >= start_h or hour < end_h


def seconds_until_morning(now_utc: Optional[datetime] = None) -> int:
    s = get_settings()
    try:
        tz = pytz.timezone(s.timezone)
    except Exception:
        tz = pytz.timezone("Asia/Kolkata")
    ref = now_utc or datetime.utcnow()
    aware = ref if ref.tzinfo else pytz.utc.localize(ref)
    local = aware.astimezone(tz)
    target = local.replace(hour=s.night_mode_end_hour, minute=0, second=0, microsecond=0)
    if target <= local:
        target += timedelta(days=1)
    return max(60, int((target - local).total_seconds()))


def order_groups(
    groups: List[Dict[str, Any]],
    mode: str = "sequential",
    shuffle: bool = False,
) -> List[Dict[str, Any]]:
    items = list(groups)
    if not items:
        return items
    if shuffle or mode == "random":
        random.shuffle(items)
        return items
    if mode == "smart":
        # Prefer groups without recent failures, then smaller member count/stable titles
        items.sort(key=lambda g: (1 if g.get("fail_reason") else 0, g.get("chat_title", "")))
        return items
    return items


def select_ad_for_step(
    ads: List[Any],
    send_mode: str,
    step_index: int,
) -> Tuple[Any, int]:
    """Select which saved ad message to send and return (ad_msg, next_index)."""
    if not ads:
        raise ValueError("No ads available")
    if send_mode == "round_robin":
        idx = step_index % len(ads)
        return ads[idx], (idx + 1) % len(ads)
    if send_mode == "random":
        return random.choice(ads), step_index
    idx = step_index % len(ads)
    return ads[idx], (idx + 1) % len(ads)


def compute_cycle_interval_seconds(user_cfg: Dict[str, Any], is_premium: bool) -> int:
    s = get_settings()
    if not is_premium:
        return s.free_interval_minutes * 60
    minutes = int(user_cfg.get("interval_min") or s.default_interval_minutes)
    return max(s.min_interval_minutes, minutes) * 60
