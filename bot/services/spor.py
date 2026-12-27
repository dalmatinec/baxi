"""⚔️ Спор дня: вопрос с двумя вариантами и голосование кнопками.

Сам: каждый день в час спора чата (по умолчанию 21:00), если в чате за сутки было живое общение.
По команде: «спор дня» или /spor в любой момент (один спор на чат за раз, между спорами минимум 30 минут).
Вопрос придумывает нейросеть по последним темам чата (без политики, религии и национальностей), иначе из заготовок.
Голос один раз. Итог через spor_len минут (30/60/120) или раньше кнопкой 🏁 Завершить (админ с правами).
В итоге: кто победил, счёт и самый активный спорщик (больше всех писал в чате, пока шёл спор)."""

import logging
import random
import time
from datetime import datetime

from aiogram import Bot
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from bot import ai, config, db
from bot.textutil import esc, mention

log = logging.getLogger(__name__)
SCHEMA = """
CREATE TABLE IF NOT EXISTS spor (
    id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id INTEGER NOT NULL, message_id INTEGER NOT NULL DEFAULT 0,
    question TEXT NOT NULL, a TEXT NOT NULL, b TEXT NOT NULL, started REAL NOT NULL, ends REAL NOT NULL,
    done INTEGER NOT NULL DEFAULT 0, thread INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS spor_votes (
    spor_id INTEGER NOT NULL, user_id INTEGER NOT NULL, choice INTEGER NOT NULL, ts REAL NOT NULL,
    PRIMARY KEY (spor_id, user_id)
);
"""
GAP = 30 * 60
BUILTIN = [
    ("Что лучше на Новый год?", "🏠 Дома с семьёй", "🎉 Тусовка с друзьями"),
    ("Без чего проще прожить месяц?", "📱 Без телефона", "🍬 Без сладкого"),
    ("Что честнее в отношениях?", "🗣 Горькая правда", "🤐 Промолчать"),
    ("Где лучше отдыхать?", "🏖 Море", "🏔 Горы"),
    ("Что важнее в работе?", "💰 Зарплата", "😌 Нервы"),
    ("Кто больше врёт?", "👨 Мужчины", "👩 Женщины"),
    ("Что лучше?", "🌅 Встать в 6 утра", "🌙 Лечь в 3 ночи"),
    ("Деньги в долг друзьям?", "✅ Давать", "❌ Никогда"),
    ("Что вкуснее?", "🥟 Манты", "🍖 Шашлык"),
    ("Что страшнее?", "🕷 Пауки", "📞 Звонок с незнакомого номера"),
    ("Первое свидание: кто платит?", "🙋‍♂️ Парень", "🤝 Пополам"),
    ("Что полезнее?", "📚 Книга", "🎬 Хороший фильм"),
    ("Сюрпризы на день рождения?", "🎁 Обожаю", "😬 Терпеть не могу"),
    ("Где жить?", "🏙 Большой город", "🌾 Тихий посёлок"),
    ("Что лучше?", "🐱 Кошки", "🐶 Собаки"),
]
_ready = False


async def ensure() -> None:
    global _ready
    if not _ready:
        await db.conn().executescript(SCHEMA)
        await db.conn().commit()
        _ready = True


async def active(chat_id: int):
    await ensure()
    rows = await db.fetch_all("SELECT * FROM spor WHERE chat_id = ? AND done = 0 ORDER BY id DESC LIMIT 1",
                              (chat_id,))
    return rows[0] if rows else None


async def last_end(chat_id: int) -> float:
    await ensure()
    rows = await db.fetch_all("SELECT MAX(ends) AS e FROM spor WHERE chat_id = ? AND done = 1", (chat_id,))
    return float(rows[0]["e"] or 0) if rows else 0.0


async def counts(spor_id: int) -> tuple[int, int]:
    rows = await db.fetch_all("SELECT choice, COUNT(*) AS n FROM spor_votes WHERE spor_id = ? GROUP BY choice",
                              (spor_id,))
    got = {r["choice"]: r["n"] for r in rows}
    return got.get(0, 0), got.get(1, 0)


def _clean(t) -> str:
    t = str(t or "")
    for a, b in (("—", ","), ("–", "-"), ("«", ""), ("»", ""), ('"', ""), ("*", "")):
        t = t.replace(a, b)
    return t.strip()


async def _question(chat) -> tuple[str, str, str]:
    """Вопрос по темам чата от нейросети, иначе из заготовок."""
    if ai.enabled():
        hist = await db.recent_history(chat["chat_id"], 40)
        lines = "\n".join(f"{h['name']}: {h['text'][:120]}" for h in hist if not h["is_bot"])[-2500:]
        topic = chat["topic"] or ""
        prompt = ("Придумай спор дня для группового чата: короткий вопрос и два варианта ответа, за которые захочется "
                  "поспорить. Опирайся на то, о чём говорят в чате, или на тему чата, но без политики, религии, "
                  "национальностей и пошлости. Варианты по 1-3 слова, в начале каждого подходящий эмодзи. Без кавычек, "
                  "звёздочек и длинных тире. Ответ только JSON: "
                  '{"q": "вопрос", "a": "вариант 1", "b": "вариант 2"}\n\n'
                  + (f"Тема чата: {topic}\n" if topic else "") + f"Последние сообщения:\n{lines}")
        data = await ai.chat_json_as("event", [{"role": "user", "content": prompt}], max_tokens=150, temperature=1.0)
        if isinstance(data, dict) and data.get("q") and data.get("a") and data.get("b"):
            return _clean(data["q"])[:200], _clean(data["a"])[:30], _clean(data["b"])[:30]
    return random.choice(BUILTIN)


def markup(spor_id: int, a: str, b: str, na: int, nb: int, done: bool = False):
    if done:
        return None
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"{a} · {na}", callback_data=f"sp:v:{spor_id}:0"),
         InlineKeyboardButton(text=f"{b} · {nb}", callback_data=f"sp:v:{spor_id}:1")],
        [InlineKeyboardButton(text="🏁 Завершить", callback_data=f"sp:x:{spor_id}")]])


def text_of(row, na: int, nb: int) -> str:
    left = max(0, int((row["ends"] - time.time()) // 60))
    return (f"⚔️ <b>Спор дня!</b>\n\n{esc(row['question'])}\n\nГолосуй кнопкой, один раз. "
            f"<i>Итог примерно через {left} мин.</i>")


async def start(bot: Bot, chat, manual: bool = False, thread: int | None = None) -> str | None:
    """Запустить спор. Возвращает текст отказа или None."""
    await ensure()
    cid = chat["chat_id"]
    if await active(cid):
        return "Спор уже идёт, голосуй выше 👆"
    if time.time() - await last_end(cid) < GAP:
        return "Только что спорили. Следующий спор можно через полчаса"
    q, a, b = await _question(chat)
    now = time.time()
    cur = await db.conn().execute("INSERT INTO spor (chat_id, question, a, b, started, ends, thread) "
                                  "VALUES (?, ?, ?, ?, ?, ?, ?)",
                                  (cid, q, a, b, now, now + chat["spor_len"] * 60, thread or 0))
    await db.conn().commit()
    sid = cur.lastrowid
    row = (await db.fetch_all("SELECT * FROM spor WHERE id = ?", (sid,)))[0]
    msg = await bot.send_message(cid, text_of(row, 0, 0), parse_mode="HTML", reply_markup=markup(sid, a, b, 0, 0),
                                 message_thread_id=thread)
    await db.conn().execute("UPDATE spor SET message_id = ? WHERE id = ?", (msg.message_id, sid))
    await db.conn().commit()
    return None


async def vote(spor_id: int, user_id: int, choice: int) -> tuple[str, object | None]:
    """Голос. Возвращает (ответ для всплывашки, строка спора для обновления кнопок или None)."""
    await ensure()
    rows = await db.fetch_all("SELECT * FROM spor WHERE id = ?", (spor_id,))
    if not rows or rows[0]["done"]:
        return "Спор уже закончился", None
    cur = await db.conn().execute("INSERT OR IGNORE INTO spor_votes (spor_id, user_id, choice, ts) VALUES (?, ?, ?, ?)",
                                  (spor_id, user_id, choice, time.time()))
    await db.conn().commit()
    if cur.rowcount == 0:
        return "Твой голос уже принят, передумать нельзя", None
    row = rows[0]
    return f"Ты за: {row['a'] if choice == 0 else row['b']}", row


async def refresh(bot: Bot, row) -> None:
    na, nb = await counts(row["id"])
    try:
        await bot.edit_message_text(text_of(row, na, nb), chat_id=row["chat_id"], message_id=row["message_id"],
                                    parse_mode="HTML", reply_markup=markup(row["id"], row["a"], row["b"], na, nb))
    except Exception as exc:
        if "not modified" not in str(exc):
            log.debug("Спор: кнопки не обновились: %s", exc)


async def finish(bot: Bot, spor_id: int) -> bool:
    await ensure()
    cur = await db.conn().execute("UPDATE spor SET done = 1, ends = ? WHERE id = ? AND done = 0", (time.time(), spor_id))
    await db.conn().commit()
    if cur.rowcount == 0:
        return False
    row = (await db.fetch_all("SELECT * FROM spor WHERE id = ?", (spor_id,)))[0]
    na, nb = await counts(spor_id)
    if na == nb:
        verdict = f"🤝 <b>Ничья</b>, {na} на {nb}. Чат разделился поровну!" if na else "🤷 Никто не проголосовал."
    else:
        win = row["a"] if na > nb else row["b"]
        # оба варианта с голосами, потом итог: «Победил вариант Модератора» без вариантов было непонятно
        verdict = (f"{esc(row['a'])}: <b>{na}</b>\n{esc(row['b'])}: <b>{nb}</b>\n\n"
                   f"🏆 Чат решил: <b>{esc(win)}</b>")
    top = await db.fetch_all("SELECT user_id, name, COUNT(*) AS n FROM history WHERE chat_id = ? AND is_bot = 0 "
                             "AND ts >= ? AND ts <= ? GROUP BY user_id ORDER BY n DESC LIMIT 1",
                             (row["chat_id"], row["started"], time.time()))
    hot = (f"\n🔥 Самый активный спорщик: {mention(top[0]['user_id'], top[0]['name'])} ({top[0]['n']} сообщ.)"
           if top and top[0]["n"] >= 3 else "")
    try:
        await bot.edit_message_text(f"⚔️ <b>Спор дня</b>\n\n{esc(row['question'])}\n\n{esc(row['a'])}: <b>{na}</b>\n"
                                    f"{esc(row['b'])}: <b>{nb}</b>", chat_id=row["chat_id"],
                                    message_id=row["message_id"], parse_mode="HTML")
    except Exception:
        pass
    try:
        await bot.send_message(row["chat_id"], f"🏁 <b>Спор окончен!</b>\n{esc(row['question'])}\n\n{verdict}{hot}",
                               parse_mode="HTML", message_thread_id=row["thread"] or None)
    except Exception:
        log.exception("Спор: итог не ушёл")
    return True


async def tick(bot: Bot) -> None:
    """Раз в минуту: закрыть просроченные споры и запустить спор дня там, где пора."""
    if config.LITE:
        return
    await ensure()
    for row in await db.fetch_all("SELECT id FROM spor WHERE done = 0 AND ends <= ?", (time.time(),)):
        try:
            await finish(bot, row["id"])
        except Exception:
            log.exception("Спор: не закрылся")
    now = datetime.now(config.TZ)
    day = db.today()
    for chat in await db.list_chats():
        try:
            if not (chat["spor"] and now.hour == chat["spor_hour"] and chat["last_spor"] != day) or chat["free"]:
                continue
            await db.update_chat(chat["chat_id"], last_spor=day)
            if await db.chat_message_count(chat["chat_id"], time.time() - 86400) < 20:
                continue   # чат молчит: спорить не с кем
            ai.CURRENT_CHAT.set(chat)
            await start(bot, chat)
        except Exception:
            log.exception("Спор дня в чате %s", chat["chat_id"])
