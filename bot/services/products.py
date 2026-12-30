"""🛒 Товары владельца: монеты (выдаются сами) или что угодно, что владелец выдаёт вручную.
Цена в звёздах и/или в USDT через подключённые кошельки (0: этим способом не продаётся).
Звёзды: payload p<id>. USDT: заказ kind=item, days = id товара. Выдача одна для обоих способов: deliver."""

import time

from aiogram import Bot

from bot import db, notify
from bot.textutil import esc

SCHEMA = """
CREATE TABLE IF NOT EXISTS products (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    title    TEXT    NOT NULL,
    descr    TEXT    NOT NULL DEFAULT '',
    kind     TEXT    NOT NULL DEFAULT 'manual',   -- coins: начисляем монеты сами; manual: выдаёт владелец
    coins    INTEGER NOT NULL DEFAULT 0,
    stars    INTEGER NOT NULL DEFAULT 0,          -- цена в звёздах, 0: за звёзды не продаётся
    usd      REAL    NOT NULL DEFAULT 0,          -- цена в USDT, 0: кошельком не продаётся
    enabled  INTEGER NOT NULL DEFAULT 1,
    sort     INTEGER NOT NULL DEFAULT 0,
    created  REAL    NOT NULL DEFAULT 0
);
"""
FIELDS = {"title", "descr", "kind", "coins", "stars", "usd", "enabled", "sort"}


async def init() -> None:
    await db.conn().executescript(SCHEMA)
    if await db.kv_get("products_seeded") != "1":   # один раз: старые пакеты монет становятся товарами
        from bot.economy import catalog
        old = {r["key"]: r for r in await db.shop_items(enabled_only=False)}
        for n, (key, (coins, stars, usd)) in enumerate(catalog.COIN_PACKS.items()):
            row = old.get(key)
            await add(title=f"💵 {catalog.num(coins)}", kind="coins", coins=coins,
                      stars=row["stars"] if row else stars, usd=usd,
                      enabled=row["enabled"] if row else 1, sort=n)
        await db.kv_set("products_seeded", "1")
    await db.conn().commit()


async def listing(enabled_only: bool = False) -> list:
    sql = "SELECT * FROM products" + (" WHERE enabled = 1" if enabled_only else "") + " ORDER BY sort, id"
    async with db.conn().execute(sql) as cur:
        return await cur.fetchall()


async def get(pid: int):
    async with db.conn().execute("SELECT * FROM products WHERE id = ?", (pid,)) as cur:
        return await cur.fetchone()


async def add(**fields) -> int:
    fields = {k: v for k, v in fields.items() if k in FIELDS}
    fields.setdefault("sort", 1000)
    cols = list(fields) + ["created"]
    cur = await db.conn().execute(f"INSERT INTO products ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                                  (*fields.values(), time.time()))
    await db.conn().commit()
    return cur.lastrowid


async def update(pid: int, **fields) -> None:
    fields = {k: v for k, v in fields.items() if k in FIELDS}
    if fields:
        await db.conn().execute(f"UPDATE products SET {', '.join(f'{k} = ?' for k in fields)} WHERE id = ?",
                                (*fields.values(), pid))
        await db.conn().commit()


async def delete(pid: int) -> None:
    await db.conn().execute("DELETE FROM products WHERE id = ?", (pid,))
    await db.conn().commit()


def invoice_text(p) -> str:
    """Описание внутри самого счёта Telegram (там только простой текст в одну строку)."""
    if p["kind"] == "coins" and p["coins"]:
        from bot.economy import catalog
        return f"{catalog.num(p['coins'])} монет на кошелёк. Монеты игровые: без вывода и обмена"
    return ((p["descr"] or p["title"]) + ". Выдам после оплаты")[:255]


def card_text(p, price: str) -> str:
    """Карточка товара перед оплатой: жирным и по строкам."""
    if p["kind"] == "coins" and p["coins"]:
        from bot.economy import catalog
        what, note = f"{catalog.num(p['coins'])} монет", "Монеты игровые: без вывода и обмена. Возврата нет"
    else:
        what, note = esc(p["descr"] or p["title"]), "Выдам после оплаты. Возврата после выдачи нет"
    return f"🛒 <b>{esc(p['title'])}</b>\n\n<b>Покупка:</b> {what}\n<b>Цена:</b> {price}\n\n<i>{note}</i>"


def price_text(p) -> str:
    parts = ([f"{p['stars']} ⭐"] if p["stars"] else []) + ([f"{p['usd']:g}$"] if p["usd"] else [])
    return " или ".join(parts) or "не продаётся"


async def deliver(bot: Bot, user_id: int, name: str, p, via: str) -> str:
    """Оплачено: монеты начисляем, остальное владельцу выдать вручную. Возвращает текст покупателю."""
    if p["kind"] == "coins" and p["coins"]:
        from bot.economy import hooks
        return await hooks.paid_coins(bot, user_id, name, int(p["coins"]))
    await notify.owners(bot, f"📦 <b>Выдай товар:</b> {esc(p['title'])}\nКупил: {esc(name)} "
                             f"(<code>{user_id}</code>), оплата {via}")
    return (f"✅ Оплата за <b>{esc(p['title'])}</b> получена! Выдам в ближайшее время, "
            "если будут вопросы: /support")
