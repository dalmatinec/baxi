"""🏁 Гонка в чате.

гонка 10к или /race 10к: заезд до 6 человек, минута на сбор (кнопка 🏎 Участвую, создатель может стартовать раньше).
Ответом на сообщение: дуэль, второй принимает или отказывается.
После сбора (или 🚦 Старт) кнопка «🎮 Ехать в игре» (веб-игра, web.py): DRIVE_SEC секунд, чтобы стартовать.
Результат только из игры: кто быстрее проехал 3 круга, тот забирает весь банк. Кто не поехал или результат
не принят, тот выбыл, его ставка остаётся в банке. Никто не поехал: ставки назад. Тактик и автопилота нет.
Ставки лежат в escrow (r:<чат>:<человек>): перезапуск бота посреди гонки их вернёт.
Кнопки rc:<действие>[:<что>]."""

import asyncio
import logging
import re
import time
from dataclasses import dataclass, field

from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery, Message

from bot.cars import catalog, logic, race, store
from bot.economy import bets, escrow, hooks
from bot.economy import catalog as eco
from bot.economy import store as eco_store
from bot.handlers.economy.common import clean_name, kb, name_of
from bot.middlewares import GROUPS
from bot.services.out import say, thread_of
from bot.textutil import esc, mention

log = logging.getLogger(__name__)
router = Router(name="cars-race")

RX = re.compile(r"^\s*(?:/race|гонка)(?:@\w+)?\s+(\d[\d\s.,]*(?:к|кк|k|млн)?)\s*$", re.I)
RX_HELP = re.compile(r"^\s*(?:/race|гонка|гонки)(?:@\w+)?\s*[!?.]*\s*$", re.I)   # без суммы: как играть
RX_TEST = re.compile(r"^\s*(?:/race|гонка)(?:@\w+)?\s+тест\s*$", re.I)   # 🧪 владелец: гонка с ботами, без ставки
TEST_BOTS = [("Бот Кексик", "vaz2107"), ("Бот Ворон", "m5"), ("Бот Тапок", "lc300")]
LOBBY_SEC, DRIVE_SEC, DUEL_SEC = 60, 45, 60
STUCK_SEC = 6 * 60   # дольше гонка идти не может: значит, зависла
MAX_RACERS = 6
_MEDAL = {1: "🥇", 2: "🥈", 3: "🥉"}


@dataclass
class Race:
    chat_id: int
    stake: int
    owner: int
    thread: int | None
    track: str
    racers: list = field(default_factory=list)   # race.Racer
    msg_id: int = 0
    stage: str = "lobby"                         # lobby, duel, drive (жмут Ехать в игре), wait (доезжают), done
    duel_with: int = 0
    deadline: float = 0
    task: asyncio.Task | None = None
    rid: str = ""                                 # номер для веб-игры
    born: float = field(default_factory=time.time)
    drove: set = field(default_factory=set)       # кто стартовал в игре (для «не доехал» и «не поехал»)

    def has(self, uid: int) -> bool:
        return any(r.uid == uid for r in self.racers)


RACES: dict[int, Race] = {}   # чат → текущая гонка (одна на чат)


def help_text() -> str:
    return ("🏁 <b>Гонки</b>\n\n<code>гонка 10к</code> заезд до 6 человек\n"
            "<code>гонка 10к</code> ответом: дуэль один на один\n\n"
            "🗺 Трасса каждый раз своя: в городе важен руль, на бездорожье проходимость\n"
            f"🎮 На старте жми <b>Ехать в игре</b>, на это {DRIVE_SEC} секунд\n"
            "🏆 Быстрее всех проехал 3 круга: забираешь весь банк\n"
            "🚶 Не поехал: выбыл, ставка остаётся в банке")


def _track_line(r: Race) -> str:
    t = catalog.TRACKS[r.track]
    return f"{t['emoji']} Трасса: <b>{t['name']}</b> · {t['hint']}"


def _racer_line(i: int, x: race.Racer) -> str:
    return f"{i}. {x.car['emoji']} {esc(x.name)} · {esc(x.car['name'])}"


def lobby_text(r: Race) -> str:
    left = max(0, int(r.deadline - time.time()))
    lines = [f"🏁 <b>Заезд</b> · ставка <b>{eco.money(r.stake)}</b>", _track_line(r), ""]
    lines += [_racer_line(i, x) for i, x in enumerate(r.racers, 1)]
    lines += ["", f"⏳ Старт через {left // 60}:{left % 60:02d} · мест {len(r.racers)} из {MAX_RACERS}"]
    return "\n".join(lines)


def lobby_kb(r: Race):
    return kb([[("🏎 Участвую", "rc:join", "success"), ("🚦 Старт", "rc:go")], [("❌ Отменить", "rc:cancel")]])


async def _take(user, stake: int) -> str:
    """Проверить и списать ставку: машина, деньги, не просрочен кредит."""
    if not await logic.race_allowed(user.id):
        return "Гонки скоро 🏁"
    car = await logic.main_car(user.id)
    if not car:
        return "🚘 Нужна машина: Магазин → 🚘 Автосалон в личке бота"
    return await bets.check_and_take(user.id, name_of(user), stake, limits=False)


async def _racer(user, chat_id: int, stake: int) -> race.Racer:
    car = dict(await logic.main_car(user.id))
    await escrow.hold(f"r:{chat_id}:{user.id}", chat_id, user.id, stake)
    return race.Racer(user.id, clean_name(name_of(user)), car)


async def _refund(r: Race) -> None:
    for x in r.racers:
        await eco_store.add_coins(x.uid, r.stake)
    await escrow.release(*(f"r:{r.chat_id}:{x.uid}" for x in r.racers))


async def _edit(bot: Bot, r: Race, text: str, markup=None) -> None:
    try:
        await bot.edit_message_text(text, chat_id=r.chat_id, message_id=r.msg_id, parse_mode="HTML", reply_markup=markup)
    except Exception as exc:
        if "not modified" not in str(exc):
            log.info("Гонка: не обновил сообщение: %s", exc)


# ---------- команда ----------

async def race_filter(message: Message, chat_row=None) -> dict | bool:
    if not message.from_user or not hooks.enabled(chat_row):
        return False
    t = message.text or ""
    from bot import config
    if RX_TEST.match(t) and message.from_user.id in config.OWNER_IDS:
        return {"race_amount": -1}
    if RX_HELP.match(t):
        return {"race_amount": 0} if await logic.race_allowed(message.from_user.id) else False
    m = RX.match(t)
    if not m:
        return False
    amount = bets.parse_amount(m.group(1))
    if not amount or not await logic.race_allowed(message.from_user.id):
        return False
    return {"race_amount": amount}


@router.message(F.chat.type.in_(GROUPS), F.text, race_filter)
async def on_race(message: Message, bot: Bot, race_amount: int) -> None:
    chat_id, user = message.chat.id, message.from_user
    if not race_amount:
        return await say(bot, chat_id, help_text(), reply_to=message)
    old = RACES.get(chat_id)
    if old and time.time() - old.born > STUCK_SEC:   # зависла (ошибка посреди гонки): ставки назад, чат свободен
        await _drop(bot, old, "🏁 Прошлая гонка сорвалась, ставки вернул")
    if chat_id in RACES:
        return await say(bot, chat_id, "🏁 В чате уже идёт гонка, дождись финиша", reply_to=message)
    if race_amount == -1:
        return await _test_race(bot, message)
    rt = message.reply_to_message
    target = rt.from_user if rt and rt.from_user and not rt.from_user.is_bot and not rt.forum_topic_created else None
    if target and target.id == user.id:
        target = None
    err = await _take(user, race_amount)
    if err:
        return await say(bot, chat_id, err, reply_to=message)
    r = Race(chat_id, race_amount, user.id, thread_of(message), race.pick_track(), rid=f"{abs(chat_id)}_{int(time.time())}")
    r.racers.append(await _racer(user, chat_id, race_amount))
    RACES[chat_id] = r
    if target:
        tcar = await logic.main_car(target.id)
        r.stage, r.duel_with, r.deadline = "duel", target.id, time.time() + DUEL_SEC
        me = r.racers[0]
        text = (f"🏁 {mention(user.id, me.name)} вызывает {mention(target.id, clean_name(name_of(target)))} на гонку\n"
                f"💵 Ставка: <b>{eco.money(race_amount)}</b>\n"
                f"{me.car['emoji']} {esc(me.car['name'])} против " +
                (f"{tcar['emoji']} {esc(tcar['name'])}" if tcar else "🚶 пока без машины") + "\n" + _track_line(r))
        sent = await say(bot, chat_id, text, reply_to=message,
                         markup=kb([[("✅ Принять", "rc:yes", "success"), ("🏳 Отказаться", "rc:no")]]))
    else:
        r.deadline = time.time() + LOBBY_SEC
        sent = await say(bot, chat_id, lobby_text(r), reply_to=message, markup=lobby_kb(r))
    r.msg_id = sent.message_id
    r.task = asyncio.create_task(_safe(bot, r, _wait_start(bot, r)))


async def _test_race(bot: Bot, message: Message) -> None:
    """🧪 Гонка владельца с тремя ботами, без ставки и без записи в топ: проверить заезд и игру."""
    user = message.from_user
    car = await logic.main_car(user.id) or await store.car("gclass")
    r = Race(message.chat.id, 0, user.id, thread_of(message), race.pick_track(), rid=f"{abs(message.chat.id)}_{int(time.time())}")
    r.racers.append(race.Racer(user.id, clean_name(name_of(user)), dict(car)))
    for i, (name, key) in enumerate(TEST_BOTS):
        bot_car = await store.car(key)
        if bot_car:
            r.racers.append(race.Racer(-(i + 1), name, dict(bot_car)))
    RACES[r.chat_id] = r
    sent = await say(bot, r.chat_id, "🧪 <b>Тестовая гонка</b> с ботами, без ставки\n" + _track_line(r), reply_to=message)
    r.msg_id = sent.message_id
    r.task = asyncio.create_task(_safe(bot, r, _start(bot, r)))


async def _drop(bot: Bot, r: Race, text: str) -> None:
    """Гонка сорвалась: живым гонщикам ставки назад, чат свободен."""
    if RACES.get(r.chat_id) is r:
        RACES.pop(r.chat_id, None)
    if r.stage != "done":
        r.stage = "done"
        for x in r.racers:
            if x.uid > 0 and r.stake > 0:
                await eco_store.add_coins(x.uid, r.stake)
        await escrow.release(*(f"r:{r.chat_id}:{x.uid}" for x in r.racers))
        await _edit(bot, r, text)


async def _safe(bot: Bot, r: Race, coro) -> None:
    """Любая ошибка посреди гонки не должна держать чат: возвращаем ставки и освобождаем."""
    try:
        await coro
    except asyncio.CancelledError:
        pass
    except Exception:
        log.exception("Гонка: сбой в чате %s", r.chat_id)
        try:
            await _drop(bot, r, "🏁 Гонка сорвалась, ставки вернул")
        except Exception:
            log.exception("Гонка: не вернул ставки в чате %s", r.chat_id)


async def _wait_start(bot: Bot, r: Race) -> None:
    """Ждём сбора (или ответа на дуэль). Время вышло: стартуем, если есть с кем, иначе всё возвращаем."""
    try:
        while time.time() < r.deadline and r.stage in ("lobby", "duel"):
            await asyncio.sleep(1)
        if r.stage not in ("lobby", "duel"):
            return
        if len(r.racers) < 2:
            await _refund(r)
            RACES.pop(r.chat_id, None)
            r.stage = "done"
            why = "никто не принял вызов" if r.duel_with else "никто не присоединился"
            return await _edit(bot, r, f"🏁 Гонка отменена: {why}\n💵 Ставка вернулась")
        await _start(bot, r)
    except asyncio.CancelledError:
        pass


async def _start(bot: Bot, r: Race) -> None:
    """Старт: только кнопка 🎮 Ехать в игре. Ждём, пока все стартуют (или выйдет время), и пока доедут."""
    from bot.cars import web
    btn = await web.play_button(bot, r)
    if not btn:   # без сайта игры нет: ставки назад
        return await _drop(bot, r, "🏁 Игра сейчас недоступна, ставки вернул")
    race.fix_ghosts(r.racers, r.track, {x.uid for x in r.racers if x.uid > 0})   # 🧪 боты теста едут сами
    r.stage = "drive"
    r.deadline = time.time() + DRIVE_SEC
    lines = [f"🚦 <b>Старт!</b> · ставка <b>{eco.money(r.stake)}</b>" if r.stake else "🚦 <b>Старт!</b> · тест",
             _track_line(r), "",
             "🎮 Жми <b>Ехать в игре</b>: 3 круга, лучшее время забирает банк",
             f"⏳ На старт {DRIVE_SEC} секунд, кто не поехал, тот выбыл", "",
             " · ".join(f"{x.car['emoji']} {esc(x.name)}" for x in r.racers)]
    await _edit(bot, r, "\n".join(lines), kb([[btn]]))
    humans = [x for x in r.racers if x.uid > 0]
    while time.time() < r.deadline and not all(web.started(r, x.uid) for x in humans):
        await asyncio.sleep(1)
    r.stage = "wait"   # новые в игру уже не заходят, кто едет, того ждём
    await _edit(bot, r, "\n".join(lines[:3] + ["🏎 Едут, ждём финиша"]))
    r.drove = {x.uid for x in humans if web.started(r, x.uid)}
    await web.wait_drivers(r)
    await _finish(bot, r)


async def _finish(bot: Bot, r: Race) -> None:
    """Места только по времени из игры. Не поехал: выбыл, ставка в банке. Никто не поехал: всё назад."""
    r.stage = "done"
    for x in r.racers:
        if x.web_time is None and x.fixed:   # 🧪 бот теста
            x.laps = list(x.fixed)
    done = sorted([x for x in r.racers if x.web_time is not None or (x.uid < 0 and x.fixed)], key=lambda z: z.total)
    out = [x for x in r.racers if x not in done]
    RACES.pop(r.chat_id, None)
    if not done:
        for x in r.racers:
            if x.uid > 0 and r.stake > 0:
                await eco_store.add_coins(x.uid, r.stake)
        await escrow.release(*(f"r:{r.chat_id}:{x.uid}" for x in r.racers))
        return await _edit(bot, r, "🏁 Никто не поехал в игре\n💵 Ставки вернулись")
    winner = done[0]
    pot = r.stake * len(r.racers)
    if winner.uid > 0 and pot:
        await eco_store.add_coins(winner.uid, pot)
    await escrow.release(*(f"r:{r.chat_id}:{x.uid}" for x in r.racers))
    under = race.underdog(winner, done) and r.stake > 0
    for x in r.racers:
        if r.stake <= 0 or x.uid < 0:   # 🧪 тест и боты в топ не идут
            continue
        await store.race_result(x.uid, x.name, x is winner, pot - r.stake if x is winner else 0,
                                race.UNDERDOG_XP if (x is winner and under) else 0)
    lines = [f"🏆 <b>{esc(winner.name)} победил!</b>"]
    sub = race.finish_line(winner, done)
    if sub:
        lines.append(esc(sub))
    lines.append("")
    for i, x in enumerate(done, 1):
        tail = f" · {x.total:.1f} сек" + (f" · <b>+{eco.money(pot - r.stake)}</b>" if x is winner and r.stake else "")
        who = mention(x.uid, x.name) if x.uid > 0 else esc(x.name)
        lines.append(f"{_MEDAL.get(i, f'{i}.')} {who}{tail}")
    for x in out:
        lines.append(f"🚶 {mention(x.uid, x.name) if x.uid > 0 else esc(x.name)} · "
                     + ("не доехал" if x.uid in r.drove else "не поехал"))
    if under:
        lines += ["", f"🔥 Аутсайдер: <b>+{race.UNDERDOG_XP} XP</b> гонщика"]
    if not r.stake:
        lines += ["", "🧪 Тест: без ставки, в топ не идёт. Ещё раз: гонка тест"]
        return await _edit(bot, r, "\n".join(lines))
    await _edit(bot, r, "\n".join(lines),
                kb([[("🔁 Реванш", f"rc:again:{r.stake}", "primary"), ("🏆 Топ гонщиков", "rc:top")]]))


# ---------- кнопки ----------

@router.callback_query(F.data.startswith("rc:"))
async def on_button(cb: CallbackQuery, bot: Bot) -> None:
    if not cb.message or cb.message.chat.type not in GROUPS:
        return await cb.answer()
    chat_id, user = cb.message.chat.id, cb.from_user
    parts = cb.data.split(":")
    action = parts[1]
    try:
        if action == "top":
            return await _top(cb, bot)
        if action == "again":
            return await _again(cb, bot, int(parts[2]))
        r = RACES.get(chat_id)
        if not r or r.msg_id != cb.message.message_id:
            return await cb.answer("Эта гонка уже закончилась", show_alert=True)
        if action == "join":
            if r.stage != "lobby":
                return await cb.answer("Сбор закончился", show_alert=True)
            if r.has(user.id):
                return await cb.answer("Ты уже в заезде")
            if len(r.racers) >= MAX_RACERS:
                return await cb.answer("Мест нет", show_alert=True)
            err = await _take(user, r.stake)
            if err:
                return await cb.answer(err.replace("<b>", "").replace("</b>", ""), show_alert=True)
            r.racers.append(await _racer(user, chat_id, r.stake))
            await cb.answer("🏎 Ты в заезде!")
            if len(r.racers) >= MAX_RACERS:
                r.deadline = time.time()
            await _edit(bot, r, lobby_text(r), lobby_kb(r))
        elif action == "go":
            if user.id != r.owner or r.stage != "lobby":
                return await cb.answer("Стартует тот, кто создал гонку", show_alert=True)
            if len(r.racers) < 2:
                return await cb.answer("Нужен хотя бы один соперник", show_alert=True)
            await cb.answer("🚦 Старт!")
            r.deadline = time.time()
        elif action == "cancel":
            if user.id != r.owner or r.stage != "lobby":
                return await cb.answer("Отменить может тот, кто создал гонку", show_alert=True)
            r.stage = "done"
            if r.task:
                r.task.cancel()
            await _refund(r)
            RACES.pop(chat_id, None)
            await cb.answer()
            await _edit(bot, r, "🏁 Гонка отменена\n💵 Ставки вернулись")
        elif action in ("yes", "no"):
            if r.stage != "duel" or user.id != r.duel_with:
                return await cb.answer("Это решать не тебе", show_alert=True)
            if action == "no":
                r.stage = "done"
                if r.task:
                    r.task.cancel()
                await _refund(r)
                RACES.pop(chat_id, None)
                await cb.answer()
                return await _edit(bot, r, f"🏳 {mention(user.id, clean_name(name_of(user)))} отказался от гонки\n"
                                           "💵 Ставка вернулась")
            err = await _take(user, r.stake)
            if err:
                return await cb.answer(err.replace("<b>", "").replace("</b>", ""), show_alert=True)
            r.racers.append(await _racer(user, chat_id, r.stake))
            await cb.answer("🏁 Погнали!")
            r.stage = "lobby"
            r.deadline = time.time()
        elif action == "t":   # старые кнопки тактики: тактик больше нет
            await cb.answer("🎮 Жми Ехать в игре")
    except Exception:
        log.exception("Гонка: кнопка %s", cb.data)
        await cb.answer("Что-то пошло не так", show_alert=True)


async def _again(cb: CallbackQuery, bot: Bot, stake: int) -> None:
    chat_id, user = cb.message.chat.id, cb.from_user
    if chat_id in RACES:
        return await cb.answer("Уже собирается новая гонка", show_alert=True)
    err = await _take(user, stake)
    if err:
        return await cb.answer(err.replace("<b>", "").replace("</b>", ""), show_alert=True)
    await cb.answer("🔁 Реванш!")
    thread = cb.message.message_thread_id if cb.message.is_topic_message else None
    r = Race(chat_id, stake, user.id, thread, race.pick_track(), rid=f"{abs(chat_id)}_{int(time.time())}")
    r.racers.append(await _racer(user, chat_id, stake))
    r.deadline = time.time() + LOBBY_SEC
    RACES[chat_id] = r
    sent = await say(bot, chat_id, lobby_text(r), thread=r.thread, markup=lobby_kb(r))
    r.msg_id = sent.message_id
    r.task = asyncio.create_task(_safe(bot, r, _wait_start(bot, r)))


async def _top(cb: CallbackQuery, bot: Bot) -> None:
    """🏆 Топ гонщиков с кнопками Этот чат и Все чаты (economy/tops.py)."""
    from bot.handlers.economy import tops
    await cb.answer()
    text, markup = await tops.render("race", cb.message.chat.id, "c")
    await say(bot, cb.message.chat.id, text, markup=markup,
              thread=cb.message.message_thread_id if cb.message.is_topic_message else None)


def winners_count(n: int) -> str:
    return f"{n} {'победа' if n % 10 == 1 and n % 100 != 11 else 'победы' if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else 'побед'}"

