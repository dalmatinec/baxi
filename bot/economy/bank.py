"""🏦 Банк без Telegram: хранение, вклады под проценты, кредит. Экраны и команды: bot/handlers/economy/bank.py,
настройки (проценты, сроки, лимиты): /admin → Деньги → 🏦 Банк (kv bank_cfg).

  Хранение    деньги лежат в банке, /rob их не достаёт. Процентов нет, снять можно когда угодно.
  Вклады      ⚡ Мини: +3% каждые 6 ч, забирать самому (пропустил: не копится), снять можно когда угодно.
              🏛 Сутки: +15% за 24 ч, деньги заморожены. 💎 Макси: +45% за 3 дня, заморожены.
              Снял раньше срока: вклад возвращается без процентов. По одному вкладу каждого вида.
              Лимит всех вкладов: уровень × 500 тыс. (у владельца бота без предела).
  Кредит      до уровень × 100 тыс. (не больше 1 млн), на 3 дня, вернуть +20%. Просрочил: половина заработка
              уходит в долг, ставки, кости, переводы и /rob закрыты, долг виден в профиле.
Деньги из банка и обратно ходят мимо «заработано», проценты считаются заработком."""

import json
import time

from bot import config
from bot.db import conn
from bot.economy import catalog, store

SCHEMA = """
CREATE TABLE IF NOT EXISTS eco_bank (
    user_id     INTEGER PRIMARY KEY,
    stored      INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS eco_deposits (
    user_id     INTEGER NOT NULL,
    kind        TEXT    NOT NULL,               -- fast / safe / gold
    amount      INTEGER NOT NULL,
    start       REAL    NOT NULL,
    last_claim  REAL    NOT NULL DEFAULT 0,      -- быстрый: когда последний раз забрал проценты
    notified    INTEGER NOT NULL DEFAULT 0,      -- написали в личку, что вклад созрел
    PRIMARY KEY (user_id, kind)
);
CREATE TABLE IF NOT EXISTS eco_loans (
    user_id     INTEGER PRIMARY KEY,
    taken       INTEGER NOT NULL,                -- сколько взял
    debt        INTEGER NOT NULL,                -- сколько осталось вернуть
    since       REAL    NOT NULL,
    due         REAL    NOT NULL,
    reminded    INTEGER NOT NULL DEFAULT 0,      -- 1: напомнили за 12 ч, 2: написали о просрочке
    chat_id     INTEGER NOT NULL DEFAULT 0
);
"""

DEFAULTS = {"fast_pct": 3, "fast_h": 6, "safe_pct": 15, "safe_h": 24, "gold_pct": 45, "gold_h": 72,
            "dep_min": 10000, "dep_per_level": 500000, "loan_per_level": 100000, "loan_max": 1000000,
            "loan_pct": 20, "loan_days": 3}
CFG: dict = dict(DEFAULTS)
KINDS = {"fast": ("⚡", "Мини"), "safe": ("🏛", "Сутки"), "gold": ("💎", "Макси")}
KIND_WORDS = {"мини": "fast", "сутки": "safe", "макси": "gold",   # старые длинные названия тоже понимаем
              "быстрый": "fast", "надёжный": "safe", "надежный": "safe", "золотой": "gold"}


async def init() -> None:
    await conn().executescript(SCHEMA)
    await conn().commit()
    await load_cfg()


async def load_cfg() -> None:
    from bot import db
    try:
        own = json.loads(await db.kv_get("bank_cfg") or "{}")
    except ValueError:
        own = {}
    CFG.clear()
    CFG.update(DEFAULTS)
    CFG.update({k: v for k, v in own.items() if k in DEFAULTS})


async def save_cfg(**changes) -> None:
    from bot import db
    CFG.update({k: v for k, v in changes.items() if k in DEFAULTS})
    await db.kv_set("bank_cfg", json.dumps({k: CFG[k] for k in DEFAULTS if CFG[k] != DEFAULTS[k]}))


def kind_pct(kind: str) -> int:
    return int(CFG[f"{kind}_pct"])


def kind_hours(kind: str) -> int:
    return int(CFG[f"{kind}_h"])


def is_owner(user_id: int) -> bool:
    return user_id in config.OWNER_IDS


async def _move(user_id: int, delta: int) -> None:
    """Деньги между кошельком и банком: без «заработано» (это не доход)."""
    await store.wallet(user_id)
    await conn().execute("UPDATE eco_users SET coins = MAX(0, coins + ?) WHERE user_id = ?", (delta, user_id))
    await conn().commit()


# ---------- хранение ----------

async def stored(user_id: int) -> int:
    async with conn().execute("SELECT stored FROM eco_bank WHERE user_id = ?", (user_id,)) as cur:
        row = await cur.fetchone()
    return row[0] if row else 0


async def _set_stored(user_id: int, value: int) -> None:
    await conn().execute("INSERT INTO eco_bank (user_id, stored) VALUES (?, ?) "
                         "ON CONFLICT(user_id) DO UPDATE SET stored = excluded.stored", (user_id, max(0, value)))
    await conn().commit()


async def put(user_id: int, amount: int | None) -> str | int:
    """В хранение. amount=None: всё с кошелька. Возвращает, сколько положили, или причину."""
    w = await store.wallet(user_id)
    amount = w["coins"] if amount is None else amount
    if amount <= 0:
        return "👛 На руках пусто"
    if not await store.spend(user_id, amount):
        return f"💸 На руках только {catalog.money(w['coins'])}"
    await _set_stored(user_id, await stored(user_id) + amount)
    return amount


async def take(user_id: int, amount: int | None) -> str | int:
    have = await stored(user_id)
    amount = have if amount is None else amount
    if have <= 0:
        return "🔒 В хранении пусто"
    if amount <= 0 or amount > have:
        return f"🔒 В хранении только {catalog.money(have)}"
    await _set_stored(user_id, have - amount)
    await _move(user_id, amount)
    return amount


# ---------- вклады ----------

async def deposits(user_id: int) -> dict:
    async with conn().execute("SELECT * FROM eco_deposits WHERE user_id = ?", (user_id,)) as cur:
        return {r["kind"]: r for r in await cur.fetchall()}


async def dep_limit(user_id: int) -> int | None:
    """Сколько всего можно держать во вкладах. None: без предела (владелец бота)."""
    if is_owner(user_id):
        return None
    return (await store.wallet(user_id))["level"] * int(CFG["dep_per_level"])


def dep_state(row, now: float | None = None) -> dict:
    """{'ready': можно забрать, 'profit': сколько процентов, 'left': секунд до готовности, 'locked': заморожен}."""
    now = now or time.time()
    kind, amount = row["kind"], row["amount"]
    hours = kind_hours(kind) * 3600
    profit = amount * kind_pct(kind) // 100
    if kind == "fast":
        left = max(0.0, (row["last_claim"] or row["start"]) + hours - now)
        return {"ready": left == 0, "profit": profit, "left": left, "locked": False}
    left = max(0.0, row["start"] + hours - now)
    return {"ready": left == 0, "profit": profit, "left": left, "locked": left > 0}


async def open_dep(user_id: int, kind: str, amount: int) -> str:
    """'' если открыли, иначе причина."""
    if kind not in KINDS:
        return "Такого вклада нет"
    emoji, title = KINDS[kind]
    mine = await deposits(user_id)
    if kind in mine:
        return f"{emoji} Вклад {title} уже открыт. Сначала забери его"
    if amount < int(CFG["dep_min"]):
        return f"Вклад от {catalog.money(int(CFG['dep_min']))}"
    limit = await dep_limit(user_id)
    used = sum(r["amount"] for r in mine.values())
    if limit is not None and used + amount > limit:
        free = max(0, limit - used)
        return (f"📊 Лимит вкладов: {catalog.money(limit)}\nСвободно: {catalog.money(free)}\n"
                "Лимит растёт с уровнем")
    w = await store.wallet(user_id)
    if not await store.spend(user_id, amount):
        return f"💸 На руках только {catalog.money(w['coins'])}"
    now = time.time()
    await conn().execute("INSERT INTO eco_deposits (user_id, kind, amount, start, last_claim) VALUES (?, ?, ?, ?, ?)",
                         (user_id, kind, amount, now, now))
    await conn().commit()
    return ""


async def collect(user_id: int) -> tuple[int, int]:
    """💸 Забрать: проценты быстрого (если готовы) и созревшие вклады целиком. (вклады назад, проценты)."""
    back = profit = 0
    now = time.time()
    for kind, row in (await deposits(user_id)).items():
        st = dep_state(row, now)
        if not st["ready"]:
            continue
        profit += st["profit"]
        if kind == "fast":
            await conn().execute("UPDATE eco_deposits SET last_claim = ? WHERE user_id = ? AND kind = ?",
                                 (now, user_id, kind))
        else:
            back += row["amount"]
            await conn().execute("DELETE FROM eco_deposits WHERE user_id = ? AND kind = ?", (user_id, kind))
    await conn().commit()
    if back:
        await _move(user_id, back)
    if profit:
        await store.add_coins(user_id, profit)
    return back, profit


async def close_dep(user_id: int, kind: str) -> tuple[int, int] | str:
    """Закрыть вклад. Созрел или быстрый с готовыми процентами: с процентами. Раньше срока: без процентов."""
    row = (await deposits(user_id)).get(kind)
    if not row:
        return "Такого вклада нет"
    st = dep_state(row)
    profit = st["profit"] if st["ready"] else 0
    await conn().execute("DELETE FROM eco_deposits WHERE user_id = ? AND kind = ?", (user_id, kind))
    await conn().commit()
    await _move(user_id, row["amount"])
    if profit:
        await store.add_coins(user_id, profit)
    return row["amount"], profit


# ---------- кредит ----------

async def loan(user_id: int):
    async with conn().execute("SELECT * FROM eco_loans WHERE user_id = ?", (user_id,)) as cur:
        return await cur.fetchone()


async def loan_limit(user_id: int) -> int | None:
    if is_owner(user_id):
        return None
    lvl = (await store.wallet(user_id))["level"]
    return min(lvl * int(CFG["loan_per_level"]), int(CFG["loan_max"]))


def to_pay(amount: int) -> int:
    return amount + amount * int(CFG["loan_pct"]) // 100


async def take_loan(user_id: int, amount: int, chat_id: int = 0) -> str:
    if await loan(user_id):
        return "💳 Кредит уже есть. Сначала верни его"
    if amount < 1000:
        return f"Кредит от {catalog.money(1000)}"
    limit = await loan_limit(user_id)
    if limit is not None and amount > limit:
        return f"💳 Можно взять до {catalog.money(limit)}\nЛимит растёт с уровнем"
    now = time.time()
    await conn().execute("INSERT INTO eco_loans (user_id, taken, debt, since, due, chat_id) VALUES (?, ?, ?, ?, ?, ?)",
                         (user_id, amount, to_pay(amount), now, now + int(CFG["loan_days"]) * 86400, chat_id))
    await conn().commit()
    await _move(user_id, amount)
    return ""


async def repay(user_id: int, amount: int | None) -> str | tuple[int, int]:
    """Вернуть кредит: всё (None) или часть. (сколько внесли, сколько осталось) или причина."""
    ln = await loan(user_id)
    if not ln:
        return "💳 Кредита нет"
    w = await store.wallet(user_id)
    amount = min(ln["debt"] if amount is None else amount, ln["debt"])
    if amount <= 0:
        return "Напиши сумму"
    if w["coins"] < amount:
        return f"💸 На руках только {catalog.money(w['coins'])}, нужно {catalog.money(amount)}"
    if not await store.spend(user_id, amount):
        return "💸 Не хватает"
    left = ln["debt"] - amount
    if left <= 0:
        await conn().execute("DELETE FROM eco_loans WHERE user_id = ?", (user_id,))
    else:
        await conn().execute("UPDATE eco_loans SET debt = ? WHERE user_id = ?", (left, user_id))
    await conn().commit()
    return amount, max(0, left)


async def overdue(user_id: int) -> bool:
    ln = await loan(user_id)
    return bool(ln and time.time() > ln["due"])


BLOCKED = "⛔ Кредит просрочен: ставки, кости, переводы и /rob закрыты. Погасить: кредит"


async def garnish(user_id: int, got: int) -> int:
    """Просроченный кредит: половина заработка уходит в долг. Возвращает, сколько списали."""
    if got <= 0:
        return 0
    ln = await loan(user_id)
    if not ln or time.time() <= ln["due"]:
        return 0
    part = min(got // 2, ln["debt"])
    if part <= 0 or not await store.spend(user_id, part):
        return 0
    left = ln["debt"] - part
    if left <= 0:
        await conn().execute("DELETE FROM eco_loans WHERE user_id = ?", (user_id,))
    else:
        await conn().execute("UPDATE eco_loans SET debt = ? WHERE user_id = ?", (left, user_id))
    await conn().commit()
    return part


# ---------- топ и итоги ----------

async def total(user_id: int) -> int:
    """Всё, что в банке: хранение и вклады."""
    deps = await deposits(user_id)
    return await stored(user_id) + sum(r["amount"] for r in deps.values())


async def top(chat_id: int | None, limit: int = 10) -> list:
    """Самые богатые в банке (хранение + вклады): в чате (кто в нём писал) или везде."""
    where = "WHERE b.user_id IN (SELECT user_id FROM users WHERE chat_id = ?)" if chat_id else ""
    args = (chat_id,) if chat_id else ()
    async with conn().execute(
            f"SELECT b.user_id, COALESCE(u.name, '') AS name, b.total FROM ("
            f"  SELECT user_id, SUM(v) AS total FROM ("
            f"    SELECT user_id, stored AS v FROM eco_bank UNION ALL SELECT user_id, amount AS v FROM eco_deposits"
            f"  ) GROUP BY user_id) b LEFT JOIN eco_users u ON u.user_id = b.user_id {where} "
            f"ORDER BY b.total DESC LIMIT ?", (*args, limit)) as cur:
        return [r for r in await cur.fetchall() if r["total"] > 0]


async def due_notices() -> list[tuple[int, str]]:
    """Раз в минуту: что написать людям в личку. [(человек, текст)]. Каждое сообщение один раз."""
    out = []
    now = time.time()
    async with conn().execute("SELECT * FROM eco_deposits WHERE notified = 0 AND kind != 'fast'") as cur:
        rows = list(await cur.fetchall())
    for r in rows:
        if dep_state(r, now)["ready"]:
            emoji, title = KINDS[r["kind"]]
            out.append((r["user_id"], f"{emoji} <b>{title} созрел</b>\n💵 {catalog.money(r['amount'])} "
                                      f"+{catalog.money(dep_state(r, now)['profit'])}\n\nЗабрать: забрать или /bank"))
            await conn().execute("UPDATE eco_deposits SET notified = 1 WHERE user_id = ? AND kind = ?",
                                 (r["user_id"], r["kind"]))
    async with conn().execute("SELECT * FROM eco_loans WHERE reminded < 2") as cur:
        loans = list(await cur.fetchall())
    for ln in loans:
        if ln["reminded"] == 0 and 0 < ln["due"] - now <= 12 * 3600:
            out.append((ln["user_id"], f"💳 <b>Кредит:</b> меньше 12 ч\n💸 Вернуть: "
                                       f"{catalog.money(ln['debt'])}\n\nПогасить: кредит"))
            await conn().execute("UPDATE eco_loans SET reminded = 1 WHERE user_id = ?", (ln["user_id"],))
        elif now > ln["due"]:
            out.append((ln["user_id"], f"⛔ <b>Кредит просрочен</b>\n💸 Долг: {catalog.money(ln['debt'])}\n\n"
                                       "Половина заработка уходит в долг, ставки, кости, переводы и /rob закрыты\n"
                                       "Погасить: кредит"))
            await conn().execute("UPDATE eco_loans SET reminded = 2 WHERE user_id = ?", (ln["user_id"],))
    await conn().commit()
    return out
