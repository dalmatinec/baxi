"""👑 /addadmin и /deladmin (по-русски +админ и -админ): выдать или забрать права админа.

/addadmin ответом, @username или ID показывает права кнопками: все включены (зелёные), нажатие выключает право,
✅ Выдать применяет. Текст после команды становится подписью в чате (до 16 символов, ограничение Telegram).
/deladmin забирает все права. Командовать может только тот, у кого есть право назначать админов (или создатель).
Бот выдаёт только те права, которые есть у него самого. Кнопки нажимает только тот, кто дал команду.

🏷 +тег Король или /tag (ответом, @username или ID): сразу админ без прав, только плашка с тегом (цветная, как у
админов), без кнопок. -тег или /untag: у админа без прав забирает плашку целиком, у админа с правами стирает подпись.
Без прав Telegram снимает админку, поэтому всегда ставим can_manage_chat (журнал действий, ничего не даёт менять)."""

import logging
import time

from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot.guard.moderation import actions, rights, targets
from bot.services.out import say
from bot.textutil import esc, mention

log = logging.getLogger(__name__)
router = Router(name="promote")
PROMOTE = "can_promote_members"
# право → подпись на кнопке
RIGHTS = [("can_delete_messages", "🗑 Удалять"), ("can_restrict_members", "🚫 Банить"),
          ("can_pin_messages", "📌 Закреплять"), ("can_invite_users", "🔗 Приглашать"),
          ("can_manage_video_chats", "🎙 Эфиры"), ("can_change_info", "✏️ Профиль чата"),
          ("can_manage_topics", "🗂 Темы"), ("can_promote_members", "👑 Назначать")]
TAG_MAX = 16                     # ограничение Telegram на подпись админа
_pending: dict[int, dict] = {}   # id сообщения с кнопками → что выдаём
TTL = 600


def _kb(key: int, p: dict) -> InlineKeyboardMarkup:
    btns = [InlineKeyboardButton(text=label, callback_data=f"pa:t:{key}:{i}",
                                 style="success" if right in p["on"] else None)
            for i, (right, label) in enumerate(RIGHTS) if right in p["allowed"]]
    rows = [btns[i:i + 2] for i in range(0, len(btns), 2)]
    rows.append([InlineKeyboardButton(text="✅ Выдать", callback_data=f"pa:ok:{key}", style="primary"),
                 InlineKeyboardButton(text="✖️ Отмена", callback_data=f"pa:x:{key}", style="danger")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def command(message: Message, bot: Bot, action: str, args) -> None:
    chat_id = message.chat.id
    u = message.from_user
    if not u or not await rights.message_can(bot, message, PROMOTE):
        if await rights.is_admin(bot, message) or message.text.startswith("/"):
            return await actions.error(bot, message, "mod_err_right", право="назначение админов")
        return
    found = await targets.resolve(bot, message, args.target)
    if isinstance(found, targets.Miss):
        return await actions.error(bot, message, found.key, юзер=esc(found.query))
    uid, name = found.user_id, found.name
    if uid == bot.id:
        return
    me = await rights.member(bot, chat_id, bot.id)
    if me is None or me.status != "administrator" or not getattr(me, PROMOTE, False):
        return await actions.error(bot, message, "mod_err_bot_right", право="назначение админов")
    if action in ("tag", "untag"):
        return await _tag(message, bot, action, uid, name, (args.reason or args.extra or "").strip())
    if action == "deladmin":
        try:
            await bot.promote_chat_member(chat_id, uid, **{r: False for r, _ in RIGHTS})
        except Exception as exc:
            if _not_mine(exc):
                return await _not_mine_say(bot, message, uid, name)
            return await actions.failed(bot, message, message.text or action, exc)
        rights.forget(chat_id, uid)
        return await say(bot, chat_id, f"👤 {mention(uid, name)} больше не админ", reply_to=message)
    allowed = [r for r, _ in RIGHTS if getattr(me, r, False)]
    title = (args.reason or args.extra or "").strip()[:16]
    p = {"chat": chat_id, "by": u.id, "uid": uid, "name": name, "title": title, "allowed": allowed,
         "on": set(r for r in allowed if r != PROMOTE), "ts": time.time()}
    sent = await say(bot, chat_id, f"👑 <b>Права для {mention(uid, name)}</b>\nЗелёные будут выданы, нажми, чтобы "
                                   f"выключить." + (f"\nПодпись: <b>{esc(title)}</b>" if title else ""),
                     reply_to=message, markup=None)
    _pending[sent.message_id] = p
    try:
        await bot.edit_message_reply_markup(chat_id=chat_id, message_id=sent.message_id,
                                            reply_markup=_kb(sent.message_id, p))
    except Exception:
        log.debug("Права: кнопки не встали")
    for k in [k for k, v in _pending.items() if time.time() - v["ts"] > TTL]:
        _pending.pop(k, None)


@router.callback_query(F.data.startswith("pa:"))
async def on_button(cb: CallbackQuery, bot: Bot) -> None:
    parts = cb.data.split(":")
    key = int(parts[2])
    p = _pending.get(key)
    if p is None:
        return await cb.answer("Кнопки устарели, дай команду ещё раз", show_alert=True)
    if cb.from_user.id != p["by"]:
        return await cb.answer("Это кнопки того, кто дал команду", show_alert=True)
    if parts[1] == "x":
        _pending.pop(key, None)
        await cb.answer("Отменено")
        try:
            await cb.message.edit_text("✖️ Выдача прав отменена")
        except Exception:
            pass
        return
    if parts[1] == "t":
        right = RIGHTS[int(parts[3])][0]
        p["on"].symmetric_difference_update({right})
        await cb.answer()
        try:
            await cb.message.edit_reply_markup(reply_markup=_kb(key, p))
        except Exception:
            pass
        return
    _pending.pop(key, None)
    chat_id, uid = p["chat"], p["uid"]
    try:
        await bot.promote_chat_member(chat_id, uid, can_manage_chat=True,
                                      **{r: (r in p["on"]) for r, _ in RIGHTS if r in p["allowed"]})
        if p["title"]:
            try:
                await bot.set_chat_administrator_custom_title(chat_id, uid, p["title"])
            except Exception as exc:
                log.info("Подпись админа не встала: %s", exc)
    except Exception as exc:
        return await cb.answer(f"Telegram не дал выдать права: {str(exc)[:120]}", show_alert=True)
    rights.forget(chat_id, uid)
    names = ", ".join(label.split(" ", 1)[1].lower() for r, label in RIGHTS if r in p["on"]) or "без прав, только подпись"
    await cb.answer("✅ Готово")
    try:
        await cb.message.edit_text(f"👑 <b>{mention(uid, p['name'])} теперь админ</b>\nПрава: {esc(names)}"
                                   + (f"\nПодпись: {esc(p['title'])}" if p["title"] else ""), parse_mode="HTML")
    except Exception:
        pass
    from bot.guard.moderation.handlers import _comment_later
    _comment_later(bot, chat_id, "addadmin", p["name"], "")


def _not_mine(exc: Exception) -> bool:
    """Telegram не даёт трогать админа, которого назначил не бот."""
    err = str(exc).lower()
    return "not enough rights" in err or "can't" in err or "right_forbidden" in err or "chat_admin_required" in err


async def _not_mine_say(bot: Bot, message: Message, uid: int, name: str) -> None:
    await say(bot, message.chat.id, f"🏷 {mention(uid, name)} назначал не я\nTelegram даёт менять тег и права только "
                                    "тому, кто выдал админку. Сними её вручную, потом +тег, и дальше я справлюсь сам",
              reply_to=message)


def _real(m) -> bool:
    """Есть хоть одно настоящее право (кроме журнала действий)."""
    return any(getattr(m, r, False) for r, _ in RIGHTS)


async def _tag(message: Message, bot: Bot, action: str, uid: int, name: str, text: str) -> None:
    chat_id = message.chat.id
    m = await rights.member(bot, chat_id, uid)
    status = getattr(m, "status", "")
    if status == "creator":
        return await say(bot, chat_id, "🏷 Подпись создателя чата меняется только в настройках группы", reply_to=message)
    if action == "untag":
        if status != "administrator":
            return await say(bot, chat_id, f"🏷 У {mention(uid, name)} нет тега", reply_to=message)
        try:
            if _real(m):
                await bot.set_chat_administrator_custom_title(chat_id, uid, "")
            else:
                await bot.promote_chat_member(chat_id, uid, can_manage_chat=False, **{r: False for r, _ in RIGHTS})
        except Exception as exc:
            if _not_mine(exc):
                return await _not_mine_say(bot, message, uid, name)
            return await actions.failed(bot, message, message.text or action, exc)
        rights.forget(chat_id, uid)
        return await say(bot, chat_id, f"🏷 У {mention(uid, name)} больше нет тега", reply_to=message)
    if not text:
        return await say(bot, chat_id, "🏷 Напиши тег после команды\nНапример: <b>+тег Король</b>", reply_to=message)
    if len(text) > TAG_MAX:
        return await say(bot, chat_id, f"🏷 Тег длинный: до {TAG_MAX} символов, у тебя {len(text)}", reply_to=message)
    try:
        if status != "administrator":
            await bot.promote_chat_member(chat_id, uid, can_manage_chat=True, **{r: False for r, _ in RIGHTS})
        await bot.set_chat_administrator_custom_title(chat_id, uid, text)
    except Exception as exc:
        err = str(exc).lower()
        if "emoji" in err or "rank" in err:
            return await say(bot, chat_id, "🏷 Telegram не принял тег\nБез эмодзи, до 16 символов", reply_to=message)
        if _not_mine(exc):
            return await _not_mine_say(bot, message, uid, name)
        return await actions.failed(bot, message, message.text or action, exc)
    rights.forget(chat_id, uid)
    extra = "" if status == "administrator" else "\nПрав нет, только плашка"
    await say(bot, chat_id, f"🏷 {mention(uid, name)} теперь с тегом <b>{esc(text)}</b>{extra}", reply_to=message)
