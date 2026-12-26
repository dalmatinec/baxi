"""Зазывала: бот отмечает людей пачками по 5 в одном сообщении с текстом, который задал админ.
Например, когда в чат пришла игра. Бот видит только тех, кто писал при нём: онлайн-статус Telegram ботам не даёт."""

import asyncio
import logging
import random
import time

from aiogram import Bot
from aiogram.types import Message

from bot import db, presets
from bot.services.out import say, thread_of
from bot.textutil import esc

log = logging.getLogger(__name__)

PAUSE = 3.5             # секунд между сообщениями, чтобы Telegram не ограничил бота
EMOJIS = ["🎮", "🔥", "⚡", "🎯", "💥", "🎲", "🚀", "👾", "🕹", "⭐"]

_running: dict[int, asyncio.Task] = {}


def running(chat_id: int) -> bool:
    task = _running.get(chat_id)
    return bool(task and not task.done())


UNREG_HOURS = 12
_unreg: dict[int, dict[int, float]] = {}   # чат → кто отписался от зазывалы → до какого времени


async def _load_unreg(chat_id: int) -> dict[int, float]:
    if chat_id not in _unreg:
        import json
        try:
            _unreg[chat_id] = {int(k): float(v) for k, v in json.loads(await db.kv_get(f"call_unreg_{chat_id}") or "{}").items()}
        except ValueError:
            _unreg[chat_id] = {}
    now = time.time()
    _unreg[chat_id] = {u: t for u, t in _unreg[chat_id].items() if t > now}
    return _unreg[chat_id]


async def unreg(chat_id: int, user_id: int) -> float:
    """/unreg, анрег: человек не отмечается зазывалой 12 часов. Возвращает, до какого времени."""
    import json
    items = await _load_unreg(chat_id)
    items[user_id] = time.time() + UNREG_HOURS * 3600
    await db.kv_set(f"call_unreg_{chat_id}", json.dumps(items))
    return items[user_id]


async def targets(chat, me_id: int, exclude: int = 0, everyone: bool = False) -> list[tuple[int, str]]:
    """Кого звать. everyone (/callall): всех, кого бот видел в чате. Telegram не даёт ботам список участников."""
    chat_id, who = chat["chat_id"], "all" if everyone else chat["call_who"]
    limit = 2000 if everyone else 300
    off = await _load_unreg(chat_id)
    if who == "list":
        rows = [(r["user_id"], r["name"]) for r in await db.call_list(chat_id)]
    else:
        since = {"hour": 3600, "day": 86400, "week": 7 * 86400}.get(who)
        users = await db.users_since(chat_id, time.time() - since if since else 0, limit + 5)
        rows = [(u["user_id"], u["name"]) for u in users]
    return [(uid, name) for uid, name in rows if uid not in (me_id, exclude) and uid not in off][:limit]


def batch_html(text_html: str, people: list[tuple[int, str]], style: str) -> str:
    if style == "emoji":
        marks = " ".join(f'<a href="tg://user?id={uid}">{EMOJIS[i % len(EMOJIS)]}</a>' for i, (uid, _) in enumerate(people))
    else:
        marks = ", ".join(f'<a href="tg://user?id={uid}">{esc(name or "друг")}</a>' for uid, name in people)
    return f"{text_html}\n\n{marks}"


async def start(bot: Bot, chat, message: Message | None = None, starter: int = 0, text_html: str = "",
                everyone: bool = False) -> int:
    """Запускает зазывалу. Возвращает, скольких позовёт (0: некого, -1: уже идёт).
    text_html: свой текст из команды (/call текст), с премиум-эмодзи и жирным. Пусто: текст из настроек."""
    chat_id = chat["chat_id"]
    if running(chat_id):
        return -1
    people = await targets(chat, bot.id, starter, everyone)
    if not people:
        return 0
    random.shuffle(people)
    text_html = text_html or chat["call_text"] or esc(presets.CALL_DEFAULT_TEXT)
    # если админ ответил командой на пост с игрой, зовём в ответ на этот пост
    anchor = message.reply_to_message if message and message.reply_to_message else None
    thread = thread_of(message)
    task = asyncio.create_task(_run(bot, chat_id, text_html, people, chat["call_style"], anchor, thread))
    _running[chat_id] = task
    task.add_done_callback(lambda _: _running.pop(chat_id, None))
    return len(people)


async def _run(bot: Bot, chat_id: int, text_html: str, people, style: str, anchor, thread) -> None:
    step = presets.CALL_BATCH
    for i in range(0, len(people), step):
        try:
            await say(bot, chat_id, batch_html(text_html, people[i:i + step], style), reply_to=anchor, thread=thread)
        except Exception as exc:
            log.warning("Зазывала в чате %s остановилась: %s", chat_id, exc)
            return
        await asyncio.sleep(PAUSE)


def stop(chat_id: int) -> bool:
    task = _running.pop(chat_id, None)
    if task and not task.done():
        task.cancel()
        return True
    return False
