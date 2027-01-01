"""🎁 Итоги года: мини-апп со слайдами про человека в чате (satpaev.ceo/itogi), титул и ИИ-портрет.

Цифры берутся из базы при каждом открытии, поэтому до 31 декабря они каждый день свежие, с 1 января застывают
(считаем только 2026 год). Титул, фраза и портрет создаются один раз на человека в чате и хранятся в itogi_cards.
Портрет только активным (от PORTRAIT_MIN сообщений), не больше PORTRAIT_DAY в сутки на все чаты, и в общем
месячном потолке OpenRouter (как рисование).

Чего нет в daily_stats, копим в itogi_counts с момента обновления: часы, стикеры и голосовые, разговоры с Бакси,
победы в играх, кому человек отвечал (для лучшего друга)."""

import asyncio
import json
import logging
import re
import time
from collections import Counter
from datetime import date, datetime, timedelta

from aiogram.types import Message

from bot import config, db

log = logging.getLogger(__name__)

YEAR = 2026
START, END = f"{YEAR}-01-01", f"{YEAR + 1}-01-01"
PORTRAIT_MIN = 100      # с какого числа сообщений рисуем портрет
PORTRAIT_DAY = 100      # не больше портретов в сутки на все чаты
DIR = config.DATA_DIR / "itogi"
MONTHS = ["январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь", "октябрь",
          "ноябрь", "декабрь"]
MONTHS_GEN = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября",
              "ноября", "декабря"]
WEEKDAYS = ["понедельник", "вторник", "среду", "четверг", "пятницу", "субботу", "воскресенье"]
MEDIA = {"sticker": "sticker", "voice": "voice", "video_note": "video", "photo": "photo", "animation": "gif"}
_locks: dict[tuple[int, int], asyncio.Lock] = {}


def year_open(now: datetime | None = None) -> bool:
    """Итоги 2026 показываются только в 2026 году: с 1 января кнопки и команды молчат, мини-апп ведёт на сайт."""
    return (now or datetime.now(config.TZ)).year == YEAR


def _keys(keys: list[str], now: datetime | None = None) -> list[str]:
    """Счётчики копятся всегда. Ключи 2026 без приставки (их читают итоги 2026), следующие годы с приставкой
    года: 2027:h5, 2027:re:123. Итоги следующего года читают свои ключи, старые не смешиваются."""
    y = (now or datetime.now(config.TZ)).year
    return keys if y == YEAR else [f"{y}:{k}" for k in keys]


def day_text(day: str) -> str:
    d = date.fromisoformat(day)
    return f"{d.day} {MONTHS_GEN[d.month - 1]}"


# ---------- сбор с сегодняшнего дня ----------

async def track(message: Message, user_id: int, reply_user_id: int, bot_id: int) -> None:
    """Из GroupTracker на каждое сообщение человека: час, тип сообщения, кому ответил."""
    keys = [f"h{datetime.now(config.TZ).hour}"]
    media = MEDIA.get(message.content_type)
    if media:
        keys.append(media)
    if reply_user_id and reply_user_id not in (user_id, bot_id):
        keys.append(f"re:{reply_user_id}")
    await db.itogi_inc(message.chat.id, user_id, *_keys(keys))


async def inc(chat_id: int, user_id: int, key: str) -> None:
    """Разговор с Бакси (baksi) или победа в игре (win). Ошибки не мешают основному делу."""
    try:
        await db.itogi_inc(chat_id, user_id, *_keys([key]))
    except Exception:
        log.exception("Итоги: счётчик %s", key)


# ---------- подсчёт ----------

def longest_streak(days: list[str]) -> int:
    best = cur = 0
    prev = None
    for d in sorted(set(days)):
        x = date.fromisoformat(d)
        cur = cur + 1 if prev and x - prev == timedelta(days=1) else 1
        best, prev = max(best, cur), x
    return best


def daypart(hours: dict) -> tuple[str, int]:
    """(кто ты по времени, любимый час) по счётчикам h0..h23."""
    if not hours or sum(hours.values()) < 20:
        return "", -1
    peak = max(hours, key=hours.get)
    parts = {"сова": range(0, 5), "жаворонок": range(5, 11), "дневной": range(11, 18), "вечерний": range(18, 24)}
    sums = {name: sum(hours.get(h, 0) for h in rng) for name, rng in parts.items()}
    return max(sums, key=sums.get), peak


async def _name(chat_id: int, user_id: int) -> str:
    row = await db.get_user(chat_id, user_id)
    return (row["name"] if row else "") or "кто-то"


async def stats(chat_id: int, user_id: int) -> dict | None:
    """Все цифры человека в чате за год. None, если он в этом году тут не писал."""
    rows = await db.fetch_all("SELECT day, user_id, msgs, mat, laughs FROM daily_stats "
                              "WHERE chat_id = ? AND day >= ? AND day < ?", (chat_id, START, END))
    mine = [r for r in rows if r["user_id"] == user_id]
    msgs = sum(r["msgs"] for r in mine)
    if not msgs:
        return None
    chat = await db.get_chat(chat_id)
    since = min(r["day"] for r in rows)
    today = min(db.today(), f"{YEAR}-12-31")
    per_user = Counter()
    for r in rows:
        per_user[r["user_id"]] += r["msgs"]
    ranking = sorted(per_user.values(), reverse=True)
    place = ranking.index(msgs) + 1
    beaten = sum(1 for v in per_user.values() if v < msgs)
    pct = round(100 * beaten / max(1, len(per_user) - 1)) if len(per_user) > 1 else 100
    best = max(mine, key=lambda r: r["msgs"])
    days = [r["day"] for r in mine]
    total_days = (date.fromisoformat(today) - date.fromisoformat(since)).days + 1
    month_msgs = Counter()
    week = Counter()
    for r in mine:
        d = date.fromisoformat(r["day"])
        month_msgs[d.month] += r["msgs"]
        week[d.weekday()] += r["msgs"]
    first_month = date.fromisoformat(since).month
    last_month = date.fromisoformat(today).month
    months = [{"m": MONTHS[m - 1][:3], "n": month_msgs.get(m, 0)} for m in range(first_month, last_month + 1)]
    fav_month = max(month_msgs, key=month_msgs.get)
    mat = sum(r["mat"] for r in mine)
    laughs = sum(r["laughs"] for r in mine)
    laugh_rank = Counter()
    for r in rows:
        laugh_rank[r["user_id"]] += r["laughs"]
    top_msg = await db.fetch_all(
        "SELECT text, total FROM msg_reacts WHERE chat_id = ? AND user_id = ? AND ts >= ? AND ts < ? AND text != '' "
        "ORDER BY total DESC LIMIT 1",
        (chat_id, user_id, datetime(YEAR, 1, 1, tzinfo=config.TZ).timestamp(),
         datetime(YEAR + 1, 1, 1, tzinfo=config.TZ).timestamp()))

    from bot.economy import store
    wallet = await store.wallet(user_id)
    rank = await store.chat_rank(chat_id, user_id, "")
    eco_rows = await db.fetch_all("SELECT user_id, earned FROM eco_users WHERE user_id IN "
                                  f"({','.join('?' * len(per_user))})", tuple(per_user))
    richer = sum(1 for r in eco_rows if r["earned"] > (wallet["earned"] or 0))
    married = await store.marriage_main(user_id, chat_id)   # брак один на все чаты
    spouse = ""
    married_days = 0
    if married:
        spouse = await _name(chat_id, married["spouse"])
        married_days = max(1, int((time.time() - married["since"]) // 86400))

    couples = await db.fetch_all("SELECT user1, user2 FROM couples WHERE chat_id = ? AND day >= ? AND day < ? "
                                 "AND (user1 = ? OR user2 = ?)", (chat_id, START, END, user_id, user_id))
    partner = Counter(c["user2"] if c["user1"] == user_id else c["user1"] for c in couples)
    pair_with = await _name(chat_id, partner.most_common(1)[0][0]) if partner else ""
    rep = await db.fetch_all("SELECT points FROM rep_points WHERE chat_id = ? AND user_id = ?", (chat_id, user_id))

    counts = await db.itogi_counts(chat_id, user_id)
    hours = {int(k[1:]): v for k, v in counts.items() if re.fullmatch(r"h\d{1,2}", k)}
    part, peak = daypart(hours)
    friends = Counter({int(k[3:]): v for k, v in counts.items() if k.startswith("re:")})
    back = await db.fetch_all("SELECT user_id, n FROM itogi_counts WHERE chat_id = ? AND key = ?",
                              (chat_id, f"re:{user_id}"))
    for r in back:
        friends[r["user_id"]] += r["n"]
    friend, friend_n = (await _name(chat_id, friends.most_common(1)[0][0]), friends.most_common(1)[0][1]) \
        if friends else ("", 0)

    return {
        "chat": (chat["title"] if chat else "") or "чат", "since": day_text(since), "year": YEAR,
        "msgs": msgs, "pct": pct, "place": place, "people": len(per_user),
        "best_day": day_text(best["day"]), "best_day_n": best["msgs"],
        "days": len(days), "total_days": total_days, "first_day": day_text(min(days)),
        "streak": longest_streak(days), "weekday": WEEKDAYS[max(week, key=week.get)],
        "months": months, "fav_month": MONTHS[fav_month - 1],
        "laughs": laughs, "laugh_place": sorted(laugh_rank.values(), reverse=True).index(laughs) + 1,
        "top_msg": (top_msg[0]["text"][:160] if top_msg else ""), "top_msg_n": (top_msg[0]["total"] if top_msg else 0),
        "clean": round(100 * (msgs - mat) / msgs),
        "earned": wallet["earned"] or 0, "richer": richer, "level": rank["level"] if rank else 1,
        "bonus_streak": wallet["streak"] or 0,
        "spouse": spouse, "married_days": married_days, "kids": 0, "house": "",
        "animals": [],   # дома, дети и животные убраны 27.12.2026
        "pairs": sum(partner.values()), "pair_with": pair_with, "rep": rep[0]["points"] if rep else 0,
        "daypart": part, "peak_hour": peak,
        "stickers": counts.get("sticker", 0), "voices": counts.get("voice", 0), "photos": counts.get("photo", 0),
        "videos": counts.get("video", 0), "gifs": counts.get("gif", 0),
        "baksi": counts.get("baksi", 0), "wins": counts.get("win", 0),
        "friend": friend, "friend_n": friend_n,
        "tracked_since": day_text(await tracked_since()),
    }


async def tracked_since() -> str:
    """С какого дня копим часы, медиа и игры (день обновления)."""
    day = await db.kv_get("itogi_since")
    if not day:
        day = db.today()
        await db.kv_set("itogi_since", day)
    return day


# ---------- титул и портрет ----------

STYLE = ("cute 3D cartoon character, Pixar-like animated movie style, cozy New Year scene, snow, fairy lights, "
         "Christmas tree, warm festive light, square composition, no text, no letters, no real people")


def clean_text(text: str, limit: int) -> str:
    text = (text or "").replace("—", ",").replace("–", "-").replace("«", "").replace("»", "")
    return re.sub(r"\s+", " ", text).strip(" ,")[:limit]


async def make_title(name: str, s: dict) -> dict:
    """Титул года, фраза и сцена для портрета от нейросети. Не ответила: простой титул по цифрам."""
    from bot import ai
    facts = {k: s[k] for k in ("msgs", "pct", "place", "people", "laughs", "clean", "earned", "spouse", "kids",
                                "house", "pairs", "rep", "daypart", "stickers", "voices", "baksi", "wins", "streak")}
    system = ("Ты Бакси, весёлый бот группового чата. По цифрам человека за год придумай ему новогодний титул "
              "года (2-3 слова, по-русски, добрый и смешной, без мата и обид), фразу про него (одно предложение до "
              "120 символов, тепло и с юмором, без длинных тире и кавычек) и сцену для новогоднего портрета: "
              "персонаж-талисман (животное) по характеру титула и его занятие, по-английски, 1-2 предложения, "
              "без людей и без текста на картинке. Ответь JSON: {\"title\": ..., \"phrase\": ..., \"scene\": ...}")
    data = None
    try:
        data = await ai.chat_json_as("itogi", [{"role": "system", "content": system},
                                               {"role": "user", "content": f"Имя: {name}\nЦифры: {json.dumps(facts, ensure_ascii=False)}"}])
    except Exception:
        log.exception("Итоги: титул")
    if not data or not data.get("title"):
        title = ("Душа чата" if s["place"] <= 3 else "Главный юморист" if s["laugh_place"] <= 3 else
                 "Звезда чата")
        data = {"title": title, "phrase": "Без тебя этот год в чате был бы скучнее.",
                "scene": "a cheerful fox in a Santa hat holding a microphone next to a decorated Christmas tree"}
    return {"title": clean_text(data.get("title", ""), 40), "phrase": clean_text(data.get("phrase", ""), 160),
            "scene": clean_text(data.get("scene", ""), 400)}


async def card(chat_id: int, user_id: int, name: str, s: dict) -> dict:
    """Титул, фраза и портрет: из базы или создаём. Портрет рисуется в фоне, пока его нет, portrait='wait'."""
    lock = _locks.setdefault((chat_id, user_id), asyncio.Lock())
    async with lock:
        row = await db.itogi_card(chat_id, user_id)
        if not row or not row["title"]:
            got = await make_title(name, s)
            await db.itogi_save_card(chat_id, user_id, **got)
            row = await db.itogi_card(chat_id, user_id)
    portrait = row["portrait"]
    if not portrait and s["msgs"] >= PORTRAIT_MIN:
        if await _can_draw():
            await db.itogi_save_card(chat_id, user_id, portrait="wait")
            asyncio.create_task(_draw(chat_id, user_id, row["scene"]))
            portrait = "wait"
    return {"title": row["title"], "phrase": row["phrase"], "portrait": portrait}


async def _can_draw() -> bool:
    from bot.services import draw, openrouter as orr
    if not await draw.globally_on() or not await orr.under_cap():
        return False
    used = json.loads(await db.kv_get("itogi_draw:" + db.today()) or "0")
    return used < PORTRAIT_DAY


async def _draw(chat_id: int, user_id: int, scene: str) -> None:
    from bot.services import draw, openrouter as orr
    name = "-"
    try:
        key = "itogi_draw:" + db.today()
        await db.kv_set(key, json.dumps(json.loads(await db.kv_get(key) or "0") + 1))
        img, cost = await draw.render(f"{scene}. {STYLE}")
        if img:
            await orr.count("draw", chat_id, cost)
            DIR.mkdir(parents=True, exist_ok=True)
            name = f"{abs(chat_id)}_{user_id}.jpg"
            (DIR / name).write_bytes(img)
        else:
            log.warning("Итоги: портрет не нарисовался: %s", orr.LAST_ERROR)
    except Exception:
        log.exception("Итоги: портрет")
    await db.itogi_save_card(chat_id, user_id, portrait=name)
