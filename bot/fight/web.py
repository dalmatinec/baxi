"""API файтинга. Живой бой: хозяин комнаты считает бой у себя, второй шлёт нажатия, сервер только передаёт."""

import json
import random
import time

from aiohttp import WSMsgType, web

from bot import config, db

ROOMS: dict[str, dict] = {}   # код → {host, guest, hname, hchar, ts}


def allowed(uid: int) -> bool:
    """Пока тест: только владелец и создатель."""
    return uid in config.OWNER_IDS or uid in config.CREATOR_IDS


def _user(init: str):
    from bot.services.itogi_web import check_init
    data = check_init(init or "", config.BOT_TOKEN)
    if not data:
        return None, ""
    u = data["user"]
    return int(u["id"]), (u.get("first_name") or "Боец")[:20]


async def api_me(request: web.Request) -> web.Response:
    uid, name = _user(request.headers.get("X-Init-Data", ""))
    if not uid:
        return web.json_response({"error": "auth"}, status=403)
    if not allowed(uid):
        return web.json_response({"ok": False, "locked": True})
    raw = await db.kv_get(f"fight_career:{uid}")
    try:
        career = json.loads(raw) if raw else {}
    except ValueError:
        career = {}
    return web.json_response({"ok": True, "name": name, "career": career})


async def api_career(request: web.Request) -> web.Response:
    uid, _ = _user(request.headers.get("X-Init-Data", ""))
    if not uid or not allowed(uid):
        return web.json_response({"error": "auth"}, status=403)
    try:
        body = await request.json()
    except Exception:
        body = {}
    char, stage = int(body.get("char", 1)), int(body.get("stage", 0))
    if not 1 <= char <= 6 or not 0 <= stage <= 5:
        return web.json_response({"error": "bad"}, status=400)
    raw = await db.kv_get(f"fight_career:{uid}")
    old = json.loads(raw) if raw else {}
    champ = int(old.get("champ", 0)) + (1 if stage == 5 and int(old.get("stage", 0)) < 5 else 0)   # прошёл турнир
    await db.kv_set(f"fight_career:{uid}", json.dumps({"char": char, "stage": stage, "champ": champ}))
    return web.json_response({"ok": True})


def _cleanup() -> None:
    for code, r in list(ROOMS.items()):
        if time.time() - r["ts"] > 1800:
            ROOMS.pop(code, None)


async def api_ws(request: web.Request) -> web.WebSocketResponse:
    """role=host: создать комнату, сервер пришлёт код. role=guest&code=1234: войти. Дальше всё пересылается."""
    uid, name = _user(request.query.get("a", ""))
    ws = web.WebSocketResponse(heartbeat=20)
    await ws.prepare(request)
    if not uid or not allowed(uid):
        await ws.send_json({"t": "err", "why": "Пока только для теста"})
        await ws.close()
        return ws
    _cleanup()
    role, char = request.query.get("role"), request.query.get("char", "1")
    room = None
    if role == "host":
        code = next(c for c in (str(random.randint(1000, 9999)) for _ in range(50)) if c not in ROOMS)
        room = ROOMS[code] = {"host": ws, "guest": None, "hname": name, "hchar": char, "ts": time.time()}
        await ws.send_json({"t": "code", "code": code})
    else:
        code = request.query.get("code", "")
        room = ROOMS.get(code)
        if not room or room["guest"] is not None:
            await ws.send_json({"t": "err", "why": "Нет такой комнаты или она занята"})
            await ws.close()
            return ws
        room["guest"] = ws
        await ws.send_json({"t": "ok", "hname": room["hname"], "hchar": room["hchar"]})
        await room["host"].send_json({"t": "join", "name": name, "char": char})
    me = "host" if role == "host" else "guest"
    peer = "guest" if me == "host" else "host"
    try:
        async for msg in ws:
            if msg.type != WSMsgType.TEXT:
                continue
            other = room.get(peer)
            if other is not None and not other.closed:
                await other.send_str(msg.data)
    finally:
        other = room.get(peer)
        if other is not None and not other.closed:
            try:
                await other.send_json({"t": "left"})
            except Exception:
                pass
        if me == "host":
            ROOMS.pop(code, None)
        else:
            room["guest"] = None
    return ws


def add_routes(app: web.Application) -> None:
    app.router.add_get("/api/fight/me", api_me)
    app.router.add_post("/api/fight/career", api_career)
    app.router.add_get("/api/fight/ws", api_ws)
