"""Groups router — browse/filter, search, detail, add, bulk import, clean, export."""

from __future__ import annotations

from typing import Optional
from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import BufferedInputFile, CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from spinify.bot_main import keyboards as kb
from spinify.bot_main.states import GroupStates
from spinify.bot_main.ui import render_card
from spinify.core.security import escape_html, mask_phone
from spinify.db.repositories import actions as actions_repo
from spinify.db.repositories import config as config_repo
from spinify.db.repositories import groups as groups_repo
from spinify.db.repositories import sessions as sessions_repo

router = Router(name="groups")
_PAGE = 8


async def _active_phone(user_id: int) -> str | None:
    sessions = await sessions_repo.get_user_sessions(user_id, connected_only=True)
    if not sessions:
        return None
    connected_phones = {s["phone"] for s in sessions}
    cfg = await config_repo.get_user_config(user_id)
    selected = cfg.get("selected_phone")
    if selected and selected in connected_phones:
        return selected
    return sessions[0]["phone"]


async def _render_groups_menu(call: CallbackQuery) -> None:
    uid = call.from_user.id
    all_g = await groups_repo.get_user_groups(uid)
    active = sum(1 for g in all_g if g.get("enabled", True))
    paused = len(all_g) - active
    fail = sum(1 for g in all_g if g.get("fail_reason"))
    text = (
        f"<b>👥 My Groups</b>  ·  <code>{active}/{len(all_g)}</code> active\n\n"
        f"<blockquote>"
        f"<b>Total</b>   <code>{len(all_g)}</code>  |  "
        f"<b>Active</b>  <code>{active}</code>\n"
        f"<b>Paused</b>  <code>{paused}</code>  |  "
        f"<b>Failed</b>  <code>{fail}</code>"
        f"</blockquote>\n\n"
        + ("<i>Add your first target group to start sending.</i>" if not all_g else "<i>Choose an action below:</i>")
    )
    await render_card(call, text, reply_markup=kb.groups_menu_kb(has_groups=bool(all_g)))


@router.callback_query(F.data == "grp:menu")
async def cb_menu(call: CallbackQuery, state: Optional[FSMContext] = None) -> None:
    if state is not None:
        await state.clear()
    await call.answer()
    await _render_groups_menu(call)


@router.callback_query(F.data.startswith("grp:list:"))
async def cb_list(call: CallbackQuery) -> None:
    await call.answer()
    parts = call.data.split(":")
    status_filter = parts[2]
    page = int(parts[3])
    uid = call.from_user.id

    items = await groups_repo.get_user_groups(uid, status_filter=status_filter)
    total = len(items)
    chunk = items[page * _PAGE : (page + 1) * _PAGE]

    b = InlineKeyboardBuilder()
    b.row(
        InlineKeyboardButton(text="• All •" if status_filter == "all" else "All", callback_data="grp:list:all:0"),
        InlineKeyboardButton(text="• Active •" if status_filter == "active" else "Active", callback_data="grp:list:active:0"),
        InlineKeyboardButton(text="• Paused •" if status_filter == "paused" else "Paused", callback_data="grp:list:paused:0"),
        InlineKeyboardButton(text="• Fail •" if status_filter == "fail" else "Fail", callback_data="grp:list:fail:0"),
    )
    for g in chunk:
        dot = "🟢" if g.get("enabled", True) else ("⚠️" if g.get("fail_reason") else "⏸")
        title = (g.get("chat_title") or str(g["chat_id"]))[:34]
        b.row(InlineKeyboardButton(text=f"{dot} {title}", callback_data=f"grp:view:{g['chat_id']}"))

    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(text="◀️ Prev", callback_data=f"grp:list:{status_filter}:{page - 1}"))
    if (page + 1) * _PAGE < total:
        nav.append(InlineKeyboardButton(text="Next ▶️", callback_data=f"grp:list:{status_filter}:{page + 1}"))
    if nav:
        b.row(*nav)
    b.row(InlineKeyboardButton(text="⬅️ Groups", callback_data="grp:menu"))

    text = f"<b>👥 Groups — {status_filter.title()} ({total})</b>\n" + (
        "\nTap a group to inspect or toggle:" if chunk else "\n<i>No groups found in this filter.</i>"
    )
    await render_card(call, text, reply_markup=b.as_markup())


async def _render_group_detail(call: CallbackQuery, chat_id: int) -> None:
    g = await groups_repo.get_group(call.from_user.id, chat_id)
    if not g:
        await render_card(call, "Group not found.", reply_markup=kb.groups_menu_kb())
        return
    enabled = bool(g.get("enabled", True))
    text = (
        f"<b>{escape_html(g.get('chat_title', chat_id))}</b>\n\n"
        f"<blockquote>"
        f"<b>Chat ID</b>   <code>{chat_id}</code>\n"
        f"<b>Status</b>    {'🟢 Active' if enabled else '⏸ Paused'}\n"
        f"<b>Folder</b>    <code>{escape_html(g.get('folder', 'General'))}</code>\n"
        f"<b>Reason</b>    {escape_html(g.get('pause_reason') or '—')}"
        f"</blockquote>"
    )
    markup = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="⏸ Pause" if enabled else "▶️ Resume", callback_data=f"grp:tog:{chat_id}"),
            InlineKeyboardButton(text="🗑 Remove", callback_data=f"grp:del:{chat_id}"),
        ],
        [InlineKeyboardButton(text="⬅️ Back", callback_data="grp:list:all:0")],
    ])
    await render_card(call, text, reply_markup=markup)


@router.callback_query(F.data.startswith("grp:view:"))
async def cb_view(call: CallbackQuery) -> None:
    await call.answer()
    chat_id = int(call.data.split(":")[-1])
    await _render_group_detail(call, chat_id)


@router.callback_query(F.data.startswith("grp:tog:"))
async def cb_toggle(call: CallbackQuery) -> None:
    chat_id = int(call.data.split(":")[-1])
    g = await groups_repo.get_group(call.from_user.id, chat_id)
    if g:
        await groups_repo.toggle_group(call.from_user.id, chat_id, not bool(g.get("enabled", True)))
        await call.answer("Updated!")
    else:
        await call.answer("Group not found", show_alert=True)
    await _render_group_detail(call, chat_id)


@router.callback_query(F.data.startswith("grp:del:"))
async def cb_del(call: CallbackQuery) -> None:
    chat_id = int(call.data.split(":")[-1])
    await groups_repo.remove_group(call.from_user.id, chat_id)
    await call.answer("Group removed")
    await _render_groups_menu(call)


@router.callback_query(F.data == "grp:add")
async def cb_add(call: CallbackQuery, state: FSMContext) -> None:
    await call.answer()
    await state.set_state(GroupStates.add_single)
    await render_card(
        call,
        "<b>➕ Add Target Group</b>\n\nSend a group link or username:\n"
        "• <code>@groupusername</code>\n• <code>https://t.me/+invitehash</code>",
    )


@router.message(GroupStates.add_single, F.text)
async def msg_add_single(message: Message, state: FSMContext) -> None:
    uid = message.from_user.id
    link = (message.text or "").strip()
    data = await state.get_data()
    specific_phone = data.get("target_group_phone")
    await state.clear()

    if specific_phone:
        sess = await sessions_repo.get_session(uid, specific_phone)
        if not sess or not sess.get("connected"):
            await message.answer(
                "⚠️ That account is no longer connected. Reconnect it via the Login Bot first.",
                reply_markup=kb.home_kb(),
            )
            return
        phone = specific_phone
    else:
        phone = await _active_phone(uid)

    if not phone:
        await message.answer("⚠️ Connect an account first via the Login Bot.", reply_markup=kb.home_kb())
        return

    cfg = await config_repo.get_user_config(uid)
    await actions_repo.enqueue(uid, "addgroup", phone=phone, payload={"link": link})
    await message.answer(
        f"✅ Queued group join & add for <code>{escape_html(link)}</code>\n"
        f"Account: <code>{escape_html(mask_phone(phone, bool(cfg.get('mask_phone', True))))}</code>",
        reply_markup=kb.groups_menu_kb(),
    )


@router.callback_query(F.data == "grp:import")
async def cb_import(call: CallbackQuery, state: FSMContext) -> None:
    await call.answer()
    await state.set_state(GroupStates.bulk_import)
    await render_card(
        call,
        "<b>📥 Bulk Import Groups</b>\n\nPaste up to 50 group links or @usernames (one per line):",
    )


@router.message(GroupStates.bulk_import, F.text)
async def msg_bulk_import(message: Message, state: FSMContext) -> None:
    links = [l.strip() for l in (message.text or "").splitlines() if l.strip()]
    phone = await _active_phone(message.from_user.id)
    if not phone:
        await state.clear()
        await message.answer("⚠️ Connect an account first.", reply_markup=kb.home_kb())
        return
    await actions_repo.enqueue(message.from_user.id, "import_groups", phone=phone, payload={"links": links[:50]})
    await state.clear()
    await message.answer(f"✅ Queued bulk import of <code>{min(len(links), 50)}</code> group(s).", reply_markup=kb.groups_menu_kb())


@router.callback_query(F.data == "grp:search")
async def cb_search(call: CallbackQuery, state: FSMContext) -> None:
    await call.answer()
    await state.set_state(GroupStates.search)
    await render_card(call, "<b>🔍 Search Groups</b>\n\nSend a keyword to match group titles or usernames:")


@router.message(GroupStates.search, F.text)
async def msg_search(message: Message, state: FSMContext) -> None:
    q = (message.text or "").strip()
    await state.clear()
    items = await groups_repo.get_user_groups(message.from_user.id, search=q)
    if not items:
        await message.answer(f"No groups matched <code>{escape_html(q)}</code>.", reply_markup=kb.groups_menu_kb())
        return
    b = InlineKeyboardBuilder()
    for g in items[:15]:
        b.row(InlineKeyboardButton(text=f"{'🟢' if g.get('enabled', True) else '⏸'} {g.get('chat_title', g['chat_id'])[:34]}", callback_data=f"grp:view:{g['chat_id']}"))
    b.row(InlineKeyboardButton(text="⬅️ Groups", callback_data="grp:menu"))
    await message.answer(f"Found <code>{len(items)}</code> group(s) matching <code>{escape_html(q)}</code>:", reply_markup=b.as_markup())


@router.callback_query(F.data == "grp:clean")
async def cb_clean(call: CallbackQuery) -> None:
    phone = await _active_phone(call.from_user.id)
    if not phone:
        await call.answer("Connect an account first!", show_alert=True)
        return
    await actions_repo.enqueue(call.from_user.id, "clean_groups", phone=phone)
    await call.answer("Cleanup queued! Dead groups will be pruned automatically.", show_alert=True)


@router.callback_query(F.data == "grp:resume_all")
async def cb_resume_all(call: CallbackQuery) -> None:
    n = await groups_repo.set_all_groups_enabled(call.from_user.id, True)
    await call.answer(f"Resumed {n} group(s)")
    await _render_groups_menu(call)


@router.callback_query(F.data == "grp:pause_all")
async def cb_pause_all(call: CallbackQuery) -> None:
    n = await groups_repo.set_all_groups_enabled(call.from_user.id, False, reason="Paused all")
    await call.answer(f"Paused {n} group(s)")
    await _render_groups_menu(call)


@router.callback_query(F.data == "grp:export")
async def cb_export(call: CallbackQuery) -> None:
    await call.answer()
    items = await groups_repo.get_user_groups(call.from_user.id)
    if not items:
        await call.message.answer("No groups to export.")
        return
    lines = []
    for g in items:
        if g.get("username"):
            lines.append(f"@{g['username']}")
        else:
            lines.append(f"{g['chat_id']} # {g.get('chat_title', '')}")
    buf = ("\n".join(lines)).encode("utf-8")
    await call.message.answer_document(BufferedInputFile(buf, filename="spinify_groups.txt"), caption=f"Exported {len(items)} group(s).")


@router.callback_query(F.data == "grp:clear_confirm")
async def cb_clear_confirm(call: CallbackQuery) -> None:
    await call.answer()
    markup = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="🗑 Yes, Clear All", callback_data="grp:clear_yes"),
            InlineKeyboardButton(text="✖️ Cancel", callback_data="grp:menu"),
        ]
    ])
    await render_card(call, "<b>Confirm Clear All Groups</b>\n\nThis removes every target group from your account.", reply_markup=markup)


@router.callback_query(F.data == "grp:clear_yes")
async def cb_clear_yes(call: CallbackQuery) -> None:
    n = await groups_repo.clear_all_groups(call.from_user.id)
    await call.answer(f"Removed {n} group(s)")
    await _render_groups_menu(call)
