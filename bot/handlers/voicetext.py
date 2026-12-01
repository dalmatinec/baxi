"""Голосовое в текст (в чатах, где владелец включил 🎙 Голос).

  ответом на голосовое: /text, «текст», «текстом», «расшифруй», «в текст» (можно с «бакси,» впереди) → Бакси пишет, что сказали
  под длинными голосовыми (от 20 секунд) Бакси сам предлагает кнопку «📝 Текстом» (не чаще раза в минуту)
  /textoff и /texton: админы чата выключают и включают эти предложения (то же в настройках чата → Фишки)
Один раз в чате Бакси рассказывает, что так умеет. Распознанное уже есть в памяти (voice.heard), второй раз
за то же голосовое не платим."""

import logging
import re
import time

from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message, ReplyParameters

from bot import db
from bot.middlewares import GROUPS
from bot.services import perms, voice
from bot.services.out import say
from bot.textutil import esc, full_name, mention

log = logging.getLogger(__name__)
router = Router(name="voicetext")

ASK = re.compile(r"^\s*(/text(@\w+)?|(бакси[,\s]+)?(текстом|текст|расшифруй|расшифровка|расшифровать|в текст)|что (он|она) сказал[аи]?)\s*[!?.]*\s*$",
                 re.I)
TOGGLE = re.compile(r"^\s*/(textoff|texton)(@\w+)?\s*$", re.I)
HINT_FROM = 20          # секунд: под голосовыми длиннее Бакси предлагает кнопку «Текстом»
HINT_GAP = 60           # в одном чате не чаще раза в минуту
_last_hint: dict[int, float] = {}
INTRO = ("🎧 Кстати, я понимаю голосовые. Ответь на голосовое словом <b>текстом</b> (или /text), и я его "
         "расшифрую. Под длинными голосовыми сам предложу кнопку, выключить: /textoff")


async def _chat_ok(message: Message, chat_row) -> bool:
    return bool(chat_row and voice.enabled(chat_row))


async def _text_of(bot: Bot, msg: Message) -> str:
    return voice.heard(msg.chat.id, msg.message_id) or await voice.hear(bot, msg)


def _who(msg: Message) -> str:
    u = msg.from_user
    return mention(u.id, full_name(u.first_name, u.last_name, u.username)) if u else "кто-то"


# ---------- команды ----------

@router.message(F.chat.type.in_(GROUPS), F.text.regexp(TOGGLE))
async def on_toggle(message: Message, bot: Bot, chat_row=None) -> None:
    if not await _chat_ok(message, chat_row):
        return
    if not await perms.is_admin(bot, message):
        return await say(bot, message.chat.id, "это пусть админы решают 😏", reply_to=message)
    on = message.text.strip().lower().startswith("/texton")
    await db.update_chat(message.chat.id, voice_hint=1 if on else 0)
    await say(bot, message.chat.id, "📝 Буду предлагать расшифровку под длинными голосовыми" if on else
              "📝 Больше не предлагаю. Расшифровать можно всегда: ответь на голосовое словом <b>текстом</b>",
              reply_to=message)


@router.message(F.chat.type.in_(GROUPS), F.text.regexp(ASK), F.reply_to_message.voice)
async def on_ask(message: Message, bot: Bot, chat_row=None) -> None:
    if not await _chat_ok(message, chat_row):
        return
    rt = message.reply_to_message
    text = await _text_of(bot, rt)
    await say(bot, message.chat.id, f"📝 {_who(rt)}:\n<blockquote>{esc(text)}</blockquote>" if text else
              "📝 не разобрал, что там сказали 🤷", reply_to=rt)


# ---------- кнопка «Текстом» под длинными голосовыми ----------

async def after_voice(bot: Bot, chat_row, message: Message) -> None:
    """Вызывается после распознавания (middlewares): один раз рассказать о фишке и предложить кнопку."""
    chat_id = chat_row["chat_id"]
    try:
        if await db.kv_get(f"voice_intro_{chat_id}") != "1":
            await db.kv_set(f"voice_intro_{chat_id}", "1")
            await say(bot, chat_id, INTRO)
            return
        if not chat_row["voice_hint"] or message.voice.duration < HINT_FROM:
            return
        if time.time() - _last_hint.get(chat_id, 0) < HINT_GAP:
            return
        _last_hint[chat_id] = time.time()
        markup = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="📝 Текстом", callback_data=f"vt:{message.message_id}")]])
        await bot.send_message(chat_id, "🎧", reply_markup=markup,
                               reply_parameters=ReplyParameters(message_id=message.message_id,
                                                                 allow_sending_without_reply=True),
                               disable_notification=True)
    except Exception as exc:
        log.info("Подсказка расшифровки не ушла: %s", exc)


@router.callback_query(F.data.startswith("vt:"))
async def on_button(cb: CallbackQuery, bot: Bot) -> None:
    msg = cb.message
    voice_msg = msg.reply_to_message if msg else None
    text = voice.heard(msg.chat.id, int(cb.data[3:])) if msg else ""
    if not text and voice_msg and voice_msg.voice:
        text = await voice.hear(bot, voice_msg)
    await cb.answer()
    who = _who(voice_msg) if voice_msg else "кто-то"
    try:
        await msg.edit_text(f"📝 {who}:\n<blockquote>{esc(text)}</blockquote>" if text else
                            "📝 не разобрал, что там сказали 🤷", parse_mode="HTML")
    except Exception:
        pass
