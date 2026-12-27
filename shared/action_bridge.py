"""
Action Bridge executor — safely executes allowlisted MongoDB `bot_actions`
using an already-connected Telethon client without altering the message-delivery engine.
"""

import logging
import re
from datetime import datetime
from typing import Optional

from models.bot_action import (
    ALLOWED_ACTION_TYPES,
    PREMIUM_ACTION_TYPES,
    claim_pending_action,
    complete_bot_action,
    save_ads_preview_cache,
)
from models.plan import is_plan_active
from core.config import OWNER_ID

logger = logging.getLogger(__name__)


async def _collect_saved_ads(client, user_id: int, phone: str) -> list[dict]:
    """Read non-system Saved Messages ads and persist sanitized previews."""
    from shared.utils import is_system_or_command_message

    ads = []
    async for msg in client.iter_messages("me", limit=100):
        if is_system_or_command_message(msg):
            continue
        text = (getattr(msg, "text", None) or "").strip()
        has_media = bool(getattr(msg, "media", None))
        if not text and not has_media:
            continue
        media_type = None
        if has_media:
            media_type = type(msg.media).__name__.replace("MessageMedia", "")
        preview = text.replace("\n", " ")[:120] if text else f"[{media_type or 'Media'}]"
        ads.append({
            "msg_id": msg.id,
            "preview": preview,
            "has_media": has_media,
            "media_type": media_type,
            "date": msg.date.isoformat() if getattr(msg, "date", None) else None,
        })
        if len(ads) >= 50:
            break

    await save_ads_preview_cache(user_id, phone, ads)
    return ads


class _ActionResultMessage:
    """Lightweight message shim so existing command helpers can report cleanly without spamming Saved Messages."""

    def __init__(self, user_id: int, text: str = ""):
        self.sender_id = user_id
        self.text = text
        self.id = 0
        self.captured: list[str] = []

    async def reply(self, text: str, *args, **kwargs):
        self.captured.append(str(text))
        return self

    async def edit(self, text: str, *args, **kwargs):
        if self.captured:
            self.captured[-1] = str(text)
        else:
            self.captured.append(str(text))
        return self

    async def get_reply_message(self):
        return None


async def process_pending_actions_for_client(
    client,
    user_id: int,
    phone: str,
    sender=None,
    max_per_tick: int = 3,
) -> int:
    """Claim and execute up to `max_per_tick` pending bot actions for one account."""
    if not client or not getattr(client, "is_connected", None) or not client.is_connected():
        return 0

    processed = 0
    for _ in range(max_per_tick):
        action = await claim_pending_action(user_id, phone)
        if not action:
            break
        processed += 1
        await _execute_single_action(client, user_id, phone, action, sender=sender)
    return processed


async def _execute_single_action(client, user_id: int, phone: str, action: dict, sender=None):
    """Execute one claimed bot_action with server-side authorization checks."""
    action_id = action["action_id"]
    action_type = action.get("action_type", "")
    payload = action.get("payload") or {}

    if action_type not in ALLOWED_ACTION_TYPES:
        await complete_bot_action(action_id, "Unsupported action.", status="failed", error="invalid_action")
        return

    # Re-verify server-side plan authorization for premium actions
    if action_type in PREMIUM_ACTION_TYPES and user_id != OWNER_ID:
        if not await is_plan_active(user_id):
            await complete_bot_action(
                action_id,
                "Premium subscription required for this action.",
                status="failed",
                error="premium_required",
            )
            return

    try:
        if action_type == "show_ads":
            ads = await _collect_saved_ads(client, user_id, phone)
            await complete_bot_action(action_id, f"Synced {len(ads)} saved ad(s) from {phone}.")
            return

        if action_type == "set_ad":
            import os
            ad_text = (payload.get("text") or "").strip()
            use_small_caps = bool(payload.get("small_caps", False))
            replace_existing = bool(payload.get("replace", True))
            raw_media_path = payload.get("media_path")
            media_path = None

            if raw_media_path:
                from main_bot.utils.ui import AD_MEDIA_DIR, resolve_safe_staged_path
                media_path = resolve_safe_staged_path(raw_media_path, user_id, AD_MEDIA_DIR)
                if not media_path or not os.path.exists(media_path):
                    await complete_bot_action(
                        action_id,
                        "Uploaded media file is no longer available. Please try again.",
                        status="failed",
                        error="media_missing",
                    )
                    return

            if not ad_text and not media_path:
                await complete_bot_action(action_id, "Ad content cannot be empty.", status="failed", error="empty_ad")
                return

            try:
                if replace_existing:
                    from shared.utils import is_system_or_command_message
                    del_ids = []
                    async for m in client.iter_messages("me", limit=100):
                        if not is_system_or_command_message(m):
                            del_ids.append(m.id)
                    if del_ids:
                        await client.delete_messages("me", del_ids, revoke=True)

                if ad_text and use_small_caps:
                    from shared.utils import to_small_caps
                    ad_text = to_small_caps(ad_text)

                if media_path:
                    sent = await client.send_file("me", media_path, caption=ad_text or None)
                else:
                    sent = await client.send_message("me", ad_text)
            finally:
                if media_path and os.path.exists(media_path):
                    try:
                        os.remove(media_path)
                    except Exception:
                        pass

            if sender is not None:
                if hasattr(sender, "_bad_ad_ids"):
                    sender._bad_ad_ids.clear()
                sender.ads_updated = True
                if hasattr(sender, "wake_up_event"):
                    sender.wake_up_event.set()
            ads = await _collect_saved_ads(client, user_id, phone)
            kind = "media ad" if media_path else "text ad"
            await complete_bot_action(
                action_id,
                f"Saved {kind} #{sent.id} ({len(ads)} total active ad(s) on {phone}).",
            )
            return

        if action_type == "remove_ad":
            msg_id = int(payload.get("msg_id", 0))
            if msg_id <= 0:
                await complete_bot_action(action_id, "Invalid message ID.", status="failed", error="invalid_msg_id")
                return
            await client.delete_messages("me", [msg_id])
            if sender is not None:
                sender.ads_updated = True
                if hasattr(sender, "wake_up_event"):
                    sender.wake_up_event.set()
            ads = await _collect_saved_ads(client, user_id, phone)
            await complete_bot_action(action_id, f"Removed ad #{msg_id}. {len(ads)} ad(s) remaining.")
            return

        if action_type == "clear_ads":
            from shared.utils import is_system_or_command_message
            del_ids = []
            async for m in client.iter_messages("me", limit=200):
                if not is_system_or_command_message(m):
                    del_ids.append(m.id)
            if del_ids:
                await client.delete_messages("me", del_ids, revoke=True)
            if sender is not None:
                if hasattr(sender, "_bad_ad_ids"):
                    sender._bad_ad_ids.clear()
                if hasattr(sender, "_active_ad_ids"):
                    sender._active_ad_ids.clear()
                sender.ads_updated = True
                if hasattr(sender, "wake_up_event"):
                    sender.wake_up_event.set()
            await save_ads_preview_cache(user_id, phone, [])
            await complete_bot_action(action_id, f"Cleared {len(del_ids)} ad message(s) from Saved Messages.")
            return

        if action_type == "clear_all":
            from models.group import clear_user_groups
            from shared.utils import is_system_or_command_message
            removed_groups = await clear_user_groups(user_id)
            del_ids = []
            async for m in client.iter_messages("me", limit=200):
                if not is_system_or_command_message(m):
                    del_ids.append(m.id)
            if del_ids:
                await client.delete_messages("me", del_ids)
            if sender is not None:
                sender.ads_updated = True
                if hasattr(sender, "wake_up_event"):
                    sender.wake_up_event.set()
            await save_ads_preview_cache(user_id, phone, [])
            await complete_bot_action(
                action_id,
                f"Wiped {removed_groups} group(s) and {len(del_ids)} saved ad message(s).",
            )
            return

        if action_type == "clean_groups":
            from models.group import clean_unusable_groups
            purged, remaining = await clean_unusable_groups(user_id, phone=phone, client=client)
            if sender is not None:
                sender.last_auto_clean_at = datetime.utcnow()
            await complete_bot_action(
                action_id,
                f"Live clean done: purged {purged} unusable group(s), {remaining} active remaining.",
            )
            return

        if action_type == "restart":
            if sender is not None:
                if hasattr(sender, "config_cache"):
                    sender.config_cache.clear()
                sender.ads_updated = True
                sender.error_streak = 0
                if hasattr(sender, "wake_up_event"):
                    sender.wake_up_event.set()
                await complete_bot_action(action_id, f"Worker reloaded for {phone} (cache cleared & woken up).")
            else:
                await complete_bot_action(
                    action_id,
                    f"Session {phone} is online via listener. Config cache invalidated.",
                )
            return

        if action_type == "setpfp":
            import os
            from models.plan import get_plan
            raw_photo_path = payload.get("photo_path")
            photo_path = None
            if raw_photo_path:
                from main_bot.utils.ui import PFP_UPLOAD_DIR, resolve_safe_staged_path
                photo_path = resolve_safe_staged_path(raw_photo_path, user_id, PFP_UPLOAD_DIR)

            plan = await get_plan(user_id)
            p_type = (plan.get("plan_type") or "").lower() if plan else ""
            is_paid = user_id == OWNER_ID or (
                await is_plan_active(user_id) and p_type and not any(k in p_type for k in ("free", "trial"))
            )
            if not photo_path and is_paid:
                await complete_bot_action(
                    action_id,
                    "Paid Premium accounts keep their own custom profile photo. Use Upload Custom Photo instead.",
                )
                return
            try:
                from shared.pfp_manager import set_client_profile_photo
                ok = await set_client_profile_photo(client, photo_path=photo_path)
            finally:
                if photo_path and os.path.exists(photo_path):
                    try:
                        os.remove(photo_path)
                    except Exception:
                        pass
            if ok:
                await complete_bot_action(action_id, f"Updated profile photo for {phone}.")
            else:
                await complete_bot_action(
                    action_id,
                    "Failed to update profile photo (pool empty or Telegram error).",
                    status="failed",
                    error="pfp_failed",
                )
            return

        if action_type == "addgroup":
            target = (payload.get("target") or "").strip()
            if not target:
                await complete_bot_action(action_id, "No group link/username provided.", status="failed", error="empty_target")
                return
            if "addlist/" in target.lower():
                from worker.commands import handle_addfolder
                shim = _ActionResultMessage(user_id, f".addfolder {target}")
                await handle_addfolder(client, user_id, shim, f".addfolder {target}")
            else:
                from worker.commands import handle_addgroup
                shim = _ActionResultMessage(user_id, f".addgroup {target}")
                await handle_addgroup(client, user_id, shim, f".addgroup {target}")
            summary = "\n".join(shim.captured[-2:]).strip() if shim.captured else "Group add request finished."
            await complete_bot_action(action_id, _strip_md_noise(summary)[:1200])
            return

        if action_type == "import_groups":
            raw = (payload.get("raw") or "").strip()
            if not raw:
                await complete_bot_action(action_id, "No URLs provided.", status="failed", error="empty_import")
                return
            from worker.commands import handle_importgroups
            shim = _ActionResultMessage(user_id, f".import {raw}")
            await handle_importgroups(client, user_id, shim, f".import {raw}")
            summary = "\n".join(shim.captured[-2:]).strip() if shim.captured else "Import finished."
            await complete_bot_action(action_id, _strip_md_noise(summary)[:1200])
            return

        if action_type == "list_folders":
            from worker.commands import handle_folders
            shim = _ActionResultMessage(user_id, ".folders")
            await handle_folders(client, user_id, shim)
            summary = "\n".join(shim.captured[-2:]).strip() if shim.captured else "Folder list fetched."
            await complete_bot_action(action_id, _strip_md_noise(summary)[:1200])
            return

        if action_type == "addfolder":
            target = (payload.get("target") or "").strip()
            if not target:
                await complete_bot_action(action_id, "No folder name or addlist link provided.", status="failed", error="empty_folder")
                return
            from worker.commands import handle_addfolder
            shim = _ActionResultMessage(user_id, f".addfolder {target}")
            await handle_addfolder(client, user_id, shim, f".addfolder {target}")
            summary = "\n".join(shim.captured[-2:]).strip() if shim.captured else "Folder sync finished."
            await complete_bot_action(action_id, _strip_md_noise(summary)[:1200])
            return

        if action_type == "health_check":
            from worker.commands import handle_health
            shim = _ActionResultMessage(user_id, ".health live")
            await handle_health(client, user_id, shim, ".health live", sender=sender)
            summary = "\n".join(shim.captured[-2:]).strip() if shim.captured else "Health check completed."
            await complete_bot_action(action_id, _strip_md_noise(summary)[:1500])
            return

        if action_type == "check_send":
            from worker.commands import handle_check
            shim = _ActionResultMessage(user_id, ".check")
            await handle_check(client, user_id, shim, ".check", sender=sender)
            summary = "\n".join(shim.captured[-2:]).strip() if shim.captured else "Send test completed."
            await complete_bot_action(action_id, _strip_md_noise(summary)[:1500])
            return

    except Exception as e:
        logger.error(f"Action bridge error ({action_type} / {action_id}): {e}")
        await complete_bot_action(action_id, f"Action failed: {e}", status="failed", error=type(e).__name__)


def _strip_md_noise(text: str) -> str:
    """Clean markdown noise and legacy dot-command hints from worker output."""
    cleaned = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    cleaned = re.sub(r"Type `?\.[a-z]+`?[^\n]*", "Use the corresponding menu button to continue.", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"Use `?\.[a-z]+`?[^\n]*", "Use the corresponding menu button to continue.", cleaned, flags=re.IGNORECASE)
    return cleaned.strip()
