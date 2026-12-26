"""🤝 Спонсоры в приветствии: до 10 на чат. Бакси встречает новичка и между делом намекает на одного спонсора,
по очереди. Каждого не больше 2 раз в день: когда все показаны, приветствие идёт без рекламы.
Под приветствием кнопка спонсора (если у него есть ссылка), свои кнопки чата (до 5) и 📜 Правила.
Настройка: /settings → чат → 🛡 Управление → 👋 Приветствие → 🤝 Спонсоры и 🔘 Кнопки."""

import json
import logging
import time
from datetime import datetime

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from bot import ai, config, db

log = logging.getLogger(__name__)
MAX_SPONSORS, PER_DAY, MAX_BUTTONS = 10, 2, 5
SCHEMA = """
CREATE TABLE IF NOT EXISTS greet_sponsors (
    id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id INTEGER NOT NULL, name TEXT NOT NULL, url TEXT NOT NULL DEFAULT '',
    about TEXT NOT NULL DEFAULT '', day TEXT NOT NULL DEFAULT '', shown INTEGER NOT NULL DEFAULT 0,
    last REAL NOT NULL DEFAULT 0, created REAL NOT NULL
);
"""
_ready = False


async def ensure() -> None:
    global _ready
    if not _ready:
        await db.conn().executescript(SCHEMA)
        await db.conn().commit()
        _ready = True


async def listing(chat_id: int) -> list:
    await ensure()
    return await db.fetch_all("SELECT * FROM greet_sponsors WHERE chat_id = ? ORDER BY id", (chat_id,))


async def add(chat_id: int, name: str, url: str, about: str) -> int:
    await ensure()
    cur = await db.conn().execute("INSERT INTO greet_sponsors (chat_id, name, url, about, created) VALUES (?, ?, ?, ?, ?)",
                                  (chat_id, name[:40], url[:300], about[:300], time.time()))
    await db.conn().commit()
    return cur.lastrowid


async def delete(sponsor_id: int) -> None:
    await ensure()
    await db.conn().execute("DELETE FROM greet_sponsors WHERE id = ?", (sponsor_id,))
    await db.conn().commit()


def _today() -> str:
    return datetime.now(config.TZ).strftime("%Y-%m-%d")


async def next_one(chat_id: int):
    """Следующий спонсор по очереди, кого сегодня показали меньше 2 раз. None: сегодня все уже были."""
    items = await listing(chat_id)
    day = _today()
    ready = [s for s in items if s["day"] != day or s["shown"] < PER_DAY]
    if not ready:
        return None
    s = min(ready, key=lambda r: r["last"])   # дольше всех не показывали
    shown = s["shown"] + 1 if s["day"] == day else 1
    await db.conn().execute("UPDATE greet_sponsors SET day = ?, shown = ?, last = ? WHERE id = ?",
                            (day, shown, time.time(), s["id"]))
    await db.conn().commit()
    return s


async def hint(chat, sponsor, newbie: str) -> str:
    """Строка о спонсоре под приветствием (HTML). Есть своя фраза: показываем её как есть, слово в слово.
    Нет фразы: одна короткая фраза в характере бота с названием спонсора (нейросеть), без неё заготовка."""
    from bot.textutil import esc
    if (sponsor["about"] or "").strip():
        return esc(sponsor["about"])
    fallback = f"Кстати, загляни в {esc(sponsor['name'])} 😉"
    if not ai.enabled():
        return fallback
    text = await ai.chat_as("event", [{"role": "user", "content": (
        f"Ты {chat['bot_name']}, свой человек в групповом чате. Ты только что поприветствовал новичка {newbie}. "
        f"Добавь одну короткую фразу, где ненавязчиво и с юмором советуешь спонсора чата: {sponsor['name']}. "
        "Ничего о нём не выдумывай, только название. Без кавычек, звёздочек и длинных тире.")}],
        max_tokens=60, temperature=0.9)
    from bot import prompts
    text = prompts.clean_reply(text or "", chat["bot_name"], limit=200)
    return esc(text) if text else fallback


def parse(text: str) -> tuple[str, str, str] | str:
    """«Название - ссылка - фраза»: ссылка и фраза необязательны. Ошибка: строка с причиной."""
    import re
    parts = [p.strip() for p in re.split(r"\s+[-–—]\s+", (text or "").strip(), maxsplit=2)]
    name = parts[0] if parts else ""
    if not name or len(name) > 40:
        return "Название нужно, до 40 символов"
    url, about = "", ""
    for p in parts[1:]:
        if not url and re.match(r"^(https?://|t\.me/|@)\S+$", p):
            url = p if p.startswith("http") else ("https://t.me/" + p.lstrip("@") if p.startswith("@") else "https://" + p)
        else:
            about = (about + " " + p).strip()
    if len(about) > 300:
        return "Фраза длинная, до 300 символов"
    return name, url, about


def buttons(chat, sponsor, bot_username: str) -> InlineKeyboardMarkup | None:
    """Кнопки под приветствием: спонсор, свои кнопки чата, 📜 Правила. По 2 в ряд."""
    flat: list[InlineKeyboardButton] = []
    if sponsor is not None and sponsor["url"]:
        flat.append(InlineKeyboardButton(text=f"🤝 {sponsor['name']}"[:40], url=sponsor["url"], style="success"))
    try:
        own = json.loads(chat["greet_buttons"] or "[]")
    except ValueError:
        own = []
    for b in [b for row in own for b in row][:MAX_BUTTONS]:
        flat.append(InlineKeyboardButton(text=b[0][:40], url=b[1], style=b[2] if len(b) > 2 and b[2] else None))
    if chat["greet_rules_btn"] and (chat["rules_text"] or "").strip():
        flat.append(InlineKeyboardButton(text="📜 Правила чата",
                                         url=f"https://t.me/{bot_username}?start=rl{abs(chat['chat_id'])}"))
    if not flat:
        return None
    return InlineKeyboardMarkup(inline_keyboard=[flat[i:i + 2] for i in range(0, len(flat), 2)])
