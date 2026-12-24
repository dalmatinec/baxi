"""⛄ Снеговик на время: бот объявляет «лепим снеговика, нужно N сообщений за час», шкала растёт от сообщений
чата и обновляется раз в 5 минут, стадии от первого кома до ведра на голове. Успели: награда всем, кто написал
от 5 сообщений, тройке самых активных бонус. Не успели: снеговик растаял.
Настройки владельца в kv «ny_snow» (Настройки → 🎄 Новый год → ⛄ Снеговик)."""

import asyncio
import json
import logging
import time
from collections import Counter
from datetime import date, datetime, timedelta

from aiogram import Bot

from bot import config, db
from bot.seasonal.newyear import tree

log = logging.getLogger(__name__)

DEFAULTS = {"on": 1, "hours": [22], "minutes": 60, "goal": 0, "reward": 300, "top": 500, "random": 1}
RANDOMS = (0, 1, 2)          # сколько раз в день сам начинает в случайное время с 12 до 21
HOURS = ([], [21], [22], [12, 22])
MINUTES, GOALS, REWARDS, TOPS = (30, 60, 90), (0, 200, 400, 800), (100, 300, 500), (0, 500, 1000)
MIN_MSGS = 5
STAGES = [(0, "🔵 Катаем первый ком"), (20, "⚪ Второй ком"), (40, "⛄ Голова"), (60, "🥕 Морковка"),
          (80, "🪣 Ведро на голову")]
EDIT_EVERY = 300
_live: dict[int, dict] = {}   # чат → {goal, ends, msg, counts: Counter, last_edit, started}
_started: set[str] = set()    # «чат:день:час», чтобы не запустить дважды
_saved = 0.0


async def settings() -> dict:
    try:
        return {**DEFAULTS, **json.loads(await db.kv_get("ny_snow") or "{}")}
    except ValueError:
        return dict(DEFAULTS)


async def save(**changes) -> dict:
    cfg = {**await settings(), **changes}
    await db.kv_set("ny_snow", json.dumps(cfg))
    return cfg


def bar(n: int, goal: int) -> str:
    filled = min(10, int(10 * n / max(goal, 1)))
    return "▓" * filled + "░" * (10 - filled)


def stage(n: int, goal: int) -> str:
    pct = 100 * n / max(goal, 1)
    name = STAGES[0][1]
    for p, s in STAGES:
        if pct >= p:
            name = s
    return name


async def auto_goal(chat_id: int, minutes: int) -> int:
    """Обычная активность чата за такое время плюс 30%: у маленького чата шансы как у большого."""
    since = (date.today() - timedelta(days=7)).isoformat()
    rows = await db.fetch_all("SELECT SUM(msgs) AS n FROM daily_stats WHERE chat_id = ? AND day >= ?", (chat_id, since))
    per_day = (rows[0]["n"] or 0) / 7
    goal = per_day / 12 * minutes / 60 * 1.3   # вечером пишут примерно вдвое чаще среднего часа
    return max(50, int(round(goal / 10) * 10))


def text(st: dict) -> str:
    n = sum(st["counts"].values())
    left = max(0, int((st["ends"] - time.time()) // 60))
    return (f"⛄ <b>Лепим снеговика!</b> Нужно {st['goal']} сообщений за {st['minutes']} мин\n\n"
            f"{bar(n, st['goal'])} {n}/{st['goal']}\n{stage(n, st['goal'])}\n\n"
            f"Осталось {left} мин. Пишите в чат, каждое сообщение это снег!")


async def persist(force: bool = False) -> None:
    """Сохранить идущих снеговиков: перезапуск бота (обновление) их не сбрасывает."""
    global _saved
    if not force and time.time() - _saved < 30:
        return
    _saved = time.time()
    data = {str(c): {**{k: v for k, v in st.items() if k not in ("counts", "names")},
                     "counts": {str(u): n for u, n in st["counts"].items()},
                     "names": {str(u): n for u, n in st["names"].items()}} for c, st in _live.items()}
    await db.kv_set("ny_snow_live", json.dumps(data, ensure_ascii=False))


async def restore() -> None:
    try:
        data = json.loads(await db.kv_get("ny_snow_live") or "{}")
    except ValueError:
        return
    for c, st in data.items():
        st["counts"] = Counter({int(u): n for u, n in st["counts"].items()})
        st["names"] = {int(u): n for u, n in st["names"].items()}
        _live.setdefault(int(c), st)


async def random_plan(day: str, n: int) -> list[int]:
    """Случайные часы на сегодня (одни и те же после перезапуска)."""
    key = f"ny_snow_plan:{day}"
    raw = await db.kv_get(key)
    if raw:
        return json.loads(raw)
    import random
    hours = sorted(random.sample(range(12, 22), n)) if n else []
    await db.kv_set(key, json.dumps(hours))
    return hours


async def start(bot: Bot, chat_id: int) -> bool:
    from bot.services.out import say
    if chat_id in _live:
        return False
    cfg = await settings()
    goal = int(cfg["goal"]) or await auto_goal(chat_id, int(cfg["minutes"]))
    st = {"goal": goal, "minutes": int(cfg["minutes"]), "ends": time.time() + int(cfg["minutes"]) * 60,
          "counts": Counter(), "names": {}, "last_edit": time.time(), "msg": 0}
    _live[chat_id] = st
    try:
        sent = await say(bot, chat_id, text(st))
        st["msg"] = sent.message_id if sent else 0
        await persist(force=True)
        return True
    except Exception as exc:
        _live.pop(chat_id, None)
        log.info("Снеговик не начался в %s: %s", chat_id, exc)
        return False


async def on_message(chat_id: int, user_id: int, name: str) -> None:
    """Из трекера сообщений: каждое сообщение человека добавляет снега."""
    st = _live.get(chat_id)
    if st and time.time() < st["ends"]:
        st["counts"][user_id] += 1
        st["names"][user_id] = name


async def _finish(bot: Bot, chat_id: int, st: dict) -> None:
    from bot.economy import store
    from bot.services.out import say
    from bot.textutil import esc
    cfg = await settings()
    n = sum(st["counts"].values())
    if st["msg"]:
        try:
            await bot.delete_message(chat_id, st["msg"])
        except Exception:
            pass
    if n < st["goal"]:
        await say(bot, chat_id, f"💧 Снеговик растаял... {n} из {st['goal']}. В следующий раз получится!")
        return
    winners = [u for u, c in st["counts"].items() if c >= MIN_MSGS]
    for u in winners:
        await store.add_coins(u, int(cfg["reward"]))
    top = st["counts"].most_common(3)
    if cfg["top"]:
        for u, _ in top:
            await store.add_coins(u, int(cfg["top"]))
    lines = [f"⛄ <b>Снеговик готов!</b> {n} из {st['goal']} сообщений", "",
             f"Каждому, кто написал от {MIN_MSGS} сообщений, +{cfg['reward']} 💵 ({len(winners)} чел.)"]
    if top:
        medals = ["🥇", "🥈", "🥉"]
        lines.append("Лепили больше всех" + (f", ещё +{cfg['top']} 💵" if cfg["top"] else "") + ":")
        lines += [f"{medals[i]} {esc(st['names'].get(u, ''))}: {c}" for i, (u, c) in enumerate(top)]
    await say(bot, chat_id, "\n".join(lines))


async def tick(bot: Bot) -> None:
    now = time.time()
    for chat_id, st in list(_live.items()):
        if now >= st["ends"]:
            _live.pop(chat_id, None)
            await persist(force=True)
            await _finish(bot, chat_id, st)
        elif st["msg"] and now - st["last_edit"] >= EDIT_EVERY:
            st["last_edit"] = now
            try:
                await bot.edit_message_text(text(st), chat_id=chat_id, message_id=st["msg"], parse_mode="HTML")
            except Exception:
                pass


async def run_scheduler(bot: Bot) -> None:
    from bot.seasonal.newyear import bag
    await restore()
    while True:
        try:
            await tick(bot)
            await persist()
            cfg = await settings()
            if await tree.active() and cfg["on"]:
                now = datetime.now(config.TZ)
                hours = set(cfg["hours"]) | set(await random_plan(str(now.date()), int(cfg.get("random", 0))))
                if now.hour in hours and now.minute < 3:
                    for chat in await bag.chats():
                        key = f"{chat['chat_id']}:{now.date()}:{now.hour}"
                        if key not in _started and chat["chat_id"] not in _live:
                            _started.add(key)
                            await start(bot, chat["chat_id"])
                            await asyncio.sleep(1)
        except Exception:
            log.exception("Снеговик: расписание")
        await asyncio.sleep(20)
