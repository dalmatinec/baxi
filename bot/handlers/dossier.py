"""🧠 Досье: «досье» или /who ответом на сообщение показывает, что бот запомнил о человеке (заметка из памяти).
О себе может любой (ответом на своё или просто «досье»), о других только админы чата: чтобы не собирали сведения."""

import re

from aiogram import Bot, F, Router
from aiogram.types import Message

from bot import db
from bot.services import perms
from bot.services.out import say
from bot.textutil import esc

router = Router(name="dossier")

_RE = re.compile(r"^\s*(?:досье|/who(?:@\w+)?|/dossier(?:@\w+)?)\s*[.!?]*\s*$", re.I)


def _strip_name(text: str) -> str:
    """«Бакси, досье» тоже досье: имя бота в начале убираем."""
    from bot import config
    names = [n.lower() for n in (config.SELF_NAMES or [config.DEFAULT_NAME or "бакси"]) if n] + ["бакси", "baksi"]
    t = (text or "").strip()
    low = t.lower()
    for n in sorted(set(names), key=len, reverse=True):
        if low.startswith(n):
            return t[len(n):].lstrip(" ,:!")
    return t


def _filter(message: Message) -> bool:
    return message.chat.type in ("group", "supergroup") and bool(_RE.match(_strip_name(message.text or "")))


@router.message(F.text, _filter)
async def on_dossier(message: Message, bot: Bot) -> None:
    me = message.from_user
    if me is None:
        return
    r = message.reply_to_message
    if r is not None and message.message_thread_id and r.message_id == message.message_thread_id:
        r = None   # в темах «ответ» на шапку темы: это не ответ человеку
    target = r.from_user if r is not None and r.from_user and not r.from_user.is_bot else me
    if target.id != me.id and not await perms.is_real_admin(bot, message):
        return await say(bot, message.chat.id, "🔒 Досье на других смотрят только админы. О себе: напиши досье",
                         reply_to=message)
    row = await db.get_user(message.chat.id, target.id)
    name = esc((row["name"] if row and row["name"] else None) or target.first_name or "этот человек")
    notes = (row["notes"] or "").strip() if row else ""
    if not notes:
        text = (f"🧠 <b>Досье: {name}</b>\n\nПока ничего не запомнил. "
                "Заметку собираю сам, когда человек напишет побольше сообщений.")
    else:
        text = f"🧠 <b>Досье: {name}</b>\n\n{esc(notes)}\n\n<i>Собрал по последним сообщениям, обновляю сам</i>"
    await say(bot, message.chat.id, text, reply_to=message)
