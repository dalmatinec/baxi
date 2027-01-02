"""/fight в личке: владельцу и создателю кнопка открыть файтинг (мини-апп). Остальным бот молчит."""

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message, WebAppInfo

from bot import config
from bot.fight.web import allowed

router = Router(name="fight")


@router.message(F.chat.type == "private", Command("fight"))
async def on_fight(message: Message) -> None:
    if not message.from_user or not allowed(message.from_user.id) or not config.SITE_URL:
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
        text="🥊 Открыть BAKSI Fight", web_app=WebAppInfo(url=f"{config.SITE_URL}/fight/"))]])
    await message.answer("🥊 <b>BAKSI Fight</b> · тест, видишь только ты\n\n🏆 Карьера: 5 соперников, потом чемпион\n"
                         "🤝 Бой с другом: создай комнату и дай код", parse_mode="HTML", reply_markup=kb)
