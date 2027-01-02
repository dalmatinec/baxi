"""🎁 Конкурс в админке: /admin → Реклама → 🎁 Конкурс. Создать, запустить, список, победитель, объявить."""

import asyncio
import logging
import random
import time

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot import config, db
from bot.contest import logic, store
from bot.handlers.admin.common import kb, show
from bot.textutil import esc

log = logging.getLogger(__name__)
router = Router(name="contest_admin")
PAGE = 30
NOTE_MAX = 500
DEFAULT = {"prize": "20 USDT", "note": "", "t": 3, "conds": ["channel", "chat", "bot", "site"], "to_channel": 1, "to_chats": 1}
REPEATS = (0, 90, 120, 180)   # 🔁 повтор поста по чатам, минут (0: выкл)


def _ends(d: dict) -> float:
    """Время итогов черновика: своё (custom) или из списка по кругу."""
    return d.get("custom") or logic.ends_from(logic.TIMES[d["t"]])


def _ends_label(d: dict) -> str:
    return logic.when_text(d["custom"]) if d.get("custom") else logic.TIMES[d["t"]]


WHEN_HELP = ("🕘 Пришли время итогов:\n<code>24</code> через 24 часа · <code>3д</code> через 3 дня\n"
             "<code>21:30</code> сегодня (или завтра, если уже прошло)\n<code>завтра 12:00</code> · "
             "<code>31.12 20:00</code>")


def _rep(m: int) -> str:
    return "выкл" if not m else f"{m // 60} ч" if m % 60 == 0 else f"{m / 60:g} ч"


class ContestEdit(StatesGroup):
    prize = State()
    note = State()        # своё сообщение: новый конкурс (note_for=0) или идущий (note_for=id)
    when = State()        # своё время итогов: новый конкурс (draft) или идущий (cid)
    number = State()


def _join_kb(username: str, cid: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
        text="🎁 Участвовать", url=f"https://t.me/{username}?start=cn{cid}", style="success")]])


# ---------- меню ----------

@router.callback_query(F.data == "cs:menu")
async def cb_menu(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await _menu(cb)


async def _menu(target) -> None:
    row = await store.current()
    if row is None:
        return await show(target, "🎁 <b>Конкурсы</b>\n\nПост с кнопкой Участвовать, условия проверяю в личке, "
                                  "список участников у тебя, вечером рандом.\n\nСейчас конкурсов нет.",
                          kb([[("➕ Новый конкурс", "cs:new", "success")], [("⬅️ Автопосты", "ad:list")]]))
    n = await store.count(row["id"])
    last = await store.last_join(row["id"])
    ago = f"{int((time.time() - last) // 60)} мин назад" if last else "пока никого"
    state_line = "идёт" if row["status"] == "open" else "приём закончен"
    note = logic.note_of(row)
    text = (f"🎁 <b>Розыгрыш {esc(row['prize'])}</b> · {state_line}\nИтоги: {logic.when_text(row['ends_at'])}\n"
            + (f"📝 {note}\n" if note else "") + "\n"
            f"👥 Участников: <b>{n}</b>\n🕐 Последний: {ago}\n\n"
            + (f"Для рандома в чате: <code>рандом {n}</code>, потом 🔢 По номеру" if n else ""))
    if row["winner_uid"]:
        w = await store.by_num(row["id"], row["winner_num"])
        text += f"\n\n🏆 Выбран: номер {row['winner_num']}, {esc(w['name'] if w else '')}"
    if row["status"] == "open":
        nxt = row["last_post"] + row["repeat_min"] * 60 - time.time() if row["repeat_min"] else 0
        text += (f"\n\n🔁 Повтор поста по чатам: <b>{_rep(row['repeat_min'])}</b>"
                 + (f", следующий через {max(0, int(nxt // 60))} мин" if row["repeat_min"] else "")
                 + "\n<i>Перед новым постом удаляю свой прошлый в этом чате.</i>")
    rows = [[(f"🔁 Повтор: {_rep(row['repeat_min'])}", "cs:rep"), ("📤 Разослать сейчас", "cs:push")],
            [("📋 Список", "cs:l:0"), ("🎲 Выбрать победителя", "cs:draw", "primary")],
            [("🔢 По номеру", "cs:num"), ("⏹ Закончить приём" if row["status"] == "open" else "▶️ Открыть приём",
                                          "cs:close" if row["status"] == "open" else "cs:open")],
            [("🔍 Проверить подписки", "cs:chk"), ("📢 Пост в канал ещё раз", "cs:repost")],
            [("🕘 Сменить время итогов", "cs:when"), ("📝 Своё сообщение", "cs:note")] if row["status"] == "open" else [],
            [("✖️ Отменить", "cs:cancel", "danger"), ("⬅️ Автопосты", "ad:list")]]
    await show(target, text, kb(rows))


@router.callback_query(F.data == "cs:chk")
async def cb_check_all(cb: CallbackQuery, bot: Bot) -> None:
    """Сколько участников прямо сейчас подписаны на канал и чат."""
    import asyncio
    row = await store.current()
    if row is None:
        return await cb.answer("Конкурса нет", show_alert=True)
    people = await store.members(row["id"])
    await cb.answer("🔍 Проверяю, это займёт немного времени...")
    ok, bad = 0, []
    for m in people:
        done = await logic.check(bot, row, m["user_id"])
        if all(done.get(c, True) for c in ("channel", "chat")):
            ok += 1
        else:
            miss = [n for c, n in (("channel", "канал"), ("chat", "чат")) if not done.get(c, True)]
            bad.append(f"{m['num']}. {esc(m['name'])}: нет {', '.join(miss)}")
        await asyncio.sleep(0.05)
    warn = await logic.can_check(bot)
    head = (f"🔍 <b>Проверка подписок</b>\n\n✅ Выполняют условия: <b>{ok}</b> из {len(people)}\n"
            f"❌ Не подписаны сейчас: <b>{len(bad)}</b>"
            + ("\n\n⚠️ " + "\n⚠️ ".join(warn) if warn else "")
            + "\n<i>При выборе победителя неподписанные пропускаются сами.</i>\n")
    rows = [[(f"📩 Напомнить им ({len(bad)})", "cs:nag", "success")]] if bad and not warn else []
    await show_long(cb, head, bad, kb(rows + [[("🔄 Ещё раз", "cs:chk"), ("⬅️ Конкурс", "cs:menu")]]))


async def nag(bot: Bot, row, force: bool = False) -> tuple[int, int]:
    """Участникам, у кого сейчас не хватает канала или чата, карточка в личку. Без force каждому один раз."""
    import asyncio
    from bot.contest.dm import _keyboard
    sent = failed = 0
    for m in await store.members(row["id"]):
        if m["nagged"] and not force:
            continue
        done = await logic.check(bot, row, m["user_id"])
        if all(done.get(c, True) for c in ("channel", "chat")):
            continue
        text = ("⚠️ <b>Ты ещё не участвуешь</b>\n\nТвой номер в списке есть, но не все условия выполнены. "
                "Без них выиграть нельзя: перед итогами я проверяю каждого.\n\n" + logic.status_text(row, done)
                + "\n\nПодпишись и нажми ✅ Проверить")
        try:
            await bot.send_message(m["user_id"], text, parse_mode="HTML", reply_markup=await _keyboard(row, done))
            sent += 1
        except Exception:
            failed += 1
        await store.set_nagged(row["id"], m["user_id"])
        await asyncio.sleep(0.05)
    return sent, failed


@router.callback_query(F.data == "cs:nag")
async def cb_nag(cb: CallbackQuery, bot: Bot) -> None:
    row = await store.current()
    if row is None or row["status"] != "open":
        return await cb.answer("Приём уже закончен", show_alert=True)
    if await logic.can_check(bot):
        return await cb.answer("Сначала сделай бота админом в канале и чате", show_alert=True)
    await cb.answer("📩 Рассылаю...")
    sent, failed = await nag(bot, row, force=True)
    await show(cb, f"📩 <b>Напоминание отправлено</b>\n\n✅ Дошло: <b>{sent}</b>"
                   + (f"\n❌ Не дошло (заблокировали бота): {failed}" if failed else ""),
               kb([[("🔍 Проверить подписки", "cs:chk"), ("⬅️ Конкурс", "cs:menu")]]))


# ---------- новый конкурс ----------

async def _draft(state: FSMContext) -> dict:
    data = await state.get_data()
    return {**DEFAULT, **data.get("draft", {})}


async def _draft_screen(target, state: FSMContext) -> None:
    d = await _draft(state)
    conds = ", ".join((logic.COND_TEXT[c][:1].lower() + logic.COND_TEXT[c][1:]) for c in store.CONDS if c in d["conds"])
    text = ("🎁 <b>Новый конкурс</b>\n\n"
            f"1. Приз: <b>{esc(d['prize'])}</b>\n2. Итоги: <b>{_ends_label(d)}</b>\n3. Условия: {conds}\n"
            f"4. Своё сообщение: {d['note'] if d.get('note') else 'нет'}\n\n"
            f"Пост: {'в канал' if d['to_channel'] else ''}{' и ' if d['to_channel'] and d['to_chats'] else ''}"
            f"{'по чатам с рекламой' if d['to_chats'] else ''}{'никуда (только ссылка)' if not (d['to_channel'] or d['to_chats']) else ''}")
    mark = lambda c: ("✅ " if c in d["conds"] else "❌ ") + {"channel": "Канал", "chat": "Чат", "site": "Сайт"}[c]  # noqa: E731
    rows = [[("✏️ Приз", "cs:d:prize"), (f"🕘 {_ends_label(d)}", "cs:d:t")],
            [("✏️ Своё время итогов", "cs:d:when"), ("📝 Своё сообщение", "cs:d:note")],
            [(mark("channel"), "cs:d:c:channel"), (mark("chat"), "cs:d:c:chat")],
            [(mark("site"), "cs:d:c:site"), ("👁 Пост", "cs:d:view")],
            [(("✅" if d["to_channel"] else "❌") + " В канал", "cs:d:ch"),
             (("✅" if d["to_chats"] else "❌") + " По чатам", "cs:d:cc")],
            [("🚀 Запустить", "cs:d:go", "success")], [("Отмена", "cs:menu")]]
    await show(target, text, kb(rows))


@router.callback_query(F.data == "cs:new")
async def cb_new(cb: CallbackQuery, state: FSMContext) -> None:
    if await store.current():
        return await cb.answer("Сначала закончи или отмени текущий конкурс", show_alert=True)
    await state.clear()
    await state.update_data(draft=dict(DEFAULT))
    await _draft_screen(cb, state)


@router.callback_query(F.data.startswith("cs:d:"))
async def cb_draft(cb: CallbackQuery, bot: Bot, state: FSMContext) -> None:
    d = await _draft(state)
    what = cb.data[5:]
    if what == "note":
        await state.set_state(ContestEdit.note)
        await state.update_data(note_for=0)
        return await show(cb, NOTE_HELP, kb([[("🗑 Убрать", "cs:note0"), ("Отмена", "cs:back")]]))
    if what == "prize":
        await state.set_state(ContestEdit.prize)
        return await show(cb, "✏️ Пришли приз одной строкой, например: 20 USDT", kb([[("Отмена", "cs:back")]]))
    if what == "when":
        await state.set_state(ContestEdit.when)
        await state.update_data(when_for=0)
        return await show(cb, WHEN_HELP, kb([[("Отмена", "cs:back")]]))
    if what == "t":
        if d.get("custom"):   # было своё время: снова по кругу с первого
            d.pop("custom", None)
        else:
            d["t"] = (d["t"] + 1) % len(logic.TIMES)
    elif what.startswith("c:"):
        c = what[2:]
        d["conds"] = [x for x in d["conds"] if x != c] if c in d["conds"] else d["conds"] + [c]
    elif what == "ch":
        d["to_channel"] = 0 if d["to_channel"] else 1
    elif what == "cc":
        d["to_chats"] = 0 if d["to_chats"] else 1
    elif what == "view":
        fake = {"id": 0, "prize": d["prize"], "ends_at": _ends(d), "note": d.get("note", ""),
                "conds": __import__("json").dumps(d["conds"])}
        me = await bot.me()
        await cb.answer()
        await bot.send_message(cb.from_user.id, logic.post_text(fake), parse_mode="HTML",
                               reply_markup=_join_kb(me.username or "", 0))
        await state.update_data(draft=d)
        return await _draft_screen(cb.message, state)
    elif what == "go":
        return await _launch(cb, bot, state, d)
    await state.update_data(draft=d)
    await cb.answer()
    await _draft_screen(cb, state)


@router.callback_query(F.data == "cs:back")
async def cb_back(cb: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(None)
    await _draft_screen(cb, state)


@router.message(ContestEdit.prize, F.text)
async def on_prize(message: Message, state: FSMContext) -> None:
    d = await _draft(state)
    d["prize"] = message.text.strip()[:60]
    await state.set_state(None)
    await state.update_data(draft=d)
    await _draft_screen(message, state)


NOTE_HELP = ("📝 Пришли своё сообщение для поста, оно встанет под названием розыгрыша.\n"
             "Например: <b>3 победителя по 20$</b>\nМожно жирный и курсив, до 500 символов.")


@router.callback_query(F.data == "cs:note")
async def cb_note_running(cb: CallbackQuery, state: FSMContext) -> None:
    row = await store.current()
    if not row:
        return await cb.answer("Конкурс уже закончился", show_alert=True)
    await state.set_state(ContestEdit.note)
    await state.update_data(note_for=row["id"])
    now = logic.note_of(row)
    await show(cb, NOTE_HELP + (f"\n\nСейчас: {now}" if now else "") + "\n\nНовые посты и повторы выйдут с ним.",
               kb([[("🗑 Убрать", "cs:note0"), ("Отмена", "cs:menu")]]))


@router.callback_query(F.data == "cs:note0")
async def cb_note_clear(cb: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    await state.set_state(None)
    if data.get("note_for"):
        await store.update(data["note_for"], note="")
        await cb.answer("Убрал")
        return await _menu(cb)
    d = await _draft(state)
    d["note"] = ""
    await state.update_data(draft=d)
    await cb.answer("Убрал")
    await _draft_screen(cb, state)


@router.message(ContestEdit.note, F.text)
async def on_note(message: Message, state: FSMContext) -> None:
    note = (message.html_text or "").strip()
    if len(note) > NOTE_MAX:
        return await message.answer(f"Длинно: до {NOTE_MAX} символов, у тебя {len(note)}. Пришли короче")
    data = await state.get_data()
    await state.set_state(None)
    if data.get("note_for"):
        await store.update(data["note_for"], note=note)
        return await _menu(message)
    d = await _draft(state)
    d["note"] = note
    await state.update_data(draft=d)
    await _draft_screen(message, state)


@router.callback_query(F.data == "cs:when")
async def cb_when_running(cb: CallbackQuery, state: FSMContext) -> None:
    """🕘 Сменить время итогов у идущего конкурса."""
    row = await store.current()
    if not row:
        return await cb.answer("Конкурса нет", show_alert=True)
    await state.set_state(ContestEdit.when)
    await state.update_data(when_for=row["id"])
    await show(cb, WHEN_HELP, kb([[("Отмена", "cs:menu")]]))


@router.message(ContestEdit.when, F.text)
async def on_when(message: Message, state: FSMContext) -> None:
    ts = logic.parse_when(message.text)
    if ts is None:
        return await message.answer("Не понял время. Например: 24, 3д, 21:30, завтра 12:00 или 31.12 20:00. "
                                    "Не в прошлом и не дальше 60 дней")
    data = await state.get_data()
    await state.set_state(None)
    if data.get("when_for"):   # идущий конкурс
        await store.update(data["when_for"], ends_at=ts)
        await message.answer(f"🕘 Итоги теперь {logic.when_text(ts)}")
        return await _menu(message)
    d = await _draft(state)
    d["custom"] = ts
    await state.update_data(draft=d)
    await _draft_screen(message, state)


async def _launch(cb: CallbackQuery, bot: Bot, state: FSMContext, d: dict) -> None:
    if await store.current():
        return await cb.answer("Уже идёт конкурс", show_alert=True)
    cid = await store.create(d["prize"], _ends(d), d["conds"], d.get("note", ""))
    row = await store.get(cid)
    await state.clear()
    await cb.answer("🚀 Запущен")
    me = await bot.me()
    html = logic.post_text(row)
    notes = []
    if d["to_channel"]:
        ref = logic.chat_ref((await logic.links())["channel"])
        try:
            sent = await bot.send_message(ref, html, parse_mode="HTML", reply_markup=_join_kb(me.username or "", cid))
            await store.update(cid, channel_msg=f"{sent.chat.id}:{sent.message_id}")
            notes.append(f"📢 Пост в канале {ref}")
        except Exception as exc:
            notes.append(f"⚠️ В канал не отправил ({esc(str(exc)[:80])}): сделай бота админом канала")
    if d["to_chats"]:
        from bot.services import adorders
        url = f"https://t.me/{me.username}?start=cn{cid}"
        oid = await db.create_order(cb.from_user.id, "владелец", "groups", f"Конкурс {d['prize']}", 0, 1, "", "",
                                    html, [[["🎁 Участвовать", url, "success"]]], "paid")
        adorders.spawn(adorders.run_order(bot, await db.get_order(oid)))
        await store.update(cid, repeat_min=120, last_post=time.time())   # 🔁 по умолчанию повтор раз в 2 часа
        notes.append("👥 Рассылка по чатам запущена, итог пришлю отдельно\n🔁 Повтор по чатам раз в 2 часа до итогов")
    warn = await logic.can_check(bot) if ("channel" in d["conds"] or "chat" in d["conds"]) else []
    link = f"https://t.me/{me.username}?start=cn{cid}"
    await bot.send_message(cb.from_user.id, "🚀 <b>Конкурс запущен</b>\n\n" + "\n".join(notes)
                           + (("\n\n⚠️ " + "\n⚠️ ".join(esc(w) for w in warn)) if warn else "")
                           + f"\n\nСсылка для своих постов:\n<code>{link}</code>", parse_mode="HTML")
    await _menu(cb.message)


# ---------- идёт конкурс ----------

async def show_long(cb: CallbackQuery, head: str, lines: list[str], markup) -> None:
    """Весь список одним куском, без листания. Не влезает в одно сообщение (4096): продолжение следующими,
    кнопки под последним."""
    parts, cur = [], head
    for line in lines:
        if len(cur) + len(line) + 1 > 3800:
            parts.append(cur)
            cur = ""
        cur += ("\n" if cur else "") + line
    parts.append(cur)
    if len(parts) == 1:
        return await show(cb, parts[0], markup)
    await show(cb, parts[0], None)
    for i, part in enumerate(parts[1:], 1):
        await cb.message.answer(part, parse_mode="HTML", reply_markup=markup if i == len(parts) - 1 else None)


@router.callback_query(F.data.startswith("cs:l:"))
async def cb_list(cb: CallbackQuery) -> None:
    row = await store.current()
    if row is None:
        return await cb.answer("Конкурса нет", show_alert=True)
    people = await store.members(row["id"])
    lines = [f"{m['num']}. {esc(m['name'])}" + (f" @{esc(m['username'])}" if m["username"] else "") for m in people]
    await cb.answer("📋 Список ниже: перешли его в чат")
    # отдельными сообщениями без кнопок, чтобы переслать в чат как есть; меню конкурса остаётся на месте
    parts, cur = [], f"🎁 <b>Розыгрыш {esc(row['prize'])}</b>\n📋 Участники: {len(people)}\n"
    for line in lines or ["Пока никого"]:
        if len(cur) + len(line) + 1 > 3800:
            parts.append(cur)
            cur = ""
        cur += ("\n" if cur else "") + line
    parts.append(cur)
    for part in parts:
        await cb.message.answer(part, parse_mode="HTML")


async def _pick(bot: Bot, row, people: list, exclude: set[int]) -> tuple:
    """Случайный участник, который до сих пор выполняет условия. (участник, сколько отсеяли)."""
    rnd = random.SystemRandom()
    pool = [m for m in people if m["user_id"] not in exclude]
    rnd.shuffle(pool)
    dropped = 0
    for m in pool[:25]:
        done = await logic.check(bot, row, m["user_id"])
        if all(done.get(c, True) for c in ("channel", "chat")):
            return m, dropped
        dropped += 1
    return None, dropped


async def _winner_screen(target, row, m, note: str = "") -> None:
    await show(target, f"🎲 <b>Победитель: номер {m['num']}</b>\n{esc(m['name'])}"
                       + (f" @{esc(m['username'])}" if m["username"] else "") + "\n✅ Подписки на месте" + note,
               kb([[("📢 Объявить в канале", "cs:ann", "success"), ("🔁 Перевыбрать", "cs:redraw")],
                   [("⬅️ Конкурс", "cs:menu")]]))


@router.callback_query(F.data.in_({"cs:draw", "cs:redraw"}))
async def cb_draw(cb: CallbackQuery, bot: Bot) -> None:
    row = await store.current()
    if row is None:
        return await cb.answer("Конкурса нет", show_alert=True)
    people = await store.members(row["id"])
    if not people:
        return await cb.answer("Участников пока нет", show_alert=True)
    await cb.answer("🎲 Выбираю...")
    exclude = {row["winner_uid"]} if cb.data == "cs:redraw" and row["winner_uid"] else set()
    m, dropped = await _pick(bot, row, people, exclude)
    if m is None:
        return await show(cb, "😔 Не нашёл никого, кто до сих пор выполняет условия.", kb([[("⬅️ Конкурс", "cs:menu")]]))
    await store.update(row["id"], winner_uid=m["user_id"], winner_num=m["num"], status="closed")
    await _winner_screen(cb, await store.get(row["id"]), m, f"\n\n<i>Отписались и пропущены: {dropped}</i>" if dropped else "")


@router.callback_query(F.data == "cs:num")
async def cb_num(cb: CallbackQuery, state: FSMContext) -> None:
    row = await store.current()
    if row is None:
        return await cb.answer("Конкурса нет", show_alert=True)
    await state.set_state(ContestEdit.number)
    await show(cb, f"🔢 Пришли номер, который выпал в рандоме (от 1 до {await store.count(row['id'])})",
               kb([[("Отмена", "cs:menu")]]))


@router.message(ContestEdit.number, F.text)
async def on_number(message: Message, bot: Bot, state: FSMContext) -> None:
    row = await store.current()
    if row is None or not message.text.strip().isdigit():
        return await message.answer("Пришли номер цифрами")
    m = await store.by_num(row["id"], int(message.text.strip()))
    if m is None:
        return await message.answer("Такого номера в списке нет")
    done = await logic.check(bot, row, m["user_id"])
    await state.clear()
    if not all(done.get(c, True) for c in ("channel", "chat")):
        return await message.answer(f"❌ Номер {m['num']} ({esc(m['name'])}) отписался от канала или чата. "
                                    "Сделай рандом ещё раз.", parse_mode="HTML",
                                    reply_markup=kb([[("🔢 Другой номер", "cs:num"), ("⬅️ Конкурс", "cs:menu")]]))
    await store.update(row["id"], winner_uid=m["user_id"], winner_num=m["num"], status="closed")
    await _winner_screen(message, row, m)


@router.callback_query(F.data == "cs:ann")
async def cb_announce(cb: CallbackQuery, bot: Bot) -> None:
    row = await store.current()
    if row is None or not row["winner_uid"]:
        return await cb.answer("Сначала выбери победителя", show_alert=True)
    m = await store.by_num(row["id"], row["winner_num"])
    n = await store.count(row["id"])
    from bot.textutil import mention
    text = (f"🏆 <b>Итоги розыгрыша {esc(row['prize'])}</b>\n\nУчастников: {n}\n"
            f"Победитель: {mention(m['user_id'], m['name'])} (номер {m['num']}) 🎉\n\nСпасибо всем! Следующий конкурс скоро 😼")
    ref = logic.chat_ref((await logic.links())["channel"])
    posted = False
    if ref:
        try:
            await bot.send_message(ref, text, parse_mode="HTML")
            posted = True
        except Exception as exc:
            log.info("Конкурс: итоги в канал не ушли: %s", exc)
    from bot.contest import dm
    try:
        await bot.send_message(m["user_id"], f"🎉 <b>Поздравляю, ты выиграл {esc(row['prize'])}!</b>\n\n"
                                             "Пришли сюда одним сообщением адрес кошелька USDT (TON или TRC20).",
                               parse_mode="HTML")
        dm.wait_wallet(m["user_id"], row["id"])
        wrote = "✉️ Победителю написал за адресом USDT"
    except Exception:
        wrote = "⚠️ Победителю написать не смог (не открывал бота): свяжись сам"
    await store.update(row["id"], status="done")
    await cb.answer()
    await show(cb, ("📢 Итоги опубликованы в канале\n" if posted else "⚠️ В канал не отправил, текст ниже\n")
               + wrote + "\n\n" + text, kb([[("⬅️ Автопосты", "ad:list")]]))


@router.callback_query(F.data.in_({"cs:close", "cs:open"}))
async def cb_close(cb: CallbackQuery, state: FSMContext) -> None:
    row = await store.current()
    if row is None:
        return await cb.answer()
    await store.update(row["id"], status="closed" if cb.data == "cs:close" else "open", notified=1)
    await cb.answer("Приём закрыт" if cb.data == "cs:close" else "Приём снова открыт")
    await _menu(cb)


@router.callback_query(F.data == "cs:repost")
async def cb_repost(cb: CallbackQuery, bot: Bot) -> None:
    row = await store.current()
    if row is None:
        return await cb.answer()
    ref = logic.chat_ref((await logic.links())["channel"])
    me = await bot.me()
    try:
        await bot.send_message(ref, logic.post_text(row, await store.count(row["id"])), parse_mode="HTML",
                               reply_markup=_join_kb(me.username or "", row["id"]))
        await cb.answer("📢 Отправил в канал", show_alert=True)
    except Exception:
        await cb.answer("Не отправил: бот должен быть админом канала", show_alert=True)


@router.callback_query(F.data == "cs:cancel")
async def cb_cancel(cb: CallbackQuery) -> None:
    await show(cb, "✖️ Отменить конкурс? Список участников останется в базе, но приём закроется навсегда.",
               kb([[("Да, отменить", "cs:cancel!", "danger"), ("Нет", "cs:menu")]]))


@router.callback_query(F.data == "cs:cancel!")
async def cb_cancel_yes(cb: CallbackQuery) -> None:
    row = await store.current()
    if row:
        await store.update(row["id"], status="cancelled")
    await cb.answer("Конкурс отменён")
    await _menu(cb)


@router.callback_query(F.data.startswith("cs:paid:"))
async def cb_paid(cb: CallbackQuery, bot: Bot) -> None:
    row = await store.get(int(cb.data.split(":")[2]))
    if row is None:
        return await cb.answer()
    await store.update(row["id"], paid=1)
    try:
        await bot.send_message(row["winner_uid"], f"✅ Приз {esc(row['prize'])} выплачен! Спасибо за участие 🎉",
                               parse_mode="HTML")
    except Exception:
        pass
    await cb.answer("✅ Отмечено, победителю написал", show_alert=True)
    try:
        await cb.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass


# ---------- 🔁 повтор поста по чатам ----------

async def push(bot: Bot, row) -> int:
    """Пост о конкурсе во все чаты с рекламой: прошлый свой пост в чате удаляем, ставим новый. Сколько отправлено."""
    from bot.services.ads import send_ad
    me = await bot.me()
    url = f"https://t.me/{me.username}?start=cn{row['id']}"
    ad = {"media_kind": "", "file_id": "", "text_html": logic.post_text(row, await store.count(row["id"])),
          "buttons": [[["🎁 Участвовать", url, "success"]]]}
    old = await store.post_ids(row["id"])
    sent = 0
    for chat in [c for c in await db.list_chats() if c["ads"]]:
        cid = chat["chat_id"]
        if cid in old:
            try:
                await bot.delete_message(cid, old[cid])
            except Exception:
                pass
        try:
            await store.save_post(row["id"], cid, await send_ad(bot, ad, cid))
            sent += 1
        except Exception as exc:
            log.info("Конкурс: пост в %s не ушёл: %s", cid, exc)
        await asyncio.sleep(0.1)   # не упираемся в лимиты Telegram
    await store.update(row["id"], last_post=time.time())
    return sent


@router.callback_query(F.data == "cs:rep")
async def cb_repeat(cb: CallbackQuery) -> None:
    row = await store.current()
    if row is None:
        return await cb.answer()
    cur = row["repeat_min"] if row["repeat_min"] in REPEATS else 0
    nxt = REPEATS[(REPEATS.index(cur) + 1) % len(REPEATS)]
    await store.update(row["id"], repeat_min=nxt, last_post=time.time())   # первый повтор через выбранный срок
    await cb.answer(f"🔁 Повтор: {_rep(nxt)}")
    await _menu(cb)


@router.callback_query(F.data == "cs:push")
async def cb_push(cb: CallbackQuery, bot: Bot) -> None:
    row = await store.current()
    if row is None or row["status"] != "open":
        return await cb.answer("Приём закрыт", show_alert=True)
    await cb.answer("📤 Рассылаю...")
    n = await push(bot, row)
    await bot.send_message(cb.from_user.id, f"📤 Пост о конкурсе разослан в {n} чатов")
    await _menu(cb.message)


# ---------- время вышло: закрыть приём и написать владельцу ----------

NAG_EVERY = 15 * 60   # раз в 15 минут сам напоминает новым неподписанным участникам


async def run_scheduler(bot: Bot) -> None:
    last_nag = 0.0
    while True:
        try:
            if time.time() - last_nag >= NAG_EVERY:
                last_nag = time.time()
                row = await store.current()
                if row and row["status"] == "open" and not await logic.can_check(bot):
                    sent, failed = await nag(bot, row)
                    if sent or failed:
                        log.info("Конкурс %s: напомнил неподписанным %s, не дошло %s", row["id"], sent, failed)
            for row in await store.repeat_due():
                n = await push(bot, row)
                log.info("Конкурс %s: повтор поста в %s чатов", row["id"], n)
            for row in await store.due():
                await store.update(row["id"], status="closed", notified=1)
                n = await store.count(row["id"])
                for owner in config.OWNER_IDS:
                    try:
                        await bot.send_message(owner, f"⏰ <b>Розыгрыш {esc(row['prize'])}</b>: приём закончен\n"
                                                      f"👥 Участников: <b>{n}</b>\n\nРандом в чате: <code>рандом {n}</code>"
                                                      " или выбери победителя кнопкой.", parse_mode="HTML",
                                               reply_markup=kb([[("🎁 Открыть конкурс", "cs:menu", "success")]]))
                    except Exception:
                        pass
        except Exception:
            log.exception("Конкурс: проверка времени")
        await asyncio.sleep(60)
