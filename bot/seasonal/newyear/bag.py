"""🎁 Мешок Деда Мороза: бот кидает в чат мешок с кнопкой, она открывает страницу на сайте (мини-апп, /bag/),
кто первый открыл, тот забрал приз, остальным «Опоздал». Сервер выдаёт приз строго одному.

Мешки двух видов:
  авто: N раз в день в случайное время с 10 до 23 во всех чатах с монетами, приз монеты из диапазона;
  розыгрыш: владелец задаёт приз (монеты, промокод или текст спонсора, приз со связью), спонсора со ссылкой,
            условие (подписка на канал, уровень в чате) и куда кинуть. Это реклама спонсора."""

import asyncio
import json
import logging
import random
import time
from datetime import datetime, timedelta

from aiogram import Bot
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from bot import config, db
from bot.seasonal.newyear import tree

log = logging.getLogger(__name__)

AUTO = {"auto": 1, "per_day": 2, "coins": [500, 1500]}
PER_DAY, COINS = (0, 1, 2, 3), ([300, 800], [500, 1500], [1000, 3000])
FROM_H, TO_H = 10, 23
SCHEMA = """
CREATE TABLE IF NOT EXISTS ny_bags (
    id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id INTEGER NOT NULL, message_id INTEGER NOT NULL DEFAULT 0,
    prize TEXT NOT NULL,          -- JSON: {"kind": coins/text/contact, "coins": N, "text": "...", "title": "..."}
    sponsor TEXT NOT NULL DEFAULT '', link TEXT NOT NULL DEFAULT '', channel TEXT NOT NULL DEFAULT '',
    level INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL, winner_id INTEGER NOT NULL DEFAULT 0,
    winner_name TEXT NOT NULL DEFAULT '', won_at REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS ny_bag_msgs (   -- один розыгрыш во много чатов: один победитель на всех
    bag_id INTEGER NOT NULL, chat_id INTEGER NOT NULL, message_id INTEGER NOT NULL,
    PRIMARY KEY (bag_id, chat_id)
);
"""
_ready = False
_plan: dict[str, list[float]] = {}   # день → когда кидать авто-мешки


async def ensure() -> None:
    global _ready
    if not _ready:
        await db.conn().executescript(SCHEMA)
        await db.conn().commit()
        _ready = True


async def settings() -> dict:
    try:
        return {**AUTO, **json.loads(await db.kv_get("ny_bag") or "{}")}
    except ValueError:
        return dict(AUTO)


async def save(**changes) -> dict:
    cfg = {**await settings(), **changes}
    await db.kv_set("ny_bag", json.dumps(cfg))
    return cfg


def prize_text(prize: dict) -> str:
    if prize.get("kind") == "coins":
        return f"{prize.get('coins', 0)} 💵"
    return prize.get("title") or "приз"


def link(username: str, bag_id: int, chat_id: int = 0) -> str:
    return f"https://t.me/{username}?startapp=b{bag_id}" + (f"c{abs(chat_id)}" if chat_id else "")


async def chats() -> list:
    """Куда кидать: одобренные живые чаты с включёнными монетами."""
    from bot.economy import hooks
    return [c for c in await db.list_chats() if c["approved"] and c["active"] and hooks.enabled(c)]


async def drop(bot: Bot, chat_id, prize: dict, sponsor: str = "", url: str = "", channel: str = "",
               level: int = 0) -> int:
    """Кинуть мешок. chat_id: один чат или список чатов. В список уходит ОДИН мешок: кто первый открыл в любом
    из чатов, тот и забрал, во всех чатах сообщение меняется на итог. Возвращает сколько чатов получили мешок."""
    from bot.textutil import esc
    await ensure()
    chat_ids = list(chat_id) if isinstance(chat_id, (list, tuple, set)) else [chat_id]
    cur = await db.conn().execute(
        "INSERT INTO ny_bags (chat_id, prize, sponsor, link, channel, level, created) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (chat_ids[0] if len(chat_ids) == 1 else 0, json.dumps(prize, ensure_ascii=False), sponsor, url, channel,
         level, time.time()))
    await db.conn().commit()
    bag_id = cur.lastrowid
    me = await bot.me()
    lines = ["🎅 <b>Дед Мороз уронил мешок с подарками!</b>", "Кто первый откроет, тот и заберёт"]
    if sponsor:
        lines.append(f"🤝 Подарок от <b>{esc(sponsor)}</b>")
    if channel:
        lines.append(f"Условие: подписка на {esc(channel)}")
    if level:
        lines.append(f"Условие: ранг в чате от {level}")
    if len(chat_ids) > 1:
        lines.append(f"Мешок один на {len(chat_ids)} чатов, успей первым!")
    sent_n = 0
    for cid in chat_ids:
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
            text="🎁 Открыть", url=link(me.username, bag_id, cid), style="success")]])
        try:
            sent = await bot.send_message(cid, "\n".join(lines), parse_mode="HTML", reply_markup=kb)
        except Exception as exc:
            log.info("Мешок не ушёл в %s: %s", cid, exc)
            continue
        sent_n += 1
        await db.conn().execute("INSERT OR REPLACE INTO ny_bag_msgs (bag_id, chat_id, message_id) VALUES (?, ?, ?)",
                                (bag_id, cid, sent.message_id))
        if len(chat_ids) > 1:
            await asyncio.sleep(0.5)
    await db.conn().commit()
    return sent_n


async def get(bag_id: int):
    await ensure()
    rows = await db.fetch_all("SELECT * FROM ny_bags WHERE id = ?", (bag_id,))
    return rows[0] if rows else None


async def _check(bot: Bot, bag, user_id: int, chat_id: int = 0) -> str:
    """Пусто, если условия выполнены, иначе что сделать."""
    if bag["channel"]:
        try:
            m = await bot.get_chat_member(bag["channel"], user_id)
            if m.status not in ("member", "administrator", "creator", "restricted"):
                return f"Чтобы открыть, подпишись на {bag['channel']} и нажми ещё раз"
        except Exception:
            pass   # бот не видит канал: условие не проверить, не мешаем людям
    if bag["level"]:
        from bot.economy import store
        r = await store.chat_rank(chat_id or bag["chat_id"], user_id)
        if r["level"] < bag["level"]:
            return f"🔒 Нужен уровень {bag['level']}\nТвой уровень: {r['level']}"
    return ""


async def open_bag(bot: Bot, bag_id: int, user_id: int, name: str, chat_id: int = 0) -> dict:
    """Нажали «Открыть» на странице. Ответ для страницы: won / late / cond / gone."""
    from bot.economy import store
    from bot.textutil import esc, mention
    bag = await get(bag_id)
    if not bag:
        return {"state": "gone"}
    prize = json.loads(bag["prize"])
    info = {"sponsor": bag["sponsor"], "link": bag["link"], "prize": prize_text(prize)}
    if bag["winner_id"]:
        return {**info, "state": "mine" if bag["winner_id"] == user_id else "late", "winner": bag["winner_name"],
                "secs": round(bag["won_at"] - bag["created"], 1), "text": prize.get("text", "") if
                bag["winner_id"] == user_id else ""}
    need = await _check(bot, bag, user_id, chat_id)
    if need:
        return {**info, "state": "cond", "need": need, "channel": bag["channel"]}
    now = time.time()
    cur = await db.conn().execute("UPDATE ny_bags SET winner_id = ?, winner_name = ?, won_at = ? "
                                  "WHERE id = ? AND winner_id = 0", (user_id, name, now, bag_id))
    await db.conn().commit()
    if cur.rowcount != 1:   # кто-то успел раньше на долю секунды
        return await open_bag(bot, bag_id, user_id, name, chat_id)
    secs = round(now - bag["created"], 1)
    if prize.get("kind") == "coins":
        await store.add_coins(user_id, int(prize.get("coins", 0)), name)
    elif prize.get("kind") == "contact":
        from bot import notify
        await notify.owners(bot, f"🎁 Приз спонсора {esc(bag['sponsor'])} ({esc(prize_text(prize))}) забрал "
                                 f"{mention(user_id, name)} в чате {bag['chat_id']}. Свяжитесь с ним.")
    if prize.get("text"):
        try:   # код или текст спонсора дублируем в личку, если человек запускал бота
            await bot.send_message(user_id, f"🎁 Твой приз из мешка: {esc(prize_text(prize))}\n\n{esc(prize['text'])}",
                                   parse_mode="HTML")
        except Exception:
            pass
    msgs = await db.fetch_all("SELECT chat_id, message_id FROM ny_bag_msgs WHERE bag_id = ?", (bag_id,))
    if not msgs and bag["message_id"]:   # мешки до обновления
        msgs = [{"chat_id": bag["chat_id"], "message_id": bag["message_id"]}]
    where = ""
    if len(msgs) > 1 and chat_id:
        chat = await db.get_chat(chat_id)
        where = f" (чат {esc((chat['title'] if chat else '') or '')})" if chat and chat["title"] else ""
    text = f"🎁 Мешок забрал {mention(user_id, name)}{where} за {secs} сек: {esc(prize_text(prize))}"
    if bag["sponsor"]:
        text += f"\n🤝 Подарок от <b>{esc(bag['sponsor'])}</b>"
    me = await bot.me()
    for m in msgs:
        try:
            await bot.edit_message_text(text, chat_id=m["chat_id"], message_id=m["message_id"], parse_mode="HTML",
                                        reply_markup=after_kb(bag, me.username, m["chat_id"]))
        except Exception:
            pass
        if len(msgs) > 1:
            await asyncio.sleep(0.3)
    return {**info, "state": "won", "secs": secs, "text": prize.get("text", ""),
            "contact": prize.get("kind") == "contact"}


def after_kb(bag, username: str, chat_id: int) -> InlineKeyboardMarkup:
    """После того как мешок забрали: кнопка остаётся. Победитель снова видит свой приз (и код),
    остальные видят красивое Опоздал. Плюс кнопка спонсора, если есть."""
    rows = [[InlineKeyboardButton(text="🎁 Открыть", url=link(username, bag["id"], chat_id))]]
    if bag["link"]:
        rows.append([InlineKeyboardButton(text=f"🤝 {bag['sponsor'] or 'Спонсор'}", url=bag["link"])])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def fix_old(bot: Bot) -> None:
    """Один раз: мешкам, которые уже забрали (за последние 2 дня), вернуть кнопку Открыть."""
    if await db.kv_get("bag_kb_fix") == "1":
        return
    await db.kv_set("bag_kb_fix", "1")
    await ensure()
    me = await bot.me()
    for b in await db.fetch_all("SELECT * FROM ny_bags WHERE winner_id != 0 AND created > ?", (time.time() - 2 * 86400,)):
        msgs = await db.fetch_all("SELECT chat_id, message_id FROM ny_bag_msgs WHERE bag_id = ?", (b["id"],))
        if not msgs and b["message_id"]:
            msgs = [{"chat_id": b["chat_id"], "message_id": b["message_id"]}]
        for m in msgs:
            try:
                await bot.edit_message_reply_markup(chat_id=m["chat_id"], message_id=m["message_id"],
                                                    reply_markup=after_kb(b, me.username, m["chat_id"]))
            except Exception:
                pass
            await asyncio.sleep(0.3)


# ---------- авто-мешки по расписанию ----------

def _day_plan(day: str, per_day: int) -> list[float]:
    base = datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=config.TZ)
    span = (TO_H - FROM_H) * 3600
    return sorted((base + timedelta(hours=FROM_H, seconds=random.randint(0, span))).timestamp()
                  for _ in range(per_day))


async def run_scheduler(bot: Bot) -> None:
    try:
        await fix_old(bot)
    except Exception:
        log.exception("Мешки: вернуть кнопки")
    while True:
        try:
            cfg = await settings()
            if await tree.active() and cfg["auto"] and cfg["per_day"]:
                day = db.today()
                if day not in _plan:
                    _plan.clear()
                    _plan[day] = [t for t in _day_plan(day, cfg["per_day"]) if t > time.time()]
                due = [t for t in _plan[day] if t <= time.time()]
                for t in due:
                    _plan[day].remove(t)
                    lo, hi = cfg["coins"]
                    for chat in await chats():
                        await drop(bot, chat["chat_id"], {"kind": "coins", "coins": random.randint(lo, hi) // 50 * 50})
                        await asyncio.sleep(1)
        except Exception:
            log.exception("Мешки: расписание")
        await asyncio.sleep(30)


# ---------- вход для страницы мешка (через itogi_web: тот же 127.0.0.1 и Caddy /api) ----------

def add_routes(app) -> None:
    from aiohttp import web

    from bot.services import itogi_web

    def who(request):
        data = itogi_web.check_init(request.headers.get("X-Init-Data", ""), config.BOT_TOKEN)
        if not data:
            return None
        import re
        m = re.fullmatch(r"b(\d+)(?:c(\d+))?", data.get("start_param", "") or request.query.get("b", ""))
        if not m:
            return None
        u = data["user"]
        name = " ".join(x for x in (u.get("first_name"), u.get("last_name")) if x) or u.get("username") or "кто-то"
        return int(m.group(1)), int(u["id"]), name, -int(m.group(2)) if m.group(2) else 0

    async def api_get(request):
        w = who(request)
        if not w:
            return web.json_response({"error": "auth"}, status=403)
        bag = await get(w[0])
        if not bag:
            return web.json_response({"state": "gone"})
        prize = json.loads(bag["prize"])
        state = "open" if not bag["winner_id"] else ("mine" if bag["winner_id"] == w[1] else "late")
        return web.json_response({"state": state, "sponsor": bag["sponsor"], "link": bag["link"],
                                  "winner": bag["winner_name"], "secs": round(bag["won_at"] - bag["created"], 1),
                                  "prize": prize_text(prize) if state != "open" else "",
                                  "text": prize.get("text", "") if state == "mine" else ""},
                                 headers={"Cache-Control": "no-store"})

    async def api_open(request):
        w = who(request)
        if not w:
            return web.json_response({"error": "auth"}, status=403)
        bag_id, user_id, name, chat_id = w
        bag = await get(bag_id)
        user = await db.get_user(chat_id or bag["chat_id"], user_id) if bag else None
        if user and user["name"]:
            name = user["name"]
        return web.json_response(await open_bag(request.app["bot"], bag_id, user_id, name, chat_id),
                                 headers={"Cache-Control": "no-store"})

    app.router.add_get("/api/bag", api_get)
    app.router.add_post("/api/bag/open", api_open)
