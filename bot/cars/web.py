"""🎮 Веб-игра гонки (site/race/index.html), открывается кнопкой «🎮 Ехать в игре» в чате.

Кнопка ведёт на t.me/<бот>?startapp=r<номер гонки>: главный мини-апп бота видит r и открывает /race/.
Здесь три адреса (их открывает Caddy по /api/*, вход общий с итогами: services/itogi_web.py):
  GET  /api/race/state   что за гонка: трасса, моя машина, соперники, этап
  POST /api/race/start   загорелся зелёный: запоминаем время старта на сервере
  POST /api/race/finish  доехал: время проверяем (не быстрее, чем может машина, и не быстрее настоящего времени)
Проверенное время идёт в заезд вместо расчёта (race.Racer.web_time)."""

import asyncio
import json
import time

from aiohttp import web

from bot import config
from bot.cars import catalog, race

LAP_LEN = 216_000          # длина круга в игре (единицы игры)
MAX_SPEED = 12_000         # предельная скорость средней машины, единиц в секунду: круг 18 сек на полном ходу
NITRO_SAVE = 4.0           # сколько секунд можно выиграть идеальным стартом и нитро (с запасом)
DRIVE_WAIT = 80            # сколько ждём того, кто начал ехать в игре
COLORS = ["#ef476f", "#06d6a0", "#ffd166", "#4cc9f0", "#b388ff", "#ff9f1c"]

_started: dict[tuple[str, int], float] = {}   # (гонка, человек) → когда загорелся зелёный (по серверу)
_done: set[tuple[str, int]] = set()            # уже прислал результат: второй раз не принимаем
_opened: dict[tuple[str, int], float] = {}     # открыл игру и смотрит на светофор: заезд его ждёт, старт примем
OPEN_WAIT = 25                                 # столько ждём от открытия игры до зелёного


def _find(rid: str):
    from bot.cars.race_chat import RACES
    return next((r for r in RACES.values() if r.rid == rid), None)


def body(car: dict) -> str:
    """Силуэт машины в игре: спорткар, джип или седан."""
    if car.get("emoji") == "🏎":
        return "sport"
    if car.get("emoji") == "🚙" or car.get("dirt", 0) >= 8:
        return "suv"
    return "sedan"


def min_time(car: dict, track: str) -> float:
    """Быстрее этого машина проехать не может даже идеально."""
    return race.LAPS * LAP_LEN / (MAX_SPEED * race.speed(car, track)) - NITRO_SAVE


def _who(request: web.Request):
    from bot.services.itogi_web import check_init
    data = check_init(request.headers.get("X-Init-Data", ""), config.BOT_TOKEN)
    if not data:
        return None, None
    rid = (data.get("start_param") or request.query.get("r") or "").lstrip("r")
    return int(data["user"]["id"]), rid


async def api_state(request: web.Request) -> web.Response:
    uid, rid = _who(request)
    if not uid:
        return web.json_response({"error": "auth"}, status=403)
    r = _find(rid)
    if not r:
        return web.json_response({"error": "gone"}, status=404)
    me = next((x for x in r.racers if x.uid == uid), None)
    t = catalog.TRACKS[r.track]
    racers = [{"uid": x.uid, "name": x.name, "car": x.car["name"], "emoji": x.car["emoji"], "color": COLORS[i % 6],
               "body": body(x.car),
               "speed": round(race.speed(x.car, r.track), 4), "web": x.web_time is not None,
               "time": x.web_time} for i, x in enumerate(r.racers)]
    out = {"stage": r.stage, "track": r.track, "track_name": t["name"], "track_emoji": t["emoji"], "hint": t["hint"],
            "laps": race.LAPS, "lap_len": LAP_LEN, "max_speed": MAX_SPEED, "seed": abs(hash(r.rid)) % 100000,
            "stake": r.stake, "racers": racers, "me": uid, "in_race": bool(me),
            "can_drive": bool(me) and r.stage == "tactic" and (r.rid, uid) not in _started}
    if out["can_drive"]:
        _opened[(r.rid, uid)] = time.time()
    if me:
        out["car"] = {k: me.car[k] for k in ("name", "emoji", "acc", "spd", "hand", "dirt")}
        out["speed"] = round(race.speed(me.car, r.track), 4)
        out["body"] = body(me.car)
        from bot.cars import store
        out["best"] = await store.personal_best(uid)
        rec = await store.chat_record(r.chat_id)
        out["record"] = {"time": rec["best"], "name": rec["name"]} if rec else None
    return web.json_response(out, headers={"Cache-Control": "no-store"})


async def api_start(request: web.Request) -> web.Response:
    uid, rid = _who(request)
    r = _find(rid) if uid else None
    me = next((x for x in r.racers if x.uid == uid), None) if r else None
    opened = time.time() - _opened.get((rid, uid), 0) < OPEN_WAIT
    if not me or (r.stage != "tactic" and not (r.stage == "wait" and opened)) or (rid, uid) in _started:
        return web.json_response({"error": "late"}, status=409)
    _started[(rid, uid)] = time.time()
    _opened.pop((rid, uid), None)
    me.tactic = me.tactic or "even"   # если игра сломается, поедет на автопилоте
    driving = {x.uid for x in r.racers if (rid, x.uid) in _started or (rid, x.uid) in _opened}
    ghosts = race.fix_ghosts(r.racers, r.track, driving)   # соперники в игре едут так же, как потом в чате
    return web.json_response({"ok": True, "ghosts": {str(k): v for k, v in ghosts.items()}})


async def api_finish(request: web.Request) -> web.Response:
    uid, rid = _who(request)
    r = _find(rid) if uid else None
    me = next((x for x in r.racers if x.uid == uid), None) if r else None
    start = _started.get((rid, uid))
    if not me or not start or (rid, uid) in _done:
        return web.json_response({"error": "late"}, status=409)
    _done.add((rid, uid))
    try:
        got = float(json.loads(await request.text()).get("time", 0))
    except (ValueError, AttributeError):
        return web.json_response({"error": "bad"}, status=400)
    real = time.time() - start
    ok = min_time(me.car, r.track) <= got <= 600 and got <= real + 2
    if ok:
        me.web_time = round(got, 2)
        if r.stake > 0:   # 🧪 тест в рекорды не идёт
            from bot.cars import store
            await store.save_record(r.chat_id, uid, me.name, me.web_time, me.car["name"])
    return web.json_response({"ok": ok})


def add_routes(app: web.Application) -> None:
    app.router.add_get("/api/race/state", api_state)
    app.router.add_post("/api/race/start", api_start)
    app.router.add_post("/api/race/finish", api_finish)


async def play_button(bot, r) -> tuple | None:
    """Кнопка «🎮 В игре» под выбором тактики. Нужен главный мини-апп бота (он же итоги) и сайт."""
    if not config.SITE_URL:
        return None
    me = await bot.me()
    return ("🎮 Ехать в игре", f"https://t.me/{me.username}?startapp=r{r.rid}", "primary")


async def wait_drivers(r) -> None:
    """После выбора тактики: кто начал ехать в игре и ещё не доехал, того ждём (до DRIVE_WAIT секунд от старта)."""
    while True:
        now = time.time()
        busy = [x for x in r.racers if ((r.rid, x.uid) in _started and (r.rid, x.uid) not in _done
                                        and now - _started[(r.rid, x.uid)] < DRIVE_WAIT)
                or ((r.rid, x.uid) not in _started and now - _opened.get((r.rid, x.uid), 0) < OPEN_WAIT)]
        if not busy:
            break
        await asyncio.sleep(1)
    for x in r.racers:
        _started.pop((r.rid, x.uid), None)
        _opened.pop((r.rid, x.uid), None)
        _done.discard((r.rid, x.uid))
