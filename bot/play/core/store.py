"""Хранилище игр: библиотека картинок (владелец добавляет в админке), статистика игроков, настройки игр.

Картинки хранятся в Telegram (file_id), на сервере только строка в базе.
Описание картинки зависит от вида раздела:
  person: возраст (молодой, средний, пожилой), род деятельности, особые приметы
  title:  название (место, предмет, событие)
  lot:    название и серия (для аукциона)
  stage:  стадия 1, 2 или 3 (убежище)"""

import json
import random
import time

from bot import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS play_images (
    id INTEGER PRIMARY KEY AUTOINCREMENT, game TEXT NOT NULL, cat TEXT NOT NULL, file_id TEXT NOT NULL,
    age TEXT NOT NULL DEFAULT '', job TEXT NOT NULL DEFAULT '', marks TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '', series TEXT NOT NULL DEFAULT '', stage INTEGER NOT NULL DEFAULT 0,
    created REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS play_images_cat ON play_images (game, cat);
CREATE TABLE IF NOT EXISTS play_stats (
    user_id INTEGER NOT NULL, game TEXT NOT NULL, played INTEGER NOT NULL DEFAULT 0,
    won INTEGER NOT NULL DEFAULT 0, best INTEGER NOT NULL DEFAULT 0, name TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (user_id, game)
);
"""
AGES = {"young": "молодой", "mid": "средних лет", "old": "пожилой"}
AGES_F = {"young": "молодая", "mid": "средних лет", "old": "пожилая"}
_ready = False


async def ensure() -> None:
    global _ready
    if not _ready:
        await db.conn().executescript(SCHEMA)
        await db.conn().commit()
        _ready = True


# ---------- картинки ----------

async def add_image(game: str, cat: str, file_id: str, **fields) -> int:
    await ensure()
    keys = [k for k in ("age", "job", "marks", "title", "series", "stage") if k in fields]
    cols = ", ".join(["game", "cat", "file_id", "created", *keys])
    marks = ", ".join("?" * (4 + len(keys)))
    cur = await db.conn().execute(f"INSERT INTO play_images ({cols}) VALUES ({marks})",
                                  (game, cat, file_id, time.time(), *[fields[k] for k in keys]))
    await db.conn().commit()
    return cur.lastrowid


async def update_image(image_id: int, **fields) -> None:
    await ensure()
    if not fields:
        return
    sets = ", ".join(f"{k} = ?" for k in fields)
    await db.conn().execute(f"UPDATE play_images SET {sets} WHERE id = ?", (*fields.values(), image_id))
    await db.conn().commit()


async def delete_image(image_id: int) -> None:
    await ensure()
    await db.conn().execute("DELETE FROM play_images WHERE id = ?", (image_id,))
    await db.conn().commit()


async def get_image(image_id: int):
    await ensure()
    rows = await db.fetch_all("SELECT * FROM play_images WHERE id = ?", (image_id,))
    return rows[0] if rows else None


async def images(game: str, cat: str) -> list:
    await ensure()
    return await db.fetch_all("SELECT * FROM play_images WHERE game = ? AND cat = ? ORDER BY id", (game, cat))


async def counts(game: str) -> dict[str, int]:
    await ensure()
    rows = await db.fetch_all("SELECT cat, COUNT(*) AS n FROM play_images WHERE game = ? GROUP BY cat", (game,))
    return {r["cat"]: r["n"] for r in rows}


async def pick(game: str, cat: str, n: int, rnd: random.Random | None = None) -> list:
    """n разных случайных картинок раздела (меньше, если столько нет)."""
    items = list(await images(game, cat))
    (rnd or random).shuffle(items)
    return items[:n]


def age_text(age: str, female: bool = False) -> str:
    """«28» → «28 лет», young → молодой. Пусто, если не указан."""
    age = str(age or "")
    if age.isdigit():
        n = int(age)
        word = "год" if n % 10 == 1 and n % 100 != 11 else "года" if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) \
            else "лет"
        return f"{n} {word}"
    return (AGES_F if female else AGES).get(age, "")


def describe(row, female: bool = False) -> str:
    """Подпись картинки словами: для нейросети и для админки."""
    if row is None:
        return ""
    if row["age"] or row["job"] or row["marks"]:
        age = age_text(row["age"], female)
        parts = [x for x in (age, row["job"]) if x]
        text = ", ".join(parts)
        if row["marks"]:
            text += f"; приметы: {row['marks']}"
        return text
    if row["stage"]:
        return f"стадия {row['stage']}"
    return row["title"] + (f" (серия: {row['series']})" if row["series"] else "")


# ---------- статистика ----------

async def stat(user_id: int, game: str, name: str = "", won: bool = False, score: int = 0) -> None:
    await ensure()
    await db.conn().execute("INSERT OR IGNORE INTO play_stats (user_id, game) VALUES (?, ?)", (user_id, game))
    await db.conn().execute("UPDATE play_stats SET played = played + 1, won = won + ?, best = MAX(best, ?), "
                            "name = CASE WHEN ? != '' THEN ? ELSE name END WHERE user_id = ? AND game = ?",
                            (1 if won else 0, score, name, name, user_id, game))
    await db.conn().commit()


async def stats_of(user_id: int) -> dict[str, dict]:
    await ensure()
    rows = await db.fetch_all("SELECT * FROM play_stats WHERE user_id = ?", (user_id,))
    return {r["game"]: {"played": r["played"], "won": r["won"], "best": r["best"]} for r in rows}


# ---------- настройки игр (kv «play_<игра>») ----------

async def settings(game: str, defaults: dict) -> dict:
    raw = await db.kv_get(f"play_{game}")
    try:
        return {**defaults, **json.loads(raw or "{}")}
    except ValueError:
        return dict(defaults)


async def save_settings(game: str, data: dict) -> None:
    await db.kv_set(f"play_{game}", json.dumps(data, ensure_ascii=False))
