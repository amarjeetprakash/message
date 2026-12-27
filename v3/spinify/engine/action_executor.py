"""Allowlisted bot_actions executor running against live Telethon clients."""

from __future__ import annotations

import logging
import os
import re
from typing import Any, Dict, List

from telethon import utils
from telethon.tl.functions.messages import CheckChatInviteRequest, GetDialogFiltersRequest, ImportChatInviteRequest
from telethon.tl.functions.photos import UploadProfilePhotoRequest
from telethon.tl.functions.channels import JoinChannelRequest
from telethon.tl.types import ChatInvite, ChatInviteAlready

from spinify.core.config import get_settings
from spinify.db.repositories import actions as actions_repo
from spinify.db.repositories import config as config_repo
from spinify.db.repositories import groups as groups_repo
from spinify.db.repositories import logs as logs_repo
from spinify.db.repositories import plans as plans_repo
from spinify.services.error_mapper import map_telegram_error
from spinify.services.formatting import is_system_message, to_small_caps
from spinify.services.notifications import notify_user
from spinify.core.security import escape_html, is_owner, resolve_safe_staged_path

logger = logging.getLogger(__name__)

_INVITE_RE = re.compile(r"(?:https?://)?t\.me/(?:\+|joinchat/)([A-Za-z0-9_-]+)", re.I)
_USERNAME_RE = re.compile(r"(?:https?://)?t\.me/([A-Za-z0-9_]{4,})|@([A-Za-z0-9_]{4,})", re.I)


async def collect_saved_ads(client, user_id: int, phone: str) -> List[Dict[str, Any]]:
    ads: List[Dict[str, Any]] = []
    async for msg in client.iter_messages("me", limit=100):
        if is_system_message(msg):
            continue
        text = (getattr(msg, "text", None) or "").strip()
        has_media = bool(getattr(msg, "media", None))
        if not text and not has_media:
            continue
        media_type = type(msg.media).__name__.replace("MessageMedia", "") if has_media else None
        preview = text.replace("\n", " ")[:120] if text else f"[{media_type or 'Media'}]"
        ads.append({
            "msg_id": int(msg.id),
            "preview": preview,
            "has_media": has_media,
            "media_type": media_type,
            "date": msg.date.isoformat() if getattr(msg, "date", None) else None,
        })
        if len(ads) >= 50:
            break
    await actions_repo.save_ads_cache(user_id, phone, ads)
    return ads


async def _resolve_and_join_group(client, raw_link: str):
    link = raw_link.strip()
    m_inv = _INVITE_RE.search(link)
    if m_inv:
        invite_hash = m_inv.group(1)
        info = await client(CheckChatInviteRequest(invite_hash))
        if isinstance(info, ChatInviteAlready):
            return info.chat
        if isinstance(info, ChatInvite):
            res = await client(ImportChatInviteRequest(invite_hash))
            return res.chats[0] if getattr(res, "chats", None) else None
    m_user = _USERNAME_RE.search(link)
    if m_user:
        username = m_user.group(1) or m_user.group(2)
        entity = await client.get_entity(username)
        try:
            await client(JoinChannelRequest(entity))
        except Exception:
            pass
        return entity
    return await client.get_entity(link)


async def process_pending_actions(client, user_id: int, phone: str, worker=None, max_per_tick: int = 3) -> int:
    if not client or not client.is_connected():
        return 0
    done = 0
    for _ in range(max_per_tick):
        action = await actions_repo.claim_next(user_id, phone)
        if not action:
            break
        done += 1
        await _execute_one(client, user_id, phone, action, worker=worker)
    return done


async def _finish(action_id: str, user_id: int, action_type: str, result: str, status: str = "completed", error: str | None = None) -> None:
    """Persist action result and push an instant 1-line completion update to the user."""
    await actions_repo.complete(action_id, result, status=status, error=error)
    icon = "✅" if status == "completed" else "⚠️"
    label = action_type.replace("_", " ").title()
    await notify_user(user_id, f"{icon} <b>{escape_html(label)}</b> — {escape_html(result)}")


async def _execute_one(client, user_id: int, phone: str, action: Dict[str, Any], worker=None) -> None:
    aid = action["action_id"]
    atype = action.get("action_type", "")
    payload = action.get("payload") or {}
    s = get_settings()

    if atype not in actions_repo.ALLOWED_ACTION_TYPES:
        await _finish(aid, user_id, atype, "Unsupported action.", status="failed", error="invalid_action")
        return

    if atype in actions_repo.PREMIUM_ACTION_TYPES and not is_owner(user_id):
        if not await plans_repo.is_plan_active(user_id):
            await _finish(aid, user_id, atype, "Premium plan required.", status="failed", error="premium_required")
            return

    try:
        if atype == "show_ads":
            ads = await collect_saved_ads(client, user_id, phone)
            await _finish(aid, user_id, atype, f"Synced {len(ads)} ad(s) from Saved Messages.")
            return

        if atype == "set_ad":
            ad_text = (payload.get("text") or "").strip()
            use_sc = bool(payload.get("small_caps", False))
            replace_existing = bool(payload.get("replace", True))
            raw_media = payload.get("media_path")
            media_path = None
            if raw_media:
                safe = resolve_safe_staged_path(raw_media, user_id, s.media_staging_dir)
                if not safe or not safe.exists():
                    await actions_repo.complete(aid, "Media file expired. Upload again.", status="failed", error="media_missing")
                    return
                media_path = str(safe)

            if not ad_text and not media_path:
                await actions_repo.complete(aid, "Ad content cannot be empty.", status="failed", error="empty_ad")
                return

            try:
                if replace_existing:
                    del_ids = [m.id async for m in client.iter_messages("me", limit=100) if not is_system_message(m)]
                    if del_ids:
                        await client.delete_messages("me", del_ids)

                final_text = to_small_caps(ad_text) if (ad_text and use_sc) else ad_text
                if media_path:
                    await client.send_file("me", media_path, caption=final_text or None)
                else:
                    await client.send_message("me", final_text)

                ads = await collect_saved_ads(client, user_id, phone)
                await logs_repo.log_event("account", f"Saved ad updated ({len(ads)} total)", user_id=user_id, phone=phone)
                await _finish(aid, user_id, atype, f"Ad saved to Saved Messages ({len(ads)} total).")
            finally:
                if media_path and os.path.exists(media_path):
                    try:
                        os.remove(media_path)
                    except OSError:
                        pass
            return

        if atype == "remove_ad":
            msg_id = int(payload.get("msg_id") or 0)
            if msg_id <= 0:
                await actions_repo.complete(aid, "Invalid message ID.", status="failed", error="invalid_msg_id")
                return
            await client.delete_messages("me", [msg_id])
            ads = await collect_saved_ads(client, user_id, phone)
            await _finish(aid, user_id, atype, f"Removed ad #{msg_id}. {len(ads)} left.")
            return

        if atype == "clear_ads":
            del_ids = [m.id async for m in client.iter_messages("me", limit=100) if not is_system_message(m)]
            if del_ids:
                await client.delete_messages("me", del_ids)
            await actions_repo.save_ads_cache(user_id, phone, [])
            await _finish(aid, user_id, atype, f"Cleared {len(del_ids)} ad(s) from Saved Messages.")
            return

        if atype in ("addgroup", "import_groups"):
            raw_links = payload.get("links") or ([payload.get("link")] if payload.get("link") else [])
            links = [str(l).strip() for l in raw_links if str(l).strip()]
            folder = (payload.get("folder") or "General")[:40]
            if not links:
                await actions_repo.complete(aid, "No links provided.", status="failed", error="empty_links")
                return

            is_prem = await plans_repo.is_plan_active(user_id)
            prem_cap, free_cap = await config_repo.get_effective_group_limits()
            cap = prem_cap if is_prem else free_cap
            added, failed = 0, 0
            for link in links[:50]:
                try:
                    entity = await _resolve_and_join_group(client, link)
                    if not entity:
                        failed += 1
                        continue
                    title = getattr(entity, "title", None) or getattr(entity, "username", str(entity.id))
                    username = getattr(entity, "username", None)
                    peer_id = int(utils.get_peer_id(entity))
                    ok, _, _ = await groups_repo.add_group(
                        user_id=user_id,
                        chat_id=peer_id,
                        chat_title=title,
                        account_phone=phone,
                        username=username,
                        folder=folder,
                        max_groups=cap,
                    )
                    if ok:
                        added += 1
                    else:
                        failed += 1
                        break
                except Exception:
                    failed += 1
            await _finish(aid, user_id, atype, f"Added {added} group(s), failed/skipped {failed}.")
            return

        if atype == "list_folders":
            try:
                filters_res = await client(GetDialogFiltersRequest())
                names = []
                for f in getattr(filters_res, "filters", []):
                    title = getattr(f, "title", None)
                    if title:
                        text = getattr(title, "text", str(title))
                        names.append(text)
                msg = "Telegram folders: " + (", ".join(names) if names else "none found")
                await actions_repo.complete(aid, msg)
            except Exception as exc:
                await actions_repo.complete(aid, f"Could not list folders: {exc}", status="failed")
            return

        if atype == "clean_groups":
            removed_stale = await groups_repo.remove_stale_failing_groups(user_id, hours=24)
            removed_repeat = await groups_repo.remove_repeatedly_failing_groups(user_id)
            groups = await groups_repo.get_user_groups(user_id, phone=phone)
            live_removed = 0
            for g in groups:
                try:
                    await client.get_entity(int(g["chat_id"]))
                except Exception as exc:
                    mapped = map_telegram_error(exc)
                    if mapped["error_code"] in ("LINK_INVALID", "ENTITY_NOT_FOUND", "PERMISSION_DENIED", "TOPIC_CLOSED", "DISCUSSION_GROUP_REQUIRED"):
                        await groups_repo.remove_group(user_id, int(g["chat_id"]), phone=phone)
                        live_removed += 1
            await _finish(aid, user_id, atype, f"Cleaned {removed_stale} stale + {removed_repeat} repeat-fail + {live_removed} dead group(s).")
            return

        if atype == "health_check":
            me = await client.get_me()
            dialogs = await client.get_dialogs(limit=1)
            await _finish(
                aid,
                user_id,
                atype,
                f"Online as {me.first_name or 'User'} (@{me.username or 'no_username'}) • Dialogs accessible ({len(dialogs) > 0}).",
            )
            return

        if atype == "check_send":
            ads = await collect_saved_ads(client, user_id, phone)
            groups = await groups_repo.get_user_groups(user_id, phone=phone, enabled_only=True)
            if not ads:
                await actions_repo.complete(aid, "No ads found in Saved Messages.", status="failed", error="no_ads")
                return
            if not groups:
                await actions_repo.complete(aid, "No active groups to test.", status="failed", error="no_groups")
                return
            target = groups[0]
            msg = await client.get_messages("me", ids=ads[0]["msg_id"])
            await client.send_message(int(target["chat_id"]), msg)
            await logs_repo.log_send(user_id, int(target["chat_id"]), ads[0]["msg_id"], status="success", phone=phone)
            await _finish(aid, user_id, atype, f"Test send succeeded to '{target.get('chat_title', target['chat_id'])}'.")
            return

        if atype == "setpfp":
            raw_path = payload.get("media_path")
            safe = resolve_safe_staged_path(raw_path, user_id, s.pfp_dir)
            if not safe or not safe.exists():
                await actions_repo.complete(aid, "Profile photo file missing.", status="failed", error="pfp_missing")
                return
            try:
                uploaded = await client.upload_file(str(safe))
                await client(UploadProfilePhotoRequest(file=uploaded))
                await _finish(aid, user_id, atype, "Profile photo updated successfully.")
            finally:
                try:
                    os.remove(safe)
                except OSError:
                    pass
            return

        if atype == "clear_all":
            g_del = await groups_repo.clear_all_groups(user_id, phone=phone)
            del_ids = [m.id async for m in client.iter_messages("me", limit=100) if not is_system_message(m)]
            if del_ids:
                await client.delete_messages("me", del_ids)
            await actions_repo.save_ads_cache(user_id, phone, [])
            await _finish(aid, user_id, atype, f"Wiped {g_del} group(s) and {len(del_ids)} ad(s).")
            return

        if atype == "restart":
            if worker is not None:
                worker.request_restart()
            await actions_repo.complete(aid, "Restart signal queued for account worker.")
            return

    except Exception as exc:
        mapped = map_telegram_error(exc)
        logger.warning(f"[{user_id}/{phone}] Action {atype} failed: {mapped['display_message']}")
        await _finish(aid, user_id, atype, mapped["display_message"], status="failed", error=mapped["error_code"])
