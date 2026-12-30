"""Личка с ботом для всех: меню-экраны, поддержка. Админка владельца живёт в handlers/admin."""

import logging

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot import config, db
from bot.services import bottom, menu
from bot.textutil import esc, full_name

log = logging.getLogger(__name__)
router = Router(name="private")
router.message.filter(F.chat.type == "private")

START_PAYLOADS = {"rent": "add", "ads": "ads", "wl": "wl", "help": "help", "terms": "terms"}


class SupportWrite(StatesGroup):
    message = State()


@router.message(CommandStart())
async def cmd_start(message: Message, bot: Bot, state: FSMContext, command: CommandObject) -> None:
    await state.clear()
    args = (command.args or "").strip()
    if args == "support":   # кнопка «Поддержка» из постов в чатах
        return await menu.show(bot, message, "support")
    if args == "look":      # подсказки Бакси в чатах: сразу оформление профиля
        from bot.handlers.economy.profile import look_menu
        text, markup = await look_menu(message.from_user)
        return await message.answer(text, parse_mode="HTML", reply_markup=markup)
    if args == "ref":       # 💸 подсказка в чате: сразу экран Пригласить и заработать
        from bot.handlers.extras import ref_screen
        text, markup = await ref_screen(message.from_user.id, bot, "s")
        return await message.answer(text, parse_mode="HTML", reply_markup=markup)
    if args == "order":
        await state.set_state(SupportWrite.message)
        await state.update_data(topic="заказ проекта")
        return await message.answer("💼 <b>Заказать проект</b>\n\nОпиши одним сообщением, что хочешь: бот, сайт, "
                                    "мини-приложение или автоматизацию. Можно с примерами и сроками. "
                                    "Отвечу сюда же.", parse_mode="HTML")
    if args in ("profile", "shop") or args.startswith("coins"):  # ссылки из чатов: профиль и магазин в личке
        from bot.handlers.economy.profile import open_profile, open_shop
        return await (open_shop(message) if args == "shop" else open_profile(message))
    if args == "houses":  # 🏠 кнопка Дома из чата: сразу список домов
        from bot.handlers.economy.common import kb as eco_kb
        from bot.handlers.economy.life import _ORIGIN, houses_screen
        _ORIGIN[message.from_user.id] = "s"
        text, rows = await houses_screen(message.from_user.id, False)
        return await message.answer(text, parse_mode="HTML", reply_markup=eco_kb(rows))
    if args == "pets":  # 🐾 кнопка Питомцы из чата
        from bot.handlers.economy.common import kb as eco_kb
        from bot.handlers.economy.life import _ORIGIN, pets_screen
        _ORIGIN[message.from_user.id] = "s"
        text, rows = await pets_screen(message.from_user.id, False)
        return await message.answer(text, parse_mode="HTML", reply_markup=eco_kb(rows))
    if args == "cars":  # 🚘 кнопка Автосалон из чата
        from bot.cars.handlers import open_salon
        return await open_salon(message)
    if args == "nick":  # купил ник в чате: сразу экран настройки
        from bot.handlers.stars import look_screen
        return await look_screen(message, message.from_user)
    if args.startswith("r") and args[1:].isdigit():   # 🎁 пришёл по реферальной ссылке: запоминаем, кто позвал
        from bot.services import referral
        await referral.bind(message.from_user.id, int(args[1:]))
        await bottom.send_keyboard(bot, message.chat.id)
        return await menu.show(bot, message, "start")
    if args.startswith("rl") and args[2:].isdigit():   # 📜 кнопка Правила под приветствием
        from bot.textutil import typed_tags
        for c in await db.list_chats():
            if abs(c["chat_id"]) == int(args[2:]) and (c["rules_text"] or "").strip():
                return await message.answer(f"📜 <b>Правила чата {esc(c['title'] or '')}</b>\n\n"
                                            + typed_tags(c["rules_text"]), parse_mode="HTML")
        return await message.answer("📜 Правила этого чата пока не заданы.")
    if args == "contest":   # 🎁 постоянная ссылка: всегда текущий конкурс
        try:
            from bot.contest import dm as contest_dm
            from bot.contest import store as contest_store
            row = await contest_store.current()
            if row is None:
                return await message.answer("🎁 Сейчас конкурса нет. Следи за каналом, скоро будет новый!")
            return await contest_dm.open_contest(message, bot, row["id"])
        except ImportError:
            pass
    if args.startswith("cn") and args[2:].isdigit():   # 🎁 кнопка Участвовать из поста конкурса
        try:
            from bot.contest import dm as contest_dm
            return await contest_dm.open_contest(message, bot, int(args[2:]))
        except ImportError:
            pass
    if args == "val":   # 💌 кнопка из подсказки: сразу валентинка
        from bot.handlers.extras import start_valentine
        return await start_valentine(message, message.from_user)
    if args == "mychats":
        from bot.handlers.chatadmin import show_list
        return await show_list(bot, message)
    if args.startswith("mc") and args[2:].lstrip("-").isdigit():
        from bot.handlers.chatadmin import can_manage, card, show_list
        cid = int(args[2:])
        if await can_manage(bot, message.from_user.id, cid):
            return await card(message, cid, message.from_user.id)
        return await show_list(bot, message)
    key = START_PAYLOADS.get((command.args or "").strip(), "start")
    if key == "start":
        await bottom.send_keyboard(bot, message.chat.id)   # ⌨️ нижнее меню: Профиль, Заработать, Мои чаты, Поддержка
    await menu.show(bot, message, key)


@router.callback_query(F.data.startswith("sc:"))
async def cb_screen(cb: CallbackQuery, bot: Bot, state: FSMContext) -> None:
    await state.clear()
    await menu.show(bot, cb, cb.data[3:])


@router.callback_query(F.data.startswith("act:support"))
async def cb_support(cb: CallbackQuery, bot: Bot, state: FSMContext) -> None:
    topic = cb.data.split(":", 2)[2] if cb.data.count(":") >= 2 else ""
    await state.set_state(SupportWrite.message)
    await state.update_data(topic=topic)
    await menu.show(bot, cb, "support")


@router.message(Command("id"))
async def cmd_id(message: Message) -> None:
    """🆔 Свой Telegram ID в личке: например, чтобы владелец добавил второй аккаунт в OWNER_IDS."""
    await message.answer(f"🆔 Твой Telegram ID: <code>{message.from_user.id}</code>", parse_mode="HTML")


@router.message(Command("mychats"))
async def cmd_mychats(message: Message, bot: Bot, state: FSMContext) -> None:
    await state.clear()
    from bot.handlers.chatadmin import show_list
    await show_list(bot, message)


@router.message(Command("shop"))
async def cmd_shop(message: Message, bot: Bot, state: FSMContext) -> None:
    await state.clear()
    from bot.handlers.economy.profile import open_shop
    await open_shop(message)


@router.message(Command("terms", "ads", "mybot"))
async def cmd_screens(message: Message, bot: Bot, state: FSMContext) -> None:
    """/terms правила, /ads реклама, /mybot свой бот: экраны, которых нет в главном меню."""
    await state.clear()
    cmd = (message.text or "").split()[0].lstrip("/").split("@")[0]
    await menu.show(bot, message, {"terms": "terms", "ads": "ads", "mybot": "wl"}[cmd])


@router.message(Command("paysupport", "support"))
async def cmd_support(message: Message, bot: Bot, state: FSMContext) -> None:
    await state.set_state(SupportWrite.message)
    await state.update_data(topic="оплата" if (message.text or "").startswith("/paysupport") else "")
    await menu.show(bot, message, "support")


@router.message(SupportWrite.message)
async def on_support_message(message: Message, bot: Bot, state: FSMContext) -> None:
    topic = (await state.get_data()).get("topic", "")
    await state.clear()
    user = message.from_user
    who = esc(full_name(user.first_name, user.last_name))
    if user.username:
        who += f" @{esc(user.username)}"
    header = (f"🆘 <b>Обращение в поддержку</b>{' · ' + esc(topic) if topic else ''}\n"
              f"От: {who} (<code>{user.id}</code>)")
    await db.support_add(user.id, full_name(user.first_name, user.last_name), user.username or "", topic, "in",
                         describe_dm(message))
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✍️ Ответить", callback_data=f"sup:{user.id}", style="primary"),
        InlineKeyboardButton(text="✅ Закрыть", callback_data=f"su:x:{user.id}")],
        [InlineKeyboardButton(text="💬 Вся переписка", callback_data=f"su:t:{user.id}")]])
    delivered = False
    for owner in config.OWNER_IDS:
        try:
            await bot.send_message(owner, header, parse_mode="HTML")
            await bot.copy_message(owner, message.chat.id, message.message_id, reply_markup=kb)
            delivered = True
        except Exception as exc:
            log.warning("Обращение не дошло до %s: %s", owner, exc)
    back = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ В меню", callback_data="sc:start")]])
    await message.answer("✅ Отправил, ответ придёт сюда же." if delivered
                         else "Не получилось отправить, попробуй позже.", reply_markup=back)


@router.message()
async def on_other(message: Message, bot: Bot, state: FSMContext) -> None:
    """Любое другое сообщение в личке: показываем меню."""
    await state.clear()
    await menu.show(bot, message, "start")


def describe_dm(message: Message) -> str:
    """Короткая запись сообщения для истории переписки поддержки."""
    text = message.text or message.caption or ""
    kind = ("[фото] " if message.photo else "[видео] " if message.video else "[голосовое] " if message.voice
            else "[файл] " if message.document else "[стикер] " if message.sticker else "")
    return (kind + text).strip() or "[сообщение]"
