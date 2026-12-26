"""👋 Встреча вернувшихся: бот встречает тех, кто вернулся.

1) Человек выходил из чата и зашёл снова (бот его уже знает): вместо обычного приветствия «о, вернулся!».
2) Человек молчал comeback_days дней (7/14/30) и написал: бот отвечает подколом по заметкам о нём.
Одного человека не чаще раза в неделю. Выключается в настройках чата: Фишки → 💬 Общение → Вернувшиеся."""

import logging
import random
import time

from aiogram import Bot
from aiogram.types import Message

from bot import ai, db, prompts
from bot.textutil import esc, mention

log = logging.getLogger(__name__)
WEEK = 7 * 86400
MIN_MSGS = 5
_seen: dict[tuple[int, int], float] = {}

BACK_JOIN = ["{name} снова с нами! Мы делали вид, что не скучали 😏", "О, {name} снова в чате! Дверь у нас, видимо, "
             "вращающаяся", "{name} снова здесь. Ну рассказывай, где тебя носило 👀"]
BACK_QUIET = ["{name} на связи! Мы уж думали, тебя похитили инопланетяне 👽", "О, {name}! Сколько лет, "
              "сколько зим 😄", "{name}, где тебя носило? Чат без тебя совсем расслабился"]


def _allowed(chat_id: int, user_id: int) -> bool:
    key = (chat_id, user_id)
    if time.time() - _seen.get(key, 0) < WEEK:
        return False
    _seen[key] = time.time()
    if len(_seen) > 20000:
        _seen.clear()
    return True


async def _text(chat, user_id: int, name: str, why: str) -> str:
    fallback = random.choice(BACK_JOIN if why == "join" else BACK_QUIET)
    if not ai.enabled():
        return fallback
    user = await db.get_user(chat["chat_id"], user_id)
    notes = (user["notes"] if user else "") or ""
    situation = ("вышел из чата, а сейчас зашёл обратно" if why == "join" else
                 f"давно не писал в чате (больше {why} дней) и вот написал")
    prompt = (f"Ты {chat['bot_name']}, свой человек в групповом чате. {name} {situation}.\n"
              + (f"Что ты о нём знаешь: {notes[:500]}\n" if notes else "")
              + "Встреть его одной-двумя короткими фразами с добрым подколом, можно по тому, что о нём знаешь. "
                "Имя не пиши, оно будет в начале. Без кавычек, звёздочек и длинных тире.")
    text = await ai.chat_as("event", [{"role": "user", "content": prompt}], max_tokens=90, temperature=1.0)
    text = prompts.clean_reply(text or "", chat["bot_name"], limit=300)
    for a, b in (("—", ","), ("–", "-"), ("«", ""), ("»", ""), ('"', ""), ("*", "")):
        text = text.replace(a, b)
    return ("{name} " + text.strip()) if text.strip() else fallback


async def on_rejoin(bot: Bot, chat, user_id: int, name: str, thread: int | None = None) -> bool:
    """Вызывается при входе в чат ДО записи человека. True: встретили, обычное приветствие не нужно."""
    if not chat["comeback"]:
        return False
    prev = await db.get_user(chat["chat_id"], user_id)
    if prev is None or prev["msg_count"] < 3 or not _allowed(chat["chat_id"], user_id):
        return False
    text = await _text(chat, user_id, name, "join")
    html = esc(text).replace("{name}", mention(user_id, name), 1)
    await bot.send_message(chat["chat_id"], html, parse_mode="HTML", message_thread_id=thread)
    return True


async def on_message(bot: Bot, chat, message: Message, prev_seen: float, prev_count: int) -> None:
    """Вызывается на сообщение человека с его прошлым last_seen (до этого сообщения)."""
    if not chat["comeback"] or prev_count < MIN_MSGS or not prev_seen:
        return
    days = chat["comeback_days"] or 7
    if time.time() - prev_seen < days * 86400:
        return
    u = message.from_user
    if not _allowed(chat["chat_id"], u.id):
        return
    from bot.textutil import full_name
    name = full_name(u.first_name, u.last_name, u.username)
    try:
        text = await _text(chat, u.id, name, str(days))
        html = esc(text).replace("{name}", mention(u.id, name), 1)
        await message.reply(html, parse_mode="HTML")
    except Exception:
        log.exception("Встреча вернувшегося в чате %s", chat["chat_id"])
