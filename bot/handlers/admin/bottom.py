"""Супер-админка → Экраны и тексты → ⌨️ Нижнее меню: кнопки под полем ввода в личке (bot/services/bottom.py).
У каждой кнопки: название, цвет по кругу, премиум-эмодзи. Куда ведёт кнопка, не меняется.
Люди видят новые названия после /start; у кого старое меню, кнопки продолжают работать."""

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from bot.handlers.admin.common import BACK_MENU, kb, show
from bot.handlers.admin.screens import STYLE_NAMES, STYLES
from bot.services import bottom
from bot.textutil import esc

router = Router(name="admin-bottom")


class BottomEdit(StatesGroup):
    text = State()
    emoji = State()


def _emoji_state(b: dict) -> str:
    if b.get("emoji"):
        return "свой премиум"
    return "из набора" if bottom.icon_for(b["text"])[0] else "нет"


async def _list(target) -> None:
    rows = [[(f"{i + 1}. {b['text']}", f"bm:o:{i}")] for i, b in enumerate(bottom.ITEMS)]
    rows.append([("↩️ Вернуть как было", "bm:r", "danger")])
    rows.append([("⬅️ Экраны", "se:list"), BACK_MENU])
    await show(target, "⌨️ <b>Нижнее меню</b>\n\nКнопки под полем ввода в личке, видны всегда. Нажми кнопку, "
                       "чтобы поменять название, цвет или премиум-эмодзи.\n\nНовые названия люди увидят после "
                       "/start. У кого старое меню, кнопки всё равно работают.", kb(rows))


async def _card(target, i: int) -> None:
    if i >= len(bottom.ITEMS):
        return await _list(target)
    b = bottom.ITEMS[i]
    text = (f"⌨️ <b>Кнопка {i + 1}</b>\n\n"
            f"Название: {esc(b['text'])}\n"
            f"Ведёт: {bottom.ACTION_NAMES.get(b['action'], b['action'])}\n"
            f"Цвет: {STYLE_NAMES.get(b.get('style', ''), 'обычная')}\n"
            f"Премиум-эмодзи: {_emoji_state(b)}")
    await show(target, text, kb([
        [("✏️ Название", f"bm:t:{i}"), (f"🎨 {STYLE_NAMES.get(b.get('style', ''), 'обычная')}", f"bm:c:{i}")],
        [("✨ Эмодзи", f"bm:e:{i}")],
        [("⬅️ Нижнее меню", "bm:list"), BACK_MENU],
    ]))


async def _update(i: int, **changes) -> None:
    items = [dict(b) for b in bottom.ITEMS]
    if i < len(items):
        items[i].update(changes)
        await bottom.save(items)


@router.callback_query(F.data == "bm:list")
async def cb_list(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await _list(cb)


@router.callback_query(F.data == "bm:r")
async def cb_reset(cb: CallbackQuery) -> None:
    await bottom.reset()
    await cb.answer("Нижнее меню как было")
    await _list(cb)


@router.callback_query(F.data.startswith("bm:o:"))
async def cb_open(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await _card(cb, int(cb.data[5:]))


@router.callback_query(F.data.startswith("bm:c:"))
async def cb_color(cb: CallbackQuery) -> None:
    i = int(cb.data[5:])
    if i < len(bottom.ITEMS):
        cur = bottom.ITEMS[i].get("style", "")
        await _update(i, style=STYLES[(STYLES.index(cur) + 1) % len(STYLES)] if cur in STYLES else "")
    await _card(cb, i)


@router.callback_query(F.data.startswith("bm:t:"))
async def cb_text(cb: CallbackQuery, state: FSMContext) -> None:
    i = int(cb.data[5:])
    await state.set_state(BottomEdit.text)
    await state.update_data(i=i)
    await show(cb, "✏️ Пришли новое название кнопки, коротко, до 30 символов. Обычный эмодзи в начале можно: "
                   "если он есть в наборе премиум-эмодзи, на кнопке будет анимированный.",
               kb([[("Отмена", f"bm:o:{i}")]]))


@router.message(BottomEdit.text, F.text)
async def on_text(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    text = " ".join(message.text.split())[:30]
    if any(text.lower() == b["text"].lower() for j, b in enumerate(bottom.ITEMS) if j != data["i"]):
        return await message.answer("Такое название уже есть у другой кнопки, пришли другое.")
    await state.clear()
    await _update(data["i"], text=text)
    await _card(message, data["i"])


@router.callback_query(F.data.startswith("bm:e:"))
async def cb_emoji(cb: CallbackQuery, state: FSMContext) -> None:
    i = int(cb.data[5:])
    await state.set_state(BottomEdit.emoji)
    await state.update_data(i=i)
    await show(cb, "✨ Пришли сообщение с одним <b>премиум-эмодзи</b>, оно встанет на кнопку перед текстом. "
                   "Работает, если у владельца бота есть Telegram Premium.\n\nПришли - чтобы брать эмодзи из набора "
                   "автоматически.", kb([[("Отмена", f"bm:o:{i}")]]))


@router.message(BottomEdit.emoji)
async def on_emoji(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    if (message.text or "").strip() == "-":
        emoji = ""
    else:
        found = [e.custom_emoji_id for e in (message.entities or []) if e.type == "custom_emoji"]
        if not found:
            return await message.answer("Не вижу премиум-эмодзи в сообщении. Пришли его или -.")
        emoji = found[0]
    await state.clear()
    await _update(data["i"], emoji=emoji)
    await _card(message, data["i"])
