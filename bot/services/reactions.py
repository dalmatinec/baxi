"""Реакции бота на сообщения: 👍, ❤, 😁. Как у живого человека, редко и по делу, без нейросети.

Когда ставит:
  - на «спасибо» или смех ответом на его сообщение: реакция вместо текстового ответа (если сообщение короткое);
  - иногда на обычные сообщения, когда сам не отвечает (около 4%);
  - когда хотел ответить, но ответ вышел бы повтором.
Ограничения: не больше 4 реакций в час на чат, одному человеку не две подряд. Выключается в Фишках («Реакции»).
Какую ставит: смех → 😁, спасибо, любовь, комплимент → ❤, остальное → 👍."""

import logging
import random
import re
import time

from aiogram import Bot
from aiogram.types import Message, ReactionTypeEmoji

from bot.textutil import is_laugh

log = logging.getLogger(__name__)

LIKE, LOVE, LAUGH, OK, DEAL = "👍", "❤", "😁", "👌", "🤝"
PER_HOUR = 4
CHANCE = 0.04

_LOVE = re.compile(r"спасиб|спс|пасиб|благодар|люблю|обожаю|красав|умниц|молодец|лучший|лучшая|рахмет|❤|😍|🥰|💕|сяб",
                   re.I)
_times: dict[int, list[float]] = {}
_last_user: dict[int, int] = {}


def choose(text: str) -> str:
    if is_laugh(text) or re.search(r"а?х(а|е){2,}|ору|ржу|😂|🤣", (text or "").lower()):
        return LAUGH
    if _LOVE.search(text or ""):
        return LOVE
    return LIKE


def allowed(chat_id: int, user_id: int, now: float | None = None) -> bool:
    now = now or time.time()
    recent = [t for t in _times.get(chat_id, []) if now - t < 3600]
    _times[chat_id] = recent
    return len(recent) < PER_HOUR and _last_user.get(chat_id) != user_id


# Короткий ответ, которым человек закрывает тему: «мхм», «ок», «согласен», «да да ты права», «+», одни эмодзи.
# На такое человек ставит реакцию, а не продолжает разговор. Вопрос или что-то по делу: не закрытие.
_OK_WORDS = {"ок", "окей", "окс", "ok", "okay", "ладно", "лады", "хорошо", "понял", "поняла", "понятно", "ясно",
             "ясненько", "принято", "договорились", "давай", "норм", "хорош", "пон"}
_AGREE_WORDS = {"согласен", "согласна", "прав", "права", "верно", "точно", "именно", "конечно", "факт", "база",
                "да", "дада", "ага", "угу", "мхм", "ммм", "м", "ну", "вот", "так", "и", "есть", "ты", "с", "тобой",
                "же", "наверное", "пожалуй", "ну-ну", "+", "++", "ладушки", "окей-окей"}


def closer(text: str) -> str | None:
    """Эмодзи-реакция, если сообщение закрывает тему (ок, согласен, ты права), иначе None."""
    t = (text or "").strip().lower().replace("ё", "е")
    if not t or "?" in t or len(t) > 40:
        return None
    words = re.findall(r"[\w+-]+", t)
    if not words:   # одни эмодзи или знаки
        return choose(t) if choose(t) != LIKE else LIKE
    if len(words) > 5 or not all(w in _OK_WORDS or w in _AGREE_WORDS for w in words):
        return None
    if not any(w in _OK_WORDS or w not in {"ну", "вот", "так", "и", "есть", "ты", "с", "тобой", "же"} for w in words):
        return None
    if any(w in _OK_WORDS for w in words):
        return OK
    from bot import config
    return random.choice([LIKE, DEAL, LOVE] if config.FEMALE else [LIKE, DEAL])
    """Короткое «спасибо», «ахах», «красава»: на такое человек ставит реакцию, а не пишет ответ."""
    t = (text or "").strip()
    return 0 < len(t.split()) <= 4 and choose(t) in (LOVE, LAUGH)


async def react(bot: Bot, chat, message: Message, emoji: str | None = None, force: bool = False) -> bool:
    """Поставить реакцию, если в чате разрешено и лимит не выбран. True, если поставил.
    force: вместо ответа текстом (закрытие темы), лимит в час не считаем."""
    if not chat["reactions"] or not message.from_user:
        return False
    chat_id, user_id = message.chat.id, message.from_user.id
    if not force and not allowed(chat_id, user_id):
        return False
    emoji = emoji or choose(message.text or message.caption or "")
    try:
        await bot.set_message_reaction(chat_id, message.message_id, [ReactionTypeEmoji(emoji=emoji)])
    except Exception as exc:   # в чате реакции ограничены или сообщение удалили
        log.debug("Реакция %s в чате %s не встала: %s", emoji, chat_id, exc)
        return False
    _times.setdefault(chat_id, []).append(time.time())
    _last_user[chat_id] = user_id
    return True


async def maybe(bot: Bot, chat, message: Message, chance: float = CHANCE) -> bool:
    return random.random() < chance and await react(bot, chat, message)
