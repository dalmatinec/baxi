"""Супер-админка → 💰 Деньги → 🛒 Товары: список, ➕ добавить (название, описание, монеты или вручную,
цена в звёздах и/или в USDT), правка, скрыть, удалить."""

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from bot.handlers.admin.common import BACK_MENU, kb, show
from bot.services import adorders, products
from bot.textutil import esc, short

router = Router(name="admin-products")


class ProdNew(StatesGroup):
    title = State()
    descr = State()
    coins = State()
    stars = State()
    usd = State()


class ProdEdit(StatesGroup):
    value = State()


ASK = {"title": "Пришли название товара, например <code>VIP на месяц</code> (до 40 знаков).",
       "descr": "Пришли описание: что получит человек. Или минус <code>-</code>, если не нужно.",
       "coins": "Сколько монет начислять? Целое число, например <code>50000</code>.",
       "stars": "Цена в звёздах? Целое число, например <code>100</code>. <code>0</code>: за звёзды не продаётся.",
       "usd": "Цена в USDT? Например <code>5</code> или <code>2.5</code>. <code>0</code>: кошельком не продаётся."}


def _num(text: str, real: bool = False):
    raw = (text or "").strip().replace(",", ".").rstrip("$⭐ ").strip()
    try:
        v = float(raw) if real else int(raw)
    except ValueError:
        return None
    return v if v >= 0 else None


async def list_screen(target) -> None:
    items = await products.listing()
    rows = [[(("" if p["enabled"] else "⏸ ") + f"{short(p['title'], 22)} · {products.price_text(p)}",
              f"pd:o:{p['id']}")] for p in items]
    text = ("🛒 <b>Товары</b>\n\nТо, что люди покупают в Профиль → Магазин. Монеты бот начисляет сам, "
            "остальное ты выдаёшь вручную: после оплаты придёт уведомление.")
    if not adorders.can_pay():
        text += "\n\n<i>Кошельки не подключены: продаётся только за звёзды.</i>"
    await show(target, text, kb(rows + [[("➕ Добавить товар", "pd:new", "success")],
                                        [("⬅️ Деньги", "sec:money"), BACK_MENU]]))


async def item_screen(target, pid: int) -> None:
    p = await products.get(pid)
    if p is None:
        return await list_screen(target)
    what = f"💵 {p['coins']} монет, начисляю сам" if p["kind"] == "coins" else "📦 выдаёшь вручную"
    usd = f"{p['usd']:g}$" if p["usd"] else "нет"
    text = (f"🛒 <b>{esc(p['title'])}</b>\n\n" + (f"{esc(p['descr'])}\n\n" if p["descr"] else "")
            + f"Что получит: {what}\n⭐ Звёзды: <b>{p['stars'] or 'нет'}</b>\n"
            f"👛 Кошелёк: <b>{usd}</b>\n"
            f"В продаже: <b>{'да' if p['enabled'] else 'скрыт'}</b>")
    rows = [[("✏️ Название", f"pd:e:{pid}:title"), ("✏️ Описание", f"pd:e:{pid}:descr")],
            [(f"⭐ {p['stars'] or 'нет'}", f"pd:e:{pid}:stars"), (f"👛 {usd}", f"pd:e:{pid}:usd")],
            [("💵 Монеты" if p["kind"] == "coins" else "📦 Вручную", f"pd:k:{pid}")]
            + ([(f"💵 {p['coins']}", f"pd:e:{pid}:coins")] if p["kind"] == "coins" else []),
            [("⏸ Скрыть" if p["enabled"] else "▶️ Продавать", f"pd:h:{pid}"), ("🗑 Удалить", f"pd:d:{pid}", "danger")],
            [("⬅️ Товары", "pd:list"), BACK_MENU]]
    await show(target, text, kb(rows))


@router.callback_query(F.data.in_({"pd:list", "sh:menu"}))
async def cb_list(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await list_screen(cb)


@router.callback_query(F.data.startswith("pd:o:"))
async def cb_open(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await item_screen(cb, int(cb.data[5:]))


# ---------- ➕ новый товар по шагам ----------

@router.callback_query(F.data == "pd:new")
async def cb_new(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await state.set_state(ProdNew.title)
    await show(cb, "➕ <b>Новый товар</b>\n\n" + ASK["title"], kb([[("Отмена", "pd:list")]]))


@router.message(ProdNew.title, F.text)
async def on_title(message: Message, state: FSMContext) -> None:
    await state.update_data(title=message.text.strip()[:40])
    await state.set_state(ProdNew.descr)
    await message.answer(ASK["descr"], parse_mode="HTML")


@router.message(ProdNew.descr, F.text)
async def on_descr(message: Message, state: FSMContext) -> None:
    text = message.text.strip()
    await state.update_data(descr="" if text == "-" else text[:300])
    await state.set_state(None)
    await message.answer("Что получит человек после оплаты?", reply_markup=kb([
        [("💵 Монеты (сам начислю)", "pd:nk:coins"), ("📦 Вручную (выдашь ты)", "pd:nk:manual")],
        [("Отмена", "pd:list")]]))


@router.callback_query(F.data.startswith("pd:nk:"))
async def cb_new_kind(cb: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    if "title" not in data:
        return await list_screen(cb)
    kind = cb.data[6:]
    await state.update_data(kind=kind)
    await state.set_state(ProdNew.coins if kind == "coins" else ProdNew.stars)
    await show(cb, ASK["coins" if kind == "coins" else "stars"], kb([[("Отмена", "pd:list")]]))


@router.message(ProdNew.coins, F.text)
async def on_coins(message: Message, state: FSMContext) -> None:
    v = _num(message.text)
    if not v:
        return await message.answer("Нужно целое число больше нуля, например 50000")
    await state.update_data(coins=v)
    await state.set_state(ProdNew.stars)
    await message.answer(ASK["stars"], parse_mode="HTML")


@router.message(ProdNew.stars, F.text)
async def on_stars(message: Message, state: FSMContext) -> None:
    v = _num(message.text)
    if v is None or v > 100000:
        return await message.answer("Нужно целое число от 0 до 100000")
    await state.update_data(stars=v)
    if adorders.can_pay():
        await state.set_state(ProdNew.usd)
        return await message.answer(ASK["usd"], parse_mode="HTML")
    await _save(message, state, usd=0)


@router.message(ProdNew.usd, F.text)
async def on_usd(message: Message, state: FSMContext) -> None:
    v = _num(message.text, real=True)
    if v is None or v > 100000:
        return await message.answer("Нужно число от 0, например 5 или 2.5")
    await _save(message, state, usd=round(v, 2))


async def _save(message: Message, state: FSMContext, usd: float) -> None:
    data = await state.get_data()
    await state.clear()
    if not data.get("stars") and not usd:
        await message.answer("⚠️ Товар без цены: сохраню скрытым, задай цену в его карточке.")
    pid = await products.add(title=data["title"], descr=data.get("descr", ""), kind=data.get("kind", "manual"),
                             coins=data.get("coins", 0), stars=data.get("stars", 0), usd=usd,
                             enabled=1 if (data.get("stars") or usd) else 0)
    await item_screen(message, pid)


# ---------- правка ----------

@router.callback_query(F.data.startswith("pd:e:"))
async def cb_edit(cb: CallbackQuery, state: FSMContext) -> None:
    _, _, pid, field = cb.data.split(":")
    if field not in ASK:
        return await cb.answer()
    await state.set_state(ProdEdit.value)
    await state.update_data(pid=int(pid), field=field)
    await show(cb, ASK[field], kb([[("Отмена", f"pd:o:{pid}")]]))


@router.message(ProdEdit.value, F.text)
async def on_edit(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    field, pid, text = data["field"], data["pid"], message.text.strip()
    if field == "title":
        value = text[:40]
    elif field == "descr":
        value = "" if text == "-" else text[:300]
    elif field == "usd":
        value = _num(text, real=True)
        if value is None:
            return await message.answer("Нужно число от 0, например 5 или 2.5")
        value = round(value, 2)
    else:
        value = _num(text)
        if value is None or (field == "coins" and not value):
            return await message.answer("Нужно целое число" + (" больше нуля" if field == "coins" else " от 0"))
    await state.clear()
    await products.update(pid, **{field: value})
    await item_screen(message, pid)


@router.callback_query(F.data.startswith("pd:k:"))
async def cb_kind(cb: CallbackQuery, state: FSMContext) -> None:
    pid = int(cb.data[5:])
    p = await products.get(pid)
    if p:
        await products.update(pid, kind="manual" if p["kind"] == "coins" else "coins")
        if p["kind"] == "manual" and not p["coins"]:   # стали монеты, а сколько не задано: сразу спрашиваем
            await state.set_state(ProdEdit.value)
            await state.update_data(pid=pid, field="coins")
            return await show(cb, ASK["coins"], kb([[("Отмена", f"pd:o:{pid}")]]))
    await item_screen(cb, pid)


@router.callback_query(F.data.startswith("pd:h:"))
async def cb_hide(cb: CallbackQuery) -> None:
    pid = int(cb.data[5:])
    p = await products.get(pid)
    if p:
        if not p["enabled"] and not p["stars"] and not p["usd"]:
            return await cb.answer("Сначала задай цену: звёзды или кошелёк", show_alert=True)
        await products.update(pid, enabled=0 if p["enabled"] else 1)
    await item_screen(cb, pid)


@router.callback_query(F.data.startswith("pd:d:"))
async def cb_delete(cb: CallbackQuery) -> None:
    pid = int(cb.data[5:])
    p = await products.get(pid)
    if p is None:
        return await list_screen(cb)
    await show(cb, f"🗑 Удалить товар <b>{esc(p['title'])}</b>? Уже купленное у людей останется.",
               kb([[("🗑 Да, удалить", f"pd:dy:{pid}", "danger"), ("Отмена", f"pd:o:{pid}")]]))


@router.callback_query(F.data.startswith("pd:dy:"))
async def cb_delete_yes(cb: CallbackQuery) -> None:
    await products.delete(int(cb.data[6:]))
    await cb.answer("Удалено")
    await list_screen(cb)
