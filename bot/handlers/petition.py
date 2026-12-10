"""✍️ Петиция в чатах: кнопка «Подписать» и ответы на пост (уходят в группу ответов, бот сам не отвечает).
Стоит раньше игр, денег и болтовни: иначе «+» на пост засчитался бы как репутация или бот ответил бы как на обращение."""

from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery, Message

from bot import db
from bot.services import petition

router = Router(name="petition")
GROUPS = ("group", "supergroup")


async def _is_petition_reply(message: Message, bot: Bot) -> bool:
    rt = message.reply_to_message
    if not rt or not rt.from_user or rt.from_user.id != bot.id:
        return False
    return bool(await db.petition_is_copy(message.chat.id, rt.message_id))


@router.message(F.chat.type.in_(GROUPS), F.reply_to_message, _is_petition_reply)
async def on_petition_reply(message: Message, bot: Bot) -> None:
    await petition.on_reply(bot, message)


@router.callback_query(F.data.startswith("pet:s:"))
async def cb_sign(cb: CallbackQuery, bot: Bot) -> None:
    try:
        pid = int(cb.data.split(":")[2])
    except (IndexError, ValueError):
        return await cb.answer()
    chat_id = cb.message.chat.id if cb.message else 0
    text = await petition.sign(bot, pid, cb.from_user.id, chat_id, cb.message)
    await cb.answer(text, show_alert=True)


@router.callback_query(F.data == "pet:pv")
async def cb_preview(cb: CallbackQuery) -> None:
    await cb.answer("Это предпросмотр, в чатах кнопка будет считать подписи", show_alert=True)
