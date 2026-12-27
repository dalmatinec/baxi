"""🎁 Конкурс: сайт открыли внутри Telegram (мини-апп) → отмечаем, что условие «Открыть сайт» выполнено.
Страница шлёт POST /api/contest/seen?cn=<конкурс> с заголовком X-Init-Data, подпись проверяем токеном бота."""

from aiohttp import web

from bot import config
from bot.contest import store


async def api_seen(request: web.Request) -> web.Response:
    from bot.services.itogi_web import check_init
    init = check_init(request.headers.get("X-Init-Data", ""), config.BOT_TOKEN)
    cid = request.query.get("cn", "")
    if not init or not cid.isdigit():
        return web.json_response({"ok": False}, status=403)
    row = await store.get(int(cid))
    if row is None or row["status"] != "open":
        return web.json_response({"ok": False}, status=404)
    await store.mark_seen(int(cid), int(init["user"]["id"]))
    return web.json_response({"ok": True})


def add_routes(app: web.Application) -> None:
    app.router.add_post("/api/contest/seen", api_seen)
