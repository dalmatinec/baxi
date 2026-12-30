"""💎 Своя машина и свой дом: куплены за USDT (bot/pay), делает владелец бота.

После оплаты: заявка own_items (status wish). Покупатель пишет пожелание (марка, цвет, как назвать).
Владелец в карточке ставит название, стикер, характеристики (машина) или какой дом взять за основу (дом), жмёт Выдать.
Машина: своя строка в каталоге (owner_uid = покупатель, не продаётся, место в гараже не занимает).
Дом: в кошельке обычный дом-основа (места детям, питомцам, машинам), а название и стикер свои (own_items)."""

import time

from bot.cars import store
from bot.db import conn
from bot.economy import catalog as eco
from bot.economy import store as eco_store

SCHEMA = """
CREATE TABLE IF NOT EXISTS own_items (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id  INTEGER NOT NULL,
    name     TEXT    NOT NULL DEFAULT '',     -- имя покупателя
    kind     TEXT    NOT NULL,                -- car, house
    status   TEXT    NOT NULL DEFAULT 'wish', -- wish: ждёт владельца, given: выдано
    wish     TEXT    NOT NULL DEFAULT '',
    title    TEXT    NOT NULL DEFAULT '',
    sticker  TEXT    NOT NULL DEFAULT '',
    base     TEXT    NOT NULL DEFAULT 'cottage',
    acc      INTEGER NOT NULL DEFAULT 8,
    spd      INTEGER NOT NULL DEFAULT 8,
    hand     INTEGER NOT NULL DEFAULT 8,
    dirt     INTEGER NOT NULL DEFAULT 8,
    bonus    INTEGER NOT NULL DEFAULT 5,
    via      TEXT    NOT NULL DEFAULT '',
    created  REAL    NOT NULL,
    given    REAL    NOT NULL DEFAULT 0
);
"""
WISH_WAIT: dict[int, int] = {}   # покупатель → заявка, для которой ждём пожелание текстом


async def init() -> None:
    await conn().executescript(SCHEMA)
    async with conn().execute("PRAGMA table_info(cars_catalog)") as cur:
        if "owner_uid" not in {r[1] for r in await cur.fetchall()}:
            await conn().execute("ALTER TABLE cars_catalog ADD COLUMN owner_uid INTEGER NOT NULL DEFAULT 0")
    await conn().commit()


async def create(user_id: int, name: str, kind: str, via: str) -> int:
    cur = await conn().execute("INSERT INTO own_items (user_id, name, kind, via, base, created) VALUES (?, ?, ?, ?, ?, ?)",
                               (user_id, name, kind, via, "private", time.time()))
    await conn().commit()
    WISH_WAIT[user_id] = cur.lastrowid
    return cur.lastrowid


async def get(item_id: int):
    async with conn().execute("SELECT * FROM own_items WHERE id = ?", (item_id,)) as cur:
        return await cur.fetchone()


async def update(item_id: int, **fields) -> None:
    sets = ", ".join(f"{k} = ?" for k in fields)
    await conn().execute(f"UPDATE own_items SET {sets} WHERE id = ?", (*fields.values(), item_id))
    await conn().commit()


async def pending() -> list:
    async with conn().execute("SELECT * FROM own_items WHERE status = 'wish' ORDER BY id") as cur:
        return await cur.fetchall()


async def given_count() -> int:
    async with conn().execute("SELECT COUNT(*) FROM own_items WHERE status = 'given'") as cur:
        return (await cur.fetchone())[0]


async def own_house(user_id: int):
    async with conn().execute("SELECT * FROM own_items WHERE user_id = ? AND kind = 'house' AND status = 'given' "
                              "ORDER BY id DESC LIMIT 1", (user_id,)) as cur:
        return await cur.fetchone()


async def house_view(user_id: int, house_key: str) -> dict | None:
    """Дом для показа: свой (💎, своё название и стикер) или обычный из каталога."""
    h = eco.HOUSES.get(house_key or "")
    if not h:
        return None
    mine = await own_house(user_id)
    if mine and mine["base"] == house_key:
        return {**h, "name": mine["title"], "emoji": "💎", "sticker": mine["sticker"], "own": True}
    return {**h, "sticker": (await store.house_stickers()).get(house_key, ""), "own": False}


def ready(item) -> str:
    """Чего не хватает, чтобы выдать. '' : всё готово."""
    if not item["title"]:
        return "Сначала поставь название"
    if not item["sticker"]:
        return "Сначала добавь стикер"
    return ""


async def give(item_id: int) -> str:
    """Выдать: машина в каталог и в гараж главной, дом в кошелёк. Вернёт '' или причину."""
    item = await get(item_id)
    if not item or item["status"] != "wish":
        return "Уже выдано"
    why = ready(item)
    if why:
        return why
    uid = item["user_id"]
    if item["kind"] == "car":
        key = f"own{item_id}"
        await conn().execute(
            "INSERT OR REPLACE INTO cars_catalog (key, name, emoji, price, bonus, acc, spd, hand, dirt, sticker, on_sale, pos, "
            "owner_uid) VALUES (?, ?, '💎', 0, ?, ?, ?, ?, ?, ?, 0, 999, ?)",
            (key, item["title"], item["bonus"], item["acc"], item["spd"], item["hand"], item["dirt"], item["sticker"], uid))
        await conn().commit()
        await store.add_owned(uid, key, 0, main=True)
    else:   # старый дом заменяется своим: его цену возвращаем целиком
        w = await eco_store.wallet(uid)
        if w["house"] and w["house_price"]:
            await eco_store.add_coins(uid, w["house_price"])
        await eco_store.update_wallet(uid, house=item["base"], house_price=0)
    await update(item_id, status="given", given=time.time())
    return ""
