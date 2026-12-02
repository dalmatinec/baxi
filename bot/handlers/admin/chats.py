"""Админка → Чаты: список, заявки, доступ и аренда, реклама в чате. Сами настройки бота (характер, частота,
фишки, правила, триггеры) открываются кнопкой «⚙️ Настроить бота» в том же меню, что у админов чатов."""

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from bot import config, db
from bot.cards.results import STYLES, style_for
from bot.services import approval
from bot.handlers.admin.common import BACK_MENU, kb, pct, show
from bot.textutil import esc, plural, short

router = Router(name="admin-chats")

def _status(c) -> str:
    if not c["active"]:
        return "⚠️ бота нет в чате (удалили или вышел)"
    if not c["approved"]:
        return "⏳ ждёт одобрения, бот молчит"
    if c["free"]:
        return "🆓 бесплатный тариф: без нейросети"
    if c["rent_until"]:
        kind = "🎁 пробный" if c["trial"] else "📅 аренда"
        return f"{kind} до {approval.until_text(c['rent_until'])}"
    return "✅ работает, без срока"


async def _card(target, chat_id: int) -> None:
    """Карточка чата: коротко о главном и разделы настроек."""
    c = await db.get_chat(chat_id)
    if c is None:
        return await show(target, "Чат не найден.", kb([[("⬅️ Чаты", "ch:list")]]))
    if not c["active"]:
        return await show(target, f"💬 <b>{esc(c['title'] or str(chat_id))}</b>\n{_status(c)}\n\n"
                                  "Бота в этом чате уже нет. Его можно убрать из списка вместе с историей "
                                  "и статистикой этого чата.",
                          kb([[("📦 Перенести всё в другой чат", f"mc:mv:{chat_id}", "primary")],
                              [("🗑 Убрать из списка", f"ch:del:{chat_id}", "danger")],
                              [("⬅️ Удалённые чаты", "ch:dead"), BACK_MENU]]))
    text = (f"💬 <b>{esc(c['title'] or str(chat_id))}</b>\n"
            f"{_status(c)}\n\n"
            f"🎭 Бот здесь: <b>{esc(c['bot_name'])}</b>, болтает {pct(c['chance'])}\n"
            f"👥 Участников: {c['members'] or '?'}\n"
            f"👤 Добавил: {approval.adder_html(c)}\n"
            f"📣 Реклама в чате: {'✅ идёт' if c['ads'] else '❌ выключена'}")
    cid = chat_id
    pending = c["active"] and not c["approved"]
    await show(target, text, kb([
        [("✅ Разрешить", f"ap:ok:{cid}", "success"), (f"🎁 Пробные {config.TRIAL_DAYS} дн", f"ap:trial:{cid}")]
        if pending else [],
        [("⚙️ Настроить бота в чате", f"mc:o:{cid}", "primary")] if not pending else [],
        [("📅 Доступ и аренда", f"ch:s:{cid}:rent"),
         (f"📣 Реклама: {'✅' if c['ads'] else '❌'}", f"ch:ads:{cid}")],
        [("👁 Итоги картинками", f"ch:rp:{cid}"),
         (f"🎨 Цвет: {STYLES[style_for(cid, c['card_style'])][0]}", f"ch:cs:{cid}")] if not pending else [],
        [("🗣 Написать от бота", f"ch:say:{cid}"), ("🎙 Сказать голосом", f"ch:sayv:{cid}")]
        if not pending else [],
        [(f"🔔 Тегать: {'✅' if c['tag_user'] else 'выкл'}", f"ch:tg:{cid}"),
         (f"🎙 Голос: {'✅' if c['voice'] else 'выкл'}", f"ch:vc:{cid}")] if not pending else [],
        [("🚫 Отказать", f"ap:no:{cid}", "danger")] if pending else [],
    ] + _contact(c) + [[("🧠 Стереть заметки", f"ch:nz:{cid}"), ("🚪 Выйти из чата", f"ch:bye:{cid}")]
                       if not pending else [],
                       [("⬅️ Чаты", "ch:list"), BACK_MENU]]))


def _contact(c) -> list[list[tuple]]:
    """Связь с тем, кто добавил бота: через бота и напрямую по юзернейму."""
    if not c["added_by"]:
        return []
    row = [("✍️ Написать ему", f"sup:{c['added_by']}")]
    if c["added_username"]:
        row.append((f"💬 @{c['added_username']}", f"https://t.me/{c['added_username']}"))
    return [row]


async def _section(target, chat_id: int, sec: str = "rent") -> None:
    c = await db.get_chat(chat_id)
    if c is None:
        return await show(target, "Чат не найден.", kb([[("⬅️ Чаты", "ch:list")]]))
    cid = chat_id
    title = esc(c["title"] or str(chat_id))
    text = (f"📅 <b>Доступ и аренда</b> · {title}\n\nСейчас: {_status(c)}\n\n"
            "<i>Аренда: бот сам предупредит за 3 дня до конца (пробный период: за день) и выйдет, когда срок "
            "кончится.</i>")
    rows = [[("✅ Разрешить", f"ap:ok:{cid}", "success")] if c["active"] and not c["approved"] else [],
            [("📅 +30 дней", f"ap:rent:{cid}", "primary"), (f"🎁 Пробные {config.TRIAL_DAYS} дн", f"ap:trial:{cid}")]
            if c["active"] else [],
            [("♾ Без срока", f"ap:inf:{cid}"), ("🆓 На бесплатный", f"ap:free:{cid}")] if c["active"] else [],
            [("⬅️ К чату", f"ch:o:{cid}"), BACK_MENU],
            [("🚪 Вывести бота из чата", f"ch:bye:{cid}")] if c["active"] else []]
    await show(target, text, kb(rows))


@router.callback_query(F.data.startswith("ch:s:"))
async def cb_section(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    _, _, cid, sec = cb.data.split(":")
    await _section(cb, int(cid), sec)


@router.callback_query(F.data == "ch:list")
async def cb_list(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await _list(cb)


async def _list(cb: CallbackQuery) -> None:
    chats = [c for c in await db.list_chats(active_only=False) if c["active"]]
    dead = await db.inactive_chats()
    rows = [[(("⏳ " if not c["approved"] else "📅 " if c["rent_until"] else "")
              + short(c["title"] or str(c["chat_id"]), 40),
              f"ch:o:{c['chat_id']}")] for c in chats[:50]]
    rows.append([("🔍 Проверить чаты", "ch:scan")])
    if dead:
        rows.append([(f"🗑 Удалённые чаты ({len(dead)})", "ch:dead")])
    text = ("💬 <b>Чаты</b>\n\nВыбери чат, чтобы настроить бота в нём." if chats else
            "💬 <b>Чаты</b>\n\nРабочих чатов пока нет. Добавь бота в группу, и она появится здесь.")
    await show(cb, text + "\n\n<i>🔍 Проверить: найду чаты, которые удалили или откуда бота выгнали, "
                          "пока он был выключен.</i>", kb(rows + [[BACK_MENU]]))


@router.callback_query(F.data == "ch:scan")
async def cb_scan(cb: CallbackQuery) -> None:
    await cb.answer("Проверяю...")
    gone = []
    for c in await db.list_chats(active_only=False):
        if c["active"] and await approval.bot_present(cb.bot, c["chat_id"]) is False:
            await db.update_chat(c["chat_id"], active=0, approved=0, pending_since=0)
            gone.append(c["title"] or str(c["chat_id"]))
    text = (f"🔍 Нашёл {len(gone)} {plural(len(gone), ('чат', 'чата', 'чатов'))} без бота:\n" + "\n".join(f"• {esc(t)}" for t in gone[:30])
            if gone else "🔍 Все чаты на месте, бот есть в каждом.")
    await show(cb, text, kb([[("🗑 Удалённые чаты", "ch:dead")] if gone else [], [("⬅️ Чаты", "ch:list"), BACK_MENU]]))


@router.callback_query(F.data == "ch:dead")
async def cb_dead(cb: CallbackQuery) -> None:
    dead = await db.inactive_chats()
    if not dead:
        return await show(cb, "🗑 Удалённых чатов нет.", kb([[("⬅️ Чаты", "ch:list"), BACK_MENU]]))
    rows = [[("⚠️ " + short(c["title"] or str(c["chat_id"]), 40), f"ch:o:{c['chat_id']}")] for c in dead[:40]]
    await show(cb, f"🗑 <b>Удалённые чаты</b>: {len(dead)}\n\nЧаты, где бота больше нет: его выгнали, чат удалили "
                   "или ты сам его вывел. Можно убрать их из списка вместе с историей и статистикой. "
                   "Платежи и заказы останутся.",
               kb(rows + [[("🗑 Убрать все из списка", "ch:purge", "danger")], [("⬅️ Чаты", "ch:list"), BACK_MENU]]))


@router.callback_query(F.data == "ch:purge")
async def cb_purge(cb: CallbackQuery) -> None:
    dead = await db.inactive_chats()
    for c in dead:
        await db.delete_chat(c["chat_id"])
    await cb.answer(f"🗑 Убрал {len(dead)}")
    await _list(cb)


@router.callback_query(F.data.startswith("ch:del:"))
async def cb_delete(cb: CallbackQuery) -> None:
    chat_id = int(cb.data.split(":")[2])
    chat = await db.get_chat(chat_id)
    if chat and chat["active"]:
        return await cb.answer("Бот ещё в этом чате. Сначала выйди из него.", show_alert=True)
    await db.delete_chat(chat_id)
    await cb.answer("🗑 Убрал из списка")
    await cb_dead(cb)


@router.callback_query(F.data.startswith("ch:o:"))
async def cb_open(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await _card(cb, int(cb.data.split(":")[2]))


@router.callback_query(F.data.startswith("ch:bye:"))
async def cb_bye(cb: CallbackQuery) -> None:
    """Выход из чата только с подтверждением: случайно нажать нельзя."""
    cid = int(cb.data.split(":")[2])
    chat = await db.get_chat(cid)
    if not chat:
        return await cb.answer("чат не найден")
    await show(cb, f"⚠️ <b>Выйти из чата {esc(chat['title'] or str(cid))}?</b>\n\n"
                   "Бот попрощается и выйдет. Вернуть его сможет только админ чата, добавив заново.\n\n"
                   "• <b>Выйти</b>: настройки и история сохранятся, чат будет в «Удалённых чатах».\n"
                   "• <b>Выйти и убрать из списка</b>: чат исчезнет из админки вместе с историей и статистикой.",
               kb([[("Нет, оставить", f"ch:o:{cid}", "success")],
                   [("🚪 Выйти", f"ap:no:{cid}"), ("🗑 Выйти и убрать из списка", f"ch:gone:{cid}", "danger")]]))


@router.callback_query(F.data.startswith(("ch:nz:", "ch:NZ:")))
async def cb_clear_chat_notes(cb: CallbackQuery) -> None:
    """Стереть, что бот помнит о людях этого чата (с подтверждением). Бот узнает их заново."""
    op, cid = cb.data.split(":")[1], int(cb.data.split(":")[2])
    if op == "nz":
        await cb.answer()
        return await show(cb, "🧠 <b>Стереть заметки о людях этого чата?</b>\n\nБот забудет имена, увлечения и прочее, "
                              "что запомнил, и узнает людей заново: первая заметка через 20 сообщений человека. "
                              "Переписка, ранги, монеты и репутация останутся.",
                          kb([[("Нет", f"ch:o:{cid}")], [("🧠 Да, стереть", f"ch:NZ:{cid}", "danger")]]))
    n = await db.clear_notes(chat_id=cid)
    await cb.answer(f"Стёр заметки: {n}", show_alert=True)
    await _card(cb, cid)


@router.callback_query(F.data.startswith("ch:rp:"))
async def cb_results_preview(cb: CallbackQuery, bot: Bot) -> None:
    """Итоги этого чата за сегодня картинками только тебе в личку. В чат ничего не уходит."""
    cid = int(cb.data.split(":")[2])
    await cb.answer("Собираю итоги, пару секунд…")
    from bot.services.daily import preview_results
    why = await preview_results(bot, await db.get_chat(cid), cb.from_user.id)
    if why:
        await cb.message.answer(f"👁 {why}")


@router.callback_query(F.data.startswith("ch:cs:"))
async def cb_card_style(cb: CallbackQuery) -> None:
    """Цвет карточек итогов: по кругу Море, Ночь, Закат, Изумруд, Графит, Вишня."""
    cid = int(cb.data.split(":")[2])
    chat = await db.get_chat(cid)
    nxt = (style_for(cid, chat["card_style"]) + 1) % len(STYLES)
    await db.update_chat(cid, card_style=nxt)
    await cb.answer(f"🎨 {STYLES[nxt][0]}. Посмотреть: Итоги картинками")
    await _card(cb, cid)


@router.callback_query(F.data.startswith("ch:gone:"))
async def cb_leave_delete(cb: CallbackQuery, bot: Bot) -> None:
    """Выйти из чата и сразу стереть его из базы: для тестовых и ненужных чатов."""
    cid = int(cb.data.split(":")[2])
    await approval.leave(bot, cid, "Тебе нужно уйти из этого чата.")
    await db.delete_chat(cid)
    await cb.answer("🗑 Вышел и убрал из списка", show_alert=True)
    await _list(cb)


@router.callback_query(F.data.startswith("ch:vc:"))
async def cb_voice(cb: CallbackQuery) -> None:
    """🎙 Голос в чате: слышит голосовые и иногда отвечает голосом. Нужен YANDEX_API_KEY в .env."""
    from bot.services import voice
    if not voice.available():
        return await cb.answer("Сначала добавь YANDEX_API_KEY в .env на сервере и перезапусти бота", show_alert=True)
    cid = int(cb.data.split(":")[2])
    chat = await db.get_chat(cid)
    if chat:
        await db.update_chat(cid, voice=0 if chat["voice"] else 1)
        await cb.answer("🎙 Голос включён" if not chat["voice"] else "🎙 Голос выключен")
    await _card(cb, cid)


@router.callback_query(F.data.startswith("ch:ads:"))
async def cb_ads(cb: CallbackQuery) -> None:
    cid = int(cb.data.split(":")[2])
    chat = await db.get_chat(cid)
    if chat:
        await db.update_chat(cid, ads=0 if chat["ads"] else 1)
    await _card(cb, cid)


# ---------- одобрение и аренда ----------

@router.callback_query(F.data.startswith("ap:"))
async def cb_approval(cb: CallbackQuery) -> None:
    _, action, cid = cb.data.split(":")
    chat_id = int(cid)
    chat = await db.get_chat(chat_id)
    if chat is None:
        return await cb.answer("чат не найден")
    bot = cb.bot
    if action == "ok":
        await approval.approve(bot, chat_id)
        await cb.answer("✅ Разрешил")
    elif action == "rent":
        await approval.approve(bot, chat_id, rent_days=approval.RENT_DAYS, announce=not chat["approved"])
        chat = await db.get_chat(chat_id)
        await cb.answer(f"📅 Аренда до {approval.until_text(chat['rent_until'])}")
    elif action == "free":
        await db.update_chat(chat_id, approved=1, pending_since=0, rent_until=0, trial=0, free=1)
        await cb.answer("🆓 Чат на бесплатном тарифе")
    elif action == "trial":
        await approval.approve(bot, chat_id, rent_days=config.TRIAL_DAYS, announce=not chat["approved"], trial=True)
        await db.update_chat(chat_id, trial_used=1)
        chat = await db.get_chat(chat_id)
        await cb.answer(f"🎁 Пробный период до {approval.until_text(chat['rent_until'])}")
    elif action == "inf":
        await db.update_chat(chat_id, rent_until=0, rent_warned=0, trial=0, free=0)
        await cb.answer("♾ Теперь без срока")
    elif action == "no":
        await approval.leave(bot, chat_id, "Хозяин попросил тебя уйти из этого чата.")
        await cb.answer("🚪 Вышел из чата")
        return await _card(cb, chat_id)
    await _section(cb, chat_id, "rent")


class TagUser(StatesGroup):
    uid = State()


async def _tag_screen(target, cid: int) -> None:
    c = await db.get_chat(cid)
    if c["tag_user"]:
        u = await db.get_user(cid, c["tag_user"])
        who = f"<b>{esc(u['name'])}</b> (ID <code>{c['tag_user']}</code>)" if u else f"ID <code>{c['tag_user']}</code>"
        now = f"Сейчас бот в каждом своём сообщении в этом чате тегает {who}."
    else:
        now = "Сейчас выключено."
    await show(target, f"🔔 <b>Тегать человека</b>\n{esc(c['title'] or str(cid))}\n\n{now}\n\n"
                       "Пришли ID человека (число). Бот будет дописывать упоминание в конец каждого своего "
                       "сообщения в этом чате. В других чатах ничего не меняется. Если бот и так отвечает этому "
                       "человеку, второй раз не тегает.\n\nID можно узнать в /admin → люди или у @userinfobot.",
               kb([[("🔕 Выключить", f"ch:tgoff:{cid}")] if c["tag_user"] else [],
                   [("⬅️ К чату", f"ch:o:{cid}")]]))


@router.callback_query(F.data.startswith("ch:tg:"))
async def cb_tag(cb: CallbackQuery, state: FSMContext) -> None:
    cid = int(cb.data.split(":")[2])
    await state.set_state(TagUser.uid)
    await state.update_data(cid=cid)
    await cb.answer()
    await _tag_screen(cb, cid)


@router.callback_query(F.data.startswith("ch:tgoff:"))
async def cb_tag_off(cb: CallbackQuery, state: FSMContext) -> None:
    cid = int(cb.data.split(":")[2])
    await state.clear()
    await db.update_chat(cid, tag_user=0)
    from bot.services import out
    await out.load_tags()
    await cb.answer("🔕 Больше не тегает")
    await _card(cb, cid)


@router.message(TagUser.uid, F.text)
async def on_tag_uid(message: Message, state: FSMContext) -> None:
    raw = message.text.strip()
    if not raw.isdigit() or not 4 <= len(raw) <= 15:
        return await message.answer("Нужен числовой ID, например <code>123456789</code>", parse_mode="HTML")
    cid = (await state.get_data()).get("cid")
    await state.clear()
    await db.update_chat(cid, tag_user=int(raw))
    from bot.services import out
    await out.load_tags()
    name = out.TAGS.get(cid, (0, ""))[1]
    await message.answer(f"✅ Готово: бот в этом чате тегает {esc(name) if name else 'ID ' + raw} в каждом сообщении."
                         + ("" if name else "\nЭтого человека бот в чате ещё не видел, тег будет без имени, "
                            "пока он не напишет."),
                         reply_markup=kb([[("⬅️ К чату", f"ch:o:{cid}")]]))


# ---------- написать в чат от лица бота: текстом или голосом ----------

class SayAs(StatesGroup):
    msg = State()


@router.callback_query(F.data.startswith(("ch:say:", "ch:sayv:")))
async def cb_say(cb: CallbackQuery, state: FSMContext) -> None:
    voice_mode = cb.data.startswith("ch:sayv:")
    cid = int(cb.data.split(":")[2])
    chat = await db.get_chat(cid)
    if not chat:
        return await cb.answer("чат не найден", show_alert=True)
    if voice_mode:
        from bot.services import voice
        if not voice.available():
            return await cb.answer("нет YANDEX_API_KEY в .env", show_alert=True)
    await state.set_state(SayAs.msg)
    await state.update_data(chat_id=cid, voice=voice_mode)
    how = ("🎙 Пиши текст, Бакси скажет его голосом в чат. Или пришли своё голосовое, перешлю как есть."
           if voice_mode else
           "🗣 Пиши, что сказать: текст с премиум-эмодзи, фото, гифку, стикер или голосовое. Уйдёт в чат от имени бота.")
    await show(cb, f"<b>{esc(chat['title'] or str(cid))}</b>\n\n{how}\n\nМожно несколько сообщений подряд. "
                   "Ответить на конкретное сообщение нельзя, просто в чат.",
               kb([[("✅ Готово", f"ch:o:{cid}")]]))


@router.message(SayAs.msg)
async def on_say(message: Message, bot: Bot, state: FSMContext) -> None:
    data = await state.get_data()
    cid, voice_mode = data["chat_id"], data.get("voice")
    chat = await db.get_chat(cid)
    try:
        if voice_mode and message.text:
            from aiogram.types import BufferedInputFile

            from bot.services import voice
            audio = await voice.synth(message.text)
            if not audio:
                return await message.answer("Яндекс не ответил, попробуй ещё раз")
            sent = await bot.send_voice(cid, BufferedInputFile(audio, "baxi.ogg"))
            said = message.text
        else:
            sent = await bot.copy_message(cid, message.chat.id, message.message_id)
            said = message.text or message.caption or "[медиа от бота]"
        if chat:   # чтобы бот помнил, что «сам» это сказал
            await db.add_history(cid, getattr(sent, "message_id", 0), bot.id, chat["bot_name"], said[:1000], is_bot=True)
        await message.answer("✅ Отправил. Можно ещё или ✅ Готово", reply_markup=kb([[("✅ Готово", f"ch:o:{cid}")]]))
    except Exception as exc:
        await message.answer(f"Не отправилось: {esc(str(exc)[:200])}")
