"""🎁 Итоги года в чате: «итоги года», «мои итоги» или /year дают кнопку в мини-апп со своими итогами.
«итоги чата» (админы): новогодняя картинка с итогами всего чата. Сама она приходит 31 декабря.
С 1 января 2027 закрыто: на эти слова бот молчит (статистика копится дальше, itogi._keys)."""

import re
import time

from aiogram import Bot, F, Router
from aiogram.types import BufferedInputFile, InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot.middlewares import GROUPS
from bot.services import itogi, itogi_card, itogi_web, perms
from bot.services.out import say

router = Router(name="itogi")
_MINE = re.compile(r"^\s*(итоги\s+года|мои\s+итоги(\s+года)?|/year)(@\w+)?\s*[!?.]*\s*$", re.I)
_CHAT = re.compile(r"^\s*(итоги\s+чата(\s+за\s+год)?|/yearchat)(@\w+)?\s*[!?.]*\s*$", re.I)
_last: dict[int, float] = {}


def button(username: str, chat_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
        text=f"🎁 Мои итоги {itogi.YEAR}", url=itogi_web.start_link(username, chat_id))]])


@router.message(F.chat.type.in_(GROUPS), F.text.regexp(_MINE))
async def on_mine(message: Message, bot: Bot, chat_row=None) -> None:
    if chat_row is None or not itogi.year_open():
        return
    chat_id = message.chat.id
    if time.time() - _last.get(chat_id, 0) < 60:   # кнопка общая: не чаще раза в минуту на чат
        return
    _last[chat_id] = time.time()
    me = await bot.me()
    from datetime import datetime

    from bot import config
    now = datetime.now(config.TZ)
    tail = ("⏳ <b>Сегодня последний день</b>, в полночь итоги закроются" if (now.month, now.day) == (12, 31)
            else "Цифры обновляются каждый день до 31 декабря.")
    await say(bot, chat_id, f"🎁 <b>Итоги {itogi.YEAR}</b>\n\nЖми кнопку: у каждого откроются свои итоги в этом чате.\n"
                            + tail,
              reply_to=message, markup=button(me.username, chat_id))


@router.message(F.chat.type.in_(GROUPS), F.text.regexp(_CHAT))
async def on_chat(message: Message, bot: Bot, chat_row=None) -> None:
    if chat_row is None or not itogi.year_open():
        return
    if not await perms.is_admin(bot, message):
        return await say(bot, message.chat.id, "Итоги чата подводят админы, а 31 декабря они придут сами",
                         reply_to=message)
    img, caption = await itogi_card.render_for(message.chat.id)
    if not img:
        return await say(bot, message.chat.id, "Пока мало данных для итогов чата", reply_to=message)
    me = await bot.me()
    await bot.send_photo(message.chat.id, BufferedInputFile(img, "itogi.jpg"), caption=caption, parse_mode="HTML",
                         reply_markup=button(me.username, message.chat.id))
