"""🚘 Таблицы машин. Каталог (cars_catalog) заполняется из catalog.CARS один раз, дальше его меняет владелец
в админке. Машины людей: eco_cars, одна главная (main = 1) видна в профиле и по команде авто."""

import json
import time

import aiosqlite

from bot import db
from bot.cars import catalog
from bot.db import conn

SCHEMA = """
CREATE TABLE IF NOT EXISTS cars_catalog (
    key      TEXT PRIMARY KEY,
    name     TEXT    NOT NULL,
    emoji    TEXT    NOT NULL DEFAULT '🚗',
    price    INTEGER NOT NULL,
    bonus    INTEGER NOT NULL DEFAULT 0,
    acc      INTEGER NOT NULL DEFAULT 5,
    spd      INTEGER NOT NULL DEFAULT 5,
    hand     INTEGER NOT NULL DEFAULT 5,
    dirt     INTEGER NOT NULL DEFAULT 5,
    sticker  TEXT    NOT NULL DEFAULT '',
    on_sale  INTEGER NOT NULL DEFAULT 1,
    pos      INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS eco_cars (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id  INTEGER NOT NULL,
    car      TEXT    NOT NULL,
    price    INTEGER NOT NULL,
    bought   REAL    NOT NULL,
    main     INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS eco_cars_user ON eco_cars (user_id);
CREATE TABLE IF NOT EXISTS race_records (
    chat_id  INTEGER NOT NULL,
    user_id  INTEGER NOT NULL,
    name     TEXT    NOT NULL DEFAULT '',
    best     REAL    NOT NULL,
    car      TEXT    NOT NULL DEFAULT '',
    at       REAL    NOT NULL DEFAULT 0,
    PRIMARY KEY (chat_id, user_id)
);
CREATE TABLE IF NOT EXISTS race_stats (
    user_id  INTEGER PRIMARY KEY,
    name     TEXT    NOT NULL DEFAULT '',
    races    INTEGER NOT NULL DEFAULT 0,
    wins     INTEGER NOT NULL DEFAULT 0,
    won      INTEGER NOT NULL DEFAULT 0,
    xp       INTEGER NOT NULL DEFAULT 0
);
"""


async def init() -> None:
    await conn().executescript(SCHEMA)
    from bot.cars import own
    await own.init()   # 💎 свои машины и дома (колонка owner_uid в каталоге)
    for i, (key, name, emoji, price, bonus, acc, spd, hand, dirt) in enumerate(catalog.CARS):
        await conn().execute("INSERT OR IGNORE INTO cars_catalog (key, name, emoji, price, bonus, acc, spd, hand, dirt, pos) "
                             "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (key, name, emoji, price, bonus, acc, spd, hand, dirt, i))
    if await db.kv_get("cars_prices") != catalog.PRICES_V:   # новые цены из catalog.py: один раз, купленное не трогаем
        for key, _n, _e, price, *_ in catalog.CARS:
            await conn().execute("UPDATE cars_catalog SET price = ? WHERE key = ?", (price, key))
        await db.kv_set("cars_prices", catalog.PRICES_V)
    await conn().commit()


# ---------- каталог ----------

async def cars(on_sale_only: bool = False) -> list[aiosqlite.Row]:
    sql = ("SELECT * FROM cars_catalog WHERE owner_uid = 0" + (" AND on_sale = 1" if on_sale_only else "")
           + " ORDER BY price, pos")
    async with conn().execute(sql) as cur:
        return await cur.fetchall()


async def car(key: str) -> aiosqlite.Row | None:
    async with conn().execute("SELECT * FROM cars_catalog WHERE key = ?", (key,)) as cur:
        return await cur.fetchone()


async def update_car(key: str, **fields) -> None:
    sets = ", ".join(f"{k} = ?" for k in fields)
    await conn().execute(f"UPDATE cars_catalog SET {sets} WHERE key = ?", (*fields.values(), key))
    await conn().commit()


async def add_car(name: str, price: int) -> str:
    key = f"c{int(time.time())}"
    async with conn().execute("SELECT COALESCE(MAX(pos), 0) + 1 FROM cars_catalog") as cur:
        pos = (await cur.fetchone())[0]
    await conn().execute("INSERT INTO cars_catalog (key, name, price, pos) VALUES (?, ?, ?, ?)", (key, name, price, pos))
    await conn().commit()
    return key


async def bought_count(key: str) -> int:
    async with conn().execute("SELECT COUNT(*) FROM eco_cars WHERE car = ?", (key,)) as cur:
        return (await cur.fetchone())[0]


# ---------- машины людей ----------

async def garage(user_id: int) -> list[aiosqlite.Row]:
    """Машины человека с данными из каталога, главная первой."""
    async with conn().execute(
            "SELECT g.id, g.car, g.price AS paid, g.main, g.bought, c.* FROM eco_cars g JOIN cars_catalog c ON c.key = g.car "
            "WHERE g.user_id = ? ORDER BY g.main DESC, c.price DESC", (user_id,)) as cur:
        return await cur.fetchall()


async def add_owned(user_id: int, key: str, price: int, main: bool) -> int:
    if main:
        await conn().execute("UPDATE eco_cars SET main = 0 WHERE user_id = ?", (user_id,))
    cur = await conn().execute("INSERT INTO eco_cars (user_id, car, price, bought, main) VALUES (?, ?, ?, ?, ?)",
                               (user_id, key, price, time.time(), 1 if main else 0))
    await conn().commit()
    return cur.lastrowid


async def owned(row_id: int) -> aiosqlite.Row | None:
    async with conn().execute("SELECT * FROM eco_cars WHERE id = ?", (row_id,)) as cur:
        return await cur.fetchone()


async def remove_owned(row_id: int) -> None:
    await conn().execute("DELETE FROM eco_cars WHERE id = ?", (row_id,))
    await conn().commit()


async def set_main(user_id: int, row_id: int) -> None:
    await conn().execute("UPDATE eco_cars SET main = (id = ?) WHERE user_id = ?", (row_id, user_id))
    await conn().commit()


# ---------- стикеры домов (дома в economy/catalog.py, стикер ставит владелец в админке) ----------

async def house_stickers() -> dict:
    try:
        return json.loads(await db.kv_get("house_stickers", "{}"))
    except ValueError:
        return {}


async def set_house_sticker(key: str, file_id: str) -> None:
    d = await house_stickers()
    if file_id:
        d[key] = file_id
    else:
        d.pop(key, None)
    await db.kv_set("house_stickers", json.dumps(d))


# ---------- статистика гонок ----------

async def race_result(user_id: int, name: str, won: bool, prize: int, xp: int) -> None:
    await conn().execute("INSERT OR IGNORE INTO race_stats (user_id) VALUES (?)", (user_id,))
    await conn().execute("UPDATE race_stats SET name = ?, races = races + 1, wins = wins + ?, won = won + ?, xp = xp + ? "
                         "WHERE user_id = ?", (name, 1 if won else 0, prize, xp, user_id))
    await conn().commit()


async def racers_top(chat_id: int | None, limit: int = 10) -> list[aiosqlite.Row]:
    where = "WHERE user_id IN (SELECT user_id FROM users WHERE chat_id = ?)" if chat_id else ""
    async with conn().execute(f"SELECT * FROM race_stats {where} ORDER BY wins DESC, won DESC LIMIT ?",
                              ((chat_id, limit) if chat_id else (limit,))) as cur:
        return await cur.fetchall()


# ---------- рекорды (только время из игры, проверенное сервером) ----------

async def save_record(chat_id: int, user_id: int, name: str, best: float, car: str) -> None:
    await conn().execute(
        "INSERT INTO race_records (chat_id, user_id, name, best, car, at) VALUES (?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(chat_id, user_id) DO UPDATE SET best = MIN(best, excluded.best), name = excluded.name, "
        "car = CASE WHEN excluded.best < best THEN excluded.car ELSE car END, at = excluded.at",
        (chat_id, user_id, name, best, car, time.time()))
    await conn().commit()


async def personal_best(user_id: int) -> float:
    async with conn().execute("SELECT MIN(best) FROM race_records WHERE user_id = ?", (user_id,)) as cur:
        row = await cur.fetchone()
    return row[0] or 0


async def chat_record(chat_id: int):
    async with conn().execute("SELECT * FROM race_records WHERE chat_id = ? ORDER BY best LIMIT 1", (chat_id,)) as cur:
        return await cur.fetchone()


async def records_top(chat_id: int | None, limit: int = 10) -> list:
    """Лучшее время каждого: в этом чате или по всем чатам."""
    if chat_id:
        sql, args = "SELECT user_id, name, best, car FROM race_records WHERE chat_id = ? ORDER BY best LIMIT ?", (chat_id, limit)
    else:
        sql = ("SELECT r.user_id, r.name, r.best, r.car FROM race_records r JOIN (SELECT user_id, MIN(best) AS b "
               "FROM race_records GROUP BY user_id) m ON m.user_id = r.user_id AND m.b = r.best "
               "GROUP BY r.user_id ORDER BY r.best LIMIT ?")
        args = (limit,)
    async with conn().execute(sql, args) as cur:
        return list(await cur.fetchall())
