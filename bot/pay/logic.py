"""💳 Цены, курс и заявки на ручную оплату USDT."""

import json
import math
import time

from bot import db
from bot.db import conn

DEFAULTS = {
    "coins_per_star": 2000,      # 100 000 монет = 50 ⭐
    "min_coins": 100_000,        # своя сумма: не меньше
    "max_coins": 50_000_000,
    "usd_per_star": 0.02,        # курс для оплаты USDT: 50 ⭐ = 1 $
    "packs": [100_000, 250_000, 500_000, 1_000_000],
    "own_car_usd": 10,           # 💎 своя машина, только USDT
    "own_house_usd": 10,         # 💎 свой дом, только USDT
    "tron": "",                  # кошелёк TRC20 для ручной оплаты
    "ton": "",                   # кошелёк TON для ручной оплаты
}
CFG: dict = dict(DEFAULTS)
CHECK_HOURS = 2

SCHEMA = """
CREATE TABLE IF NOT EXISTS pay_requests (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id  INTEGER NOT NULL,
    name     TEXT    NOT NULL DEFAULT '',
    kind     TEXT    NOT NULL,                 -- coins, own_car, own_house
    amount   INTEGER NOT NULL DEFAULT 0,       -- монет (для coins)
    usd      REAL    NOT NULL,
    status   TEXT    NOT NULL DEFAULT 'new',   -- new: счёт показан, sent: «я оплатил», paid, rejected, cancel
    proof    TEXT    NOT NULL DEFAULT '',
    created  REAL    NOT NULL,
    decided  REAL    NOT NULL DEFAULT 0
);
"""
KIND_TITLE = {"coins": "монеты", "own_car": "💎 своя машина", "own_house": "💎 свой дом"}


async def init() -> None:
    await conn().executescript(SCHEMA)
    await conn().commit()
    try:
        CFG.update(json.loads(await db.kv_get("pay_cfg", "{}")))
    except ValueError:
        pass


async def save_cfg(**fields) -> None:
    CFG.update(fields)
    await db.kv_set("pay_cfg", json.dumps({k: CFG[k] for k in DEFAULTS}))


STARS_MARKUP = 30   # 💎 своё звёздами на 30% дороже, чем USDT (Telegram берёт свою долю)


def own_stars(kind: str) -> int:
    """Цена своей машины или дома в звёздах: цена в USDT по курсу плюс 30%."""
    usd = float(CFG["own_car_usd" if kind == "own_car" else "own_house_usd"])
    return math.ceil(usd / CFG["usd_per_star"] * (100 + STARS_MARKUP) / 100)


def manual_on() -> bool:
    return bool(CFG["tron"] or CFG["ton"])


def stars_for(coins: int) -> int:
    return max(1, math.ceil(coins / CFG["coins_per_star"]))


def usd_for(coins: int) -> float:
    return round(stars_for(coins) * CFG["usd_per_star"], 2)


def usd_text(v: float) -> str:
    return f"{v:.2f}".rstrip("0").rstrip(".").replace(".", ",")


def title(kind: str, amount: int = 0) -> str:
    from bot.economy import catalog
    return f"{catalog.num(amount)} монет" if kind == "coins" else KIND_TITLE.get(kind, kind)


async def create(user_id: int, name: str, kind: str, amount: int, usd: float) -> int:
    cur = await conn().execute("INSERT INTO pay_requests (user_id, name, kind, amount, usd, created) VALUES (?, ?, ?, ?, ?, ?)",
                               (user_id, name, kind, amount, usd, time.time()))
    await conn().commit()
    return cur.lastrowid


async def get(rid: int):
    async with conn().execute("SELECT * FROM pay_requests WHERE id = ?", (rid,)) as cur:
        return await cur.fetchone()


async def set_status(rid: int, status: str, **extra) -> None:
    fields = {"status": status, **extra}
    if status in ("paid", "rejected"):
        fields["decided"] = time.time()
    sets = ", ".join(f"{k} = ?" for k in fields)
    await conn().execute(f"UPDATE pay_requests SET {sets} WHERE id = ?", (*fields.values(), rid))
    await conn().commit()


async def waiting() -> list:
    async with conn().execute("SELECT * FROM pay_requests WHERE status = 'sent' ORDER BY id") as cur:
        return await cur.fetchall()


async def paid_count() -> int:
    async with conn().execute("SELECT COUNT(*) FROM pay_requests WHERE status = 'paid'") as cur:
        return (await cur.fetchone())[0]
