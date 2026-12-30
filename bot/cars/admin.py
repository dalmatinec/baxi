"""🚘 Админка: /admin → Деньги → 🚘 Машины и дома.
Машины: цена, бонус к работе, название, характеристики, продаётся ли, стикер. Дома: стикер для команды дом.
Стикер: пришли любой стикер или картинку (из картинки бот сам сделает стикер).
Здесь же 🧪 проверка: пока не нажал «Включить для всех», машины и гонки видишь только ты.
Кнопки cra:..., ввод через состояние CarsEdit."""

import io
import logging

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import BufferedInputFile, CallbackQuery, Message

from bot import config
from bot.cars import catalog, logic, store
from bot.economy import catalog as eco
from bot.handlers.admin.common import BACK_MENU, kb, show
from bot.textutil import esc

log = logging.getLogger(__name__)
router = Router(name="admin-cars")
router.message.filter(F.from_user.id.in_(config.OWNER_IDS))
router.callback_query.filter(F.from_user.id.in_(config.OWNER_IDS))


_FROM: dict[int, str] = {}   # откуда пришли в машины и дома: ph (Фразы и стикеры) или меню машин


def _back_btn(uid: int) -> tuple:
    return ("⬅️ Фразы, стикеры", "ph:menu") if _FROM.get(uid) == "ph" else ("⬅️ Назад", "cra:menu")


class CarsEdit(StatesGroup):
    value = State()     # число или текст для поля машины
    sticker = State()   # стикер или картинка


FIELD_ASK = {"price": "💵 Новая цена (можно 500к, 1,5кк)", "bonus": "📈 Бонус к работе в % (от 0 до 50)",
             "name": "✏️ Новое название (до 24 букв)", "emoji": "🚗 Значок машины одним эмодзи",
             "stats": "📊 Четыре числа от 1 до 10 через пробел:\n⚡ разгон, 🏁 скорость, 🎯 руль, 🪨 грязь\n"
                      "Например: <code>6 5 4 9</code>",
             "new": "➕ Название и цену через запятую, например:\n<code>Nissan GT-R, 2кк</code>"}


def _short(name: str) -> str:
    return logic.short_name(name)


async def _menu(target) -> None:
    public = await logic.is_public()
    cars = await store.cars()
    stk_h = await store.house_stickers()
    no_car = sum(1 for c in cars if not c["sticker"])
    no_house = sum(1 for k in eco.HOUSE_SALE if k not in stk_h)
    text = ("🚘 <b>Машины и дома</b>\n\n"
            f"🚗 Машин: <b>{len(cars)}</b>" + (f" · ⚠️ без стикера {no_car}" if no_car else " · стикеры у всех ✅") + "\n"
            f"🏠 Домов: <b>{len(eco.HOUSE_SALE)}</b>" + (f" · ⚠️ без стикера {no_house}" if no_house else " · стикеры у всех ✅")
            + "\n\n" + ("🌍 Машины <b>видят все</b>" if public else
                        "🧪 <b>Режим проверки:</b> машины и гонки видишь только ты. Проверь и включи для всех")
            + ("\n🏁 Гонки: <b>для всех</b>" if public and await logic.race_public() else
               "\n🏁 Гонки: <b>только ты</b> (проверить: гонка тест)" if public else ""))
    race_on = await logic.race_public()
    rows = [[("🚗 Машины", "cra:cars", "primary"), ("🏠 Стикеры домов", "cra:houses")],
            [("💎 Свои машины и дома", "cra:own")],
            [("🧪 Спрятать, только я", "cra:pub:0") if public else ("🌍 Включить для всех", "cra:pub:1", "success")],
            [("🏁 Гонки: для всех" if race_on else "🏁 Гонки: только я", "cra:race")],
            [("⬅️ Деньги", "sec:money"), BACK_MENU]]
    await show(target, text, kb(rows))


async def _cars(target) -> None:
    uid = target.from_user.id
    cars = await store.cars()
    lines = [f"🚗 <b>Машины</b> · {len(cars)}", ""]
    btns = []
    for c in cars:
        mark = "🖼" if c["sticker"] else "⚠️"
        off = " · 🚫 не продаётся" if not c["on_sale"] else ""
        lines.append(f"{c['emoji']} {esc(c['name'])} · {eco.short_money(c['price'])} · {mark}{off}")
        btns.append((f"{c['emoji']} {_short(c['name'])}" + ("" if c["sticker"] else " ⚠️"), f"cra:c:{c['key']}"))
    lines += ["", "<i>🖼 стикер есть · ⚠️ нет стикера</i>"]
    rows = [btns[i:i + 2] for i in range(0, len(btns), 2)]
    rows.append([("➕ Новая машина", "cra:e:new:-", "success"), _back_btn(uid)])
    await show(target, "\n".join(lines), kb(rows))


async def _card(target, key: str) -> None:
    c = await store.car(key)
    if not c:
        return await _cars(target)
    text = (f"{c['emoji']} <b>{esc(c['name'])}</b>\n\n"
            f"💵 Цена: <b>{eco.num(c['price'])}</b>\n📈 К работе: <b>+{c['bonus']}%</b>\n"
            f"🖼 Стикер: {'есть' if c['sticker'] else 'нет ⚠️'}\n🛒 В продаже: {'да' if c['on_sale'] else 'нет'}\n"
            f"👥 Куплено: {await store.bought_count(key)}\n\n"
            f"⚡ {c['acc']} · 🏁 {c['spd']} · 🎯 {c['hand']} · 🪨 {c['dirt']}")
    rows = [[("🖼 Сменить стикер" if c["sticker"] else "🖼 Добавить стикер", f"cra:s:{key}", "primary"),
             ("✏️ Название", f"cra:e:name:{key}")],
            [("💵 Цена", f"cra:e:price:{key}"), ("📈 Бонус", f"cra:e:bonus:{key}")],
            [("📊 Характеристики", f"cra:e:stats:{key}"), ("🚗 Значок", f"cra:e:emoji:{key}")],
            [(f"🛒 В продаже: {'да' if c['on_sale'] else 'нет'}", f"cra:sale:{key}"), ("⬅️ Машины", "cra:cars")]]
    await show(target, text, kb(rows))


async def _houses(target) -> None:
    stk = await store.house_stickers()
    lines = ["🏠 <b>Стикеры домов</b>", "<i>Видно по команде дом в чате</i>", ""]
    btns = []
    for k in eco.HOUSE_SALE:
        h = eco.HOUSES[k]
        lines.append(f"{h['emoji']} {h['name']} · " + ("🖼" if k in stk else "⚠️ нет стикера"))
        btns.append((f"{h['emoji']} {h['name']}" + ("" if k in stk else " ⚠️"), f"cra:s:h_{k}"))
    rows = [btns[i:i + 2] for i in range(0, len(btns), 2)]
    rows.append([_back_btn(target.from_user.id)])
    await show(target, "\n".join(lines), kb(rows))


@router.callback_query(F.data == "cra:menu")
async def cb_menu(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    _FROM.pop(cb.from_user.id, None)
    await _menu(cb)


@router.callback_query(F.data.in_({"cra:cars", "cra:cars:ph"}))
async def cb_cars(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    if cb.data.endswith(":ph"):
        _FROM[cb.from_user.id] = "ph"
    await _cars(cb)


@router.callback_query(F.data.in_({"cra:houses", "cra:houses:ph"}))
async def cb_houses(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    if cb.data.endswith(":ph"):
        _FROM[cb.from_user.id] = "ph"
    await _houses(cb)


@router.callback_query(F.data.startswith("cra:pub:"))
async def cb_public(cb: CallbackQuery) -> None:
    on = cb.data.endswith("1")
    await logic.set_public(on)
    await cb.answer("🌍 Машины и гонки включены для всех" if on else "🧪 Теперь видишь только ты", show_alert=True)
    await _menu(cb)


@router.callback_query(F.data == "cra:race")
async def cb_race(cb: CallbackQuery) -> None:
    on = not await logic.race_public()
    await logic.set_race_public(on)
    await cb.answer("🏁 Гонки для всех" if on else "🏁 Гонки только у тебя", show_alert=True)
    await _menu(cb)


@router.callback_query(F.data.startswith("cra:c:"))
async def cb_card(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await _card(cb, cb.data[6:])


@router.callback_query(F.data.startswith("cra:sale:"))
async def cb_sale(cb: CallbackQuery) -> None:
    key = cb.data[9:]
    c = await store.car(key)
    if c:
        await store.update_car(key, on_sale=0 if c["on_sale"] else 1)
    await _card(cb, key)


@router.callback_query(F.data.startswith("cra:e:"))
async def cb_edit(cb: CallbackQuery, state: FSMContext) -> None:
    _, _, field, key = cb.data.split(":", 3)
    await state.set_state(CarsEdit.value)
    await state.update_data(field=field, key=key)
    back = "cra:cars" if field == "new" else f"cra:c:{key}"
    await show(cb, FIELD_ASK[field], kb([[("Отмена", back)]]))


@router.message(CarsEdit.value, F.text)
async def on_value(message: Message, state: FSMContext) -> None:
    from bot.economy.bets import parse_amount
    data = await state.get_data()
    field, key, t = data["field"], data["key"], message.text.strip()
    if field == "new":
        name, _, price = t.rpartition(",")
        value = parse_amount(price.strip())
        if not name.strip() or not value or value < 1000:
            return await message.answer("Нужно название и цену через запятую, например: Nissan GT-R, 2кк")
        await state.clear()
        key = await store.add_car(name.strip()[:24], value)
        await message.answer("✅ Машина добавлена. Добавь ей стикер и характеристики")
        return await _card(message, key)
    if field in ("price", "bonus"):
        value = parse_amount(t)
        if value is None or value < 0 or (field == "bonus" and value > 50) or (field == "price" and value < 1000):
            return await message.answer("Нужно число" + (" от 0 до 50" if field == "bonus" else ", от 1000"))
        await store.update_car(key, **{field: value})
    elif field == "name":
        if not 1 < len(t) <= 24:
            return await message.answer("Название от 2 до 24 букв")
        await store.update_car(key, name=t)
    elif field == "emoji":
        if len(t) > 4 or t.isalnum():
            return await message.answer("Пришли один эмодзи, например 🏎")
        await store.update_car(key, emoji=t)
    elif field == "stats":
        try:
            nums = [int(x) for x in t.replace(",", " ").split()]
        except ValueError:
            nums = []
        if len(nums) != 4 or not all(1 <= n <= 10 for n in nums):
            return await message.answer("Нужно 4 числа от 1 до 10, например: 6 5 4 9")
        await store.update_car(key, **dict(zip([k for k, _, _ in catalog.STATS], nums, strict=True)))
    await state.clear()
    await _card(message, key)


@router.callback_query(F.data.startswith("cra:s:"))
async def cb_sticker(cb: CallbackQuery, state: FSMContext) -> None:
    key = cb.data[6:]
    if key.startswith("h_"):
        h = eco.HOUSES.get(key[2:])
        what, back = (f"{h['emoji']} {h['name']}" if h else "дом"), "cra:houses"
    else:
        c = await store.car(key)
        what, back = (f"{c['emoji']} {esc(c['name'])}" if c else "машина"), f"cra:c:{key}"
    await state.set_state(CarsEdit.sticker)
    await state.update_data(key=key)
    await show(cb, f"🖼 Пришли стикер для <b>{what}</b>\n\n<i>Любой стикер из набора. Можно картинку, "
                   "сделаю из неё стикер</i>", kb([[("Отмена", back)]]))


async def _photo_to_sticker(bot: Bot, message: Message) -> str:
    """Картинка → стикер: квадрат до 512 точек в WEBP, отправляем владельцу и берём file_id стикера."""
    from PIL import Image
    src = message.photo[-1] if message.photo else message.document
    buf = io.BytesIO()
    await bot.download(src, destination=buf)
    img = Image.open(io.BytesIO(buf.getvalue())).convert("RGBA")
    img.thumbnail((512, 512))
    out = io.BytesIO()
    img.save(out, "WEBP")
    sent = await bot.send_sticker(message.chat.id, BufferedInputFile(out.getvalue(), "car.webp"))
    return sent.sticker.file_id


@router.message(CarsEdit.sticker, F.sticker | F.photo | F.document)
async def on_sticker(message: Message, bot: Bot, state: FSMContext) -> None:
    key = (await state.get_data())["key"]
    try:
        file_id = message.sticker.file_id if message.sticker else await _photo_to_sticker(bot, message)
    except Exception as exc:
        log.warning("Машины: картинка в стикер не вышла: %s", exc)
        return await message.answer("Не получилось сделать стикер из этой картинки, пришли другую или стикер")
    await state.clear()
    if key.startswith("h_"):
        await store.set_house_sticker(key[2:], file_id)
        await message.answer("✅ Стикер дома сохранён")
        return await _houses(message)
    await store.update_car(key, sticker=file_id)
    await message.answer("✅ Стикер машины сохранён")
    await _card(message, key)
