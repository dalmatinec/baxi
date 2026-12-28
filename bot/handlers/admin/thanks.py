"""🎉 Раздача: /admin → Реклама → 🎉 Раздача. Карточка «Нас уже N!» во все чаты с рекламой и монеты всем,
кто писал в них за 30 дней. Сначала предпросмотр, потом подтверждение. Не чаще раза в сутки."""

import asyncio

from aiogram import Bot, F, Router
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import BufferedInputFile, CallbackQuery, Message

from bot import db
from bot.handlers.admin.common import BACK_MENU, kb, show
from bot.services import thanks

router = Router(name="admin-thanks")


class ThEdit(StatesGroup):
    text = State()


async def _amount() -> int:
    raw = await db.kv_get("thanks_amount")
    return int(raw) if raw and raw.isdigit() else 10000


async def _menu(cb: CallbackQuery) -> None:
    amount = await _amount()
    chats = await thanks.targets()
    people = await thanks.recipients([c["chat_id"] for c in chats])
    reach = await db.reach()
    text = ("🎉 <b>Раздача</b>\n\nКрасивая карточка «Нас уже N!» с благодарностью и кнопкой на сайт во все чаты, где включена реклама, "
            f"и монеты каждому, кто писал в этих чатах за последние {thanks.DAYS} дней (каждому один раз).\n\n"
            f"Участников по последнему подсчёту: {thanks.num(reach['members'])} в {reach['chats']} чатах\n"
            f"Карточка уйдёт в: {len(chats)} чатов\nМонеты получат: {len(people)} человек по {thanks.num(amount)} 💵")
    own = await db.kv_get("thanks_text")
    text += "\nТекст: " + ("свой" if own else "стандартный, цифры подставляются сами")
    await show(cb, text, kb([
        [(f"💵 Сумма: {thanks.num(amount)}", "th:amt"), ("👁 Предпросмотр", "th:view")],
        [("✏️ Текст", "th:txt"), ("↩️ Стандартный", "th:txt0") if own else ("🗑 Удалить", "th:del")],
        *([[("🗑 Удалить", "th:del")]] if own else []),
        [("🎉 Разослать", "th:go", "success")],
        [("⬅️ Автопосты", "ad:list"), BACK_MENU],
    ]))


@router.callback_query(F.data == "th:menu")
async def cb_menu(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await cb.answer()
    await _menu(cb)


@router.callback_query(F.data == "th:txt")
async def cb_text(cb: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(ThEdit.text)
    await cb.answer()
    await show(cb, "✏️ Пришли новый текст под картинкой (можно с жирным, курсивом и премиум-эмодзи). "
                   "Цифры в своём тексте пиши сами, картинка остаётся прежней.", kb([[("Отмена", "th:menu")]]))


@router.message(StateFilter(ThEdit.text), F.text)
async def on_text(message: Message, state: FSMContext) -> None:
    if len(message.text) > 1024:
        return await message.answer("Под картинкой Telegram пускает до 1024 символов. Сократи.")
    await db.kv_set("thanks_text", message.html_text)
    await state.clear()
    await message.answer("✅ Текст сохранён. Глянь в 👁 Предпросмотре.", reply_markup=kb([[("⬅️ Раздача", "th:menu")]]))


@router.callback_query(F.data == "th:txt0")
async def cb_text_default(cb: CallbackQuery) -> None:
    await db.kv_set("thanks_text", "")
    await cb.answer("Вернул стандартный текст")
    await _menu(cb)


@router.callback_query(F.data == "th:del")
async def cb_del(cb: CallbackQuery, state: FSMContext) -> None:
    """Убрать Раздачу из бота совсем."""
    await db.kv_set("thanks_hidden", "1")   # остаётся только отметка, что раздача удалена
    await db.conn().execute("DELETE FROM kv WHERE key IN ('thanks_text', 'thanks_amount') OR key LIKE 'thanks_done:%'")
    await db.conn().commit()
    await cb.answer("Раздача удалена", show_alert=True)
    await state.clear()
    from bot.handlers.admin.common import section
    text, rows = await section("ads")
    await show(cb, text, kb(rows + [[BACK_MENU]]))


@router.callback_query(F.data == "th:amt")
async def cb_amount(cb: CallbackQuery) -> None:
    cur = await _amount()
    steps = list(thanks.AMOUNTS)
    await db.kv_set("thanks_amount", str(steps[(steps.index(cur) + 1) % len(steps)] if cur in steps else steps[0]))
    await cb.answer()
    await _menu(cb)


@router.callback_query(F.data == "th:view")
async def cb_view(cb: CallbackQuery, bot: Bot) -> None:
    await cb.answer("Рисую...")
    img, text, _, _ = await thanks.preview(await _amount())
    if img:
        await bot.send_photo(cb.from_user.id, BufferedInputFile(img, "thanks.jpg"), caption=text, parse_mode="HTML",
                             reply_markup=thanks.site_kb())
    else:
        await bot.send_message(cb.from_user.id, text, parse_mode="HTML", reply_markup=thanks.site_kb())


@router.callback_query(F.data == "th:go")
async def cb_go(cb: CallbackQuery) -> None:
    amount = await _amount()
    chats = await thanks.targets()
    people = await thanks.recipients([c["chat_id"] for c in chats])
    await cb.answer()
    await show(cb, f"🎉 Точно разослать?\n\nКарточка уйдёт в {len(chats)} чатов, {len(people)} человек получат по "
                   f"{thanks.num(amount)} 💵. Отменить потом нельзя.",
               kb([[("✅ Да, разослать", "th:yes", "success"), ("Отмена", "th:menu")]]))


@router.callback_query(F.data == "th:yes")
async def cb_yes(cb: CallbackQuery, bot: Bot) -> None:
    key = "thanks_done:" + db.today()
    if await db.kv_get(key):
        return await cb.answer("Сегодня раздача уже была", show_alert=True)
    await db.kv_set(key, "1")
    await cb.answer("Начал")
    await show(cb, "🎉 Начисляю монеты и рассылаю, это займёт пару минут. Пришлю итог.", kb([[("⬅️ Автопосты", "ad:list")]]))

    async def go():
        sent, people = await thanks.run(bot, await _amount())
        await bot.send_message(cb.from_user.id, f"🎉 Готово: карточка ушла в {sent} чатов, монеты получили {people} человек.")
    asyncio.create_task(go())
