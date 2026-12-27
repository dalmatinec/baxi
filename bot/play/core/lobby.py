"""Лобби: набор игроков в чате перед игрой. Одна большая игра на чат за раз.

Карточка: название, кто играет, сколько ждать. Кнопки: ✋ Играю (ещё раз: выйти), ❓ Как играть,
▶️ Начать (организатор или админ чата, когда набралось минимум), ✖️ Отменить.
Игре нужна личка (тайные улики, личное меню): при входе бот пишет игроку в личку. Если личка с ботом
не открыта, кнопка сама открывает её ссылкой t.me/бот?start=pj<чат>, и там человек сразу попадает в игру."""

import asyncio
import logging
import time

from aiogram import Bot
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from bot import config
from bot.textutil import esc, mention

log = logging.getLogger(__name__)
ACTIVE: dict[int, "Lobby"] = {}


def kb(rows: list[list[tuple]]) -> InlineKeyboardMarkup:
    """[[('текст', 'данные' или 'https://...', 'success'|'primary'|'danger'), ...], ...]"""
    out = []
    for row in rows:
        line = []
        for item in row:
            text, data, *rest = item
            style = rest[0] if rest else None
            if data.startswith("http"):
                line.append(InlineKeyboardButton(text=text, url=data, style=style))
            else:
                line.append(InlineKeyboardButton(text=text, callback_data=data, style=style))
        if line:
            out.append(line)
    return InlineKeyboardMarkup(inline_keyboard=out)


class Lobby:
    def __init__(self, chat_id: int, title: str, game, host_id: int, host_name: str, thread: int | None):
        self.chat_id, self.chat_title, self.game, self.thread = chat_id, title, game, thread
        self.info = game.INFO
        self.host_id = host_id
        self.players: dict[int, str] = {}
        self.state = "lobby"
        self.message_id = 0
        self.deadline = time.time() + self.info.get("wait", 90)
        self.rules_shown = False
        self.data: dict = {}           # состояние самой игры
        self.task: asyncio.Task | None = None
        self.join_order: list[int] = []
        self._host_name = host_name
        self.pressed: set[int] = set()     # кто нажимал ✋ Играю (для отчёта владельцу)
        self.nodm: set[int] = set()        # кому не смогли написать в личку
        self.report_to: int | None = None  # запуск из админки: сюда итог набора

    @property
    def key(self) -> str:
        return self.info["key"]

    def name(self, user_id: int) -> str:
        return self.players.get(user_id, "игрок")

    def tag(self, user_id: int) -> str:
        return mention(user_id, self.name(user_id))

    def card(self) -> tuple[str, InlineKeyboardMarkup]:
        i = self.info
        left = max(0, int(self.deadline - time.time()))
        when = f"{(left + 59) // 60} мин" if left >= 120 else f"{left} сек"
        names = ", ".join(self.tag(u) for u in self.players) or "пока никого"
        text = (f"{i['emoji']} <b>{esc(i['title'])}! Набираю игроков</b>\n\n{i['short']}\n\n"
                f"👥 Игроки {len(self.players)} из {i['max']}: {names}\n"
                f"⏳ Старт примерно через {when}, нужно минимум {i['min']}.\n"
                f"<i>Организатор может нажать ▶️ Старт раньше.</i>")
        c = self.chat_id
        rows = [[("✋ Играю", f"pl:j:{c}", "success"), ("📖 Правила", f"pl:r:{c}", "primary")],
                [("▶️ Старт", f"pl:go:{c}", "primary"), ("✖️ Отмена", f"pl:x:{c}", "danger")]]
        return text, kb(rows)

    async def send(self, bot: Bot, html: str, markup=None, reply_to: int | None = None):
        from aiogram.types import ReplyParameters
        return await bot.send_message(self.chat_id, html, parse_mode="HTML", reply_markup=markup,
                                      message_thread_id=self.thread if reply_to is None else None,
                                      reply_parameters=ReplyParameters(message_id=reply_to,
                                                                       allow_sending_without_reply=True)
                                      if reply_to else None)

    async def send_photo(self, bot: Bot, file_id: str, caption: str, markup=None):
        return await bot.send_photo(self.chat_id, file_id, caption=caption, parse_mode="HTML", reply_markup=markup,
                                    message_thread_id=self.thread)

    async def dm(self, bot: Bot, user_id: int, html: str, markup=None, photo: str | None = None) -> bool:
        try:
            if photo:
                await bot.send_photo(user_id, photo, caption=html, parse_mode="HTML", reply_markup=markup)
            else:
                await bot.send_message(user_id, html, parse_mode="HTML", reply_markup=markup)
            return True
        except Exception:
            return False


def get(chat_id: int) -> "Lobby | None":
    lob = ACTIVE.get(chat_id)
    if lob and lob.state == "done":
        ACTIVE.pop(chat_id, None)
        return None
    return lob


def find_abs(n: int) -> "Lobby | None":
    for cid, lob in ACTIVE.items():
        if abs(cid) == n and lob.state != "done":
            return lob
    return None


def players_in_games() -> set[int]:
    return {u for lob in ACTIVE.values() if lob.state == "running" for u in lob.players}


async def open_lobby(bot: Bot, chat_id: int, title: str, game, user_id: int, name: str,
                     thread: int | None = None, wait: int | None = None, join_host: bool = True,
                     report_to: int | None = None, intro: str | None = None) -> str | None:
    """Новое лобби. Возвращает текст ошибки или None.
    Запуск из админки: join_host=False (владелец не игрок), wait дольше, intro: приглашение перед карточкой,
    report_to: кому прислать итог набора."""
    cur = get(chat_id)
    if cur:
        return f"Сейчас уже идёт {cur.info['emoji']} {cur.info['title']}. Дождись конца."
    lob = Lobby(chat_id, title, game, user_id, name, thread)
    if wait:
        lob.deadline = time.time() + wait
    lob.report_to = report_to
    if intro:
        try:
            await lob.send(bot, intro)
        except Exception as e:
            return f"Не смог написать в чат: {e}"
    ACTIVE[chat_id] = lob
    if join_host and user_id not in players_in_games() and (not lob.info.get("needs_dm") or await lob.dm(
            bot, user_id, f"✅ Игра {lob.info['emoji']} <b>{esc(lob.info['title'])}</b> открыта в чате "
                          f"{esc(title)}.\nСюда буду присылать то, что видишь только ты.")):
        lob.players[user_id] = name   # кто открыл игру, сразу в ней
    text, markup = lob.card()
    msg = await lob.send(bot, text, markup)
    lob.message_id = msg.message_id
    lob.task = asyncio.create_task(_countdown(bot, lob))
    return None


async def refresh(bot: Bot, lob: Lobby) -> None:
    if lob.state != "lobby":
        return
    text, markup = lob.card()
    try:
        await bot.edit_message_text(text, chat_id=lob.chat_id, message_id=lob.message_id, parse_mode="HTML",
                                    reply_markup=markup)
    except Exception as exc:
        if "not modified" not in str(exc):
            log.debug("Лобби не обновилось: %s", exc)


async def join(bot: Bot, lob: Lobby, user_id: int, name: str) -> str:
    """Вход или выход. Возвращает короткий ответ для всплывашки. "dm" значит: нужна личка."""
    if lob.state != "lobby":
        return "Игра уже идёт, жди следующую"
    if user_id not in lob.players:
        lob.pressed.add(user_id)
    if user_id in lob.players:
        lob.players.pop(user_id)
        await refresh(bot, lob)
        return "Ты больше не в игре"
    if len(lob.players) >= lob.info["max"]:
        return "Мест больше нет"
    busy = players_in_games()
    if user_id in busy:
        return "Ты уже играешь в другом чате"
    if lob.info.get("needs_dm"):
        ok = await lob.dm(bot, user_id, f"✅ Ты в игре {lob.info['emoji']} <b>{esc(lob.info['title'])}</b> "
                                         f"в чате {esc(lob.chat_title)}.\nСюда буду присылать то, что видишь только ты.")
        if not ok:
            lob.nodm.add(user_id)
            return "dm"
    lob.players[user_id] = name
    await refresh(bot, lob)
    if len(lob.players) >= lob.info["max"]:
        await start(bot, lob)
    return "Ты в игре ✅"


async def _countdown(bot: Bot, lob: Lobby) -> None:
    try:
        while lob.state == "lobby" and time.time() < lob.deadline:
            await asyncio.sleep(min(15, max(1, lob.deadline - time.time())))
            if lob.state == "lobby" and lob.players:
                await refresh(bot, lob)
        if lob.state == "lobby":
            if len(lob.players) >= lob.info["min"]:
                await start(bot, lob)
            else:
                await cancel(bot, lob, f"Не набралось игроков: нужно минимум {lob.info['min']}. Попробуйте позже.")
    except asyncio.CancelledError:
        pass
    except Exception:
        log.exception("Лобби %s", lob.key)


async def cancel(bot: Bot, lob: Lobby, why: str = "Игра отменена.") -> None:
    lob.state = "done"
    ACTIVE.pop(lob.chat_id, None)
    await _report(bot, lob, f"✖️ Не началась: {why}")
    try:
        await bot.edit_message_text(f"{lob.info['emoji']} <b>{esc(lob.info['title'])}</b>\n\n✖️ {why}",
                                    chat_id=lob.chat_id, message_id=lob.message_id, parse_mode="HTML")
    except Exception:
        pass


async def start(bot: Bot, lob: Lobby) -> None:
    if lob.state != "lobby":
        return
    lob.state = "running"
    lob.join_order = list(lob.players)
    await _report(bot, lob, "▶️ Игра началась")
    names = ", ".join(lob.tag(u) for u in lob.players)
    try:
        await bot.edit_message_text(f"{lob.info['emoji']} <b>{esc(lob.info['title'])}: игра началась!</b>\n\n"
                                    f"👥 Играют: {names}", chat_id=lob.chat_id, message_id=lob.message_id,
                                    parse_mode="HTML")
    except Exception:
        pass
    lob.run_task = asyncio.create_task(_run(bot, lob))   # ⏹ стоп игра отменяет эту задачу


async def stop(bot: Bot, lob: Lobby, by: str) -> None:
    """⏹ Остановить игру: в наборе это отмена, на ходу обрываем задачу игры."""
    if lob.state == "lobby":
        return await cancel(bot, lob, f"Игру остановил {by}.")
    lob.state = "done"
    ACTIVE.pop(lob.chat_id, None)
    task = getattr(lob, "run_task", None)
    if task and not task.done():
        task.cancel()
    try:
        await lob.send(bot, f"⏹ <b>{esc(lob.info['title'])}</b>: игру остановил {by}. Монеты не начислены.")
    except Exception:
        pass


async def _run(bot: Bot, lob: Lobby) -> None:
    try:
        from bot import ai, db
        chat = await db.get_chat(lob.chat_id)
        if chat is not None:
            ai.CURRENT_CHAT.set(chat)
        await lob.game.run(bot, lob)
    except asyncio.CancelledError:
        pass   # ⏹ остановили командой
    except Exception:
        log.exception("Игра %s в чате %s упала", lob.key, lob.chat_id)
        try:
            await lob.send(bot, "😵 Игра сломалась на ходу, извините. Уже чиню.")
        except Exception:
            pass
    finally:
        lob.state = "done"
        if ACTIVE.get(lob.chat_id) is lob:
            ACTIVE.pop(lob.chat_id, None)


async def _report(bot: Bot, lob: Lobby, outcome: str) -> None:
    """Итог набора владельцу, если игру запустили из админки. Один раз."""
    to, lob.report_to = lob.report_to, None
    if not to:
        return
    joined = set(lob.players)
    nodm = lob.nodm - joined
    left = lob.pressed - joined - nodm
    text = (f"📊 {lob.info['emoji']} <b>{esc(lob.info['title'])}</b> в чате {esc(lob.chat_title)}\n\n{outcome}\n\n"
            f"✋ Нажали Играю: <b>{len(lob.pressed)}</b>\n✅ В игре: <b>{len(joined)}</b>\n"
            f"📩 Не открыли личку с ботом: <b>{len(nodm)}</b>\n🚪 Передумали и вышли: <b>{len(left)}</b>")
    try:
        await bot.send_message(to, text, parse_mode="HTML")
    except Exception:
        log.warning("Не смог прислать итог набора %s", to)


def can_control(lob: Lobby, user_id: int) -> bool:
    return user_id == lob.host_id or user_id in config.OWNER_IDS
