"""Запуск больших игр в чате и кнопки лобби.

Витрина: /play или /baksi → Игры (слово «игры» и /games не трогаем, /games это игры с записью); «аукцион» /auction, «детектив» /detective,
«последний день» /survival: сразу лобби. Работает, если в чате включены игры (Фишки → Игры)."""

import re

from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery, Message

from bot import config, db, play
from bot.play.core import lobby as lb
from bot.services import perms
from bot.textutil import esc, full_name

router = Router(name="play")
GROUPS = {"group", "supergroup"}


def _norm(text: str) -> str:
    t = (text or "").lower().replace("ё", "е").strip()
    t = re.sub(r"@\w+", "", t)
    return re.sub(r"[!?.\s]+$", "", t).strip()


def _which(text: str) -> str | None:
    t = _norm(text)
    if t == "/play":   # витрина только командой: слово «игры» и /games не трогаем (/games: игры с записью)
        return "menu"
    for m in play.games():
        if t in m.INFO["words"]:
            return m.INFO["key"]
    return None


async def play_filter(message: Message, chat_row=None) -> dict | bool:
    if chat_row is None or not chat_row["games"] or not chat_row["biggames"] or chat_row["free"] or config.LITE:
        return False   # 💳 большие игры по подписке: в бесплатном чате слово просто не срабатывает
    key = _which(message.text or "")
    return {"what": key} if key else False


async def showcase() -> tuple[str, object]:
    lines = ["🎮 <b>Игры Бакси</b>\n"]
    rows, line = [], []
    for m in play.games():
        if hasattr(m, "settings") and not (await m.settings()).get("on", 1):
            continue   # выключенную владельцем игру не показываем
        i = m.INFO
        lines.append(f"{i['emoji']} <b>{esc(i['title'])}</b>: {i['min']}-{i['max']} чел., {i['time']}")
        line.append((f"{i['emoji']} {i['button']}", f"pl:i:{i['key']}", "primary"))
        if len(line) == 2:
            rows.append(line)
            line = []
    if line:
        rows.append(line)
    lines.append("\n<i>Быстрые игры: викторина, кости, слоты. Все команды: /baksi</i>")
    return "\n".join(lines), lb.kb(rows)


def info_card(m) -> tuple[str, object]:
    i = m.INFO
    text = (f"{i['emoji']} <b>{esc(i['title'])}</b>\n\n{i['about']}\n\n"
            f"👥 {i['min']}-{i['max']} игроков · ⏱ {i['time']}\n<i>Начать может любой участник.</i>")
    return text, lb.kb([[("▶️ Играть", f"pl:o:{i['key']}", "success"), ("📖 Правила", f"pl:rr:{i['key']}", "primary")],
                        [("⬅️ Все игры", "pl:menu")]])


def rules_text(m) -> str:
    i = m.INFO
    return f"📖 <b>{esc(i['title'])}: как играть</b>\n\n" + "\n".join(i["rules"])


async def _open(bot: Bot, chat_id: int, title: str, m, user, thread=None) -> str | None:
    from bot.play.core import store
    await store.ensure()
    if hasattr(m, "settings") and not (await m.settings()).get("on", 1):
        return f"{m.INFO['emoji']} {m.INFO['title']} сейчас выключен владельцем."
    return await lb.open_lobby(bot, chat_id, title, m, user.id, full_name(user.first_name, user.last_name,
                                                                             user.username), thread)


_STOP_RE = re.compile(r"^\s*(стоп игра|стоп игру|стоп детектив|остановить игру|/stopplay(@\w+)?)\s*$", re.I)


def _stop_filter(message: Message) -> bool:
    return bool(_STOP_RE.match(message.text or "")) and lb.get(message.chat.id) is not None


@router.message(F.chat.type.in_(GROUPS), F.text, _stop_filter)
async def on_stop(message: Message, bot: Bot) -> None:
    """⏹ стоп игра: организатор, админ чата или владелец бота останавливают большую игру."""
    lob = lb.get(message.chat.id)
    uid = message.from_user.id if message.from_user else 0
    if lob is None or not (uid in config.OWNER_IDS or lb.can_control(lob, uid)
                           or await perms.is_real_admin_id(bot, message.chat.id, uid)):
        return
    who = "админ" if uid not in config.OWNER_IDS else "владелец бота"
    await lb.stop(bot, lob, who)


@router.message(F.chat.type.in_(GROUPS), F.text, play_filter)
async def on_word(message: Message, bot: Bot, what: str, chat_row) -> None:
    if what == "menu":
        text, markup = await showcase()
        await message.reply(text, parse_mode="HTML", reply_markup=markup)
        return
    m = play.game(what)
    if m is None:
        return
    thread = message.message_thread_id if message.is_topic_message else None
    err = await _open(bot, message.chat.id, message.chat.title or "", m, message.from_user, thread)
    if err:
        await message.reply(err)


@router.callback_query(F.data == "pl:menu")
async def cb_menu(cb: CallbackQuery) -> None:
    text, markup = await showcase()
    await cb.answer()
    try:
        await cb.message.edit_text(text, parse_mode="HTML", reply_markup=markup)
    except Exception:
        pass


@router.callback_query(F.data.startswith("pl:i:"))
async def cb_info(cb: CallbackQuery) -> None:
    m = play.game(cb.data.split(":")[2])
    if m is None:
        return await cb.answer()
    text, markup = info_card(m)
    await cb.answer()
    try:
        await cb.message.edit_text(text, parse_mode="HTML", reply_markup=markup)
    except Exception:
        pass


@router.callback_query(F.data.startswith("pl:rr:"))
async def cb_rules_card(cb: CallbackQuery) -> None:
    m = play.game(cb.data.split(":")[2])
    if m is None:
        return await cb.answer()
    await cb.answer()
    _, markup = info_card(m)
    try:
        await cb.message.edit_text(rules_text(m), parse_mode="HTML", reply_markup=markup)
    except Exception:
        pass


@router.callback_query(F.data.startswith("pl:o:"))
async def cb_open(cb: CallbackQuery, bot: Bot) -> None:
    m = play.game(cb.data.split(":")[2])
    if m is None or cb.message is None or cb.message.chat.type not in GROUPS:
        return await cb.answer("Игры запускаются в чате", show_alert=True)
    chat = await db.get_chat(cb.message.chat.id)
    if chat is None or not chat["games"] or not chat["biggames"]:
        return await cb.answer("Большие игры в этом чате выключены. Включает админ: /settings → Фишки → Игры",
                               show_alert=True)
    if chat["free"]:
        return await cb.answer("🔒 Большие игры доступны по подписке. Подключает админ в настройках чата",
                               show_alert=True)
    thread = cb.message.message_thread_id if cb.message.is_topic_message else None
    err = await _open(bot, cb.message.chat.id, cb.message.chat.title or "", m, cb.from_user, thread)
    await cb.answer(err or "Лобби открыто 👇", show_alert=bool(err))


def _lobby(cb: CallbackQuery) -> "lb.Lobby | None":
    try:
        return lb.get(int(cb.data.split(":")[2]))
    except ValueError:
        return None


@router.callback_query(F.data.startswith("pl:j:"))
async def cb_join(cb: CallbackQuery, bot: Bot) -> None:
    lob = _lobby(cb)
    if lob is None:
        return await cb.answer("Эта игра уже закончилась", show_alert=True)
    res = await lb.join(bot, lob, cb.from_user.id, full_name(cb.from_user.first_name, cb.from_user.last_name,
                                                             cb.from_user.username))
    if res == "dm":
        me = await bot.me()
        return await cb.answer(url=f"https://t.me/{me.username}?start=pj{abs(lob.chat_id)}")
    await cb.answer(res)


@router.callback_query(F.data.startswith("pl:r:"))
async def cb_rules(cb: CallbackQuery, bot: Bot) -> None:
    lob = _lobby(cb)
    if lob is None:
        return await cb.answer()
    if lob.rules_shown:
        return await cb.answer("Правила уже выше в чате 👆")
    lob.rules_shown = True
    await cb.answer()
    await lob.send(bot, rules_text(lob.game), reply_to=lob.message_id)


@router.callback_query(F.data.startswith(("pl:go:", "pl:x:")))
async def cb_control(cb: CallbackQuery, bot: Bot) -> None:
    lob = _lobby(cb)
    if lob is None or lob.state != "lobby":
        return await cb.answer("Игра уже идёт или закончилась")
    allowed = lb.can_control(lob, cb.from_user.id) or await perms.is_real_admin_id(bot, lob.chat_id, cb.from_user.id)
    if not allowed:
        return await cb.answer("Это может организатор или админ чата", show_alert=True)
    if cb.data.startswith("pl:x:"):
        await cb.answer("Отменено")
        return await lb.cancel(bot, lob, "Организатор отменил игру.")
    need = 1 if cb.from_user.id in config.OWNER_IDS else lob.info["min"]   # владелец может проверить игру один
    if len(lob.players) < need:
        return await cb.answer(f"Игроков нужно минимум: {lob.info['min']}, сейчас {len(lob.players)}",
                               show_alert=True)
    await cb.answer("Поехали!")
    await lb.start(bot, lob)


async def join_from_dm(bot: Bot, message: Message, arg: str) -> bool:
    """/start pj<чат>: человек открыл личку по кнопке ✋ Играю. Сразу добавляем в игру."""
    try:
        lob = lb.find_abs(int(arg))
    except ValueError:
        lob = None
    if lob is None or lob.state != "lobby":
        await message.answer("Эта игра уже началась или закончилась. Жди следующую в чате 🎮")
        return True
    u = message.from_user
    if u.id in lob.players:
        await message.answer("Ты уже в игре ✅ Возвращайся в чат")
        return True
    res = await lb.join(bot, lob, u.id, full_name(u.first_name, u.last_name, u.username))
    if res not in ("Ты в игре ✅",):
        await message.answer(res if res != "dm" else "Не получилось, попробуй ещё раз в чате")
    return True


@router.callback_query(F.data == "pl:dm")
async def cb_dm_games(cb: CallbackQuery) -> None:
    """🎮 Игры из главного меню лички: какие есть и как запустить в чате."""
    text, _ = await showcase()
    rows, line = [], []
    for m in play.games():
        line.append((f"{m.INFO['emoji']} {m.INFO['button']}", f"pl:dmi:{m.INFO['key']}", "primary"))
        if len(line) == 2:
            rows.append(line)
            line = []
    if line:
        rows.append(line)
    rows.append([("⬅️ Меню", "sc:start")])
    text = text.replace("Все команды: /baksi", "Запускаются в чате, где есть Бакси")
    await cb.answer()
    await _dm_show(cb, text + "\n\nНапиши в чате название игры, например <b>детектив</b>, или /play.", lb.kb(rows))


@router.callback_query(F.data.startswith("pl:dmi:"))
async def cb_dm_info(cb: CallbackQuery) -> None:
    m = play.game(cb.data.split(":")[2])
    if m is None:
        return await cb.answer()
    i = m.INFO
    words = sorted(w for w in i["words"] if not w.startswith("/"))
    cmd = next((w for w in sorted(i["words"]) if w.startswith("/")), "")
    text = (rules_text(m) + f"\n\n👥 {i['min']}-{i['max']} игроков · ⏱ {i['time']}\n"
            f"▶️ Как начать: напиши в чате <b>{esc(words[0]) if words else ''}</b> или {cmd}")
    await cb.answer()
    await _dm_show(cb, text, lb.kb([[("⬅️ Игры", "pl:dm"), ("🏠 Меню", "sc:start")]]))


async def _dm_show(cb: CallbackQuery, text: str, markup) -> None:
    """В личке экран меню может быть с картинкой: тогда удаляем его и шлём текст."""
    if cb.message.photo or cb.message.caption is not None:
        try:
            await cb.message.delete()
        except Exception:
            pass
        await cb.message.answer(text, parse_mode="HTML", reply_markup=markup)
        return
    try:
        await cb.message.edit_text(text, parse_mode="HTML", reply_markup=markup)
    except Exception as exc:
        if "not modified" not in str(exc):
            await cb.message.answer(text, parse_mode="HTML", reply_markup=markup)
