"""🎁 Итоги года: маленький веб-вход для мини-аппа. Слушает только 127.0.0.1, снаружи его открывает Caddy
по адресу satpaev.ceo/api/... (deploy/site.sh). Только читает базу; упал вход, бот и сайт работают дальше.

Кто открыл мини-апп, узнаём по initData: Telegram подписывает его токеном бота, подделать нельзя.
Человек видит только свои итоги и только в чате, из которого открыл (start_param = c<номер чата>)."""

import asyncio
import hashlib
import hmac
import json
import logging
import time
from urllib.parse import parse_qsl

from aiogram import Bot
from aiogram.types import BufferedInputFile, InlineKeyboardButton, InlineKeyboardMarkup
from aiohttp import web

from bot import config, db
from bot.services import itogi

log = logging.getLogger(__name__)
PORT = int(__import__("os").getenv("ITOGI_PORT", "8095"))
MAX_AGE = 7 * 86400
SHARE_EVERY = 3600
_shared: dict[tuple[int, int], float] = {}


def check_init(init_data: str, token: str, now: float | None = None) -> dict | None:
    """Проверить подпись initData. Вернёт поля (user уже разобран) или None."""
    try:
        pairs = dict(parse_qsl(init_data, keep_blank_values=True, strict_parsing=True))
    except ValueError:
        return None
    got = pairs.pop("hash", "")
    if not got:
        return None
    check = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    if not hmac.compare_digest(hmac.new(secret, check.encode(), hashlib.sha256).hexdigest(), got):
        return None
    if (now or time.time()) - int(pairs.get("auth_date", "0") or 0) > MAX_AGE:
        return None
    try:
        pairs["user"] = json.loads(pairs.get("user", "{}"))
    except ValueError:
        return None
    return pairs if pairs["user"].get("id") else None


def chat_from_param(param: str) -> int | None:
    """c1001234567890 → -1001234567890 (в start_param нельзя минус в начале)."""
    if not param or not param.startswith("c") or not param[1:].isdigit():
        return None
    return -int(param[1:])


def start_link(username: str, chat_id: int) -> str:
    return f"https://t.me/{username}?startapp=c{abs(chat_id)}"


def _sign(chat_id: int, user_id: int) -> str:
    msg = f"{chat_id}:{user_id}".encode()
    return hmac.new(config.BOT_TOKEN.encode(), msg, hashlib.sha256).hexdigest()[:16]


def _who(request: web.Request) -> tuple[int, int, str] | None:
    data = check_init(request.headers.get("X-Init-Data", ""), config.BOT_TOKEN)
    if not data:
        return None
    chat_id = chat_from_param(data.get("start_param", "") or request.query.get("c", ""))
    if not chat_id:
        return None
    u = data["user"]
    name = " ".join(x for x in (u.get("first_name"), u.get("last_name")) if x) or u.get("username") or "друг"
    return chat_id, int(u["id"]), name


async def api_itogi(request: web.Request) -> web.Response:
    who = _who(request)
    if not who:
        return web.json_response({"error": "auth"}, status=403)
    chat_id, user_id, name = who
    s = await itogi.stats(chat_id, user_id)
    if not s:
        return web.json_response({"error": "empty"}, status=404)
    row = await db.get_user(chat_id, user_id)
    name = (row["name"] if row and row["name"] else name).split()[0]
    c = await itogi.card(chat_id, user_id, name, s)
    portrait = c["portrait"]
    if portrait not in ("", "-", "wait"):
        portrait = f"/api/itogi/p/{abs(chat_id)}_{user_id}_{_sign(chat_id, user_id)}.jpg"
    return web.json_response({**s, "name": name, "title": c["title"], "phrase": c["phrase"], "portrait": portrait},
                             headers={"Cache-Control": "no-store"})


_chats_cache: dict[int, tuple[float, list]] = {}


async def api_chats(request: web.Request) -> web.Response:
    """Мини-апп открыли без чата (кнопка в профиле бота): список чатов, где человек сейчас состоит
    и писал в этом году. Состоит ли, спрашиваем у Telegram, чужие чаты не показываем."""
    data = check_init(request.headers.get("X-Init-Data", ""), config.BOT_TOKEN)
    if not data:
        return web.json_response({"error": "auth"}, status=403)
    u = data["user"]
    uid = int(u["id"])
    name = (u.get("first_name") or u.get("username") or "друг").split()[0]
    bot: Bot = request.app["bot"]
    me = (await bot.me()).username
    hit = _chats_cache.get(uid)
    if hit and time.time() - hit[0] < 600:
        return web.json_response({"name": name, "bot": me, "chats": hit[1]}, headers={"Cache-Control": "no-store"})
    rows = await db.fetch_all(
        "SELECT s.chat_id, SUM(s.msgs) AS n, c.title FROM daily_stats s JOIN chats c ON c.chat_id = s.chat_id "
        "WHERE s.user_id = ? AND s.day >= ? AND s.day < ? AND s.chat_id < 0 AND c.active = 1 "
        "GROUP BY s.chat_id ORDER BY n DESC LIMIT 15", (uid, itogi.START, itogi.END))

    async def member(chat_id: int) -> bool:
        try:
            m = await bot.get_chat_member(chat_id, uid)
            return m.status not in ("left", "kicked")
        except Exception:
            return False

    ok = await asyncio.gather(*(member(r["chat_id"]) for r in rows))
    out = []
    for r, yes in zip(rows, ok, strict=True):
        if not yes or not r["n"]:
            continue
        place = await db.fetch_all(
            "SELECT COUNT(*) AS k FROM (SELECT user_id, SUM(msgs) AS n FROM daily_stats WHERE chat_id = ? "
            "AND day >= ? AND day < ? GROUP BY user_id HAVING n > ?)", (r["chat_id"], itogi.START, itogi.END, r["n"]))
        out.append({"c": f"c{abs(r['chat_id'])}", "title": r["title"] or "Чат", "msgs": r["n"],
                    "place": (place[0]["k"] if place else 0) + 1})
    _chats_cache[uid] = (time.time(), out)
    return web.json_response({"name": name, "bot": me, "chats": out}, headers={"Cache-Control": "no-store"})


async def api_portrait(request: web.Request) -> web.StreamResponse:
    try:
        chat, user, sig = request.match_info["key"].split("_")
        chat_id, user_id = -int(chat), int(user)
    except ValueError:
        raise web.HTTPNotFound() from None
    if not hmac.compare_digest(sig, _sign(chat_id, user_id)):
        raise web.HTTPNotFound()
    path = itogi.DIR / f"{chat}_{user}.jpg"
    if not path.exists():
        raise web.HTTPNotFound()
    return web.FileResponse(path, headers={"Cache-Control": "max-age=86400"})


async def api_share(request: web.Request) -> web.Response:
    """Кнопка «Отправить в чат»: бот выкладывает в группу титул, портрет и пару цифр."""
    who = _who(request)
    if not who:
        return web.json_response({"error": "auth"}, status=403)
    chat_id, user_id, name = who
    if time.time() - _shared.get((chat_id, user_id), 0) < SHARE_EVERY:
        return web.json_response({"error": "often"}, status=429)
    s = await itogi.stats(chat_id, user_id)
    c = await db.itogi_card(chat_id, user_id)
    if not s or not c:
        return web.json_response({"error": "empty"}, status=404)
    _shared[(chat_id, user_id)] = time.time()
    bot: Bot = request.app["bot"]
    from bot.textutil import esc, mention
    row = await db.get_user(chat_id, user_id)
    who_html = mention(user_id, (row["name"] if row and row["name"] else name))
    lines = [f"🎁 <b>Итоги {itogi.YEAR}</b>: {who_html}", f"🏆 {esc(c['title'])}", "",
             f"💬 {s['msgs']:,} сообщений, больше чем у {s['pct']}% чата".replace(",", " ")]
    if s["laughs"]:
        lines.append(f"😂 Над ним поржали {s['laughs']} раз")
    if s["spouse"]:
        lines.append(f"💍 В браке с {esc(s['spouse'])} {s['married_days']} дн.")
    if c["phrase"]:
        lines += ["", esc(c["phrase"])]
    me = await bot.me()
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
        text="🎁 Мои итоги", url=start_link(me.username, chat_id))]])
    path = itogi.DIR / f"{abs(chat_id)}_{user_id}.jpg"
    try:
        if path.exists():
            await bot.send_photo(chat_id, BufferedInputFile(path.read_bytes(), "itogi.jpg"), caption="\n".join(lines),
                                 parse_mode="HTML", reply_markup=kb)
        else:
            await bot.send_message(chat_id, "\n".join(lines), parse_mode="HTML", reply_markup=kb)
    except Exception as exc:
        log.warning("Итоги: не отправил в чат %s: %s", chat_id, exc)
        return web.json_response({"error": "send"}, status=502)
    return web.json_response({"ok": True})


def make_app(bot: Bot) -> web.Application:
    app = web.Application(client_max_size=64 * 1024)
    app["bot"] = bot
    app.router.add_get("/api/itogi", api_itogi)
    app.router.add_get("/api/itogi/chats", api_chats)
    app.router.add_post("/api/itogi/share", api_share)
    app.router.add_get("/api/itogi/p/{key}.jpg", api_portrait)
    from bot import seasonal
    seasonal.web_routes(app)   # 🎁 мешок Деда Мороза и другие сезонные страницы
    try:   # 🎮 веб-игра гонки (bot/cars/web.py)
        from bot.cars import web as race_web
        race_web.add_routes(app)
    except ImportError:
        pass
    try:   # 🥊 файтинг, тест (bot/fight/web.py)
        from bot.fight import web as fight_web
        fight_web.add_routes(app)
    except ImportError:
        pass
    try:   # 🎡 колесо фортуны (bot/wheel/web.py)
        from bot.wheel import web as wheel_web
        wheel_web.add_routes(app)
    except ImportError:
        pass
    try:   # 🎁 конкурс: сайт открыли как мини-апп
        from bot.contest import web as contest_web
        contest_web.add_routes(app)
    except ImportError:
        pass
    return app


async def run(bot: Bot) -> web.AppRunner | None:
    """Запустить вход на 127.0.0.1:PORT. Не вышло (порт занят): пишем в лог, бот работает без итогов."""
    if config.LITE:
        return None
    try:
        runner = web.AppRunner(make_app(bot), access_log=None)
        await runner.setup()
        await web.TCPSite(runner, "127.0.0.1", PORT).start()
        log.info("Итоги года: вход на 127.0.0.1:%s", PORT)
        return runner
    except Exception:
        log.exception("Итоги года: вход не запустился")
        return None
