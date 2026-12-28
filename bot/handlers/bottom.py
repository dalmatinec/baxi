"""⌨️ Нажатия нижнего меню в личке (логика и защита в bot/services/bottom.py).

Стоит первым среди разделов: кнопка внизу срабатывает, даже если человек был посреди анкеты (ввод ника,
сообщение в поддержку). Анкета при этом отменяется. Нажатие человека удаляется, прошлый экран тоже,
новый экран приходит одним сообщением. В группах не работает."""

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot.services import bottom

router = Router(name="bottom")


def _filter(message: Message) -> bool:
    return message.chat.type == "private" and bottom.match(message.text or "") is not None


@router.message(F.text, _filter)
async def on_press(message: Message, bot: Bot, state: FSMContext) -> None:
    item = bottom.match(message.text or "")
    uid = message.from_user.id
    try:
        await message.delete()   # само нажатие в личке не нужно
    except Exception:
        pass
    if item is None or bottom.busy(uid) or not bottom.allow(uid, "b:" + item["action"]):
        return
    async with bottom.hold(uid):
        await state.clear()
        await bottom.clear_screen(bot, message.chat.id)
        await run(bot, message, item["action"], state)


async def run(bot: Bot, message: Message, action: str, state: FSMContext) -> None:
    from bot.services import menu
    if action == "pf:home":
        from bot.handlers.economy.profile import open_profile
        return await open_profile(message)
    if action == "rf:menu:s":
        from bot.handlers.extras import ref_screen
        text, markup = await ref_screen(message.from_user.id, bot, "s")
        return await message.answer(text, parse_mode="HTML", reply_markup=markup)
    if action == "act:mychats":
        from bot.handlers.chatadmin import show_list
        return await show_list(bot, message)
    if action == "act:support":
        from bot.handlers.private import SupportWrite
        await state.set_state(SupportWrite.message)
        await state.update_data(topic="")
        return await menu.show(bot, message, "support")
    await menu.show(bot, message, action[7:] if action.startswith("screen:") else "start")


class ButtonGuard:
    """Защита инлайн-кнопок в личке: одно действие за раз, повтор того же клика и долбёжка молча пропускаются
    (крутилка на кнопке сразу гаснет). В группах кнопки игр и настроек работают как раньше."""

    async def __call__(self, handler, event: CallbackQuery, data: dict):
        msg = event.message
        if msg is None or msg.chat.type != "private" or event.from_user is None:
            return await handler(event, data)
        uid = event.from_user.id
        if bottom.busy(uid) or not bottom.allow(uid, "c:" + (event.data or "")):
            try:
                await event.answer()
            except Exception:
                pass
            return None
        async with bottom.hold(uid):
            return await handler(event, data)
