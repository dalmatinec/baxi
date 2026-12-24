"""🎄 Ёлка чата: одно живое сообщение с картинкой, люди вешают игрушки за монеты, полная ёлка зажигается
кнопкой или сама в заданный час. Спонсорские игрушки (до 5 на спонсора) висят на всех ёлках и занимают места.
Настройки владельца в kv «ny» (админка: Настройки → 🎄 Новый год)."""

import asyncio
import json
import logging
import random
import time
from datetime import datetime

from aiogram import Bot
from aiogram.types import BufferedInputFile, InlineKeyboardButton, InlineKeyboardMarkup, InputMediaPhoto

from bot import config, db
from bot.seasonal.newyear import art

log = logging.getLogger(__name__)

TOYS = {   # вид: (эмодзи, слово на кнопке, цена, кто повесил: глагол)
    "ball": ("🔴", "Шар", 300), "flake": ("❄️", "Снежинка", 400), "candy": ("🍭", "Леденец", 500),
    "bow": ("🎀", "Бантик", 500), "bell": ("🔔", "Колокол", 600), "garland": ("✨", "Гирлянда", 800),
    "star": ("⭐", "Звезда", 1000),
}
ORDER = ["ball", "flake", "candy", "bow", "bell", "garland", "star"]
SPONSOR_MAX = 5           # игрушек на одного спонсора
SPONSOR_TOTAL = 20        # всего спонсорских на ёлке, чтобы людям осталось место
DEFAULTS = {"on": 1, "until": "2027-01-10", "limit": 5, "bonus": 300, "hour": 23, "mult": 1.0}
LIMITS, BONUSES, HOURS, MULTS = (3, 5, 10), (0, 300, 500, 1000), (22, 23, 0, -1), (0.5, 1.0, 1.5, 2.0)
SCHEMA = """
CREATE TABLE IF NOT EXISTS ny_toys (
    chat_id INTEGER NOT NULL, slot INTEGER NOT NULL, kind TEXT NOT NULL, color INTEGER NOT NULL DEFAULT 0,
    user_id INTEGER NOT NULL, name TEXT NOT NULL DEFAULT '', day TEXT NOT NULL, ts REAL NOT NULL,
    PRIMARY KEY (chat_id, slot)
);
CREATE TABLE IF NOT EXISTS ny_tree (
    chat_id INTEGER PRIMARY KEY, message_id INTEGER NOT NULL DEFAULT 0, lit REAL NOT NULL DEFAULT 0,
    last TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS ny_sponsors (
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, file TEXT NOT NULL, created REAL NOT NULL
);
"""
_ready = False
_locks: dict[int, asyncio.Lock] = {}
_pending: set[int] = set()


async def ensure() -> None:
    global _ready
    if not _ready:
        await db.conn().executescript(SCHEMA)
        await db.conn().commit()
        _ready = True


async def settings() -> dict:
    raw = await db.kv_get("ny")
    try:
        return {**DEFAULTS, **json.loads(raw or "{}")}
    except ValueError:
        return dict(DEFAULTS)


async def save(**changes) -> dict:
    cfg = {**await settings(), **changes}
    await db.kv_set("ny", json.dumps(cfg))
    return cfg


async def active() -> bool:
    cfg = await settings()
    return bool(cfg["on"]) and datetime.now(config.TZ).strftime("%Y-%m-%d") <= cfg["until"]


def price(kind: str, cfg: dict) -> int:
    return int(round(TOYS[kind][2] * cfg["mult"] / 50) * 50)


# ---------- данные ----------

async def sponsors() -> list:
    await ensure()
    return await db.fetch_all("SELECT * FROM ny_sponsors ORDER BY id LIMIT ?", (SPONSOR_TOTAL,))


def sponsor_slots(n: int) -> list[int]:
    """Места спонсоров: заметные, в середине ёлки, всегда одни и те же."""
    spots = art.toy_slots()
    mid = sorted(range(len(spots)), key=lambda i: abs(spots[i][1] - 620) + abs(spots[i][0] - art.CX) * 0.3)
    return [art.FIRST_TOY + i for i in mid[:n]]


async def toys(chat_id: int) -> list[dict]:
    """Всё, что висит на ёлке чата: игрушки людей и спонсоров."""
    await ensure()
    rows = [dict(r) for r in await db.fetch_all("SELECT * FROM ny_toys WHERE chat_id = ?", (chat_id,))]
    sp = await sponsors()
    taken = {r["slot"] for r in rows}
    free = [s for s in sponsor_slots(len(sp) + len(taken)) if s not in taken]
    for row, slot in zip(sp, free, strict=False):
        rows.append({"slot": slot, "kind": "sponsor", "file": str(art.sponsor_path(row["file"])),
                     "name": row["name"], "user_id": 0})
    return rows


async def tree_row(chat_id: int):
    await ensure()
    await db.conn().execute("INSERT OR IGNORE INTO ny_tree (chat_id) VALUES (?)", (chat_id,))
    await db.conn().commit()
    rows = await db.fetch_all("SELECT * FROM ny_tree WHERE chat_id = ?", (chat_id,))
    return rows[0]


async def set_tree(chat_id: int, **fields) -> None:
    await tree_row(chat_id)
    sets = ", ".join(f"{k} = ?" for k in fields)
    await db.conn().execute(f"UPDATE ny_tree SET {sets} WHERE chat_id = ?", (*fields.values(), chat_id))
    await db.conn().commit()


# ---------- картинка и подпись ----------

def _plural(n: int, one: str, few: str, many: str) -> str:
    n100, n10 = abs(n) % 100, abs(n) % 10
    return many if 10 < n100 < 20 else one if n10 == 1 else few if 1 < n10 < 5 else many


async def caption(chat_id: int, items: list[dict], lit: bool, last: str = "") -> str:
    from bot.textutil import esc
    cfg = await settings()
    n = len(items)
    kinds = [t["kind"] for t in items]
    people: dict[int, list] = {}
    for t in items:
        if t["user_id"]:
            people.setdefault(t["user_id"], [t["name"], 0])[1] += 1
    top = sorted(people.values(), key=lambda p: -p[1])[:3]
    sp = sorted({t["name"] for t in items if t["kind"] == "sponsor"})
    lines = [f"🎄 <b>Ёлка зажжена! С наступающим {datetime.now(config.TZ).year + 1}!</b>" if lit
             else f"🎄 <b>Ёлка чата: {n} из {art.SLOTS}</b>"]
    if not lit:
        lines.append(f"⭐ Звезда: {'есть' if 'star' in kinds else 'свободна'} · ✨ Гирлянд: "
                     f"{kinds.count('garland')} из {art.GARLANDS}")
    if top:
        lines.append("🏅 Украшатели: " + " · ".join(f"{esc(p[0])} {p[1]}" for p in top))
    if sp:
        lines.append("🤝 Спонсоры ёлки: " + ", ".join(esc(s) for s in sp))
    if not lit:
        lines.append("💵 " + " · ".join(f"{TOYS[k][0]} {price(k, cfg)}" for k in ORDER))
    if last:
        lines += ["", esc(last)]
    return "\n".join(lines)


def keyboard(lit: bool) -> InlineKeyboardMarkup | None:
    if lit:
        return None
    rows, row = [], []
    for k in ORDER:
        row.append(InlineKeyboardButton(text=f"{TOYS[k][0]} {TOYS[k][1]}", callback_data=f"ny:b:{k}"))
        if len(row) == 2:
            rows.append(row)
            row = []
    row.append(InlineKeyboardButton(text="🎄 Зажечь", callback_data="ny:light", style="success"))
    rows.append(row)
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def picture(chat_id: int, lit: bool) -> tuple[bytes | None, list[dict]]:
    items = await toys(chat_id)
    img = await asyncio.to_thread(art.render, items, lit)
    return img, items


async def show(bot: Bot, chat_id: int) -> None:
    """«ёлка» в чате: прислать живое сообщение заново внизу, прошлое удалить."""
    row = await tree_row(chat_id)
    img, items = await picture(chat_id, bool(row["lit"]))
    if not img:
        return
    if row["message_id"]:
        try:
            await bot.delete_message(chat_id, row["message_id"])
        except Exception:
            pass
    sent = await bot.send_photo(chat_id, BufferedInputFile(img, "tree.jpg"),
                                caption=await caption(chat_id, items, bool(row["lit"]), row["last"]),
                                parse_mode="HTML", reply_markup=keyboard(bool(row["lit"])))
    await set_tree(chat_id, message_id=sent.message_id)


async def refresh_soon(bot: Bot, chat_id: int) -> None:
    """Обновить картинку через пару секунд: несколько покупок подряд дают одно обновление."""
    if chat_id in _pending:
        return
    _pending.add(chat_id)

    async def later():
        try:
            await asyncio.sleep(2)
            _pending.discard(chat_id)
            row = await tree_row(chat_id)
            if not row["message_id"]:
                return
            img, items = await picture(chat_id, bool(row["lit"]))
            await bot.edit_message_media(
                InputMediaPhoto(media=BufferedInputFile(img, "tree.jpg"),
                                caption=await caption(chat_id, items, bool(row["lit"]), row["last"]), parse_mode="HTML"),
                chat_id=chat_id, message_id=row["message_id"], reply_markup=keyboard(bool(row["lit"])))
        except Exception as exc:
            _pending.discard(chat_id)
            log.info("Ёлка не обновилась в %s: %s", chat_id, exc)
    asyncio.create_task(later())


# ---------- покупка и зажжение ----------

async def buy(bot: Bot, chat_id: int, user_id: int, name: str, kind: str) -> str:
    """Повесить игрушку. Возвращает текст всплывающего окна."""
    from bot.economy import store
    if kind not in TOYS:
        return "Такой игрушки нет"
    cfg = await settings()
    lock = _locks.setdefault(chat_id, asyncio.Lock())
    async with lock:
        row = await tree_row(chat_id)
        if row["lit"]:
            return "Ёлка уже горит 🎄"
        items = await toys(chat_id)
        taken = {t["slot"] for t in items}
        today = db.today()
        mine = await db.fetch_all("SELECT COUNT(*) AS n FROM ny_toys WHERE chat_id = ? AND user_id = ? AND day = ?",
                                  (chat_id, user_id, today))
        if mine[0]["n"] >= cfg["limit"]:
            return f"Сегодня ты уже повесил {cfg['limit']}, дай украсить и другим. Завтра можно ещё"
        if kind == "star":
            if art.STAR in taken:
                return "Звезда уже на верхушке ⭐"
            slot = art.STAR
        elif kind == "garland":
            free = [i for i in range(1, art.GARLANDS + 1) if i not in taken]
            if not free:
                return "Все гирлянды уже висят ✨"
            slot = free[0]
        else:
            free = [i for i in range(art.FIRST_TOY, art.SLOTS) if i not in taken]
            if not free:
                return "На ёлке не осталось места для игрушек"
            slot = random.choice(free)
        cost = price(kind, cfg)
        if not await store.spend(user_id, cost):
            have = (await store.wallet(user_id, name))["coins"]
            return f"Не хватает {cost - have} 💵"
        emoji, word, _ = TOYS[kind]
        await db.conn().execute("INSERT INTO ny_toys (chat_id, slot, kind, color, user_id, name, day, ts) "
                                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                                (chat_id, slot, kind, random.randrange(len(art.BALLS)), user_id, name, today, time.time()))
        await db.conn().commit()
        await set_tree(chat_id, last=f"{emoji} {name} повесил(а): {word.lower()}")
        left = art.SLOTS - len(items) - 1
    await refresh_soon(bot, chat_id)
    return f"{emoji} {word} на ёлке! " + (f"Осталось {left}" if left else "Ёлка полная, можно зажигать 🎄")


async def missing(chat_id: int) -> int:
    """Сколько игрушек не хватает до полной ёлки (-1: уже горит)."""
    row = await tree_row(chat_id)
    return -1 if row["lit"] else max(0, art.SLOTS - len(await toys(chat_id)))


def missing_text(left: int) -> str:
    if left < 0:
        return "Ёлка уже горит 🎄"
    return f"Сначала украсьте ёлку: ещё {left} {_plural(left, 'игрушка', 'игрушки', 'игрушек')}"


async def light(bot: Bot, chat_id: int, who: str = "") -> str:
    """Зажечь полную ёлку: обратный отсчёт, картинка горящей ёлки, бонус украшателям."""
    from bot.economy import store
    cfg = await settings()
    lock = _locks.setdefault(chat_id, asyncio.Lock())
    async with lock:
        row = await tree_row(chat_id)
        if row["lit"]:
            return "Ёлка уже горит 🎄"
        items = await toys(chat_id)
        left = art.SLOTS - len(items)
        if left > 0:
            return f"Сначала украсьте ёлку: ещё {left} {_plural(left, 'игрушка', 'игрушки', 'игрушек')}"
        await set_tree(chat_id, lit=time.time(), last="")
    if row["message_id"]:
        try:
            await bot.edit_message_reply_markup(chat_id=chat_id, message_id=row["message_id"], reply_markup=None)
        except Exception:
            pass
    from bot.services.out import say
    await say(bot, chat_id, "🎄 Внимание! Зажигаем ёлку!" + (f" Зажигает {who}" if who else ""))
    for n in ("3...", "2...", "1..."):
        await asyncio.sleep(1.2)
        await say(bot, chat_id, n)
    people: dict[int, list] = {}
    for t in items:
        if t["user_id"]:
            people.setdefault(t["user_id"], [t["name"], 0])[1] += 1
    bonus = int(cfg["bonus"])
    for uid in people:
        if bonus:
            await store.add_coins(uid, bonus)
    best = max(people.values(), key=lambda p: p[1]) if people else None
    img = await asyncio.to_thread(art.render, items, True)
    text = await caption(chat_id, items, True)
    text += f"\n\nУкрашали {len(people)} {_plural(len(people), 'человек', 'человека', 'человек')}"
    if bonus:
        text += f", каждому +{bonus} 💵"
    if best:
        from bot.textutil import esc
        text += f"\nГлавный украшатель: {esc(best[0])}, {best[1]} {_plural(best[1], 'игрушка', 'игрушки', 'игрушек')}"
    sent = await bot.send_photo(chat_id, BufferedInputFile(img, "tree.jpg"), caption=text, parse_mode="HTML")
    await set_tree(chat_id, message_id=sent.message_id)
    return "🎄 Зажигаем!"


async def run_scheduler(bot: Bot) -> None:
    """Каждую минуту: в заданный час полные ёлки зажигаются сами."""
    while True:
        try:
            if await active():
                cfg = await settings()
                now = datetime.now(config.TZ)
                if cfg["hour"] >= 0 and now.hour == cfg["hour"] and now.minute < 5:
                    await ensure()
                    for row in await db.fetch_all("SELECT chat_id FROM ny_tree WHERE lit = 0"):
                        if len(await toys(row["chat_id"])) >= art.SLOTS:
                            await light(bot, row["chat_id"])
        except Exception:
            log.exception("Ёлка: расписание")
        await asyncio.sleep(60)
