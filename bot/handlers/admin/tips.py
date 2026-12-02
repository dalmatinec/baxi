"""Админка → Реклама → 💡 Подсказки Бакси: список подсказок, добавить, убрать, посмотреть, сколько раз в день."""

import html as _html

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from bot import db
from bot.handlers.admin.ads import BUTTONS_HINT
from bot.handlers.admin.common import BACK_MENU, kb, show
from bot.services import tips
from bot.textutil import esc, parse_buttons, short

router = Router(name="admin-tips")


class TipEdit(StatesGroup):
    text = State()
    buttons = State()


async def _list(target) -> None:
    items = await tips.load()
    n = await tips.per_day()
    lines = [f"{i + 1}. {esc(short(_html.unescape(_strip(t['html'])), 70))}" + (" 🔘" if t.get("buttons") else "")
             + (" 🎙" if t.get("voice") else "") for i, t in enumerate(items)]
    text = ("💡 <b>Подсказки Бакси</b>\n\nБакси сам пишет их в живых чатах (где включены деньги и Жизнь) "
            "с 12 до 22 часов, по кругу. 🔘 с кнопкой, 🎙 только где включён голос.\n\n"
            f"Сейчас: <b>{n if n else 'выключены'}</b>{' раза в день на чат' if n else ''}\n\n"
            + ("\n".join(lines) or "Пусто"))
    rows = [[(("✓ " if n == v else "") + (str(v) if v else "выкл"), f"tip:n:{v}") for v in (0, 1, 2, 3, 4)],
            [("➕ Добавить", "tip:add", "success"), ("↩️ Как было", "tip:reset")]]
    rows += [[(f"👁 {i + 1}", f"tip:v:{i}"), (f"🗑 {i + 1}", f"tip:d:{i}")] for i in range(len(items))]
    rows.append([("⬅️ Реклама", "sec:ads"), BACK_MENU])
    await show(target, text, kb(rows))


def _strip(html: str) -> str:
    import re
    return re.sub(r"<[^>]+>", "", html or "")


@router.callback_query(F.data == "tip:list")
async def cb_list(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await _list(cb)


@router.callback_query(F.data.startswith("tip:n:"))
async def cb_freq(cb: CallbackQuery) -> None:
    await db.kv_set("tips_per_day", cb.data[6:])
    await _list(cb)


@router.callback_query(F.data == "tip:reset")
async def cb_reset(cb: CallbackQuery) -> None:
    await db.kv_set("tips", "")
    await cb.answer("вернул стандартные подсказки")
    await _list(cb)


@router.callback_query(F.data.startswith("tip:d:"))
async def cb_delete(cb: CallbackQuery) -> None:
    items = await tips.load()
    i = int(cb.data[6:])
    if 0 <= i < len(items):
        items.pop(i)
        await tips.save(items)
    await _list(cb)


@router.callback_query(F.data.startswith("tip:v:"))
async def cb_view(cb: CallbackQuery, bot: Bot) -> None:
    items = await tips.load()
    i = int(cb.data[6:])
    if not 0 <= i < len(items):
        return await cb.answer()
    await cb.answer()
    await tips.send(bot, {"chat_id": cb.from_user.id}, items[i])


@router.callback_query(F.data == "tip:add")
async def cb_add(cb: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(TipEdit.text)
    await show(cb, "✏️ Пришли текст подсказки в стиле Бакси, можно с премиум-эмодзи и жирным. Коротко, 1-2 строки.\n\n"
                   "Например: <i>🤔 А ты знал, что можно поставить стикер в профиль?</i>",
               kb([[("Отмена", "tip:list")]]))


@router.message(TipEdit.text, F.text)
async def on_text(message: Message, state: FSMContext) -> None:
    await state.update_data(html=message.html_text)
    await state.set_state(TipEdit.buttons)
    await message.answer("🔘 Кнопка? Ссылки на бота пиши с {bot}: он подставит себя.\n"
                         "<code>🖼 Поставить стикер - https://t.me/{bot}?start=look</code>\n"
                         "start=look: оформление, start=shop: магазин, start=profile: профиль\n\n" + BUTTONS_HINT,
                         parse_mode="HTML", reply_markup=kb([[("Без кнопки", "tip:nob")], [("Отмена", "tip:list")]]))


async def _store(state: FSMContext, buttons: list) -> None:
    data = await state.get_data()
    items = await tips.load()
    items.append({"html": data["html"], "buttons": buttons})
    await tips.save(items)
    await state.clear()


@router.message(TipEdit.buttons, F.text)
async def on_buttons(message: Message, state: FSMContext) -> None:
    rows, errors = parse_buttons(message.text.replace("{bot}", "BOTNAME"))
    if errors or not rows:
        return await message.answer("Не разобрал:\n" + "\n".join(esc(e) for e in errors[:5]))
    from bot.services.ads import button_icons
    rows = [[[b[0], b[1].replace("BOTNAME", "{bot}"), *b[2:]] for b in row] for row in button_icons(rows, message)]
    await _store(state, rows)
    await message.answer("✅ Подсказка добавлена")
    await _list(message)


@router.callback_query(TipEdit.buttons, F.data == "tip:nob")
async def cb_nob(cb: CallbackQuery, state: FSMContext) -> None:
    await _store(state, [])
    await cb.answer("✅ Подсказка добавлена")
    await _list(cb)
