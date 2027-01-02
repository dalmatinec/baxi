"""🎡 Мини-апп колеса: /api/wheel/state и /api/wheel/spin. Чат из start_param w<номер чата без минуса>.
Тот же лимит в день, что в чате. Выигрыш одной строкой уходит в чат, чтобы все видели."""

import time

from aiohttp import web

from bot import config, db
from bot.economy import hooks
from bot.economy import store as eco
from bot.textutil import mention
from bot.wheel import logic

_member: dict[tuple[int, int], float] = {}


async def _who(request: web.Request):
    """(user_id, имя, chat_id) или (None, None, None). Человек должен быть в этом чате, а чат с Монетами."""
    from bot.services.itogi_web import check_init
    data = check_init(request.headers.get("X-Init-Data", ""), config.BOT_TOKEN)
    if not data:
        return None, None, None
    u = data["user"]
    uid, name = int(u["id"]), (u.get("first_name") or "") + (" " + u["last_name"] if u.get("last_name") else "")
    p = (data.get("start_param") or request.query.get("w") or "").lstrip("w")
    if not p.isdigit():
        return uid, name, None
    chat_id = -int(p)
    if not hooks.enabled(await db.get_chat(chat_id)):
        return uid, name, None
    key = (chat_id, uid)
    if time.time() - _member.get(key, 0) > 600:
        try:
            m = await request.app["bot"].get_chat_member(chat_id, uid)
            if m.status in ("left", "kicked"):
                return uid, name, None
            _member[key] = time.time()
        except Exception:
            return uid, name, None
    return uid, name.strip() or "Игрок", chat_id


def _sectors(c: dict) -> list[dict]:
    return [{"label": s["label"], "emoji": s["emoji"], "color": logic.color(i)} for i, s in enumerate(c["sectors"])]


async def api_state(request: web.Request) -> web.Response:
    uid, _, chat_id = await _who(request)
    if not uid:
        return web.json_response({"error": "auth"}, status=403)
    c = await logic.cfg()
    chat = await db.get_chat(chat_id) if chat_id else None
    feed = await db.fetch_all("SELECT s.prize, u.name FROM wheel_spins s LEFT JOIN eco_users u ON u.user_id = s.user_id "
                              "WHERE s.chat_id = ? ORDER BY s.ts DESC LIMIT 5", (chat_id or 0,))
    w = await eco.wallet(uid)
    return web.json_response({
        "ok": bool(chat_id), "chat": chat["title"] if chat else "", "sectors": _sectors(c),
        "left": await logic.left_today(uid), "per_day": c["per_day"], "coins": w["coins"],
        "feed": [{"name": f["name"] or "Кто-то", "prize": f["prize"]} for f in feed]})


async def api_spin(request: web.Request) -> web.Response:
    uid, name, chat_id = await _who(request)
    if not uid or not chat_id:
        return web.json_response({"error": "auth"}, status=403)
    res = await logic.spin(uid, chat_id, name)
    if res is None:
        return web.json_response({"error": "limit"}, status=409)
    i, s, got = res
    bot = request.app["bot"]
    c = await logic.cfg()

    async def _post():   # в чат после того, как колесо докрутится в мини-аппе
        import asyncio
        await asyncio.sleep(5)
        try:
            await bot.send_message(chat_id, f"🎡 {mention(uid, name)} крутил колесо: <b>{got}</b>", parse_mode="HTML",
                                   disable_notification=True)
        except Exception:
            pass
        if s["kind"] == "sponsor":
            from bot.wheel.handlers import sponsor_notice
            await sponsor_notice(bot, uid, name, chat_id, s)
    import asyncio
    asyncio.create_task(_post())
    w = await eco.wallet(uid)
    return web.json_response({"ok": True, "index": i, "prize": got, "kind": s["kind"],
                              "left": await logic.left_today(uid), "per_day": c["per_day"], "coins": w["coins"]})


def add_routes(app: web.Application) -> None:
    app.router.add_get("/api/wheel/state", api_state)
    app.router.add_post("/api/wheel/spin", api_spin)
