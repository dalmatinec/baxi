"""🧠 Досье: «досье» или /who ответом на сообщение показывает, что бот запомнил о человеке (заметка из памяти).
О себе может любой (ответом на своё или просто «досье»), о других только админы чата: чтобы не собирали сведения.
Заметки собираются из всех чатов, где человек пишет (по Telegram ID), кроме чатов с выключенной общей памятью;
если в этом чате общая память выключена, только здешняя. Названия других чатов не показываем.
Несколько заметок нейросеть сводит в одну, итог хранится в памяти, пока заметки не поменяются."""

import re

from aiogram import Bot, F, Router
from aiogram.types import Message

from bot import ai, db
from bot.services import perms
from bot.services.out import say
from bot.textutil import esc, plural

router = Router(name="dossier")
_merged: dict[int, tuple[str, str]] = {}   # user_id → (заметки, из которых собрано; итог)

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
    if r is not None and message.is_topic_message and r.message_id == message.message_thread_id:
        r = None   # в темах «ответ» на шапку темы: это не ответ человеку
    target = r.from_user if r is not None and r.from_user and not r.from_user.is_bot else me
    if target.id != me.id and not await perms.is_real_admin(bot, message):
        return await say(bot, message.chat.id, "🔒 Досье на других смотрят только админы. О себе: напиши досье",
                         reply_to=message)
    row = await db.get_user(message.chat.id, target.id)
    chat = await db.get_chat(message.chat.id)
    rows = await db.notes_shared(target.id, message.chat.id)
    if chat is not None and not chat["share_notes"]:
        rows = [x for x in rows if x["chat_id"] == message.chat.id]
    name = esc((row["name"] if row and row["name"] else None) or (rows[0]["name"] if rows else None)
               or target.first_name or "этот человек")
    if not rows:
        text = (f"🧠 <b>Досье: {name}</b>\n\nПока ничего не запомнил. "
                "Заметку собираю сам, когда человек напишет побольше сообщений.")
    else:
        notes = await _merge(target.id, [x["notes"].strip() for x in rows])
        n = len(rows)
        where = f"Собрал из {n} {plural(n, ('чата', 'чатов', 'чатов'))}" if n > 1 else "Собрал по сообщениям"
        text = f"🧠 <b>Досье: {name}</b>\n\n{esc(notes)}\n\n<i>{where}, обновляю сам</i>"
    await say(bot, message.chat.id, text, reply_to=message)


async def _merge(user_id: int, notes: list[str]) -> str:
    """Одна заметка как есть; несколько нейросеть сводит без повторов. Не вышло: склеиваем по строкам."""
    notes = list(dict.fromkeys(x for x in notes if x))
    if len(notes) == 1:
        return notes[0]
    key = "\n".join(notes)
    cached = _merged.get(user_id)
    if cached and cached[0] == key:
        return cached[1]
    out = await ai.chat_as("dossier", [
        {"role": "system", "content": (
            "Тебе дают заметки об одном человеке, собранные в разных чатах. Сведи их в одну заметку: все факты без "
            "повторов, противоречия реши в пользу более свежего факта (с датой). Только факты из заметок, ничего не "
            "добавляй и не оценивай. Названия чатов не упоминай. До 600 символов, короткими предложениями, "
            "можно в 2-3 строки. Ответь только заметкой.")},
        {"role": "user", "content": "\n".join(f"- {x}" for x in notes)}], max_tokens=500, temperature=0.2)
    out = (out or "").strip()
    if not out:
        return "\n".join(notes)
    _merged[user_id] = (key, out)
    return out
