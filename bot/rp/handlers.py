"""Слово из phrases.ACTIONS ответом на сообщение человека: Бакси пишет фразу с именами-ссылками.
Без ответа, ответом на себя или на другого бота: молчит. Хвост после слова (по голове) дописывается."""

import re

from aiogram import Bot, F, Router
from aiogram.types import Message

from bot.handlers.economy.common import clean_name, name_of
from bot.middlewares import GROUPS
from bot.rp.phrases import ACTIONS
from bot.services.out import say
from bot.textutil import esc, mention

router = Router(name="rp")
TAIL_MAX = 40   # длиннее: это уже не действие, а обычное сообщение


def match(text: str) -> tuple[str, str] | None:
    """('обнять', 'по голове') или None. Самое длинное слово первым: пожать руку раньше пожать."""
    text = (text or "").strip().rstrip("!.?)😊🙂 ")
    t = re.sub(r"\s+", " ", text.lower().replace("ё", "е"))
    for key in sorted(ACTIONS, key=len, reverse=True):
        k = key.replace("ё", "е")
        if t == k:
            return key, ""
        if t.startswith(k + " "):
            tail = text[len(key):].strip(" ,.!")
            if tail and len(tail) <= TAIL_MAX and "\n" not in tail:
                return key, tail
    return None


def render(key: str, who: str, whom: str, tail: str = "") -> str:
    """who и whom уже готовый HTML (ссылки), хвост экранируется."""
    out = ACTIONS[key].replace("{кто}", who).replace("{кого}", whom)
    return out + (f" {esc(tail)}" if tail else "")


async def rp_filter(message: Message) -> dict | bool:
    rt = message.reply_to_message
    if not message.from_user or not rt or not rt.from_user or rt.forum_topic_created:
        return False
    if rt.from_user.id == message.from_user.id:
        return False
    found = match(message.text)
    return {"rp": found} if found else False


@router.message(F.chat.type.in_(GROUPS), F.text, rp_filter)
async def on_rp(message: Message, bot: Bot, rp: tuple[str, str]) -> None:
    target = message.reply_to_message.from_user
    me = await bot.me()
    if target.is_bot and target.id != me.id:   # другим ботам не отвечаем
        return
    who = mention(message.from_user.id, clean_name(name_of(message.from_user)))
    whom = mention(target.id, clean_name(name_of(target)))
    await say(bot, message.chat.id, render(rp[0], who, whom, rp[1]), reply_to=message)
