"""Команды только для владельца в личке (их видишь только ты в меню по кнопке /):
  /admin    админка
  /health   состояние сервера: память, диск, пульс, бэкап
  /preview  итоги дня картинками для любого чата, только тебе
  /backup   бэкап базы прямо сейчас (в канал бэкапов, если он задан)
  /give     выдать монеты людям (можно сразу многим)
  /chats    список чатов
  /maint    режим «меня обновляют»: /maint (на 2 часа), /maint 30 (на 30 минут), /maint off
  /ban      бан в личке спамеру: /ban 123456, /ban @ник или ответом на пересланное от него. /unban 123456, /bans список
Работают только в личке и только для OWNER_IDS (фильтр в admin/__init__.py)."""

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot import db
from bot.handlers.admin.common import BACK_MENU, kb, show
from bot.textutil import esc, short

router = Router(name="admin-owner-cmds")


@router.message(Command("health"))
async def cmd_health(message: Message, state: FSMContext) -> None:
    from bot.handlers.admin.settings import health_text
    await state.clear()
    await show(message, await health_text(), kb([[("🔄 Обновить", "cfg:hl")], [BACK_MENU]]))


@router.message(Command("preview"))
async def cmd_preview(message: Message, state: FSMContext) -> None:
    await state.clear()
    chats = [c for c in await db.list_chats() if c["approved"]]
    if not chats:
        return await message.answer("Чатов пока нет.")
    rows = [[(f"👁 {short(c['title'] or str(c['chat_id']), 40)}", f"ch:rp:{c['chat_id']}")] for c in chats[:30]]
    await show(message, "👁 <b>Итоги дня картинками</b>\n\nВыбери чат: соберу итоги за сегодня и пришлю только тебе, "
                        "в чат ничего не уйдёт.", kb(rows + [[BACK_MENU]]))


@router.message(Command("backup"))
async def cmd_backup(message: Message, bot: Bot, state: FSMContext) -> None:
    from bot.services import backup
    await state.clear()
    wait = await message.answer("💾 Делаю бэкап…")
    try:
        path = await backup.run(bot)
        await wait.edit_text(f"✅ Бэкап готов: {path.name}, {path.stat().st_size // 1024} КБ")
    except Exception as exc:
        await wait.edit_text(f"⚠️ Бэкап не получился: {exc}")


@router.message(Command("give"))
async def cmd_give(message: Message, state: FSMContext) -> None:
    from bot.handlers.admin.economy import GiveCoins
    await state.set_state(GiveCoins.who)
    await message.answer("🎁 Кому выдать монеты? Пришли @username или ID, можно сразу многим через запятую.\n"
                         "Отмена: /cancel")


@router.message(Command("chats"))
async def cmd_chats(message: Message, state: FSMContext) -> None:
    await state.clear()
    await show(message, "💬 Чаты", kb([[("💬 Открыть список чатов", "ch:list")]]))


@router.message(Command("maint"))
async def cmd_maint(message: Message, state: FSMContext) -> None:
    import time
    from datetime import datetime

    from bot import config
    from bot.services import maint
    await state.clear()
    arg = ((message.text or "").split(maxsplit=1)[1:] or [""])[0].strip().lower()
    if arg in ("off", "выкл", "0", "стоп", "нет"):
        await maint.turn_off()
        return await message.answer("✅ Режим обновления выключен, бот снова говорит как обычно.")
    if not arg and maint.is_on():
        left = int((maint.until() - time.time()) // 60) + 1
        return await message.answer(f"🔧 Режим обновления включён ещё {left} мин.\n"
                                    "Выключить: /maint off. Продлить: /maint 60")
    minutes = int(arg) if arg.isdigit() and 1 <= int(arg) <= 1440 else maint.DEFAULT_MIN
    until = await maint.turn_on(minutes)
    await message.answer(f"🔧 Режим обновления включён до {datetime.fromtimestamp(until, config.TZ):%H:%M}.\n\n"
                         "Нейросеть на паузе, сам в разговоры не лезет, на обращения отвечает шуткой вроде "
                         f"<i>{maint.PHRASES[0]}</i>\nИгры и команды работают. Выключить: /maint off",
                         parse_mode="HTML")


@router.message(Command("voicetest"))
async def cmd_voicetest(message: Message, bot: Bot, state: FSMContext) -> None:
    """Проверка голоса: Захар говорит фразу (или твой текст после команды). Только владельцу."""
    from aiogram.types import BufferedInputFile

    from bot.services import voice
    await state.clear()
    if not voice.available():
        return await message.answer("🎙 Ключа нет: добавь YANDEX_API_KEY в .env на сервере и перезапусти бота")
    from bot import config
    default = (f"Привет, я {config.DEFAULT_NAME or 'тут'}. Теперь умею говорить голосом, так что слушайте внимательно."
               if config.FEMALE else "Салам, я Бакси. Теперь умею говорить голосом, так что держитесь.")
    text = (message.text or "").partition(" ")[2].strip() or default
    audio = await voice.synth(text)
    if not audio:
        return await message.answer("🎙 Яндекс не ответил. Смотри логи: journalctl -u linkhub -n 50 | grep -i озвуч")
    cur = await voice.settings()
    await bot.send_voice(message.chat.id, BufferedInputFile(audio, "baxi.ogg"),
                         caption=f"🎙 {cur['voice']} · {cur['role'] or 'обычный'} · {cur['speed']}")


async def _who(message: Message, arg: str) -> tuple[int, str]:
    """ID и имя: из числа, @ника (если бот его видел) или ответа на пересланное сообщение."""
    rt = message.reply_to_message
    origin = getattr(rt, "forward_origin", None) if rt else None
    user = getattr(origin, "sender_user", None) if origin else None
    if user:
        return user.id, user.full_name
    t = (arg or "").strip().lstrip("@")
    if t.isdigit():
        rows = await db.fetch_all("SELECT name FROM users WHERE user_id = ? LIMIT 1", (int(t),))
        return int(t), (rows[0]["name"] if rows else t)
    if t:
        rows = await db.fetch_all("SELECT user_id, name FROM users WHERE LOWER(username) = LOWER(?) LIMIT 1", (t,))
        if rows:
            return rows[0]["user_id"], rows[0]["name"] or t
    return 0, ""


@router.message(Command("ban"))
async def cmd_ban(message: Message, command: CommandObject, state: FSMContext) -> None:
    from bot import config
    from bot.services import dmban
    await state.clear()
    uid, name = await _who(message, command.args or "")
    if not uid:
        return await message.answer("🚫 Кого забанить в личке? /ban 123456, /ban @ник или ответом на пересланное от него\n"
                                    "ID видно по /id в чате")
    if uid in config.OWNER_IDS:
        return await message.answer("Владельца забанить нельзя")
    await dmban.ban(uid, name)
    await message.answer(f"🚫 {esc(name)} (<code>{uid}</code>) в бане в личке: бот ему больше не отвечает. "
                         f"В чатах всё как было\nРазбан: /unban {uid}", parse_mode="HTML")


@router.message(Command("unban"))
async def cmd_unban(message: Message, command: CommandObject, state: FSMContext) -> None:
    from bot.services import dmban
    await state.clear()
    uid, name = await _who(message, command.args or "")
    if not uid:
        return await message.answer("Кого разбанить? /unban 123456")
    ok = await dmban.unban(uid)
    await message.answer(f"✅ {esc(name)} разбанен в личке" if ok else "Его нет в бане")


@router.message(Command("bans"))
async def cmd_bans(message: Message, state: FSMContext) -> None:
    from bot.services import dmban
    await state.clear()
    d = await dmban.banned()
    if not d:
        return await message.answer("🚫 Бан в личке пуст")
    lines = ["🚫 <b>Бан в личке</b>", ""] + [f"• {esc(n)} · <code>{i}</code>" for i, n in list(d.items())[:50]]
    rows = [[(f"✅ {short(n, 14)}", f"dban:u:{i}")] for i, n in list(d.items())[:20]]
    await show(message, "\n".join(lines), kb(rows + [[BACK_MENU]]))


@router.callback_query(F.data.startswith("dban:u:"))
async def cb_unban(cb: CallbackQuery) -> None:
    from bot.services import dmban
    await dmban.unban(int(cb.data.split(":")[2]))
    await cb.answer("✅ Разбанен", show_alert=True)
    d = await dmban.banned()
    lines = ["🚫 <b>Бан в личке</b>", ""] + ([f"• {esc(n)} · <code>{i}</code>" for i, n in list(d.items())[:50]] or ["Пусто"])
    rows = [[(f"✅ {short(n, 14)}", f"dban:u:{i}")] for i, n in list(d.items())[:20]]
    await show(cb, "\n".join(lines), kb(rows + [[BACK_MENU]]))
