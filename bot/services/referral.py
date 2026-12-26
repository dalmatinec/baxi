"""🎁 Рефералы: заработок за приглашения.

У каждого ссылка t.me/<бот>?start=r<id>. Кто пришёл по ней (первая ссылка навсегда), тот приглашённый.
Приглашённый платит полную цену, пригласивший получает 30% от оплаты аренды и своего бота на баланс (в $).
Вывод: от 10$, человек пишет кошелёк USDT, заявка приходит владельцу бота, он платит и жмёт «Выплачено».
Экран: личка → 👤 Мой профиль → 🎁 Пригласить и заработать."""

import logging
import time

from aiogram import Bot

from bot import config, db
from bot.textutil import esc, mention

log = logging.getLogger(__name__)
MIN_OUT = 10
SCHEMA = """
CREATE TABLE IF NOT EXISTS ref_links (
    user_id INTEGER PRIMARY KEY, referrer INTEGER NOT NULL, ts REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS ref_wallet (
    user_id INTEGER PRIMARY KEY, balance REAL NOT NULL DEFAULT 0, earned REAL NOT NULL DEFAULT 0,
    paid REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS ref_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT, referrer INTEGER NOT NULL, user_id INTEGER NOT NULL,
    order_id INTEGER NOT NULL, amount REAL NOT NULL, ts REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS ref_payouts (
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, amount REAL NOT NULL, wallet TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'new', ts REAL NOT NULL
);
"""
_ready = False


async def ensure() -> None:
    global _ready
    if not _ready:
        await db.conn().executescript(SCHEMA)
        await db.conn().commit()
        _ready = True


def link(bot_username: str, user_id: int) -> str:
    return f"https://t.me/{bot_username}?start=r{user_id}"


async def bind(user_id: int, referrer: int) -> bool:
    """Первая ссылка навсегда. Себя пригласить нельзя."""
    await ensure()
    if referrer == user_id or referrer <= 0:
        return False
    cur = await db.conn().execute("INSERT OR IGNORE INTO ref_links (user_id, referrer, ts) VALUES (?, ?, ?)",
                                  (user_id, referrer, time.time()))
    await db.conn().commit()
    return cur.rowcount > 0


async def referrer_of(user_id: int) -> int:
    await ensure()
    rows = await db.fetch_all("SELECT referrer FROM ref_links WHERE user_id = ?", (user_id,))
    return rows[0]["referrer"] if rows else 0


async def wallet(user_id: int) -> dict:
    await ensure()
    rows = await db.fetch_all("SELECT * FROM ref_wallet WHERE user_id = ?", (user_id,))
    invited = await db.fetch_all("SELECT COUNT(*) AS n FROM ref_links WHERE referrer = ?", (user_id,))
    paying = await db.fetch_all("SELECT COUNT(DISTINCT user_id) AS n FROM ref_log WHERE referrer = ?", (user_id,))
    w = rows[0] if rows else None
    return {"balance": round(w["balance"], 2) if w else 0.0, "earned": round(w["earned"], 2) if w else 0.0,
            "paid": round(w["paid"], 2) if w else 0.0, "invited": invited[0]["n"], "paying": paying[0]["n"]}


async def on_paid(bot: Bot, order) -> None:
    """Заказ оплачен: 30% пригласившему. Один раз на заказ."""
    from bot.services.adorders import REF_SHARE
    ref = await referrer_of(order["user_id"])
    if not ref:
        return
    done = await db.fetch_all("SELECT 1 FROM ref_log WHERE order_id = ?", (order["id"],))
    if done:
        return
    amount = round(float(order["price"]) * REF_SHARE, 2)
    if amount <= 0:
        return
    await db.conn().execute("INSERT INTO ref_log (referrer, user_id, order_id, amount, ts) VALUES (?, ?, ?, ?, ?)",
                            (ref, order["user_id"], order["id"], amount, time.time()))
    await db.conn().execute("INSERT INTO ref_wallet (user_id, balance, earned) VALUES (?, ?, ?) ON CONFLICT(user_id) "
                            "DO UPDATE SET balance = balance + excluded.balance, earned = earned + excluded.earned",
                            (ref, amount, amount))
    await db.conn().commit()
    try:
        await bot.send_message(ref, f"🎁 <b>+{amount:g}$</b> на твой реферальный баланс!\nТвой приглашённый оплатил: "
                                    f"{esc(order['title'])}.", parse_mode="HTML")
    except Exception:
        pass


async def request_payout(bot: Bot, user, wallet_text: str) -> tuple[bool, str]:
    w = await wallet(user.id)
    if w["balance"] < MIN_OUT:
        return False, f"Вывести можно от {MIN_OUT}$, у тебя {w['balance']:g}$"
    pending = await db.fetch_all("SELECT 1 FROM ref_payouts WHERE user_id = ? AND status = 'new'", (user.id,))
    if pending:
        return False, "Прошлая заявка ещё в работе, дождись выплаты"
    amount = w["balance"]
    cur = await db.conn().execute("INSERT INTO ref_payouts (user_id, amount, wallet, ts) VALUES (?, ?, ?, ?)",
                                  (user.id, amount, wallet_text[:200], time.time()))
    await db.conn().commit()
    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
        text="✅ Выплачено", callback_data=f"rf:paid:{cur.lastrowid}", style="success")]])
    from bot.textutil import full_name
    name = full_name(user.first_name, user.last_name, user.username)
    for owner in config.OWNER_IDS:
        try:
            await bot.send_message(owner, f"🎁 <b>Заявка на вывод</b>\n{mention(user.id, name)} (<code>{user.id}</code>)\n"
                                          f"Сумма: <b>{amount:g}$</b>\nКошелёк: <code>{esc(wallet_text[:200])}</code>",
                                   parse_mode="HTML", reply_markup=kb)
        except Exception:
            pass
    return True, f"Заявка на {amount:g}$ отправлена. Выплата обычно в течение суток."


async def mark_paid(bot: Bot, payout_id: int) -> str:
    await ensure()
    rows = await db.fetch_all("SELECT * FROM ref_payouts WHERE id = ?", (payout_id,))
    if not rows or rows[0]["status"] != "new":
        return "Уже выплачено"
    p = rows[0]
    await db.conn().execute("UPDATE ref_payouts SET status = 'paid' WHERE id = ?", (payout_id,))
    await db.conn().execute("UPDATE ref_wallet SET balance = MAX(0, balance - ?), paid = paid + ? WHERE user_id = ?",
                            (p["amount"], p["amount"], p["user_id"]))
    await db.conn().commit()
    try:
        await bot.send_message(p["user_id"], f"✅ Выплата <b>{p['amount']:g}$</b> отправлена на твой кошелёк. Спасибо, "
                                             "что зовёшь друзей!", parse_mode="HTML")
    except Exception:
        pass
    return f"Отмечено: {p['amount']:g}$"
