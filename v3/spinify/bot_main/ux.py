"""Smart Home & UX helpers: onboarding checklist, contextual primary CTA, cleaner card formatting."""

from __future__ import annotations

from dataclasses import dataclass
from typing import List

from spinify.services.formatting import progress_bar


@dataclass
class CampaignState:
    stage: str  # "connect" | "groups" | "ads" | "paused" | "running"
    connected_accounts: int
    active_accounts: int
    total_groups: int
    active_groups: int
    saved_ads_count: int
    drafts_count: int
    step_connect_done: bool
    step_groups_done: bool
    step_ads_done: bool

    @property
    def setup_done_count(self) -> int:
        return int(self.step_connect_done) + int(self.step_groups_done) + int(self.step_ads_done)

    @property
    def is_setup_complete(self) -> bool:
        return self.setup_done_count == 3

    @property
    def status_badge(self) -> str:
        return {
            "connect": "⚪ Setup Required",
            "groups": "🟡 Add Target Groups",
            "ads": "🟡 Create Your Ad",
            "paused": "⏸ Paused",
            "running": "🟢 Live & Running",
        }[self.stage]


def compute_campaign_state(
    sessions: List[dict],
    groups: List[dict],
    saved_ads_count: int = 0,
    drafts_count: int = 0,
) -> CampaignState:
    connected = [s for s in sessions if s.get("connected")]
    active_accts = [s for s in connected if not s.get("paused")]
    active_groups = [g for g in groups if g.get("enabled", True)]

    has_acct = len(connected) > 0
    has_groups = len(groups) > 0
    has_ads = (saved_ads_count + drafts_count) > 0

    if not has_acct:
        stage = "connect"
    elif not has_groups:
        stage = "groups"
    elif not has_ads:
        stage = "ads"
    elif not active_accts or not active_groups:
        stage = "paused"
    else:
        stage = "running"

    return CampaignState(
        stage=stage,
        connected_accounts=len(connected),
        active_accounts=len(active_accts),
        total_groups=len(groups),
        active_groups=len(active_groups),
        saved_ads_count=saved_ads_count,
        drafts_count=drafts_count,
        step_connect_done=has_acct,
        step_groups_done=has_groups,
        step_ads_done=has_ads,
    )


def format_setup_checklist(cs: CampaignState) -> str:
    """Compact 3-step visual onboarding checklist shown until setup is complete."""
    def _mark(done: bool) -> str:
        return "✅" if done else "○"

    bar = progress_bar(cs.setup_done_count / 3, length=6)
    return (
        f"<b>Quick Setup</b>  <code>{bar}</code> <b>{cs.setup_done_count}/3</b>\n"
        f"{_mark(cs.step_connect_done)}  Connect Telegram account\n"
        f"{_mark(cs.step_groups_done)}  Add at least one group\n"
        f"{_mark(cs.step_ads_done)}  Create your first ad"
    )


def primary_cta_spec(cs: CampaignState, login_bot_username: str, origin: str = "home") -> dict:
    """
    Return contextual top button spec:
      {"text": str, "callback_data": str} OR {"text": str, "url": str}
    """
    if cs.stage == "connect":
        return {"text": "🚀 Connect Your First Account", "url": f"https://t.me/{login_bot_username}"}
    if cs.stage == "groups":
        return {"text": "📥 Add Your First Group", "callback_data": "grp:add"}
    if cs.stage == "ads":
        return {"text": "📝 Create Your First Ad", "callback_data": "ad:create"}
    if cs.stage == "paused":
        return {"text": "▶️ Start Campaign", "callback_data": f"nav:campaign_toggle:start:{origin}"}
    return {"text": "⏸ Pause Campaign", "callback_data": f"nav:campaign_toggle:pause:{origin}"}
