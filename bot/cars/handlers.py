"""🚘 Машины в чате и в личке.

В чате: авто или /car (ответом: машина того человека), гараж или /garage, дом (свой дом со стикером).
В личке: Профиль → 🛒 Магазин → 🚘 Автосалон, там же гараж: главная машина, продажа.
Кнопки car:<хозяин>:<действие>[:<что>]. Стикер машины в личке показываем над карточкой и убираем при переходе."""

import logging
import re

from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery, Message

from bot.cars import catalog, logic, store
from bot.economy import catalog as eco
from bot.economy import hooks
from bot.economy import store as eco_store
from bot.handlers.economy.common import bar, kb, name_of
from bot.middlewares import GROUPS
from bot.services.out import reply_params, say, thread_of
from bot.textutil import esc, mention

log = logging.getLogger(__name__)
router = Router(name="cars")

_TAIL = r"(@\w+)?\s*[!?.]*\s*$"
COMMANDS = [
    ("car", re.compile(r"^\s*(/car|авто|моя машина|тачка)" + _TAIL, re.I)),
    ("garage", re.compile(r"^\s*(/garage|гараж)" + _TAIL, re.I)),
    ("home", re.compile(r"^\s*(дом|мой дом)" + _TAIL, re.I)),
]
_STK: dict[int, tuple[int, int]] = {}   # личка: стикер над карточкой (чат, сообщение), убираем при переходе


def match(text: str) -> str | None:
    for name, rx in COMMANDS:
        if rx.match(text or ""):
            return name
    return None


def _cb(owner: int, action: str, arg: str | int = "") -> str:
    return f"car:{owner}:{action}" + (f":{arg}" if arg != "" else "")


def _short(name: str) -> str:
    return logic.short_name(name)


def stats_lines(c) -> list[str]:
    return [f"{e} {label:<9} {bar(c[k], 10)}" for k, e, label in catalog.STATS]


def house_slots_text(house_key: str) -> str:
    h = eco.HOUSES.get(house_key or "")
    return f"{h['emoji']} {h['name']}" if h else "без дома"


async def garage_text(uid: int, name: str, in_chat: bool) -> str:
    w = await eco_store.wallet(uid)
    cars = await store.garage(uid)
    lines = [f"🚘 <b>Гараж</b> · {mention(uid, name) if in_chat else esc(name)}",
             f"🅿️ Мест: <b>{logic.parked(cars)} из {logic.slots_for(w['house'])}</b> · {house_slots_text(w['house'])}", ""]
    if not cars:
        lines.append("Пока пусто. Машины в Автосалоне, в личке бота: Магазин → 🚘 Автосалон")
    for c in cars:
        lines.append(("⭐ " if c["main"] else "") + f"{c['emoji']} {esc(c['name'])}")
    if cars:
        lines += ["", f"💰 Стоимость: <b>{eco.short_money(sum(c['price'] for c in cars))}</b>"]
        best = max(c["bonus"] for c in cars)
        if best:
            lines.append(f"📈 К работе: <b>+{best}%</b>")
    return "\n".join(lines)


async def salon_screen(uid: int) -> tuple[str, list]:
    w = await eco_store.wallet(uid)
    owned = await store.garage(uid)
    mine = {c["car"] for c in owned}
    cars = await store.cars(on_sale_only=True)
    lines = ["🚘 <b>Автосалон</b>", f"🅿️ Гараж: <b>{logic.parked(owned)} из {logic.slots_for(w['house'])}</b> · "
             f"{house_slots_text(w['house'])}", f"👛 На руках: <b>{eco.money(w['coins'])}</b>", ""]
    buttons = []
    for c in cars:
        lines.append(f"{c['emoji']} {esc(c['name'])} · <b>{eco.short_money(c['price'])}</b>" + (" ✅" if c["key"] in mine else ""))
        buttons.append((f"{c['emoji']} {_short(c['name'])}", _cb(uid, "v", c["key"])))
    if mine:
        lines += ["", "<i>✅ уже в гараже</i>"]
    rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    from bot.pay import logic as pay
    if pay.manual_on():   # 💎 своя машина и дом за USDT: только если в админке есть кошелёк
        lines += ["", "💎 <b>Своя машина</b> и <b>свой дом</b> · только у тебя"]
        rows.append([("💎 Своя машина", "pay:own:own_car", "primary"), ("🏠 Свой дом", "pay:own:own_house", "primary")])
    rows.append([("🚘 Мой гараж", _cb(uid, "g")), ("⬅️ Магазин", "pf:shop")])
    return "\n".join(lines), rows


async def card_screen(uid: int, key: str) -> tuple[str, list, str]:
    c = await store.car(key)
    w = await eco_store.wallet(uid)
    mine = await store.garage(uid)
    have = any(m["car"] == key for m in mine)
    free = logic.parked(mine) < logic.slots_for(w["house"])
    lines = [f"{c['emoji']} <b>{esc(c['name'])}</b>", f"💵 Цена: <b>{eco.money(c['price'])}</b>"]
    if c["bonus"]:
        lines.append(f"📈 К работе: <b>+{c['bonus']}%</b>")
    lines += ["", "<code>" + "\n".join(stats_lines(c)) + "</code>", "",
              f"👛 У тебя: {eco.money(w['coins'])}",
              "✅ Уже в гараже" if have else ("🅿️ Место в гараже: есть" if free else "🅿️ Места в гараже нет")]
    rows = [[("⬅️ Автосалон", _cb(uid, "salon"))]] if have else \
        [[("✅ Купить", _cb(uid, "b", key), "success"), ("⬅️ Автосалон", _cb(uid, "salon"))]]
    return "\n".join(lines), rows, c["sticker"]


async def garage_screen(uid: int, name: str) -> tuple[str, list]:
    text = await garage_text(uid, name, False)
    cars = await store.garage(uid)
    if len(cars) > 1:
        text += "\n\n<i>Нажми на машину, чтобы сделать главной. Главную видно в профиле и по команде авто</i>"
    btns = [(f"⭐ {_short(c['name'])}", _cb(uid, "m", c["id"])) for c in cars if not c["main"]] if len(cars) > 1 else []
    rows = [btns[i:i + 2] for i in range(0, len(btns), 2)]
    rows.append(([("💸 Продать", _cb(uid, "s"))] if cars else []) + [("🚘 Автосалон", _cb(uid, "salon"))])
    rows.append([("⬅️ Магазин", "pf:shop")])
    return text, rows


async def sell_screen(uid: int) -> tuple[str, list]:
    cars = [c for c in await store.garage(uid) if not c["owner_uid"]]
    lines = ["💸 <b>Продать машину</b>", f"<i>Вернётся {catalog.SELL_SHARE}% от цены покупки</i>", ""]
    btns = []
    for c in cars:
        lines.append(f"{c['emoji']} {esc(c['name'])} · <b>{eco.short_money(logic.sell_price(c['paid']))}</b>")
        btns.append((f"{c['emoji']} {_short(c['name'])}", _cb(uid, "sx", c["id"])))
    rows = [btns[i:i + 2] for i in range(0, len(btns), 2)]
    rows.append([("⬅️ Гараж", _cb(uid, "g"))])
    return "\n".join(lines), rows


# ---------- чат ----------

async def cars_filter(message: Message, chat_row=None) -> dict | bool:
    if not message.from_user or not hooks.enabled(chat_row):
        return False
    found = match(message.text or "")
    if not found or not await logic.allowed(message.from_user.id):
        return False
    return {"carcmd": found}


async def _sticker(bot: Bot, message: Message, file_id: str) -> None:
    if not file_id:
        return
    try:
        await bot.send_sticker(message.chat.id, file_id, message_thread_id=thread_of(message),
                               reply_parameters=reply_params(message))
    except Exception as exc:
        log.info("Машины: стикер не отправился: %s", exc)


@router.message(F.chat.type.in_(GROUPS), F.text, cars_filter)
async def on_cars(message: Message, bot: Bot, carcmd: str) -> None:
    rt = message.reply_to_message
    who = rt.from_user if rt and rt.from_user and not rt.from_user.is_bot and not rt.forum_topic_created \
        else message.from_user
    uid, name = who.id, name_of(who)
    me = await bot.me()
    salon_btn = kb([[("🚘 Автосалон", f"https://t.me/{me.username}?start=cars", "success")]])
    try:
        if carcmd == "car":
            car = await logic.main_car(uid)
            if not car:
                return await say(bot, message.chat.id, f"🚘 У {mention(uid, name)} пока нет машины", reply_to=message,
                                 markup=salon_btn if uid == message.from_user.id else None)
            await _sticker(bot, message, car["sticker"])
            rest = len(await store.garage(uid)) - 1
            lines = [f"{car['emoji']} <b>{esc(car['name'])}</b> · {mention(uid, name)}"]
            if car["owner_uid"]:
                lines.append("✨ Эксклюзив, одна такая")
            if car["bonus"]:
                lines.append(f"📈 +{car['bonus']}% к работе")
            if rest:
                lines.append(f"🅿️ В гараже ещё {rest} " + ("машина" if rest == 1 else "машины" if rest < 5 else "машин"))
            await say(bot, message.chat.id, "\n".join(lines), reply_to=message)
        elif carcmd == "garage":
            await say(bot, message.chat.id, await garage_text(uid, name, True), reply_to=message,
                      markup=salon_btn if uid == message.from_user.id else None)
        elif carcmd == "home":
            w = await eco_store.wallet(uid)
            from bot.cars import own
            h = await own.house_view(uid, w["house"])
            if not h:
                return await say(bot, message.chat.id, f"🏠 У {mention(uid, name)} пока нет дома\n<i>Дома: /house</i>",
                                 reply_to=message)
            await _sticker(bot, message, h["sticker"])
            kids = len(await eco_store.kids_of(uid))
            pets = len(await eco_store.animals_of(uid))
            cars = logic.parked(await store.garage(uid))
            lines = [f"{h['emoji']} <b>{esc(h['name'])}</b> · {mention(uid, name)}"] + (["✨ Эксклюзив, один такой"] if h["own"] else []) + [
                     f"👶 Дети: {kids} из {h['kids']}", f"🐾 Питомцы: {pets} из {h['pets']}",
                     f"🅿️ Гараж: {cars} из {logic.slots_for(w['house'])}"]
            if h["bonus"]:
                lines.append(f"📈 +{h['bonus']}% к доходу")
            await say(bot, message.chat.id, "\n".join(lines), reply_to=message)
    except Exception:
        log.exception("Машины: команда %s в чате %s", carcmd, message.chat.id)


# ---------- личка ----------

async def open_salon(message: Message) -> None:
    """Ссылка start=cars из чата: сразу Автосалон."""
    if not await logic.allowed(message.from_user.id):
        return
    text, rows = await salon_screen(message.from_user.id)
    await message.answer(text, parse_mode="HTML", reply_markup=kb(rows))


async def _drop_sticker(bot: Bot, uid: int) -> None:
    got = _STK.pop(uid, None)
    if got:
        try:
            await bot.delete_message(*got)
        except Exception:
            pass


async def _edit(cb: CallbackQuery, text: str, rows: list) -> None:
    try:
        await cb.message.edit_text(text, parse_mode="HTML", reply_markup=kb(rows), disable_web_page_preview=True)
    except Exception as exc:
        if "not modified" not in str(exc):
            await cb.message.answer(text, parse_mode="HTML", reply_markup=kb(rows))


@router.callback_query(F.data.startswith("car:"))
async def on_button(cb: CallbackQuery, bot: Bot) -> None:
    parts = cb.data.split(":")
    owner, action = int(parts[1]), parts[2]
    arg = parts[3] if len(parts) > 3 else ""
    uid = cb.from_user.id
    if uid != owner:
        return await cb.answer("Это не твоё меню", show_alert=True)
    if not await logic.allowed(uid):
        return await cb.answer("Скоро 🚘", show_alert=True)
    try:
        await _button(cb, bot, uid, action, arg)
    except Exception:
        log.exception("Машины: кнопка %s", cb.data)
        await cb.answer("Что-то пошло не так, попробуй ещё раз", show_alert=True)


async def _button(cb: CallbackQuery, bot: Bot, uid: int, action: str, arg: str) -> None:
    name = name_of(cb.from_user)
    if action != "v":
        await _drop_sticker(bot, uid)
    if action == "salon":
        await cb.answer()
        await _edit(cb, *await salon_screen(uid))
    elif action == "v":
        await cb.answer()
        await _drop_sticker(bot, uid)
        text, rows, sticker = await card_screen(uid, arg)
        if sticker:   # стикер над карточкой: карточку шлём заново под ним, старое меню убираем
            try:
                s = await bot.send_sticker(cb.message.chat.id, sticker)
                _STK[uid] = (cb.message.chat.id, s.message_id)
                await cb.message.delete()
                return await cb.message.answer(text, parse_mode="HTML", reply_markup=kb(rows))
            except Exception as exc:
                log.info("Машины: стикер в личке не отправился: %s", exc)
        await _edit(cb, text, rows)
    elif action == "b":
        res = await logic.buy(uid, arg)
        if isinstance(res, str):
            return await cb.answer(res, show_alert=True)
        c = await store.car(arg)
        await cb.answer()
        w = await eco_store.wallet(uid)
        n = logic.parked(await store.garage(uid))
        await _edit(cb, f"🎉 <b>{esc(c['name'])}</b> теперь твой!\n🅿️ Гараж: <b>{n} из {logic.slots_for(w['house'])}</b>\n\n"
                        "<i>Покажи в чате: авто</i>",
                    [[("🚘 Мой гараж", _cb(uid, "g")), ("⬅️ Автосалон", _cb(uid, "salon"))]])
    elif action == "g":
        await cb.answer()
        await _edit(cb, *await garage_screen(uid, name))
    elif action == "m":
        await store.set_main(uid, int(arg))
        await cb.answer("⭐ Теперь это главная машина")
        await _edit(cb, *await garage_screen(uid, name))
    elif action == "s":
        await cb.answer()
        await _edit(cb, *await sell_screen(uid))
    elif action == "sx":
        row = await store.owned(int(arg))
        if not row or row["user_id"] != uid:
            return await cb.answer("Этой машины у тебя нет", show_alert=True)
        c = await store.car(row["car"])
        await cb.answer()
        await _edit(cb, f"Продать {c['emoji']} <b>{esc(c['name'])}</b> за <b>{eco.money(logic.sell_price(row['price']))}</b>?\n"
                        f"<i>Это цена покупки минус {100 - catalog.SELL_SHARE}%</i>",
                    [[("💸 Продать", _cb(uid, "sz", arg), "danger"), ("⬅️ Назад", _cb(uid, "s"))]])
    elif action == "sz":
        res = await logic.sell(uid, int(arg))
        if isinstance(res, str):
            return await cb.answer(res, show_alert=True)
        await cb.answer(f"Продано, +{eco.money(res)}", show_alert=True)
        await _edit(cb, *await garage_screen(uid, name))
