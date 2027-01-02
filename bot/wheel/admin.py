"""/admin → Деньги → 🎡 Колесо: сектора (приз, шанс, подпись), лимит прокрутов в день, сброс как было."""

from aiogram import F, Router
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from bot.handlers.admin.common import kb, show
from bot.textutil import esc
from bot.wheel import logic

router = Router(name="admin-wheel")
PER_DAY = [1, 2, 3, 5, 10]


class WEdit(StatesGroup):
    prize = State()
    weight = State()
    label = State()


def _pct(p: float) -> str:
    return f"{p * 100:.1f}".rstrip("0").rstrip(".") + "%"


async def _menu(target) -> None:
    c = await logic.cfg()
    ch = logic.chances(c["sectors"])
    avg = 0
    lines = []
    for s, p in zip(c["sectors"], ch, strict=True):
        lines.append(f"{s['emoji']} {esc(logic.prize_text(s)[2:])} · <b>{_pct(p)}</b>")
        if s["kind"] == "coins":
            avg += p * int(s["value"])
    rows, row = [], []
    for i, (s, p) in enumerate(zip(c["sectors"], ch, strict=True)):
        row.append((f"{s['emoji']} {s['label']} · {_pct(p)}", f"whl:s:{i}"))
        if len(row) == 2:
            rows.append(row); row = []
    if row:
        rows.append(row)
    rows += [[("➕ Сектор", "whl:add"), (f"🎟 В день: {c['per_day']}", "whl:day")],
             [("🔁 Как было", "whl:reset"), ("⬅️ Деньги", "sec:money")]]
    await show(target, "🎡 <b>Колесо фортуны</b>\n\nБесплатно, без ставок. В чате: <b>колесо</b> или /wheel, "
                       f"и кнопка в мини-апп.\n🎟 Прокрутов в день на человека: <b>{c['per_day']}</b> (во всех чатах вместе)\n\n"
                       + "\n".join(lines) + f"\n\n💵 В среднем монетами за прокрут: <b>{int(avg):,}</b>".replace(",", " ")
                       + "\n<i>Жми на сектор, чтобы поменять приз, шанс или подпись</i>", kb(rows))


async def _sector(target, i: int) -> None:
    c = await logic.cfg()
    if i >= len(c["sectors"]):
        return await _menu(target)
    s = c["sectors"][i]
    p = logic.chances(c["sectors"])[i]
    await show(target, f"{s['emoji']} <b>Сектор {i + 1}</b>\n\nПриз: <b>{esc(logic.prize_text(s))}</b>\n"
                       f"Шанс: <b>{_pct(p)}</b> (вес {s['weight']})\nНа колесе: <b>{esc(s['label'])}</b>\n\n"
                       f"<i>Виды призов: {', '.join(logic.KINDS.values())}</i>",
               kb([[("🎁 Приз", f"whl:p:{i}"), ("🎲 Шанс", f"whl:w:{i}")],
                   [("🏷 Подпись", f"whl:l:{i}"), ("🗑 Убрать", f"whl:d:{i}", "danger")],
                   [("⬅️ Колесо", "whl:menu")]]))


@router.callback_query(F.data == "whl:menu")
async def cb_menu(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await _menu(cb)


@router.callback_query(F.data.startswith("whl:s:"))
async def cb_sector(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await _sector(cb, int(cb.data.split(":")[2]))


@router.callback_query(F.data == "whl:day")
async def cb_day(cb: CallbackQuery) -> None:
    c = await logic.cfg()
    cur = int(c["per_day"])
    c["per_day"] = PER_DAY[(PER_DAY.index(cur) + 1) % len(PER_DAY)] if cur in PER_DAY else 3
    await logic.save(c)
    await cb.answer(f"🎟 В день: {c['per_day']}")
    await _menu(cb)


@router.callback_query(F.data == "whl:add")
async def cb_add(cb: CallbackQuery) -> None:
    c = await logic.cfg()
    if len(c["sectors"]) >= 12:
        return await cb.answer("Больше 12 секторов не влезет на колесо", show_alert=True)
    c["sectors"].append({"emoji": "💵", "label": "100", "kind": "coins", "value": 100, "weight": 10})
    await logic.save(c)
    await _sector(cb, len(c["sectors"]) - 1)


@router.callback_query(F.data.startswith("whl:d:"))
async def cb_del(cb: CallbackQuery) -> None:
    c = await logic.cfg()
    i = int(cb.data.split(":")[2])
    if len(c["sectors"]) <= 4:
        return await cb.answer("Меньше 4 секторов нельзя", show_alert=True)
    c["sectors"].pop(i)
    await logic.save(c)
    await cb.answer("🗑 Убрал")
    await _menu(cb)


@router.callback_query(F.data == "whl:reset")
async def cb_reset(cb: CallbackQuery) -> None:
    await show(cb, "🔁 <b>Вернуть колесо как было?</b>\n\nСектора, призы и шансы станут стандартными",
               kb([[("Нет", "whl:menu"), ("🔁 Да, вернуть", "whl:RESET", "danger")]]))


@router.callback_query(F.data == "whl:RESET")
async def cb_reset_do(cb: CallbackQuery) -> None:
    await logic.save({})
    await cb.answer("🔁 Вернул как было")
    await _menu(cb)


_ASK = {"p": (WEdit.prize, "🎁 Пришли приз одной строкой:\n\n<code>монеты 500</code>\n<code>xp 100</code>\n<code>пусто</code>\n"
                           "<code>машина vaz2107</code>\n<code>спонсор Подписка от @shop на месяц</code>\n\n"
                           "Приз спонсора выдаёшь сам: бот пришлёт тебе, кто выиграл"),
        "w": (WEdit.weight, "🎲 Пришли вес шанса числом, например <code>10</code>\nШанс сектора = его вес / сумма всех весов"),
        "l": (WEdit.label, "🏷 Пришли подпись на колесе, до 8 символов, например <code>10 000</code>")}


@router.callback_query(F.data.regexp(r"^whl:[pwl]:\d+$"))
async def cb_ask(cb: CallbackQuery, state: FSMContext) -> None:
    _, what, i = cb.data.split(":")
    st, text = _ASK[what]
    await state.set_state(st)
    await state.update_data(i=int(i))
    await cb.answer()
    await show(cb, text, kb([[("⬅️ Сектор", f"whl:s:{i}")]]))


@router.message(StateFilter(WEdit.prize, WEdit.weight, WEdit.label), F.text)
async def on_edit(message: Message, state: FSMContext) -> None:
    i = (await state.get_data()).get("i", 0)
    c = await logic.cfg()
    if i >= len(c["sectors"]):
        await state.clear()
        return await _menu(message)
    st = await state.get_state()
    s = c["sectors"][i]
    t = message.text.strip()
    if st == WEdit.prize.state:
        got = logic.parse_prize(t)
        if isinstance(got, str):
            return await message.answer(got)
        s.update(got)
    elif st == WEdit.weight.state:
        if not t.isdigit() or not 0 < int(t) <= 10000:
            return await message.answer("Пришли число от 1 до 10000")
        s["weight"] = int(t)
    else:
        s["label"] = t[:8]
    await logic.save(c)
    await state.clear()
    await _sector(message, i)
