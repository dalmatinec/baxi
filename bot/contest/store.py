"""🎁 Конкурсы: таблицы и запросы. Своя папка, с остальным ботом связана только хуками (см. __init__.py)."""

import json
import time

from bot import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS contests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    prize TEXT NOT NULL,
    ends_at REAL NOT NULL,
    conds TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'open',       -- open | closed | done | cancelled
    channel_msg TEXT NOT NULL DEFAULT '',      -- куда опубликован пост в канале: "chat_id:message_id"
    winner_uid INTEGER NOT NULL DEFAULT 0,
    winner_num INTEGER NOT NULL DEFAULT 0,
    paid INTEGER NOT NULL DEFAULT 0,
    notified INTEGER NOT NULL DEFAULT 0,       -- владельцу уже написали, что приём закончен
    created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS contest_members (
    contest_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    num INTEGER NOT NULL,
    name TEXT NOT NULL DEFAULT '',
    username TEXT NOT NULL DEFAULT '',
    joined REAL NOT NULL,
    PRIMARY KEY (contest_id, user_id)
);
CREATE TABLE IF NOT EXISTS contest_posts (
    contest_id INTEGER NOT NULL,
    chat_id INTEGER NOT NULL,
    message_id INTEGER NOT NULL,
    PRIMARY KEY (contest_id, chat_id)
);
CREATE TABLE IF NOT EXISTS contest_seen (
    contest_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    PRIMARY KEY (contest_id, user_id)
);
"""

CONDS = ("channel", "chat", "bot", "site")   # bot: человек открыл личку бота, выполняется само


NEW_COLUMNS = {"repeat_min": "INTEGER NOT NULL DEFAULT 0",   # 🔁 повтор поста по чатам: раз в столько минут
               "last_post": "REAL NOT NULL DEFAULT 0",
               "note": "TEXT NOT NULL DEFAULT ''"}   # своё сообщение владельца в посте (например: 3 победителя по 20$)


async def init() -> None:
    await db.conn().executescript(SCHEMA)
    async with db.conn().execute("PRAGMA table_info(contests)") as cur:
        have = {r[1] for r in await cur.fetchall()}
    for name, ddl in NEW_COLUMNS.items():
        if name not in have:
            await db.conn().execute(f"ALTER TABLE contests ADD COLUMN {name} {ddl}")
    async with db.conn().execute("PRAGMA table_info(contest_members)") as cur:
        mcols = {r[1] for r in await cur.fetchall()}
    if "nagged" not in mcols:   # когда отправили напоминание «не хватает условий» (0: ещё нет)
        await db.conn().execute("ALTER TABLE contest_members ADD COLUMN nagged REAL NOT NULL DEFAULT 0")
    await db.conn().commit()


async def set_nagged(cid: int, user_id: int) -> None:
    await db.conn().execute("UPDATE contest_members SET nagged = ? WHERE contest_id = ? AND user_id = ?",
                            (time.time(), cid, user_id))
    await db.conn().commit()


async def post_ids(cid: int) -> dict[int, int]:
    async with db.conn().execute("SELECT chat_id, message_id FROM contest_posts WHERE contest_id = ?", (cid,)) as cur:
        return {r[0]: r[1] for r in await cur.fetchall()}


async def save_post(cid: int, chat_id: int, message_id: int) -> None:
    await db.conn().execute("INSERT OR REPLACE INTO contest_posts (contest_id, chat_id, message_id) VALUES (?, ?, ?)",
                            (cid, chat_id, message_id))
    await db.conn().commit()


async def repeat_due() -> list:
    """Идущие конкурсы, где пора повторить пост по чатам (до итогов больше 20 минут)."""
    now = time.time()
    async with db.conn().execute("SELECT * FROM contests WHERE status = 'open' AND repeat_min > 0 "
                                 "AND last_post + repeat_min * 60 <= ? AND ends_at - ? > 1200", (now, now)) as cur:
        return await cur.fetchall()


async def create(prize: str, ends_at: float, conds: list[str], note: str = "") -> int:
    cur = await db.conn().execute("INSERT INTO contests (prize, ends_at, conds, created, note) VALUES (?, ?, ?, ?, ?)",
                                  (prize, ends_at, json.dumps(conds), time.time(), note))
    await db.conn().commit()
    return cur.lastrowid


async def get(cid: int):
    async with db.conn().execute("SELECT * FROM contests WHERE id = ?", (cid,)) as cur:
        return await cur.fetchone()


async def current():
    """Последний не завершённый конкурс (идёт или приём закончен, но победителя ещё нет)."""
    async with db.conn().execute("SELECT * FROM contests WHERE status IN ('open', 'closed') ORDER BY id DESC LIMIT 1") as cur:
        return await cur.fetchone()


async def update(cid: int, **fields) -> None:
    keys = ", ".join(f"{k} = ?" for k in fields)
    await db.conn().execute(f"UPDATE contests SET {keys} WHERE id = ?", (*fields.values(), cid))
    await db.conn().commit()


def conds_of(row) -> list[str]:
    try:
        return [c for c in json.loads(row["conds"] or "[]") if c in CONDS]
    except ValueError:
        return list(CONDS)


async def add_member(cid: int, user_id: int, name: str, username: str) -> tuple[int, bool]:
    """Записать участника. Возвращает (номер, новый ли). Повторно не записывает."""
    async with db.conn().execute("SELECT num FROM contest_members WHERE contest_id = ? AND user_id = ?",
                                 (cid, user_id)) as cur:
        row = await cur.fetchone()
    if row:
        return row[0], False
    async with db.conn().execute("SELECT COALESCE(MAX(num), 0) + 1 FROM contest_members WHERE contest_id = ?",
                                 (cid,)) as cur:
        num = (await cur.fetchone())[0]
    await db.conn().execute("INSERT INTO contest_members (contest_id, user_id, num, name, username, joined) "
                            "VALUES (?, ?, ?, ?, ?, ?)", (cid, user_id, num, name[:64], username[:64], time.time()))
    await db.conn().commit()
    return num, True


async def member(cid: int, user_id: int):
    async with db.conn().execute("SELECT * FROM contest_members WHERE contest_id = ? AND user_id = ?",
                                 (cid, user_id)) as cur:
        return await cur.fetchone()


async def by_num(cid: int, num: int):
    async with db.conn().execute("SELECT * FROM contest_members WHERE contest_id = ? AND num = ?", (cid, num)) as cur:
        return await cur.fetchone()


async def members(cid: int, offset: int = 0, limit: int = 1000) -> list:
    async with db.conn().execute("SELECT * FROM contest_members WHERE contest_id = ? ORDER BY num LIMIT ? OFFSET ?",
                                 (cid, limit, offset)) as cur:
        return await cur.fetchall()


async def count(cid: int) -> int:
    async with db.conn().execute("SELECT COUNT(*) FROM contest_members WHERE contest_id = ?", (cid,)) as cur:
        return (await cur.fetchone())[0]


async def last_join(cid: int) -> float:
    async with db.conn().execute("SELECT MAX(joined) FROM contest_members WHERE contest_id = ?", (cid,)) as cur:
        return (await cur.fetchone())[0] or 0


async def mark_seen(cid: int, user_id: int) -> None:
    await db.conn().execute("INSERT OR IGNORE INTO contest_seen (contest_id, user_id) VALUES (?, ?)", (cid, user_id))
    await db.conn().commit()


async def seen(cid: int, user_id: int) -> bool:
    async with db.conn().execute("SELECT 1 FROM contest_seen WHERE contest_id = ? AND user_id = ?",
                                 (cid, user_id)) as cur:
        return await cur.fetchone() is not None


async def due() -> list:
    """Конкурсы, у которых вышло время, а приём ещё открыт."""
    async with db.conn().execute("SELECT * FROM contests WHERE status = 'open' AND ends_at <= ?", (time.time(),)) as cur:
        return await cur.fetchall()
