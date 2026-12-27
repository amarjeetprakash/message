"""Adaptive anti-ban controller: jitter, warm-up scaling, FloodWait decay, and circuit breaker."""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional


@dataclass
class AdaptiveDelayController:
    """Dynamically adjusts send delays based on Telegram rate-limit signals."""

    base_gap: int
    jitter_min: float = 0.8
    jitter_max: float = 1.25
    max_multiplier: float = 8.0
    warmup_multiplier: float = 1.0
    multiplier: float = 1.0
    success_streak: int = 0
    flood_count_window: int = 0
    flood_timestamps: list = field(default_factory=list)
    last_flood_at: Optional[datetime] = None
    cooldown_until: Optional[datetime] = None
    _rng: random.Random = field(default_factory=random.Random, repr=False)

    def _decay(self, now: Optional[datetime] = None) -> None:
        if not self.last_flood_at or self.multiplier <= 1.0:
            return
        ref = now or datetime.utcnow()
        elapsed = max(0.0, (ref - self.last_flood_at).total_seconds())
        decay_periods = elapsed / 300.0  # 15% decay every 5 minutes of rest
        factor = 0.85 ** decay_periods
        self.multiplier = max(1.0, 1.0 + (self.multiplier - 1.0) * factor)

    def next_delay(self, now: Optional[datetime] = None) -> float:
        """Compute next humanized sleep duration in seconds."""
        self._decay(now)
        jitter = self._rng.uniform(self.jitter_min, self.jitter_max)
        raw = self.base_gap * self.multiplier * self.warmup_multiplier * jitter
        return max(3.0, round(raw, 2))

    def on_success(self) -> None:
        self.success_streak += 1
        if self.success_streak >= 10:
            self.multiplier = max(1.0, self.multiplier * 0.9)
            self.flood_count_window = max(0, self.flood_count_window - 1)
            self.success_streak = 0

    def on_flood_wait(self, wait_seconds: int, now: Optional[datetime] = None) -> int:
        ref = now or datetime.utcnow()
        cutoff = ref - timedelta(hours=1)
        self.flood_timestamps = [t for t in self.flood_timestamps if t >= cutoff]
        self.flood_timestamps.append(ref)
        self.last_flood_at = ref
        self.flood_count_window = len(self.flood_timestamps)
        self.success_streak = 0
        boosted = max(self.multiplier * 1.4, (wait_seconds / max(1, self.base_gap)) * 1.1)
        self.multiplier = min(self.max_multiplier, boosted)
        # Add small safety padding to Telegram's required wait
        padded = int(wait_seconds + self._rng.uniform(3, 10))
        self.cooldown_until = ref + timedelta(seconds=padded)
        return padded

    def should_auto_pause(self, limit: int = 3, now: Optional[datetime] = None) -> bool:
        ref = now or datetime.utcnow()
        cutoff = ref - timedelta(hours=1)
        self.flood_timestamps = [t for t in self.flood_timestamps if t >= cutoff]
        self.flood_count_window = len(self.flood_timestamps)
        return self.flood_count_window >= max(1, limit)

    def on_peer_flood(self, cooldown_hours: int = 2, now: Optional[datetime] = None) -> datetime:
        ref = now or datetime.utcnow()
        self.last_flood_at = ref
        self.success_streak = 0
        self.multiplier = self.max_multiplier
        self.cooldown_until = ref + timedelta(hours=cooldown_hours)
        return self.cooldown_until

    def is_in_cooldown(self, now: Optional[datetime] = None) -> bool:
        if not self.cooldown_until:
            return False
        return (now or datetime.utcnow()) < self.cooldown_until

    def remaining_cooldown(self, now: Optional[datetime] = None) -> float:
        if not self.cooldown_until:
            return 0.0
        return max(0.0, (self.cooldown_until - (now or datetime.utcnow())).total_seconds())
