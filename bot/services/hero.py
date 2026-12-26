"""🏆 Человек недели: в воскресенье в 20:00 бот выбирает героя недели по настоящим цифрам и пишет речь.

Цифры за 7 дней из daily_stats (сообщения, над кем смеялись) и ответы других людей ему (history.reply_name).
Герой: больше всех очков = сообщения + 3 за каждый ответ ему + 5 за каждый смех. Нужно минимум 30 сообщений.
Нейросеть пишет торжественную речь только по этим фактам и заметкам о человеке. Нет нейросети: заготовка."""

import logging
import random
import time
from datetime import datetime, timedelta

from aiogram import Bot

from bot import ai, config, db, prompts
from bot.textutil import esc, mention

log = logging.getLogger(__name__)
HOUR, WEEKDAY, MIN_MSGS = 20, 6, 30


async def pick(chat_id: int) -> dict | None:
    since_day = (datetime.now(config.TZ) - timedelta(days=7)).strftime("%Y-%m-%d")
    rows = await db.fetch_all("SELECT user_id, MAX(name) AS name, SUM(msgs) AS msgs, SUM(laughs) AS laughs "
                              "FROM daily_stats WHERE chat_id = ? AND day > ? GROUP BY user_id", (chat_id, since_day))
    if not rows:
        return None
    since = time.time() - 7 * 86400
    replies = {r["reply_name"]: r["n"] for r in await db.fetch_all(
        "SELECT reply_name, COUNT(*) AS n FROM history WHERE chat_id = ? AND ts >= ? AND is_bot = 0 "
        "AND reply_name != '' GROUP BY reply_name", (chat_id, since))}
    best = None
    for r in rows:
        if (r["msgs"] or 0) < MIN_MSGS:
            continue
        rep = replies.get(r["name"], 0)
        score = (r["msgs"] or 0) + 3 * rep + 5 * (r["laughs"] or 0)
        if best is None or score > best["score"]:
            best = {"user_id": r["user_id"], "name": r["name"], "msgs": r["msgs"] or 0, "laughs": r["laughs"] or 0,
                    "replies": rep, "score": score}
    return best


def _clean(t: str) -> str:
    for a, b in (("—", ","), ("–", "-"), ("«", ""), ("»", ""), ('"', ""), ("*", "")):
        t = t.replace(a, b)
    return t.strip()


async def speech(chat, hero: dict) -> str:
    fallback = random.choice([
        "Неделю этот человек держал чат на себе: писал, отвечал, спорил и не давал заскучать. Аплодисменты!",
        "Без нашего героя в чате была бы тишина и пыль. Спасибо за неделю, так держать!",
        "Писать, когда все молчат, и отвечать, когда все стесняются: это талант. Медаль заслужена!"])
    if not ai.enabled():
        return fallback
    user = await db.get_user(chat["chat_id"], hero["user_id"])
    notes = (user["notes"] if user else "") or ""
    msgs = await db.user_messages(chat["chat_id"], hero["user_id"], 15)
    prompt = (f"Ты {chat['bot_name']}, участник группового чата. Сегодня ты объявляешь человека недели: {hero['name']}.\n"
              f"Факты за неделю: {hero['msgs']} сообщений, {hero['replies']} раз ему отвечали, "
              f"{hero['laughs']} раз над его словами смеялись.\n"
              + (f"Что о нём известно: {notes[:500]}\n" if notes else "")
              + "Его сообщения за неделю:\n" + "\n".join(m[:150] for m in msgs[-15:]) + "\n\n"
              "Напиши торжественную и смешную речь в 3-4 предложения, по-русски, с добрым подколом. Опирайся только "
              "на факты выше, ничего не выдумывай. Не повторяй цифры, они будут отдельно. Без эмодзи, кавычек, "
              "звёздочек и длинных тире.")
    text = await ai.chat_as("event", [{"role": "user", "content": prompt}], max_tokens=260, temperature=0.9)
    text = prompts.clean_reply(_clean(text or ""), chat["bot_name"], limit=700)
    return text or fallback


async def announce(bot: Bot, chat) -> bool:
    hero = await pick(chat["chat_id"])
    if hero is None:
        return False
    words = await speech(chat, hero)
    facts = f"сообщений: {hero['msgs']}, ответов от других: {hero['replies']}" + \
            (f", смеха в ответ: {hero['laughs']}" if hero["laughs"] else "")
    await bot.send_message(chat["chat_id"], f"🏆 <b>Человек недели: {mention(hero['user_id'], hero['name'])}!</b>\n"
                                            f"<i>{facts}</i>\n\n{esc(words)}", parse_mode="HTML")
    return True


async def tick(bot: Bot) -> None:
    if config.LITE:
        return
    now = datetime.now(config.TZ)
    if now.weekday() != WEEKDAY or now.hour != HOUR:
        return
    day = db.today()
    for chat in await db.list_chats():
        if not chat["hero"] or chat["last_hero"] == day or chat["free"]:
            continue
        await db.update_chat(chat["chat_id"], last_hero=day)
        try:
            ai.CURRENT_CHAT.set(chat)
            await announce(bot, chat)
        except Exception:
            log.exception("Человек недели в чате %s", chat["chat_id"])
