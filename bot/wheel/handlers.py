"""🎡 В чате: «колесо» или /wheel. Бесплатный прокрут (лимит в день), гифка крутится, потом подпись с призом
и одна кнопка «🎡 Крутить самому» в мини-апп, если прокруты ещё остались."""

import asyncio
import re

from aiogram import Bot, F, Router
from aiogram.types import FSInputFile, InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot import db
from bot.economy import hooks
from bot.handlers.economy.common import clean_name, name_of
from bot.middlewares import GROUPS
from bot.services.out import reply_params, say
from bot.textutil import mention
from bot.wheel import logic, render

router = Router(name="wheel")
RX = re.compile(r"^\s*(колесо(\s+фортуны)?|/wheel)(@\w+)?\s*[!?.]*\s*$", re.I)
_locks: dict[int, asyncio.Lock] = {}


def app_link(username: str, chat_id: int) -> str:
    return f"https://t.me/{username}?startapp=w{abs(chat_id)}"


def caption(who_html: str, got: str, left: int, per_day: int) -> str:
    tail = ("🎟 Без лимита" if left >= logic.UNLIMITED else f"🎟 Осталось сегодня: <b>{left}</b> из {per_day}" if left
            else "🎟 На сегодня всё, завтра снова")
    return f"🎡 <b>Колесо фортуны</b> · {who_html}\nВыпало: <b>{got}</b>\n\n{tail}"


async def sponsor_notice(bot: Bot, user_id: int, name: str, chat_id: int, s: dict) -> None:
    """Приз спонсора: победителю в личку, владельцу уведомление с контактом. Выдаёт владелец."""
    from bot import notify
    chat = await db.get_chat(chat_id)
    await notify.owners(bot, f"🎁 <b>Приз спонсора на колесе</b>\n\n{mention(user_id, name)} (ID <code>{user_id}</code>)\n"
                             f"Выиграл: <b>{s['value']}</b>\nЧат: {chat['title'] if chat else chat_id}\n\nВыдай приз сам")
    try:
        await bot.send_message(user_id, f"🎉 Ты выиграл на колесе: <b>{s['value']}</b>\nСкоро с тобой свяжутся, "
                                        "чтобы выдать приз", parse_mode="HTML")
    except Exception:
        pass


async def wheel_filter(message: Message, chat_row=None) -> bool:
    return bool(hooks.enabled(chat_row) and message.from_user and RX.match(message.text or ""))


@router.message(F.chat.type.in_(GROUPS), F.text, wheel_filter)
async def on_wheel(message: Message, bot: Bot) -> None:
    user, chat_id = message.from_user, message.chat.id
    lock = _locks.setdefault(user.id, asyncio.Lock())
    if lock.locked():
        return
    async with lock:
        c = await logic.cfg()
        name = clean_name(name_of(user))
        res = await logic.spin(user.id, chat_id, name)
        if res is None:
            from bot.handlers.economy.bets import temp
            return await temp(bot, chat_id, f"🎡 На сегодня прокруты кончились: {c['per_day']} из {c['per_day']}\n"
                                            "Завтра снова", message)
        i, s, got = res
        sectors = c["sectors"]
        colors = [logic.color(k) for k in range(len(sectors))]
        key = f"wheel_fid:{render.signature(sectors)}_{i}"
        fid = await db.kv_get(key)
        try:
            media = fid or FSInputFile(await asyncio.to_thread(render.cached, sectors, colors, i))
            sent = await bot.send_animation(chat_id, media, caption="🎡 Крутится...",
                                            reply_parameters=reply_params(message))
            if not fid and sent.animation:
                await db.kv_set(key, sent.animation.file_id)
            await asyncio.sleep(render.SPIN_SEC + 0.4)
        except Exception:
            sent = None
        left = await logic.left_today(user.id)
        me = await bot.me()
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
            text="🎡 Крутить самому", url=app_link(me.username, chat_id))]]) if left else None
        text = caption(mention(user.id, name), got, left, c["per_day"])
        if sent:
            try:
                await bot.edit_message_caption(chat_id=chat_id, message_id=sent.message_id, caption=text,
                                               parse_mode="HTML", reply_markup=kb)
            except Exception:
                await say(bot, chat_id, text, reply_to=message, markup=kb)
        else:
            await say(bot, chat_id, text, reply_to=message, markup=kb)
        if s["kind"] == "sponsor":
            await sponsor_notice(bot, user.id, name, chat_id, s)
