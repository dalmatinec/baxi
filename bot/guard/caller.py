"""📣 Зазывала командами в чате.

/call текст или зов текст: отмечает тех, кто недавно писал (кого именно, задаётся в настройках: за час, сегодня...).
/callall текст или зов всех текст: всех, кого бот видел в этом чате. Telegram не даёт ботам полный список участников.
Свой текст сохраняется как есть: премиум-эмодзи, жирный, ссылки. Без текста: текст из настроек.
/stop или стоп: остановить (админ или тот, кто запустил). /unreg или анрег: меня не отмечать 12 часов.
Кто может звать: настройка чата call_by (admins или all)."""

import re
import time
from datetime import datetime

from aiogram import Bot
from aiogram.dispatcher.event.bases import SkipHandler
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot import config, db
from bot.guard.moderation import rights
from bot.services import caller
from bot.services.out import say
from bot.textutil import full_name, mention

_HEAD = re.compile(r"^\s*(?:/callall|/call|/stopcall|/stop|/unreg|зов\s+всех|зов|стоп|анрег)(?:@\w+)?\s*", re.I)
_starter: dict[int, int] = {}


def _text_of(message: Message) -> str:
    """HTML текста после команды, с премиум-эмодзи и форматированием как прислали."""
    html = message.html_text or ""
    return _HEAD.sub("", html, count=1).strip()


async def command(message: Message, bot: Bot, action: str, extra: str) -> None:
    chat = await db.get_chat(message.chat.id)
    if chat is None:
        return
    u = message.from_user
    admin = await rights.is_admin(bot, message)
    if action == "unreg":
        if not u:
            return
        until = await caller.unreg(chat["chat_id"], u.id)
        at = datetime.fromtimestamp(until, config.TZ).strftime("%H:%M")
        await say(bot, chat["chat_id"], f"🔕 {mention(u.id, full_name(u.first_name, u.last_name, u.username))} не будет "
                                        f"отмечен зазывалой 12 часов, до {at}", reply_to=message)
        return
    if action == "stopcall":
        if not caller.running(chat["chat_id"]):
            raise SkipHandler   # «стоп» без зазывалы: обычное слово
        if not (admin or (u and _starter.get(chat["chat_id"]) == u.id)):
            return
        caller.stop(chat["chat_id"])
        await say(bot, chat["chat_id"], "⏹ Зазывала остановлена", reply_to=message)
        return
    if not admin and (chat["call_by"] or "admins") != "all":
        raise SkipHandler   # звать могут только админы: у остальных это обычное слово
    if action == "callall" and chat["free"]:   # призыв всех по подписке, обычный /call бесплатно
        me = await bot.me()
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
            text="💳 Подключить", url=f"https://t.me/{me.username}?start=mc{chat['chat_id']}", style="success")]])
        await say(bot, chat["chat_id"], "🔒 Призыв всех доступен по подписке. Обычный призыв работает: /call текст",
                  reply_to=message, markup=kb)
        return
    n = await caller.start(bot, chat, message, starter=u.id if u else 0, text_html=_text_of(message),
                           everyone=action == "callall")
    if n == -1:
        await say(bot, chat["chat_id"], "📣 Уже зову. Остановить: /stop", reply_to=message)
    elif n == 0:
        await say(bot, chat["chat_id"], "📣 Звать некого: я ещё никого здесь не видел", reply_to=message)
    else:
        _starter[chat["chat_id"]] = u.id if u else 0
        _starter[-chat["chat_id"]] = int(time.time())
