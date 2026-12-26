"""Команды триггеров в чате. Пересланный пост сохраняется пересылкой (с плашкой, медиа и кнопками канала):
копия кладётся в служебный канал STORAGE_CHAT_ID, если он задан, чтобы триггер жил, даже если пост в чате
удалят. Обычное сообщение сохраняется копией."""

import asyncio
import logging

from aiogram import Bot
from aiogram.types import Message

from bot import config, db
from bot.middlewares import real_reply
from bot.guard.moderation import actions
from bot.services import triggers
from bot.services.out import say
from bot.textutil import esc
from bot.guard.triggers.texts import KINDS, render

log = logging.getLogger(__name__)
MAX_TRIGGERS = 30


GAP = 0.3   # пачка пересланных команд (15 штук разом): ответы по очереди, чтобы не словить антифлуд Telegram
_locks: dict[int, asyncio.Lock] = {}


async def _say(bot: Bot, message: Message, html: str):
    """Ответ в чат по очереди с паузой: пачка «-т слово» пересылкой удаляется вся, на каждое свой ответ."""
    lock = _locks.setdefault(message.chat.id, asyncio.Lock())
    async with lock:
        sent = await say(bot, message.chat.id, html, reply_to=message)
        await asyncio.sleep(GAP)
        return sent


async def _error(bot: Bot, message: Message, key: str, **values) -> None:
    sent = await _say(bot, message, await render(key, **values))
    actions.delete_later(bot, sent, 10)


async def save(message: Message, bot: Bot, word_text: str) -> None:
    chat_id = message.chat.id
    rt = real_reply(message)
    if rt is None:
        return await _error(bot, message, "trig_need_reply")
    word = triggers.norm(word_text)
    if not word:
        return await _error(bot, message, "trig_need_word")
    existing = await db.list_triggers(chat_id)
    old = next((t for t in existing if triggers.norm(t["word"]) == word), None)
    if len(existing) >= MAX_TRIGGERS and old is None:
        return await _error(bot, message, "trig_full", макс=MAX_TRIGGERS)
    if rt.forward_origin is not None:
        source = f"{chat_id}:{rt.message_id}"
        if config.STORAGE_CHAT_ID:
            try:
                kept = await bot.forward_message(config.STORAGE_CHAT_ID, chat_id, rt.message_id)
                source = f"{config.STORAGE_CHAT_ID}:{kept.message_id}"
            except Exception as exc:
                log.warning("Не положил триггер в служебный канал: %s", exc)
        kind, file_id, html = "forward", source, ""
    else:
        kind, file_id, html = triggers.extract(rt)
    if old is not None:
        await triggers.drop_source(bot, old)   # замена: старую копию из канала убираем
    await db.add_trigger(chat_id, word, kind, file_id, (html or "")[:3500])
    triggers.forget(chat_id)
    await _say(bot, message, await render("trig_saved", слово=esc(word), вид=KINDS.get(kind, "текст")))


async def delete(message: Message, bot: Bot, word_text: str) -> None:
    word = triggers.norm(word_text)
    if not word:
        return await _error(bot, message, "trig_need_word")
    for t in await db.list_triggers(message.chat.id):
        if triggers.norm(t["word"]) == word:
            await triggers.drop_source(bot, t)
            await db.delete_trigger(t["id"])
            triggers.forget(message.chat.id)
            return await _say(bot, message, await render("trig_deleted", слово=esc(word)))
    await _error(bot, message, "trig_missing", слово=esc(word))


async def listing(message: Message, bot: Bot) -> None:
    items = await db.list_triggers(message.chat.id)
    if not items:
        return await say(bot, message.chat.id, await render("trig_none"), reply_to=message)
    lines = "\n".join(f"{esc(t['word'])} · {KINDS.get(t['media_kind'], 'текст')}" for t in items)
    await say(bot, message.chat.id, await render("trig_list", сколько=len(items), список=lines), reply_to=message)
