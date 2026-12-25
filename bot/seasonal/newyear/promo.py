"""🎟 Промокоды на Бакси: админ чата пишет в чате «промокод БАКСИ2027», чат получает полную платную версию на
N дней (продлевает, если аренда уже идёт). Один код на один чат. Коды создаёт владелец:
/admin → Настройки → 🎄 Новый год → 🎟 Промокоды."""

import re
import time

from aiogram import Bot, F, Router
from aiogram.types import Message

from bot import db
from bot.middlewares import GROUPS

router = Router(name="newyear-promo")
SCHEMA = """
CREATE TABLE IF NOT EXISTS ny_promo (
    code TEXT PRIMARY KEY, days INTEGER NOT NULL, max_uses INTEGER NOT NULL, used INTEGER NOT NULL DEFAULT 0,
    created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS ny_promo_used (
    code TEXT NOT NULL, chat_id INTEGER NOT NULL, user_id INTEGER NOT NULL, ts REAL NOT NULL,
    PRIMARY KEY (code, chat_id)
);
"""
_PROMO = re.compile(r"^\s*(?:промокод|promo|/promo)(?:@\w+)?\s+([A-Za-zА-Яа-яЁё0-9 _-]{3,30}?)\s*$", re.I)
_ready = False


async def ensure() -> None:
    global _ready
    if not _ready:
        await db.conn().executescript(SCHEMA)
        await db.conn().commit()
        _ready = True


def norm(code: str) -> str:
    return code.strip().upper().replace("Ё", "Е").replace(" ", "")


_BARE = re.compile(r"^\s*[A-Za-zА-Яа-яЁё0-9 _-]{3,30}\s*$")


async def bare_code(message) -> dict | bool:
    """Человек написал в чате просто код (Бакси 2027, БАКСИ2027): если такой промокод есть, ловим."""
    text = message.text or ""
    if not _BARE.match(text) or not any(ch.isdigit() for ch in text):
        return False
    await ensure()
    rows = await db.fetch_all("SELECT code FROM ny_promo WHERE code = ?", (norm(text),))
    return {"code": rows[0]["code"]} if rows else False


async def codes() -> list:
    await ensure()
    return await db.fetch_all("SELECT * FROM ny_promo ORDER BY created DESC")


async def create(code: str, days: int, max_uses: int) -> None:
    await ensure()
    await db.conn().execute("INSERT OR REPLACE INTO ny_promo (code, days, max_uses, used, created) VALUES "
                            "(?, ?, ?, COALESCE((SELECT used FROM ny_promo WHERE code = ?), 0), ?)",
                            (norm(code), days, max_uses, norm(code), time.time()))
    await db.conn().commit()


async def delete(code: str) -> None:
    await ensure()
    await db.conn().execute("DELETE FROM ny_promo WHERE code = ?", (norm(code),))
    await db.conn().commit()


async def activate(chat_id: int, user_id: int, code: str) -> str:
    """Применить код к чату. Возвращает ответ для чата."""
    await ensure()
    code = norm(code)
    rows = await db.fetch_all("SELECT * FROM ny_promo WHERE code = ?", (code,))
    if not rows:
        return "Такого промокода нет"
    p = rows[0]
    if p["used"] >= p["max_uses"]:
        return "Этот промокод уже закончился"
    if await db.fetch_all("SELECT 1 FROM ny_promo_used WHERE code = ? AND chat_id = ?", (code, chat_id)):
        return "Этот промокод в чате уже применяли"
    chat = await db.get_chat(chat_id)
    if not chat:
        return "Не нашёл этот чат"
    if not chat["free"] and not chat["trial"] and not chat["rent_until"] and chat["approved"]:
        return "У чата и так полный Бакси без срока 😎"
    start = max(time.time(), chat["rent_until"] or 0) if not chat["free"] and not chat["trial"] else time.time()
    until = start + p["days"] * 86400
    await db.update_chat(chat_id, approved=1, pending_since=0, free=0, trial=0, rent_until=until, rent_warned=0)
    await db.conn().execute("INSERT INTO ny_promo_used (code, chat_id, user_id, ts) VALUES (?, ?, ?, ?)",
                            (code, chat_id, user_id, time.time()))
    await db.conn().execute("UPDATE ny_promo SET used = used + 1 WHERE code = ?", (code,))
    await db.conn().commit()
    from datetime import datetime

    from bot import config
    day = datetime.fromtimestamp(until, config.TZ).strftime("%d.%m.%Y")
    return f"🎟 Промокод принят! Полный Бакси в этом чате до {day} 🎄"


@router.message(F.chat.type.in_(GROUPS), F.text.regexp(_PROMO))
async def on_promo(message: Message, bot: Bot, chat_row=None) -> None:
    await _apply(message, bot, chat_row, _PROMO.match(message.text).group(1))


@router.message(F.chat.type.in_(GROUPS), F.text, bare_code)
async def on_bare(message: Message, bot: Bot, code: str, chat_row=None) -> None:
    await _apply(message, bot, chat_row, code)


async def _apply(message: Message, bot: Bot, chat_row, code: str) -> None:
    from bot.services import perms
    from bot.services.out import say
    if chat_row is None:
        return
    if not await perms.is_admin(bot, message):
        return await say(bot, message.chat.id, "Промокод вводят админы чата", reply_to=message)
    await say(bot, message.chat.id, await activate(message.chat.id, message.from_user.id, code), reply_to=message)
