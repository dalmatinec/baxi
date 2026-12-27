"""/fc в чате и кнопки периодов: карточка меняется на месте, новых сообщений нет."""

import time

from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot import db
from bot.guard.fc import logic, store
from bot.guard.fc.texts import render
from bot.services.out import say
from bot.textutil import esc, mention

router = Router(name="fc")
_members: dict[int, tuple[float, int]] = {}


async def _member_count(bot: Bot, chat_id: int) -> int:
    hit = _members.get(chat_id)
    if hit and time.time() - hit[0] < 600:
        return hit[1]
    try:
        n = await bot.get_chat_member_count(chat_id)
    except Exception:
        n = hit[1] if hit else 0
    _members[chat_id] = (time.time(), n)
    return n


async def _who(chat_id: int, user_id: int) -> str:
    row = await db.get_user(chat_id, user_id)
    if row is None:
        return mention(user_id, f"ID {user_id}")
    return mention(user_id, f"@{row['username']}" if row["username"] else row["name"])


def keyboard(active: str) -> InlineKeyboardMarkup:
    def b(k: str) -> InlineKeyboardButton:
        return InlineKeyboardButton(text=logic.PERIOD_BUTTON[k], callback_data=f"fc:{k}",
                                    style="primary" if k == active else None)
    return InlineKeyboardMarkup(inline_keyboard=[[b("h"), b("d")], [b("w"), b("a")]])


async def card(bot: Bot, chat_id: int, title: str, period: str) -> str:
    total, rows = await store.top(chat_id, logic.PERIODS[period])
    lines = []
    for i, (uid, n) in enumerate(rows):
        place = logic.MEDALS[i] if i < 3 else f"<b>{i + 1}.</b>"
        lines.append(f"{place} {await _who(chat_id, uid)} · <b>{n}</b>")
    return await render("fc_card", чат=esc(title), период=logic.PERIOD_TEXT[period], сообщений=total,
                        участников=await _member_count(bot, chat_id),
                        топ="\n".join(lines) or await render("fc_empty"))


USER_BUTTON = {"h": "🕐 Час", "d": "🌅 Сегодня", "w": "🗓 Неделя", "a": "♾ Всё время"}


def user_keyboard(uid: int, active: str) -> InlineKeyboardMarkup:
    def b(k: str) -> InlineKeyboardButton:
        return InlineKeyboardButton(text=USER_BUTTON[k], callback_data=f"fcu:{uid}:{k}",
                                    style="primary" if k == active else None)
    return InlineKeyboardMarkup(inline_keyboard=[
        [b("h"), b("d")], [b("w"), b("a")],
        [InlineKeyboardButton(text="🌐 ФК в других чатах", callback_data=f"fco:{uid}")],
        [InlineKeyboardButton(text="⬅️ Общий ФК чата", callback_data="fc:a")]])


async def user_card(chat_id: int, title: str, uid: int, period: str) -> str:
    n, place = await store.user_stat(chat_id, uid, logic.PERIODS[period])
    return await render("fc_user", кто=await _who(chat_id, uid), чат=esc(title), период=logic.PERIOD_TEXT[period],
                        сообщений=f"<b>{n}</b>", место=f"<b>{place}</b>" if place else "нет")


async def show(message: Message, bot: Bot) -> None:
    """/fc: ответом на сообщение ФК этого человека (на своё: свой), без ответа ФК всего чата."""
    r = message.reply_to_message
    if r is not None and message.message_thread_id and r.message_id == message.message_thread_id:
        r = None   # в темах «ответ» на шапку темы: это не ответ человеку
    target = r.from_user if r is not None and r.from_user and not r.from_user.is_bot else None
    if target is not None:
        return await say(bot, message.chat.id, await user_card(message.chat.id, message.chat.title or "", target.id, "a"),
                         reply_to=message, markup=user_keyboard(target.id, "a"))
    await say(bot, message.chat.id, await card(bot, message.chat.id, message.chat.title or "", "a"),
              reply_to=message, markup=keyboard("a"))


async def _edit(cb: CallbackQuery, text: str, markup) -> None:
    try:
        await cb.message.edit_text(text, parse_mode="HTML", reply_markup=markup)
    except Exception as exc:
        if "not modified" not in str(exc):
            raise
    await cb.answer()


@router.callback_query(F.data.startswith("fcu:"))
async def on_user_period(cb: CallbackQuery) -> None:
    _, uid, period = cb.data.split(":")
    if period not in logic.PERIODS or cb.message is None:
        return await cb.answer()
    chat = cb.message.chat
    await _edit(cb, await user_card(chat.id, chat.title or "", int(uid), period), user_keyboard(int(uid), period))


@router.callback_query(F.data.startswith("fco:"))
async def on_user_other(cb: CallbackQuery) -> None:
    uid = int(cb.data[4:])
    if cb.message is None:
        return await cb.answer()
    lines = []
    for i, (cid, n) in enumerate(await store.user_chats(uid)):
        row = await db.get_chat(cid)
        lines.append(f"{i + 1}. {esc(row['title'] if row and row['title'] else 'чат')} · <b>{n}</b>")
    text = await render("fc_other", кто=await _who(cb.message.chat.id, uid), список="\n".join(lines) or "пока пусто")
    back = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ К ФК пользователя",
                                                                        callback_data=f"fcu:{uid}:a")]])
    await _edit(cb, text, back)


@router.callback_query(F.data.startswith("fc:"))
async def on_period(cb: CallbackQuery, bot: Bot) -> None:
    period = cb.data[3:]
    if period not in logic.PERIODS or cb.message is None:
        return await cb.answer()
    chat = cb.message.chat
    try:
        await cb.message.edit_text(await card(bot, chat.id, chat.title or "", period), parse_mode="HTML",
                                   reply_markup=keyboard(period))
    except Exception as exc:
        if "not modified" not in str(exc):
            raise
    await cb.answer()
