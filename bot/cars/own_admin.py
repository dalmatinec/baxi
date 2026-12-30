"""💎 Свои машины и дома: карточка заявки у владельца и пожелание покупателя.

Владелец (router, внутри /admin): own:<действие>:<заявка>
  n название · s стикер · st характеристики (4 числа и бонус) · b дом за основу (по кругу) · go выдать
  cra:own список заявок · cra:give выдать вручную (кто заплатил напрямую)
Покупатель (public): own:w:<заявка> написать пожелание, потом просто текстом."""

import logging

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from bot import config
from bot.cars import own
from bot.economy import catalog as eco
from bot.handlers.admin.common import kb, show
from bot.textutil import esc

log = logging.getLogger(__name__)
router = Router(name="admin-own")          # только владелец (подключается в админке)
router.message.filter(F.from_user.id.in_(config.OWNER_IDS))
router.callback_query.filter(F.from_user.id.in_(config.OWNER_IDS))
public = Router(name="own-public")         # покупатель пишет пожелание
public.message.filter(F.chat.type == "private")

BASES = [k for k in eco.HOUSE_SALE]


class OwnEdit(StatesGroup):
    title = State()
    sticker = State()
    stats = State()
    who = State()


def card(item) -> tuple[str, list]:
    car = item["kind"] == "car"
    lines = [f"💎 <b>{'Своя машина' if car else 'Свой дом'}</b> · заявка {item['id']}",
             f"👤 {esc(item['name'])} (<code>{item['user_id']}</code>)", f"💳 {esc(item['via'])}", "",
             f"✍️ Пожелание: {esc(item['wish']) or '<i>пока не написал</i>'}", "",
             f"✏️ Название: <b>{esc(item['title']) or '⚠️ нет'}</b>",
             f"🖼 Стикер: {'есть' if item['sticker'] else '⚠️ нет'}"]
    if car:
        lines.append(f"🏁 ⚡ {item['acc']} · 🏁 {item['spd']} · 🎯 {item['hand']} · 🪨 {item['dirt']} · 📈 +{item['bonus']}%")
    else:
        h = eco.HOUSES[item["base"]]
        lines.append(f"🏠 Как: {h['emoji']} {h['name']} (👶 {h['kids']} · 🐾 {h['pets']})")
    if item["status"] == "given":
        lines += ["", "✅ Выдано"]
        return "\n".join(lines), [[("⬅️ Заявки", "cra:own")]]
    i = item["id"]
    rows = [[("✏️ Название", f"own:n:{i}"), ("🖼 Стикер", f"own:s:{i}")],
            [("📊 Характеристики", f"own:st:{i}") if car else (f"🏠 Как: {eco.HOUSES[item['base']]['name']}", f"own:b:{i}"),
             ("✅ Выдать", f"own:go:{i}", "success")],
            [("⬅️ Заявки", "cra:own")]]
    return "\n".join(lines), rows


async def notify_new(bot: Bot, item_id: int) -> None:
    text, rows = card(await own.get(item_id))
    for owner in config.OWNER_IDS:
        try:
            await bot.send_message(owner, text, parse_mode="HTML", reply_markup=kb(rows))
        except Exception as exc:
            log.info("Владелец %s не получил заявку: %s", owner, exc)


# ---------- список и выдача вручную ----------

@router.callback_query(F.data == "cra:own")
async def cb_list(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    items = await own.pending()
    lines = ["💎 <b>Свои машины и дома</b>", "", f"⏳ Ждут тебя: <b>{len(items)}</b>",
             f"✅ Выдано: <b>{await own.given_count()}</b>"]
    rows = [[(f"{'🚘' if x['kind'] == 'car' else '🏠'} {x['name'][:14]} · {x['id']}", f"own:o:{x['id']}")] for x in items[:10]]
    rows.append([("🎁 Выдать вручную", "cra:give", "success"), ("⬅️ Назад", "cra:menu")])
    await show(cb, "\n".join(lines), kb(rows))


@router.callback_query(F.data == "cra:give")
async def cb_give(cb: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(OwnEdit.who)
    await show(cb, "🎁 <b>Выдать вручную</b>\nДля тех, кто заплатил тебе напрямую (Kaspi и т.п.)\n\n"
                   "Пришли ID человека или @ник (он должен был писать боту)", kb([[("Отмена", "cra:own")]]))


@router.message(OwnEdit.who, F.text)
async def on_who(message: Message, state: FSMContext) -> None:
    from bot import db
    t = message.text.strip().lstrip("@")
    uid, name = 0, t
    if t.isdigit():
        uid = int(t)
    else:
        rows = await db.fetch_all("SELECT user_id, name FROM users WHERE LOWER(username) = LOWER(?) LIMIT 1", (t,))
        if rows:
            uid, name = rows[0]["user_id"], rows[0]["name"] or t
    if not uid:
        return await message.answer("Не нашёл. Пришли числовой ID (его видно по /id в чате)")
    await state.clear()
    await message.answer(f"Что выдать <b>{esc(name)}</b>?", parse_mode="HTML",
                         reply_markup=kb([[("🚘 Машину", f"own:mk:{uid}:car"), ("🏠 Дом", f"own:mk:{uid}:house")],
                                          [("Отмена", "cra:own")]]))


# ---------- карточка ----------

@router.callback_query(F.data.startswith("own:") & ~F.data.startswith("own:w:"))
async def cb_own(cb: CallbackQuery, bot: Bot, state: FSMContext) -> None:
    parts = cb.data.split(":")
    action = parts[1]
    if action == "mk":
        from bot.economy import store as eco_store
        uid = int(parts[2])
        w = await eco_store.wallet(uid)
        item_id = await own.create(uid, w["name"] or str(uid), parts[3], "напрямую владельцу")
        own.WISH_WAIT.pop(uid, None)
        return await show(cb, *card(await own.get(item_id)))
    item_id = int(parts[2])
    item = await own.get(item_id)
    if not item:
        return await cb.answer("Заявки нет", show_alert=True)
    if action == "o":
        await state.clear()
        return await show(cb, *card(item))
    if item["status"] == "given":
        return await cb.answer("Уже выдано", show_alert=True)
    if action == "b":
        nxt = BASES[(BASES.index(item["base"]) + 1) % len(BASES)] if item["base"] in BASES else BASES[0]
        await own.update(item_id, base=nxt)
        return await show(cb, *card(await own.get(item_id)))
    if action == "go":
        why = await own.give(item_id)
        if why:
            return await cb.answer(why, show_alert=True)
        await cb.answer("✅ Выдано")
        await show(cb, *card(await own.get(item_id)))
        return await _tell_buyer(bot, await own.get(item_id))
    asks = {"n": (OwnEdit.title, "✏️ Пришли название (до 24 букв)"),
            "s": (OwnEdit.sticker, "🖼 Пришли стикер или картинку, из картинки сделаю стикер"),
            "st": (OwnEdit.stats, "📊 Пять чисел через пробел: ⚡ разгон, 🏁 скорость, 🎯 руль, 🪨 грязь (от 1 до 10) "
                                  "и 📈 бонус к работе в % (от 0 до 50)\nНапример: <code>8 8 8 8 5</code>")}
    if action in asks:
        st, text = asks[action]
        await state.set_state(st)
        await state.update_data(item=item_id)
        return await show(cb, text, kb([[("Отмена", f"own:o:{item_id}")]]))
    await cb.answer()


async def _back(message: Message, state: FSMContext, item_id: int) -> None:
    await state.clear()
    text, rows = card(await own.get(item_id))
    await message.answer(text, parse_mode="HTML", reply_markup=kb(rows))


@router.message(OwnEdit.title, F.text)
async def on_title(message: Message, state: FSMContext) -> None:
    t = message.text.strip()
    if not 1 < len(t) <= 24:
        return await message.answer("Название от 2 до 24 букв")
    item_id = (await state.get_data())["item"]
    await own.update(item_id, title=t)
    await _back(message, state, item_id)


@router.message(OwnEdit.stats, F.text)
async def on_stats(message: Message, state: FSMContext) -> None:
    try:
        nums = [int(x) for x in message.text.replace(",", " ").split()]
    except ValueError:
        nums = []
    if len(nums) not in (4, 5) or not all(1 <= n <= 10 for n in nums[:4]) or (len(nums) == 5 and not 0 <= nums[4] <= 50):
        return await message.answer("Нужно 4 или 5 чисел, например: 8 8 8 8 5")
    item_id = (await state.get_data())["item"]
    fields = dict(zip(("acc", "spd", "hand", "dirt"), nums[:4], strict=True))
    if len(nums) == 5:
        fields["bonus"] = nums[4]
    await own.update(item_id, **fields)
    await _back(message, state, item_id)


@router.message(OwnEdit.sticker, F.sticker | F.photo | F.document)
async def on_sticker(message: Message, bot: Bot, state: FSMContext) -> None:
    from bot.cars.admin import _photo_to_sticker
    try:
        file_id = message.sticker.file_id if message.sticker else await _photo_to_sticker(bot, message)
    except Exception as exc:
        log.warning("Свои: картинка в стикер не вышла: %s", exc)
        return await message.answer("Не получилось сделать стикер, пришли другую картинку или стикер")
    item_id = (await state.get_data())["item"]
    await own.update(item_id, sticker=file_id)
    await _back(message, state, item_id)


async def _tell_buyer(bot: Bot, item) -> None:
    car = item["kind"] == "car"
    text = (f"💎 <b>{esc(item['title'])}</b> готов{'а' if car else ''}!\n"
            + ("Машина уже в гараже и стоит главной. Покажи в чате: авто" if car
               else "Дом уже твой. Покажи в чате: дом"))
    try:
        if item["sticker"]:
            await bot.send_sticker(item["user_id"], item["sticker"])
        await bot.send_message(item["user_id"], text, parse_mode="HTML")
    except Exception as exc:
        log.info("Свои: покупатель %s не получил сообщение: %s", item["user_id"], exc)


# ---------- пожелание покупателя ----------

@public.callback_query(F.data.startswith("own:w:"))
async def cb_wish(cb: CallbackQuery) -> None:
    item = await own.get(int(cb.data.split(":")[2]))
    if not item or item["user_id"] != cb.from_user.id or item["status"] != "wish":
        return await cb.answer("Заявка уже у владельца", show_alert=True)
    own.WISH_WAIT[cb.from_user.id] = item["id"]
    await cb.answer()
    await cb.message.answer("✍️ Напиши одним сообщением, что хочешь: марку, цвет, как назвать")


async def _wish_filter(message: Message) -> bool:
    return bool(message.from_user and message.from_user.id in own.WISH_WAIT and message.text
                and not message.text.startswith("/"))


@public.message(F.text, _wish_filter)
async def on_wish(message: Message, bot: Bot) -> None:
    item_id = own.WISH_WAIT.pop(message.from_user.id)
    await own.update(item_id, wish=message.text.strip()[:400])
    await message.answer("✅ Записал! Владелец сделает название и стикер, я напишу, когда будет готово")
    await notify_new(bot, item_id)
