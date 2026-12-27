"""Tests for smart campaign state, setup checklist, and contextual primary CTAs."""

from __future__ import annotations

from spinify.bot_main.keyboards import ads_menu_kb, dash_kb, groups_menu_kb, home_kb
from spinify.bot_main.ux import compute_campaign_state, format_setup_checklist, primary_cta_spec


def test_campaign_state_progression():
    # Step 1: No account
    cs0 = compute_campaign_state([], [], saved_ads_count=0, drafts_count=0)
    assert cs0.stage == "connect" and cs0.setup_done_count == 0
    cta0 = primary_cta_spec(cs0, "spinifyLoginbot")
    assert "Connect" in cta0["text"] and "url" in cta0
    assert "0/3" in format_setup_checklist(cs0)

    # Step 2: Account connected, no groups
    sess = [{"phone": "+911", "connected": True, "paused": False}]
    cs1 = compute_campaign_state(sess, [], saved_ads_count=0, drafts_count=0)
    assert cs1.stage == "groups" and cs1.setup_done_count == 1
    assert primary_cta_spec(cs1, "spinifyLoginbot")["callback_data"] == "grp:add"

    # Step 3: Groups added, no ads
    grps = [{"chat_id": -1001, "enabled": True}]
    cs2 = compute_campaign_state(sess, grps, saved_ads_count=0, drafts_count=0)
    assert cs2.stage == "ads" and cs2.setup_done_count == 2
    assert primary_cta_spec(cs2, "spinifyLoginbot")["callback_data"] == "ad:create"

    # Step 4: Setup done, paused
    paused_sess = [{"phone": "+911", "connected": True, "paused": True}]
    cs3 = compute_campaign_state(paused_sess, grps, saved_ads_count=1)
    assert cs3.stage == "paused" and cs3.is_setup_complete
    assert primary_cta_spec(cs3, "spinifyLoginbot", origin="dash")["callback_data"] == "nav:campaign_toggle:start:dash"

    # Step 5: Running
    cs4 = compute_campaign_state(sess, grps, saved_ads_count=2)
    assert cs4.stage == "running" and cs4.is_setup_complete
    assert primary_cta_spec(cs4, "spinifyLoginbot")["callback_data"] == "nav:campaign_toggle:pause:home"


def test_keyboards_include_contextual_cta_and_switcher():
    hk = home_kb(is_admin=True, primary_cta={"text": "⏸ Pause Campaign", "callback_data": "nav:campaign_toggle:pause:home"})
    assert hk.inline_keyboard[0][0].text == "⏸ Pause Campaign"

    dk = dash_kb(
        primary_cta={"text": "▶️ Start Campaign", "callback_data": "nav:campaign_toggle:start:dash"},
        sessions=[{"phone": "+919876543210"}, {"phone": "+918888777766"}],
        selected_phone="+919876543210",
    )
    assert dk.inline_keyboard[0][0].text == "▶️ Start Campaign"
    assert len(dk.inline_keyboard[1]) == 2  # Account switcher strip

    gk_empty = groups_menu_kb(has_groups=False)
    assert "First Group" in gk_empty.inline_keyboard[0][0].text

    ak_empty = ads_menu_kb(has_ads=False)
    assert "First Ad" in ak_empty.inline_keyboard[0][0].text
