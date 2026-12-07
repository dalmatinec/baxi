"""🎲 Рандом для розыгрышей: админ с правом бана пишет «рандом 30» и бот выдаёт число от 1 до 30 карточкой.
Включается в фишках чата (по умолчанию выключено). Остальные «рандом 30» не трогает: обычная болтовня."""

import asyncio
import re
import secrets

from aiogram import Bot, F, Router
from aiogram.dispatcher.event.bases import SkipHandler
from aiogram.types import Message

from bot import config
from bot.services.out import say
from bot.textutil import esc, mention

router = Router(name="rand")

_RE = re.compile(r"^(?:/)?(?:рандом|random|ранд)(?:@\w+)?\s+(\d{1,9})\s*$", re.I)
MAX = 1_000_000
_KEYCAP = {str(d): f"{d}️⃣" for d in range(10)}


def parse(text: str) -> int | None:
    m = _RE.match((text or "").strip())
    return int(m.group(1)) if m else None


def digits(n: int) -> str:
    """27 → 2️⃣7️⃣: крупно и красиво."""
    return "".join(_KEYCAP[c] for c in str(n))


def card(n: int, top: int, who: str) -> str:
    return (f"🎲 <b>Рандом</b>\n"
            f"<blockquote>Диапазон: от 1 до {top}</blockquote>\n"
            f"🎯 Выпало число:\n\n"
            f"{digits(n)}\n\n"
            f"👤 Админ: {who}")


async def can_roll(bot: Bot, message: Message) -> bool:
    """Владельцы бота, создатель чата, админ с правом бана, анонимный админ."""
    if message.sender_chat and message.sender_chat.id == message.chat.id:
        return True
    u = message.from_user
    if not u:
        return False
    if u.id in config.OWNER_IDS or u.id in config.CREATOR_IDS:
        return True
    try:
        m = await bot.get_chat_member(message.chat.id, u.id)
    except Exception:
        return False
    return m.status == "creator" or (m.status == "administrator" and bool(getattr(m, "can_restrict_members", False)))


def _filter(message: Message) -> bool:
    return message.chat.type in ("group", "supergroup") and parse(message.text or "") is not None


@router.message(F.text, _filter)
async def on_rand(message: Message, bot: Bot, chat_row=None) -> None:
    if not chat_row or not chat_row["rand"] or not await can_roll(bot, message):
        raise SkipHandler   # выключено или пишет не админ: обычная болтовня
    top = parse(message.text)
    if top < 2:
        await say(bot, message.chat.id, "🎲 Укажи число от 2, например: рандом 30", reply_to=message)
        return
    if top > MAX:
        await say(bot, message.chat.id, f"🎲 Максимум {MAX}, например: рандом 100", reply_to=message)
        return
    u = message.from_user
    who = (mention(u.id, u.full_name) if u and not message.sender_chat
           else f"<b>{esc(message.sender_chat.title or 'Админ')}</b>" if message.sender_chat else "Админ")
    n = secrets.randbelow(top) + 1
    sent = await say(bot, message.chat.id, f"🎲 <b>Кручу рандом от 1 до {top}...</b>", reply_to=message)
    await asyncio.sleep(1.5)
    try:
        await bot.edit_message_text(card(n, top, who), chat_id=message.chat.id, message_id=sent.message_id,
                                    parse_mode="HTML")
    except Exception:
        await say(bot, message.chat.id, card(n, top, who), reply_to=message)
