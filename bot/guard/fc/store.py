"""Счётчики ФК. По 10-минуткам храним 8 дней (хватает на час, день и неделю), за всё время отдельный итог."""

import time

from bot import db

BUCKET = 600
KEEP_DAYS = 8
SCHEMA = """
CREATE TABLE IF NOT EXISTS fc_buckets (
    chat_id     INTEGER NOT NULL,
    user_id     INTEGER NOT NULL,
    bucket      INTEGER NOT NULL,                 -- время // 600
    n           INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (chat_id, user_id, bucket)
);
CREATE TABLE IF NOT EXISTS fc_total (
    chat_id     INTEGER NOT NULL,
    user_id     INTEGER NOT NULL,
    n           INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (chat_id, user_id)
);
CREATE INDEX IF NOT EXISTS fc_buckets_time ON fc_buckets (chat_id, bucket);   -- топ за час, день, неделю
CREATE INDEX IF NOT EXISTS fc_buckets_old ON fc_buckets (bucket);             -- чистка старых
CREATE INDEX IF NOT EXISTS fc_total_top ON fc_total (chat_id, n DESC);        -- топ за всё время
"""
_pruned = 0.0


async def init() -> None:
    await db.conn().executescript(SCHEMA)
    await db.conn().commit()


async def add(chat_id: int, user_id: int) -> None:
    global _pruned
    now = time.time()
    b = int(now // BUCKET)
    await db.conn().execute("INSERT INTO fc_buckets (chat_id, user_id, bucket, n) VALUES (?, ?, ?, 1) "
                            "ON CONFLICT(chat_id, user_id, bucket) DO UPDATE SET n = n + 1", (chat_id, user_id, b))
    await db.conn().execute("INSERT INTO fc_total (chat_id, user_id, n) VALUES (?, ?, 1) "
                            "ON CONFLICT(chat_id, user_id) DO UPDATE SET n = n + 1", (chat_id, user_id))
    if now - _pruned > 3600:
        _pruned = now
        await db.conn().execute("DELETE FROM fc_buckets WHERE bucket < ?", (int((now - KEEP_DAYS * 86400) // BUCKET),))
        await db.conn().execute("PRAGMA optimize")   # раз в час: SQLite обновляет статистику индексов
    await db.conn().commit()


async def top(chat_id: int, seconds: int, limit: int = 10) -> tuple[int, list]:
    """(всего сообщений за период, [(user_id, n), ...] по убыванию). seconds = 0: за всё время."""
    if seconds:
        since = int((time.time() - seconds) // BUCKET) + 1
        where, args = "FROM fc_buckets WHERE chat_id = ? AND bucket >= ?", (chat_id, since)
        async with db.conn().execute(f"SELECT user_id, SUM(n) AS n {where} GROUP BY user_id ORDER BY n DESC LIMIT ?",
                                     (*args, limit)) as cur:
            rows = await cur.fetchall()
        async with db.conn().execute(f"SELECT COALESCE(SUM(n), 0) {where}", args) as cur:
            total = (await cur.fetchone())[0]
    else:
        async with db.conn().execute("SELECT user_id, n FROM fc_total WHERE chat_id = ? ORDER BY n DESC LIMIT ?",
                                     (chat_id, limit)) as cur:
            rows = await cur.fetchall()
        async with db.conn().execute("SELECT COALESCE(SUM(n), 0) FROM fc_total WHERE chat_id = ?", (chat_id,)) as cur:
            total = (await cur.fetchone())[0]
    return total, [(r[0], r[1]) for r in rows]


async def user_stat(chat_id: int, user_id: int, seconds: int) -> tuple[int, int]:
    """(сообщений человека за период, место в чате). Место 0: сообщений нет."""
    if seconds:
        since = int((time.time() - seconds) // BUCKET) + 1
        per_user = ("SELECT user_id, SUM(n) AS n FROM fc_buckets WHERE chat_id = ? AND bucket >= ? GROUP BY user_id",
                    (chat_id, since))
    else:
        per_user = ("SELECT user_id, n FROM fc_total WHERE chat_id = ?", (chat_id,))
    async with db.conn().execute(f"SELECT n FROM ({per_user[0]}) WHERE user_id = ?", (*per_user[1], user_id)) as cur:
        row = await cur.fetchone()
    mine = row[0] if row else 0
    if not mine:
        return 0, 0
    async with db.conn().execute(f"SELECT COUNT(*) FROM ({per_user[0]}) WHERE n > ?", (*per_user[1], mine)) as cur:
        higher = (await cur.fetchone())[0]
    return mine, higher + 1


async def user_chats(user_id: int, limit: int = 15) -> list[tuple[int, int]]:
    """[(chat_id, сообщений за всё время)] по всем чатам с Бакси, по убыванию."""
    async with db.conn().execute("SELECT chat_id, n FROM fc_total WHERE user_id = ? ORDER BY n DESC LIMIT ?",
                                 (user_id, limit)) as cur:
        return [(r[0], r[1]) for r in await cur.fetchall()]
