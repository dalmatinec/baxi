"""💳 Экраны покупателя и кнопки владельца по заявкам.

pay:coins          💳 Монеты: пакеты и своя сумма
pay:c:<монет>      выбрать способ: звёзды (счёт сразу) или USDT
pay:own:<что>      💎 своя машина или дом: только USDT
pay:u:<что>:<монет> создать заявку USDT и показать кошелёк
pay:sent:<id>      «Я оплатил»: заявка уходит владельцу, проверка до 2 часов
pay:x:<id>         отменить заявку
pay:ok:<id> / pay:no:<id>   владелец: оплата пришла / оплаты нет"""

import logging
import re

from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery, LabeledPrice, Message

from bot import config
from bot.economy import catalog
from bot.handlers.economy.common import kb, name_of
from bot.pay import logic
from bot.textutil import esc

log = logging.getLogger(__name__)
router = Router(name="pay")
router.message.filter(F.chat.type == "private")

WAIT_AMOUNT: set[int] = set()       # ждём свою сумму монет
WAIT_PROOF: dict[int, int] = {}     # ждём скрин или хеш к заявке
BACK_SHOP = ("⬅️ Магазин", "pf:shop")


def _num_short(n: int) -> str:
    return catalog.num(n)


async def coins_screen(user_id: int) -> tuple[str, list]:
    from bot.economy import store
    w = await store.wallet(user_id)
    c = logic.CFG
    lines = ["💳 <b>Монеты</b>", f"👛 На руках: <b>{catalog.money(w['coins'])}</b>", ""]
    lines += [f"💵 <b>{_num_short(p)}</b> · {logic.stars_for(p)} ⭐" for p in c["packs"]]
    lines += ["", f"✏️ Своя сумма: {catalog.num(c['coins_per_star'])} 💵 за 1 ⭐, от {catalog.num(c['min_coins'])}",
              "<i>Можно звёздами" + (" или USDT" if _usdt_ok() else "") + ". Монеты игровые: вывести нельзя, "
              "возврата нет</i>"]
    btns = [(f"💵 {_num_short(p)}", f"pay:c:{p}") for p in c["packs"]]
    rows = [btns[i:i + 2] for i in range(0, len(btns), 2)]
    rows.append([("✏️ Своя сумма", "pay:amount", "primary"), ("📜 Правила", "pay:terms")])
    rows.append([BACK_SHOP])
    from bot.services import products
    if any(p["kind"] != "coins" for p in await products.listing(enabled_only=True)):
        rows.insert(-1, [("🛒 Другие товары", "pf:prod")])
    return "\n".join(lines), rows


def _usdt_ok() -> bool:
    from bot.services import adorders
    return logic.manual_on() or adorders.can_pay()


async def method_screen(bot: Bot, coins: int) -> tuple[str, list]:
    stars = logic.stars_for(coins)
    usd = logic.usd_for(coins)
    link = await bot.create_invoice_link(title=f"{catalog.num(coins)} монет", description=f"💵 {catalog.num(coins)} в Бакси",
                                         payload=f"pc{coins}", currency="XTR",
                                         prices=[LabeledPrice(label=f"{catalog.num(coins)} 💵", amount=stars)])
    lines = [f"💵 <b>{catalog.num(coins)}</b> монет", "", f"⭐ Звёздами: <b>{stars} ⭐</b>"]
    row = [(f"⭐ {stars} звёзд", link, "success")]
    if _usdt_ok():
        lines.append(f"💲 USDT: <b>{logic.usd_text(usd)} $</b>")
        row.append((f"💲 {logic.usd_text(usd)} USDT", f"pay:u:coins:{coins}"))
    lines += ["", "<i>Оплачивая, соглашаешься с правилами. Монеты игровые, возврата нет</i>"]
    return "\n".join(lines), [row, [("✏️ Другая сумма", "pay:amount"), ("📜 Правила", "pay:terms")],
                              [("⬅️ Монеты", "pay:coins")]]


async def own_screen(bot: Bot, kind: str) -> tuple[str, list]:
    usd = logic.CFG["own_car_usd" if kind == "own_car" else "own_house_usd"]
    stars = logic.own_stars(kind)
    label = "Своя машина" if kind == "own_car" else "Свой дом"
    link = await bot.create_invoice_link(title=f"💎 {label}", description=f"💎 {label} в Бакси: своё название и стикер",
                                         payload=kind, currency="XTR", prices=[LabeledPrice(label=label, amount=stars)])
    price = (f"💲 USDT: <b>{logic.usd_text(usd)} $</b>\n" if logic.manual_on() else "") + \
        f"⭐ Звёздами: <b>{stars} ⭐</b> <i>(на {logic.STARS_MARKUP}% дороже, это доля Telegram)</i>"
    if kind == "own_car":
        text = ("💎 <b>Своя машина</b>\n\nМашина, которой больше ни у кого нет:\n✏️ Своё название\n🖼 Свой стикер\n"
                "🏁 Характеристики как у топовых\n📈 +5% к работе\n🅿️ Места в гараже не занимает\n"
                "💎 Значок эксклюзива в профиле и в гонках\n\n"
                "После оплаты напишешь, какую хочешь: марку, цвет, как назвать. Название и стикер сделает владелец бота, "
                "обычно в течение суток\n\n" + price + "\n\n"
                "<i>Делается под тебя, поэтому возврата нет после подтверждения оплаты</i>")
    else:
        text = ("🏠 <b>Свой дом</b>\n\nДом, которого больше ни у кого нет:\n✏️ Своё название\n🖼 Свой стикер\n"
                "👶 Места для детей, питомцев и машин как у большого дома\n💎 Значок эксклюзива\n\n"
                "После оплаты напишешь, какой хочешь. Название и стикер сделает владелец бота, обычно в течение суток\n\n"
                + price + "\n\n<i>Делается под тебя, поэтому возврата нет после подтверждения оплаты</i>")
    row = [(f"⭐ {stars}", link, "success")]
    if logic.manual_on():
        row.append((f"💲 {logic.usd_text(usd)} USDT", f"pay:u:{kind}:0"))
    return text, [row, [("📜 Правила", "pay:terms"), ("⬅️ Автосалон", "pay:salon")]]


def bill_text(req) -> str:
    c = logic.CFG
    lines = [f"💲 <b>Оплата USDT</b> · заявка #{req['id']}",
             f"{'💵' if req['kind'] == 'coins' else '💎'} {esc(logic.title(req['kind'], req['amount']))}", "",
             f"Сумма: <code>{logic.usd_text(req['usd']).replace(',', '.')}</code> USDT", ""]
    if c["tron"]:
        lines += ["🔺 Сеть <b>TRC20</b>:", f"<code>{esc(c['tron'])}</code>", ""]
    if c["ton"]:
        lines += ["💎 Сеть <b>TON</b>:", f"<code>{esc(c['ton'])}</code>", ""]
    lines.append("Переведи и нажми кнопку ниже. Проверка вручную, обычно до 2 часов.\n"
                 "⚠️ Только USDT, ровно эта сумма и только в указанной сети: ошибочный перевод вернуть нельзя. "
                 "Возврата после выдачи нет. Оплачивая, соглашаешься с правилами")
    return "\n".join(lines)


async def _show(cb: CallbackQuery, text: str, rows: list) -> None:
    await cb.answer()
    try:
        await cb.message.edit_text(text, parse_mode="HTML", reply_markup=kb(rows), disable_web_page_preview=True)
    except Exception as exc:
        if "not modified" not in str(exc):
            await cb.message.answer(text, parse_mode="HTML", reply_markup=kb(rows))


@router.callback_query(F.data.startswith("pay:"))
async def on_button(cb: CallbackQuery, bot: Bot) -> None:
    parts = cb.data.split(":")
    action, user = parts[1], cb.from_user
    try:
        if action == "coins":
            WAIT_AMOUNT.discard(user.id)
            return await _show(cb, *await coins_screen(user.id))
        if action == "amount":
            WAIT_AMOUNT.add(user.id)
            c = logic.CFG
            return await _show(cb, f"✏️ Сколько монет хочешь?\nНапиши числом, например <code>300к</code> или <code>2кк</code>\n\n"
                                   f"<i>{catalog.num(c['coins_per_star'])} 💵 за 1 ⭐, от {catalog.num(c['min_coins'])}</i>",
                               [[("Отмена", "pay:coins")]])
        if action == "c":
            coins = int(parts[2])
            if coins not in logic.CFG["packs"] and not logic.CFG["min_coins"] <= coins <= logic.CFG["max_coins"]:
                return await cb.answer("Такой суммы нет", show_alert=True)
            return await _show(cb, *await method_screen(bot, coins))
        if action == "terms":   # правила отдельным сообщением: экран покупки остаётся на месте
            from bot.services import menu
            await cb.answer()
            text = (await menu.load("terms"))["text"]
            return await cb.message.answer(text, parse_mode="HTML", reply_markup=kb([[("✖️ Закрыть", "pay:close")]]))
        if action == "close":
            await cb.answer()
            try:
                return await cb.message.delete()
            except Exception:
                return None
        if action == "salon":
            from bot.cars.handlers import salon_screen
            return await _show(cb, *await salon_screen(user.id))
        if action == "own":
            if parts[2] not in ("own_car", "own_house"):
                return await cb.answer()
            return await _show(cb, *await own_screen(bot, parts[2]))
        if action == "u":
            return await _usdt(cb, bot, parts[2], int(parts[3]))
        if action == "sent":
            return await _sent(cb, bot, int(parts[2]))
        if action == "x":
            req = await logic.get(int(parts[2]))
            if req and req["user_id"] == user.id and req["status"] == "new":
                await logic.set_status(req["id"], "cancel")
            return await _show(cb, "✖️ Заявка отменена", [[("💳 Монеты", "pay:coins"), BACK_SHOP]])
        if action in ("ok", "no"):
            return await _decide(cb, bot, int(parts[2]), action == "ok")
    except Exception:
        log.exception("Оплата: кнопка %s", cb.data)
        await cb.answer("Что-то пошло не так, попробуй ещё раз", show_alert=True)


async def _usdt(cb: CallbackQuery, bot: Bot, kind: str, coins: int) -> None:
    user = cb.from_user
    name = name_of(user) + (f" @{user.username}" if user.username else "")
    if kind == "coins":
        if coins not in logic.CFG["packs"] and not logic.CFG["min_coins"] <= coins <= logic.CFG["max_coins"]:
            return await cb.answer("Такой суммы нет", show_alert=True)
        usd = logic.usd_for(coins)
        if not logic.manual_on():   # ручного кошелька нет: старая оплата с автопроверкой
            from bot import db
            from bot.services import adorders
            if not adorders.can_pay():
                return await cb.answer("Оплата USDT сейчас недоступна", show_alert=True)
            await cb.answer()
            oid = await db.create_order(user.id, name, "coins", f"💵 {catalog.num(coins)}", usd, coins, "", "", "", [],
                                        "awaiting")
            return await adorders.start_payment(bot, oid)
    elif kind in ("own_car", "own_house"):
        if not logic.manual_on():
            return await cb.answer("Скоро 💎", show_alert=True)
        usd, coins = float(logic.CFG[f"{kind}_usd"]), 0
    else:
        return await cb.answer()
    rid = await logic.create(user.id, name, kind, coins, usd)
    await _show(cb, bill_text(await logic.get(rid)), [[("✅ Я оплатил", f"pay:sent:{rid}", "success"), ("✖️ Отмена", f"pay:x:{rid}")],
                                                     [("📜 Правила", "pay:terms")]])


async def _owner_card(req) -> tuple[str, list]:
    text = (f"💲 <b>Заявка #{req['id']}</b> · проверь оплату\n👤 {esc(req['name'])} (<code>{req['user_id']}</code>)\n"
            f"{'💵' if req['kind'] == 'coins' else '💎'} {esc(logic.title(req['kind'], req['amount']))}\n"
            f"💲 Ждём: <b>{logic.usd_text(req['usd'])} USDT</b>"
            + (f"\n🧾 {esc(req['proof'][:200])}" if req["proof"] else ""))
    return text, [[("✅ Оплата пришла", f"pay:ok:{req['id']}", "success"), ("❌ Оплаты нет", f"pay:no:{req['id']}", "danger")]]


async def _sent(cb: CallbackQuery, bot: Bot, rid: int) -> None:
    req = await logic.get(rid)
    if not req or req["user_id"] != cb.from_user.id or req["status"] != "new":
        return await cb.answer("Заявка уже отправлена", show_alert=True)
    await logic.set_status(rid, "sent")
    WAIT_PROOF[cb.from_user.id] = rid
    await _show(cb, f"⏳ <b>Заявка #{rid} принята</b>\nПроверка до {logic.CHECK_HOURS} часов. Как только оплата подтвердится, "
                    "напишу сюда\n\n<i>Если есть скрин или хеш перевода, пришли его сюда, так проверка быстрее</i>",
                [[("💳 Монеты", "pay:coins"), BACK_SHOP]])
    text, rows = await _owner_card(await logic.get(rid))
    for owner in config.OWNER_IDS:
        try:
            await bot.send_message(owner, text, parse_mode="HTML", reply_markup=kb(rows))
        except Exception as exc:
            log.info("Владелец %s не получил заявку: %s", owner, exc)


async def _decide(cb: CallbackQuery, bot: Bot, rid: int, ok: bool) -> None:
    if cb.from_user.id not in config.OWNER_IDS:
        return await cb.answer()
    req = await logic.get(rid)
    if not req or req["status"] not in ("sent", "new"):
        return await cb.answer("Заявка уже решена", show_alert=True)
    await logic.set_status(rid, "paid" if ok else "rejected")
    WAIT_PROOF.pop(req["user_id"], None)
    head = (await _owner_card(req))[0].split("\n")[0]
    if not ok:
        await _show(cb, head + "\n\n❌ Отмечено: оплаты нет", [])
        return await _tell(bot, req["user_id"], f"❌ Оплата по заявке #{rid} не найдена.\nЕсли ты точно платил, напиши в /support "
                                                "и приложи скрин перевода")
    await _show(cb, head + "\n\n✅ Оплачено, выдаю", [])
    await deliver(bot, req)


async def deliver(bot: Bot, req) -> None:
    """Оплата подтверждена: монеты сразу, своя машина или дом в работу (покупателя просим написать пожелание)."""
    uid = req["user_id"]
    if req["kind"] == "coins":
        from bot.economy import hooks
        text = await hooks.paid_coins(bot, uid, req["name"], req["amount"])
        return await _tell(bot, uid, f"✅ Оплата по заявке #{req['id']} подтверждена!\n\n" + text)
    text, item = await start_own(bot, uid, req["name"], req["kind"], f"USDT, заявка #{req['id']}")
    await _tell(bot, uid, text, kb([[("✍️ Пожелание", f"own:w:{item}")]]))


async def start_own(bot: Bot, uid: int, name: str, kind: str, via: str) -> tuple[str, int]:
    """Оплачено (USDT или звёзды): заявка владельцу, покупателю текст «напиши пожелание»."""
    from bot.cars import own, own_admin
    k = "car" if kind == "own_car" else "house"
    item = await own.create(uid, name, k, via)
    await own_admin.notify_new(bot, item)
    what = "какую машину" if k == "car" else "какой дом"
    return (f"✅ <b>Оплата подтверждена!</b>\n\nНапиши одним сообщением, {what} хочешь: "
            + ("марку, цвет, как назвать." if k == "car" else "какой он, как назвать.")
            + "\nНазвание и стикер сделает владелец бота, обычно в течение суток"), item


async def _tell(bot: Bot, uid: int, text: str, markup=None) -> None:
    try:
        await bot.send_message(uid, text, parse_mode="HTML", reply_markup=markup)
    except Exception as exc:
        log.info("Оплата: человек %s не получил сообщение: %s", uid, exc)


# ---------- ввод текста в личке ----------

async def _amount_filter(message: Message) -> bool:
    return bool(message.from_user and message.from_user.id in WAIT_AMOUNT and message.text)


@router.message(F.text, _amount_filter)
async def on_amount(message: Message, bot: Bot) -> None:
    from bot.economy.bets import parse_amount
    c = logic.CFG
    coins = parse_amount(re.sub(r"\s+", "", message.text))
    if not coins or not c["min_coins"] <= coins <= c["max_coins"]:
        return await message.answer(f"Нужно число от {catalog.num(c['min_coins'])} до {catalog.num(c['max_coins'])}, "
                                    "например 300к")
    WAIT_AMOUNT.discard(message.from_user.id)
    text, rows = await method_screen(bot, coins)
    await message.answer(text, parse_mode="HTML", reply_markup=kb(rows))


async def _proof_filter(message: Message) -> bool:
    return bool(message.from_user and message.from_user.id in WAIT_PROOF and (message.text or message.photo or message.document))


@router.message(_proof_filter)
async def on_proof(message: Message, bot: Bot) -> None:
    rid = WAIT_PROOF.pop(message.from_user.id)
    req = await logic.get(rid)
    if not req or req["status"] != "sent":
        return
    proof = (message.text or message.caption or "скрин").strip()
    await logic.set_status(rid, "sent", proof=proof[:300])
    for owner in config.OWNER_IDS:
        try:
            await bot.forward_message(owner, message.chat.id, message.message_id)
            text, rows = await _owner_card(await logic.get(rid))
            await bot.send_message(owner, text, parse_mode="HTML", reply_markup=kb(rows))
        except Exception as exc:
            log.info("Владелец %s не получил подтверждение: %s", owner, exc)
    await message.answer(f"🧾 Добавил к заявке #{rid}, проверка до {logic.CHECK_HOURS} часов")
