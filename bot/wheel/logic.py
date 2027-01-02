"""Колесо: настройки, выбор сектора, лимит в день, выдача приза. Без Telegram."""

import json
import random
import time

from bot import db

KINDS = {"coins": "💵 Монеты", "xp": "⭐ XP", "car": "🚗 Машина", "sponsor": "🎁 Приз спонсора", "empty": "💀 Пусто"}
COLORS = ["#4361ee", "#7209b7", "#f4a261", "#3a0ca3", "#e63946", "#2a9d8f", "#f72585", "#ffb703", "#2b2d42",
          "#06d6a0", "#ef476f", "#118ab2"]
DEFAULT = {
    "per_day": 3,
    "sectors": [
        {"emoji": "💵", "label": "500", "kind": "coins", "value": 500, "weight": 25},
        {"emoji": "⭐", "label": "+50 XP", "kind": "xp", "value": 50, "weight": 15},
        {"emoji": "💵", "label": "1 000", "kind": "coins", "value": 1000, "weight": 20},
        {"emoji": "💀", "label": "Пусто", "kind": "empty", "value": 0, "weight": 12},
        {"emoji": "💵", "label": "2 500", "kind": "coins", "value": 2500, "weight": 15},
        {"emoji": "💰", "label": "10 000", "kind": "coins", "value": 10000, "weight": 8},
        {"emoji": "🚗", "label": "ВАЗ", "kind": "car", "value": "vaz2107", "weight": 1},
        {"emoji": "💎", "label": "50 000", "kind": "coins", "value": 50000, "weight": 4},
    ],
}
SCHEMA = """
CREATE TABLE IF NOT EXISTS wheel_spins (
    user_id  INTEGER NOT NULL,
    chat_id  INTEGER NOT NULL,
    day      TEXT    NOT NULL,
    sector   INTEGER NOT NULL,
    prize    TEXT    NOT NULL DEFAULT '',
    ts       REAL    NOT NULL
);
CREATE INDEX IF NOT EXISTS wheel_spins_day ON wheel_spins (user_id, day);
"""


async def init() -> None:
    await db.conn().executescript(SCHEMA)
    await db.conn().commit()


async def cfg() -> dict:
    raw = await db.kv_get("wheel_cfg")
    try:
        c = json.loads(raw) if raw else {}
    except ValueError:
        c = {}
    out = {**json.loads(json.dumps(DEFAULT)), **c}
    if not out.get("sectors"):
        out["sectors"] = json.loads(json.dumps(DEFAULT["sectors"]))
    return out


async def save(c: dict) -> None:
    await db.kv_set("wheel_cfg", json.dumps(c, ensure_ascii=False))


def chances(sectors: list[dict]) -> list[float]:
    total = sum(max(0, s["weight"]) for s in sectors) or 1
    return [max(0, s["weight"]) / total for s in sectors]


def color(i: int) -> str:
    return COLORS[i % len(COLORS)]


def prize_text(s: dict) -> str:
    if s["kind"] == "coins":
        return f"{s['emoji']} {s['value']:,} монет".replace(",", " ")
    if s["kind"] == "xp":
        return f"{s['emoji']} +{s['value']} XP"
    if s["kind"] == "car":
        return f"{s['emoji']} машина {s['label']}"
    if s["kind"] == "sponsor":
        return f"{s['emoji']} {s['value']}"
    return f"{s['emoji']} Пусто"


async def used_today(user_id: int) -> int:
    rows = await db.fetch_all("SELECT COUNT(*) AS n FROM wheel_spins WHERE user_id = ? AND day = ?", (user_id, db.today()))
    return rows[0]["n"] if rows else 0


UNLIMITED = 999   # владелец и создатель крутят без лимита: показать людям, как работает


def unlimited(user_id: int) -> bool:
    from bot import config
    return user_id in config.OWNER_IDS or user_id in config.CREATOR_IDS


async def left_today(user_id: int) -> int:
    if unlimited(user_id):
        return UNLIMITED
    c = await cfg()
    return max(0, int(c["per_day"]) - await used_today(user_id))


async def spin(user_id: int, chat_id: int, name: str = "", rng: random.Random | None = None) -> tuple[int, dict, str] | None:
    """Крутануть: (номер сектора, сектор, что выдали словами) или None, если прокруты на сегодня кончились."""
    c = await cfg()
    if not unlimited(user_id) and await used_today(user_id) >= int(c["per_day"]):
        return None
    sectors = c["sectors"]
    i = (rng or random).choices(range(len(sectors)), weights=[max(0, s["weight"]) for s in sectors])[0]
    got = await give(user_id, sectors[i], name)
    await db.conn().execute("INSERT INTO wheel_spins (user_id, chat_id, day, sector, prize, ts) VALUES (?, ?, ?, ?, ?, ?)",
                            (user_id, chat_id, db.today(), i, got, time.time()))
    await db.conn().commit()
    return i, sectors[i], got


async def give(user_id: int, s: dict, name: str = "") -> str:
    """Выдать приз сектора. Машина: если нет места, уже есть или машины выключены, отдаём 70% её цены монетами."""
    from bot.economy import catalog, store
    if s["kind"] == "coins":
        await store.add_coins(user_id, int(s["value"]), name)
        return prize_text(s)
    if s["kind"] == "xp":
        w = await store.wallet(user_id, name)
        xp = w["xp"] + int(s["value"])
        await store.update_wallet(user_id, xp=xp, level=catalog.level_for(xp))
        return prize_text(s)
    if s["kind"] == "car":
        try:
            from bot.cars import logic as cl
            from bot.cars import store as cs
            car = await cs.car(str(s["value"]))
            if not car:
                return "💀 Пусто"
            mine = await cs.garage(user_id)
            if await cl.allowed(user_id) and not any(m["car"] == car["key"] for m in mine) \
                    and cl.parked(mine) < await cl.slots(user_id):
                await cs.add_owned(user_id, car["key"], car["price"], main=not mine)
                return f"🚗 {car['name']} в гараж"
            back = car["price"] * 70 // 100   # как если бы продал
            await store.add_coins(user_id, back, name)
            return f"🚗 {car['name']} не влезла в гараж, держи {back:,} монет".replace(",", " ")
        except Exception:   # машин нет в этой версии бота
            return "💀 Пусто"
    if s["kind"] == "sponsor":
        return prize_text(s)
    return "💀 Пусто"


def parse_prize(text: str) -> dict | str:
    """Приз из сообщения владельца: «монеты 500», «xp 100», «пусто», «машина vaz2107», «спонсор Подписка от @shop».
    Вернёт поля сектора или текст ошибки."""
    t = (text or "").strip()
    low = t.lower()
    num = "".join(ch for ch in low.split(" ", 1)[-1] if ch.isdigit())
    if low.startswith(("монет", "coins")) and num:
        v = int(num)
        return {"kind": "coins", "value": v, "emoji": "💎" if v >= 50000 else "💰" if v >= 10000 else "💵",
                "label": f"{v:,}".replace(",", " ")}
    if low.startswith(("xp", "опыт", "хп")) and num:
        return {"kind": "xp", "value": int(num), "emoji": "⭐", "label": f"+{int(num)} XP"}
    if low.startswith("пусто"):
        return {"kind": "empty", "value": 0, "emoji": "💀", "label": "Пусто"}
    if low.startswith("машин") and len(t.split()) > 1:
        return {"kind": "car", "value": t.split()[1].strip(), "emoji": "🚗", "label": t.split()[1].strip()[:8]}
    if low.startswith("спонсор") and len(t) > 8:
        what = t[7:].strip()
        return {"kind": "sponsor", "value": what[:80], "emoji": "🎁", "label": what.split()[0][:8]}
    return "Не понял приз. Примеры: монеты 500 · xp 100 · пусто · машина vaz2107 · спонсор Подписка от @shop"
