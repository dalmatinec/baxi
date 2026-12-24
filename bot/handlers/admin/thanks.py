"""🎉 Раздача: /admin → Реклама → 🎉 Раздача. Карточка «Нас уже N!» во все чаты с рекламой и монеты всем,
кто писал в них за 30 дней. Сначала предпросмотр, потом подтверждение. Не чаще раза в сутки."""

import asyncio

from aiogram import Bot, F, Router
from aiogram.types import BufferedInputFile, CallbackQuery

from bot import db
from bot.handlers.admin.common import BACK_MENU, kb, show
from bot.services import thanks

router = Router(name="admin-thanks")


async def _amount() -> int:
    raw = await db.kv_get("thanks_amount")
    return int(raw) if raw and raw.isdigit() else 10000


async def _menu(cb: CallbackQuery) -> None:
    amount = await _amount()
    chats = await thanks.targets()
    people = await thanks.recipients([c["chat_id"] for c in chats])
    reach = await db.reach()
    text = ("🎉 <b>Раздача</b>\n\nКрасивая карточка «Нас уже N!» с благодарностью и кнопкой на сайт во все чаты, "
            f"и монеты каждому, кто писал в этих чатах за последние {thanks.DAYS} дней (каждому один раз).\n\n"
            f"Участников по последнему подсчёту: {thanks.num(reach['members'])} в {reach['chats']} чатах\n"
            f"Карточка уйдёт в: {len(chats)} чатов\nМонеты получат: {len(people)} человек по {thanks.num(amount)} 💵")
    await show(cb, text, kb([
        [(f"💵 Сумма: {thanks.num(amount)}", "th:amt"), ("👁 Предпросмотр", "th:view")],
        [("🎉 Разослать", "th:go", "success")],
        [("⬅️ Реклама", "sec:ads"), BACK_MENU],
    ]))


@router.callback_query(F.data == "th:menu")
async def cb_menu(cb: CallbackQuery) -> None:
    await cb.answer()
    await _menu(cb)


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
    await show(cb, "🎉 Начисляю монеты и рассылаю, это займёт пару минут. Пришлю итог.", kb([[("⬅️ Реклама", "sec:ads")]]))

    async def go():
        sent, people = await thanks.run(bot, await _amount())
        await bot.send_message(cb.from_user.id, f"🎉 Готово: карточка ушла в {sent} чатов, монеты получили {people} человек.")
    asyncio.create_task(go())
