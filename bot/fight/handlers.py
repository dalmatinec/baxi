"""/fight в чате: владельцу и создателю кнопка открыть файтинг (главный мини-апп, startapp=f…). Остальным бот молчит.
В личке не работает (так попросил владелец)."""

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot.fight.web import allowed
from bot.middlewares import GROUPS
from bot.services.out import say

router = Router(name="fight")


@router.message(F.chat.type.in_(GROUPS), Command("fight"))
async def on_fight(message: Message, bot: Bot) -> None:
    if not message.from_user or not allowed(message.from_user.id):
        return
    me = await bot.me()
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
        text="🥊 Открыть BAKSI Fight", url=f"https://t.me/{me.username}?startapp=f{abs(message.chat.id)}")]])
    await say(bot, message.chat.id, "🥊 <b>BAKSI Fight</b> · тест\n\n🏆 Карьера: 5 соперников, потом чемпион\n"
                                    "🤝 Бой с другом: создай комнату и дай код", reply_to=message, markup=kb)
