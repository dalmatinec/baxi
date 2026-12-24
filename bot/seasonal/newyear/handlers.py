"""🎄 Ёлка в чате: «ёлка» или /tree показывает живое сообщение, кнопки вешают игрушки и зажигают."""

import re

from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery, Message

from bot import db
from bot.middlewares import GROUPS
from bot.seasonal.newyear import tree

router = Router(name="newyear")
_TREE = re.compile(r"^\s*(ёлка|елка|ёлочка|елочка|наша ёлка|/tree)(@\w+)?\s*[!?.]*\s*$", re.I)


async def _usable(chat_row) -> bool:
    from bot.economy import hooks
    return chat_row is not None and hooks.enabled(chat_row) and await tree.active()


@router.message(F.chat.type.in_(GROUPS), F.text.regexp(_TREE))
async def on_tree(message: Message, bot: Bot, chat_row=None) -> None:
    if not await _usable(chat_row):
        return
    await tree.show(bot, message.chat.id)


@router.callback_query(F.data.startswith("ny:b:") | (F.data == "ny:light"))
async def on_button(cb: CallbackQuery, bot: Bot) -> None:
    chat = cb.message.chat if cb.message else None
    chat_row = await db.get_chat(chat.id) if chat else None
    if not chat or not await _usable(chat_row):
        return await cb.answer("Ёлка сейчас не работает", show_alert=True)
    user = await db.get_user(chat.id, cb.from_user.id)
    name = (user["name"] if user else "") or cb.from_user.first_name or "кто-то"
    if cb.data == "ny:light":
        left = await tree.missing(chat.id)
        if left != 0:
            return await cb.answer(tree.missing_text(left), show_alert=True)
        await cb.answer("🎄 Зажигаем!")
        import asyncio
        asyncio.create_task(tree.light(bot, chat.id, name))
        return
    else:
        text = await tree.buy(bot, chat.id, cb.from_user.id, name, cb.data.split(":")[2])
    await cb.answer(text, show_alert=not text.startswith(("🔴", "❄️", "🍭", "🎀", "🔔", "✨", "⭐", "🎄 Зажигаем")))
