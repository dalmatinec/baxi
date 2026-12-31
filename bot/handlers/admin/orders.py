"""Супер-админка: заказы рекламы (одобрить, отклонить, отметить оплату), форматы и цены, рассылка."""

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from bot import config, db
from bot.handlers.admin.ads import BUTTONS_HINT
from bot.handlers.admin.common import BACK_MENU, kb, onoff, show
from bot.services import adorders
from bot.services.ads import extract_post, send_ad
from bot.textutil import esc, parse_buttons, short

router = Router(name="admin-orders")

STATUS = {"moderation": "🕵️ на проверке", "awaiting": "⏳ ждёт оплату", "paid": "💸 оплачен",
          "running": "▶️ идёт", "done": "✅ выполнен", "rejected": "❌ отклонён", "expired": "⌛ не оплачен"}
DAYS = [1, 2, 3, 5, 7, 14]
KIND_ICON = {"item": "🛒", "coins": "💵", "rent": "📅", "wl": "💼", "wlf": "💼"}
KIND_NAME = {"item": "🛒 товар из магазина", "coins": "💵 монеты", "rent": "📅 аренда чата", "wl": "💼 свой бот",
             "wlf": "💼 свой бот"}


class PriceEdit(StatesGroup):
    price = State()
    title = State()


class Broadcast(StatesGroup):
    pick = State()
    post = State()
    buttons = State()
    ready_text = State()   # готовая реклама: ждём свой текст, кнопки остаются


# ---------- заказы ----------

@router.callback_query(F.data == "or:list")
async def cb_orders(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    items = await db.orders_by_status(*STATUS, limit=20)
    items = [o for o in items if o["price"]]  # свои рассылки не показываем
    rows = [[(f"#{o['id']} {KIND_ICON.get(o['kind'], '📣')} {STATUS.get(o['status'], o['status'])} · "
              f"{short(o['title'], 18)}", f"or:o:{o['id']}")] for o in items]
    await show(cb, "🧾 <b>Заказы</b> (последние 20)\n📣 реклама · 🛒 товар · 💵 монеты · 📅 аренда · 💼 свой бот"
               if items else "🧾 Заказов пока нет.", kb(rows + [[BACK_MENU]]))


async def _order_card(target, oid: int) -> None:
    o = await db.get_order(oid)
    if not o:
        return await show(target, "Заказ не найден", kb([[("⬅️ Заказы", "or:list")]]))
    text = (f"🧾 <b>Заказ #{oid}</b> · {STATUS.get(o['status'], o['status'])}\n\n"
            f"Что: {KIND_NAME.get(o['kind'], '📣 реклама')}\n"
            f"{'Товар' if o['kind'] in adorders.SERVICE_KINDS else 'Формат'}: {esc(o['title'])}\nЦена: {o['price']:g} USDT\n"
            + (f"К оплате: <code>{adorders.usdt(o['amount'])}</code> USDT\n" if o["amount"] else "")
            + f"Заказчик: {esc(o['user_name'])} (<code>{o['user_id']}</code>)\n"
            + (f"Результат: {esc(o['result'])}\n" if o["result"] else "")
            + (f"Транзакция: <code>{esc(short(o['tx'], 40))}</code>\n" if o["tx"] else ""))
    has_post = o["kind"] not in adorders.SERVICE_KINDS and (o["text_html"] or o["file_id"])
    rows = [[("👁 Пост", f"or:v:{oid}")]] if has_post else []   # у товаров, монет и аренды поста нет
    if o["status"] == "moderation":
        rows.append([("✅ Одобрить", f"ord:ok:{oid}", "success"), ("❌ Отклонить", f"ord:no:{oid}", "danger")])
    if o["status"] in ("moderation", "awaiting", "expired"):
        rows.append([("💵 Оплачено напрямую", f"ord:paid:{oid}")])
    rows.append([("⬅️ Заказы", "or:list"), BACK_MENU])
    await show(target, text, kb(rows))


@router.callback_query(F.data.startswith("or:o:"))
async def cb_order(cb: CallbackQuery) -> None:
    await _order_card(cb, int(cb.data.split(":")[2]))


@router.callback_query(F.data.startswith("or:v:"))
async def cb_order_post(cb: CallbackQuery, bot: Bot) -> None:
    order = await db.get_order(int(cb.data.split(":")[2]))
    if not order or not (order["text_html"] or order["file_id"]):
        return await cb.answer("У этого заказа нет поста: это товар, монеты или аренда", show_alert=True)
    await cb.answer()
    await send_ad(bot, order, cb.from_user.id)


@router.callback_query(F.data.regexp(r"^ord:(ok|no|paid):\d+$"))
async def cb_decide(cb: CallbackQuery, bot: Bot) -> None:
    _, action, oid = cb.data.split(":")
    oid = int(oid)
    order = await db.get_order(oid)
    if not order:
        return await cb.answer("Заказ не найден")
    if action == "ok":
        if order["status"] != "moderation":
            return await cb.answer("Уже решено")
        await adorders.approve(bot, oid)
        await cb.answer("✅ Одобрен, заказчику ушли реквизиты")
    elif action == "no":
        if order["status"] != "moderation":
            return await cb.answer("Уже решено")
        await db.update_order(oid, status="rejected")
        try:
            await bot.send_message(order["user_id"], f"❌ Заказ #{oid} не прошёл проверку. "
                                                     "Подробности можно узнать в поддержке.")
        except Exception:
            pass
        await cb.answer("❌ Отклонён")
    elif action == "paid":
        await adorders.mark_paid(bot, oid, "manual")
        await cb.answer("💵 Отмечен оплаченным, запускаю")
    await _order_card(cb, oid)


# ---------- форматы и цены ----------

@router.callback_query(F.data == "pr:list")
async def cb_products(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await db.seed_products(adorders.DEFAULT_PRODUCTS)
    rows = [[(f"{'' if p['enabled'] else '⏸ '}{short(p['title'], 30)} · ${p['price']:g}", f"pr:o:{p['id']}")]
            for p in await db.products(enabled_only=False)]
    await show(cb, "🛍 <b>Форматы и цены рекламы</b>\n\nТак их видят люди в личке → Реклама.", kb(rows + [[BACK_MENU]]))


async def _product_card(target, pid: int) -> None:
    p = await db.get_product(pid)
    if not p:
        return
    await show(target, f"🛍 <b>{esc(p['title'])}</b>\n\nЧто это: {adorders.KIND_TEXT.get(p['kind'], p['kind'])}\n"
                       f"Цена: <b>{p['price']:g} USDT</b>\nДней подряд: {p['days']}\nПоказывается: {onoff(p['enabled'])}",
               kb([[("💵 Цена", f"pr:pr:{pid}"), ("✏️ Название", f"pr:ti:{pid}")],
                   [(f"📅 Дней: {p['days']}", f"pr:d:{pid}")] if p["kind"] == "groups" else [],
                   [("⏸ Скрыть" if p["enabled"] else "▶️ Показывать", f"pr:e:{pid}")],
                   [("⬅️ Форматы", "pr:list")]]))


@router.callback_query(F.data.startswith("pr:o:"))
async def cb_product(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await _product_card(cb, int(cb.data.split(":")[2]))


@router.callback_query(F.data.startswith(("pr:d:", "pr:e:")))
async def cb_product_quick(cb: CallbackQuery) -> None:
    pid = int(cb.data.split(":")[2])
    p = await db.get_product(pid)
    if p and cb.data.startswith("pr:d:"):
        await db.update_product(pid, days=next((d for d in DAYS if d > p["days"]), DAYS[0]))
    elif p:
        await db.update_product(pid, enabled=0 if p["enabled"] else 1)
    await _product_card(cb, pid)


@router.callback_query(F.data.startswith(("pr:pr:", "pr:ti:")))
async def cb_product_edit(cb: CallbackQuery, state: FSMContext) -> None:
    pid = int(cb.data.split(":")[2])
    is_price = cb.data.startswith("pr:pr:")
    await state.set_state(PriceEdit.price if is_price else PriceEdit.title)
    await state.update_data(pid=pid)
    await show(cb, "💵 Пришли новую цену в USDT, например 12.5" if is_price else "✏️ Пришли новое название формата",
               kb([[("Отмена", f"pr:o:{pid}")]]))


@router.message(PriceEdit.price, F.text)
async def on_price(message: Message, state: FSMContext) -> None:
    try:
        price = round(float(message.text.replace(",", ".").strip()), 2)
        assert 0 < price < 100000
    except (ValueError, AssertionError):
        return await message.answer("Нужно число больше нуля, например 12.5")
    pid = (await state.get_data())["pid"]
    await state.clear()
    await db.update_product(pid, price=price)
    await _product_card(message, pid)


@router.message(PriceEdit.title, F.text)
async def on_title(message: Message, state: FSMContext) -> None:
    pid = (await state.get_data())["pid"]
    await state.clear()
    await db.update_product(pid, title=message.text.strip()[:60])
    await _product_card(message, pid)


# ---------- рассылка ----------

TARGETS = {"dm": "👤 в личку бота", "groups": "👥 по группам", "both": "🌐 везде", "pick": "💬 в выбранные чаты"}


@router.callback_query(F.data == "bc:new")
async def cb_broadcast(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    reach = await db.reach()
    await show(cb, f"📢 <b>Рассылка</b>\n\nВ личке: {reach['dm']} человек\nГрупп: {reach['chats']} "
                   f"({reach['members']} участников)\n\nКуда отправить?",
               kb([[("🔥 Готовая реклама Бакси", "bc:rd", "success")],
                   [("👤 В личку", "bc:t:dm"), ("👥 По группам", "bc:t:groups")],
                   [("💬 Выбрать чаты", "bc:t:pick"), ("🌐 Везде", "bc:t:both", "primary")], [BACK_MENU]]))


# ---------- 🔥 готовая реклама Бакси: текст и кнопки канала, чата, сайта уже вставлены ----------

READY_HTML = (
    "🔥 <b>Бакси + Гард: два бота в одном</b>\n\n"
    "Хватит держать в чате модератора, бота для приветствий и бота для игр. Бакси теперь делает всё сам.\n\n"
    "🛡 <b>Полноценный модератор</b>\n"
    "Мут, бан и преды одним словом, антиспам, стоп-слова, запрет пересылок, режим атаки от набега ботов, "
    "выдача админки кнопками\n\n"
    "💬 <b>Живой участник, а не скрипт</b>\n"
    "Отвечает в характере вашего чата, помнит людей, сам заводит разговор, встречает новичков\n\n"
    "🏆 <b>Актив каждый день</b>\n"
    "Рулетка, перестрелка, спор дня, человек недели, призыв всех на игру\n\n"
    "⚙️ Всё включается кнопками: /settings\n"
    "🎁 Первые 3 дня бесплатно, дальше 60$ в месяц"
)


async def ready_buttons(bot: Bot) -> list:
    """Кнопки готовой рекламы: канал и чат Бакси, добавить в чат, сайт."""
    from bot.services import community
    me = await bot.me()
    have = await community.links()
    rows = [[b for b in (["📢 Канал Бакси", have["channel"], "primary"] if have["channel"] else None,
                         ["💬 Чат Бакси", have["chat"], "primary"] if have["chat"] else None) if b]]
    rows.append([["➕ Добавить Бакси в чат", f"https://t.me/{me.username}?startgroup=true"
                  "&admin=delete_messages+pin_messages+invite_users", "success"]])
    if config.SITE_URL:
        rows.append([["🌐 Сайт и справка", f"{config.SITE_URL}/baxi", ""]])
    return [r for r in rows if r]


async def _ready_preview(bot: Bot, chat_id: int, state: FSMContext) -> None:
    data = await state.get_data()
    fake = {"media_kind": data["media_kind"], "file_id": data["file_id"], "text_html": data["html"],
            "buttons": data.get("buttons", [])}
    await send_ad(bot, fake, chat_id)
    await bot.send_message(chat_id, f"☝️ Предпросмотр. Отправить {TARGETS[data['target']]}?\n\n"
                                    "✏️ <b>Свой текст</b>: пришли новый текст или фото с подписью, эмодзи и "
                                    "форматирование сохранятся, кнопки останутся эти.", parse_mode="HTML",
                           reply_markup=kb([[("🚀 Отправить", "bc:go", "success"), ("✏️ Свой текст", "bc:rtx")],
                                            [("Отмена", "bc:new")]]))


async def _ready_saved() -> dict:
    """Свой текст готовой рекламы владельца (сохраняется), иначе стандартный."""
    import json
    try:
        saved = json.loads(await db.kv_get("ready_ad") or "{}")
    except ValueError:
        saved = {}
    return saved if saved.get("html") or saved.get("file_id") else {}


async def _ready_menu(target) -> None:
    own = await _ready_saved()
    text = ("🔥 <b>Готовая реклама Бакси</b>\n\n"
            + ("Текст: <b>твой</b>, сохранён.\n" if own else "Текст: стандартный, про Бакси + Гард.\n")
            + "Кнопки: канал, чат, добавить в чат и сайт.\n\n"
              "✏️ <b>Изменить текст</b>: пришлёшь свой текст или фото с подписью, я его запомню.\n"
              "👁 <b>Посмотреть</b>: покажу, как выглядит пост.\n\nКуда отправить?")
    rows = [[("✏️ Изменить текст", "bc:re", "primary"), ("👁 Посмотреть", "bc:rv")],
            [("👥 По группам", "bc:rt:groups", "success"), ("👤 В личку", "bc:rt:dm")],
            [("🌐 Везде", "bc:rt:both")]]
    if own:
        rows.append([("↩️ Вернуть стандартный текст", "bc:rr")])
    rows.append([("Отмена", "bc:new")])
    await show(target, text, kb(rows))


@router.callback_query(F.data == "bc:rd")
async def cb_ready(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await _ready_menu(cb)


@router.callback_query(F.data == "bc:re")
async def cb_ready_edit(cb: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(Broadcast.ready_text)
    await state.update_data(target="")
    await show(cb, "✏️ Пришли текст рекламы (или фото, видео, гифку с подписью). Эмодзи и форматирование сохранятся, "
                   "кнопки останутся.\n\n<i>Стандартный текст можно скопировать: нажми 👁 Посмотреть.</i>",
               kb([[("Отмена", "bc:rd")]]))


@router.callback_query(F.data == "bc:rv")
async def cb_ready_view(cb: CallbackQuery, bot: Bot, state: FSMContext) -> None:
    own = await _ready_saved()
    from bot.services import emoji
    await cb.answer()
    await send_ad(bot, {"media_kind": own.get("media_kind", ""), "file_id": own.get("file_id", ""),
                        "text_html": own.get("html") or emoji.decorate(READY_HTML),
                        "buttons": await ready_buttons(bot)}, cb.from_user.id)
    await _ready_menu(cb.message)


@router.callback_query(F.data == "bc:rr")
async def cb_ready_reset(cb: CallbackQuery, state: FSMContext) -> None:
    await db.kv_set("ready_ad", "")
    await cb.answer("Вернул стандартный текст")
    await _ready_menu(cb)


@router.callback_query(F.data.startswith("bc:rt:"))
async def cb_ready_target(cb: CallbackQuery, bot: Bot, state: FSMContext) -> None:
    from bot.services import emoji
    own = await _ready_saved()
    await state.set_state(Broadcast.buttons)   # в этом состоянии работает 🚀 Отправить (bc:go)
    await state.update_data(target=cb.data[6:], media_kind=own.get("media_kind", ""), file_id=own.get("file_id", ""),
                            html=own.get("html") or emoji.decorate(READY_HTML), buttons=await ready_buttons(bot))
    await cb.answer()
    await _ready_preview(bot, cb.from_user.id, state)


@router.callback_query(Broadcast.buttons, F.data == "bc:rtx")
async def cb_ready_text(cb: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(Broadcast.ready_text)
    await cb.answer()
    await cb.message.answer("✏️ Пришли свой текст (или фото, видео, гифку с подписью). Кнопки останутся те же.",
                            reply_markup=kb([[("Отмена", "bc:new")]]))


@router.message(Broadcast.ready_text)
async def on_ready_text(message: Message, bot: Bot, state: FSMContext) -> None:
    post = extract_post(message)
    if isinstance(post, str):
        return await message.answer(post)
    import json

    from bot.services import emoji
    html = emoji.decorate(post[2])
    await db.kv_set("ready_ad", json.dumps({"media_kind": post[0], "file_id": post[1], "html": html},
                                           ensure_ascii=False))   # запоминаем: в следующий раз уже этот текст
    if not (await state.get_data()).get("target"):   # меняли текст из меню готовой рекламы: назад в меню
        await state.clear()
        await message.answer("✅ Текст сохранён")
        return await _ready_menu(message)
    await state.update_data(media_kind=post[0], file_id=post[1], html=html)
    await state.set_state(Broadcast.buttons)
    await _ready_preview(bot, message.chat.id, state)


async def _pick_screen(cb: CallbackQuery, state: FSMContext) -> None:
    picked = set((await state.get_data()).get("picked", []))
    chats = [c for c in await db.list_chats() if c["approved"]]
    rows = [[(("✅ " if c["chat_id"] in picked else "▫️ ") + short(c["title"] or str(c["chat_id"]), 28),
              f"bc:p:{c['chat_id']}")] for c in chats]
    rows.append([(f"Готово, дальше ▶️ ({len(picked)})", "bc:pd", "success")] if picked else [])
    rows.append([("Отмена", "bc:new")])
    await show(cb, "💬 <b>Выбери чаты</b> для рассылки (нажми, чтобы отметить). Сюда уйдёт пост, даже если "
                   "в чате выключена реклама.", kb(rows))


@router.callback_query(F.data == "bc:t:pick")
async def cb_broadcast_pick(cb: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(Broadcast.pick)
    await state.update_data(target="pick", picked=[])
    await _pick_screen(cb, state)


@router.callback_query(Broadcast.pick, F.data.startswith("bc:p:"))
async def cb_broadcast_pick_toggle(cb: CallbackQuery, state: FSMContext) -> None:
    cid = int(cb.data[5:])
    picked = set((await state.get_data()).get("picked", []))
    picked ^= {cid}
    await state.update_data(picked=sorted(picked))
    await _pick_screen(cb, state)


@router.callback_query(Broadcast.pick, F.data == "bc:pd")
async def cb_broadcast_pick_done(cb: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(Broadcast.post)
    await show(cb, "📝 Пришли пост: текст, фото, видео или гифку. Премиум-эмодзи и форматирование сохранятся, "
                   "обычные эмодзи из твоего эмодзи-пака станут премиум.", kb([[("Отмена", "bc:new")]]))


@router.callback_query(F.data.in_({"bc:t:dm", "bc:t:groups", "bc:t:both"}))
async def cb_broadcast_target(cb: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(Broadcast.post)
    await state.update_data(target=cb.data[5:])
    await show(cb, "📝 Пришли пост: текст, фото, видео или гифку. Премиум-эмодзи и форматирование сохранятся, "
                   "обычные эмодзи из твоего эмодзи-пака станут премиум.", kb([[("Отмена", "bc:new")]]))


@router.message(Broadcast.post)
async def on_broadcast_post(message: Message, state: FSMContext) -> None:
    post = extract_post(message)
    if isinstance(post, str):
        return await message.answer(post)
    from bot.services import emoji
    await state.update_data(media_kind=post[0], file_id=post[1], html=emoji.decorate(post[2]))
    await state.set_state(Broadcast.buttons)
    from bot.services.ads import post_buttons
    keep = post_buttons(message)
    if keep:   # переслал пост с кнопками: берём их, сразу предпросмотр
        await state.update_data(buttons=keep)
        return await _broadcast_preview(message.bot, message.chat.id, state)
    await message.answer("🔘 Кнопки?\n\n" + BUTTONS_HINT + "\n\nПремиум-эмодзи в начале подписи кнопки станет её значком.",
                         parse_mode="HTML",
                         reply_markup=kb([[("Без кнопок", "bc:nob")], [("Отмена", "bc:new")]]))


async def _broadcast_preview(bot: Bot, chat_id: int, state: FSMContext) -> None:
    data = await state.get_data()
    fake = {"media_kind": data["media_kind"], "file_id": data["file_id"], "text_html": data["html"],
            "buttons": data.get("buttons", [])}
    await send_ad(bot, fake, chat_id)
    where = TARGETS[data["target"]] + (f" ({len(data.get('picked', []))})" if data["target"] == "pick" else "")
    await bot.send_message(chat_id, f"☝️ Предпросмотр. Отправить {where}?",
                           reply_markup=kb([[("🚀 Отправить", "bc:go", "success"), ("Отмена", "bc:new")]]))


@router.message(Broadcast.buttons, F.text)
async def on_broadcast_buttons(message: Message, bot: Bot, state: FSMContext) -> None:
    rows, errors = parse_buttons(message.text.replace("{bot}", (await message.bot.me()).username or ""))
    if errors or not rows:
        return await message.answer("Не разобрал:\n" + "\n".join(esc(e) for e in errors[:5]))
    from bot.services.ads import button_icons
    await state.update_data(buttons=button_icons(rows, message))
    await _broadcast_preview(bot, message.chat.id, state)


@router.callback_query(Broadcast.buttons, F.data == "bc:nob")
async def cb_broadcast_nob(cb: CallbackQuery, bot: Bot, state: FSMContext) -> None:
    await state.update_data(buttons=[])
    await cb.answer()
    await _broadcast_preview(bot, cb.from_user.id, state)


@router.callback_query(Broadcast.buttons, F.data == "bc:go")
async def cb_broadcast_go(cb: CallbackQuery, bot: Bot, state: FSMContext) -> None:
    data = await state.get_data()
    await state.clear()
    kind = "groups" if data["target"] == "pick" else data["target"]
    oid = await db.create_order(cb.from_user.id, "владелец", kind, f"Рассылка {TARGETS[data['target']]}",
                                0, 1, data["media_kind"], data["file_id"], data["html"], data.get("buttons", []),
                                "paid")
    if data["target"] == "pick":
        await db.update_order(oid, target="pick:" + ",".join(str(c) for c in data.get("picked", [])))
    adorders.spawn(adorders.run_order(bot, await db.get_order(oid)))
    await cb.answer()
    await cb.message.edit_text(f"🚀 Рассылка #{oid} запущена. Когда закончу, напишу итог.")
