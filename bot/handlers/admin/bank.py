"""Админка → Деньги → 🏦 Банк: проценты, сроки и лимиты банка (bot/economy/bank.py, хранятся в kv bank_cfg).
Нажал на кнопку, прислал число: сразу работает у всех. «Вернуть как было» ставит стандартные цифры."""

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from bot.db import conn
from bot.economy import bank, catalog
from bot.handlers.admin.common import BACK_MENU, kb, show

router = Router(name="admin-bank")

FIELDS = {"fast_pct": "⚡ Быстрый, %", "fast_h": "⚡ Быстрый, часов", "safe_pct": "🏛 Надёжный, %",
          "safe_h": "🏛 Надёжный, часов", "gold_pct": "💎 Золотой, %", "gold_h": "💎 Золотой, часов",
          "dep_per_level": "📊 Лимит вкладов за уровень", "dep_min": "💵 Мин. вклад",
          "loan_pct": "💳 Кредит, % сверху", "loan_days": "💳 Кредит, дней",
          "loan_per_level": "💳 Кредит за уровень", "loan_max": "💳 Кредит, максимум"}
SHORT = {"fast_pct": "⚡ %", "fast_h": "⚡ часы", "safe_pct": "🏛 %", "safe_h": "🏛 часы", "gold_pct": "💎 %",
         "gold_h": "💎 часы", "dep_per_level": "📊 Лимит", "dep_min": "💵 Мин. вклад", "loan_pct": "💳 %",
         "loan_days": "💳 Дней", "loan_per_level": "💳 За уровень", "loan_max": "💳 Максимум"}


class BankEdit(StatesGroup):
    value = State()


async def _stats() -> str:
    async with conn().execute("SELECT COALESCE(SUM(stored), 0) FROM eco_bank") as cur:
        stored = (await cur.fetchone())[0]
    async with conn().execute("SELECT COUNT(*), COALESCE(SUM(amount), 0) FROM eco_deposits") as cur:
        deps, dep_sum = await cur.fetchone()
    async with conn().execute("SELECT COUNT(*), COALESCE(SUM(debt), 0), "
                              "COALESCE(SUM(CASE WHEN due < strftime('%s','now') THEN 1 ELSE 0 END), 0) "
                              "FROM eco_loans") as cur:
        loans, debt, late = await cur.fetchone()
    return (f"🔒 В хранении: <b>{catalog.money(stored)}</b>\n📈 Вкладов: <b>{deps}</b> на {catalog.money(dep_sum)}\n"
            f"💳 Кредитов: <b>{loans}</b>, долг {catalog.money(debt)}" + (f", просрочено {late}" if late else ""))


async def _menu(target) -> None:
    c = bank.CFG
    text = ("🏦 <b>Банк: настройки</b>\n\n"
            f"⚡ <b>Быстрый:</b> +{c['fast_pct']}% каждые {c['fast_h']} ч\n"
            f"🏛 <b>Надёжный:</b> +{c['safe_pct']}% за {c['safe_h']} ч\n"
            f"💎 <b>Золотой:</b> +{c['gold_pct']}% за {c['gold_h']} ч\n"
            f"📊 <b>Лимит вкладов:</b> уровень × {catalog.money(c['dep_per_level'])}\n"
            f"💵 <b>Мин. вклад:</b> {catalog.money(c['dep_min'])}\n"
            f"💳 <b>Кредит:</b> уровень × {catalog.money(c['loan_per_level'])}, не больше "
            f"{catalog.money(c['loan_max'])}, +{c['loan_pct']}%, {c['loan_days']} дн.\n\n"
            + await _stats() + "\n\n<i>Нажми, что поменять, и пришли число. У владельца бота лимитов нет</i>")
    keys = list(FIELDS)
    rows = [[(SHORT[k], f"bka:e:{k}") for k in keys[i:i + 2]] for i in range(0, len(keys), 2)]
    rows.append([("↩️ Вернуть как было", "bka:reset", "danger")])
    rows.append([("⬅️ Деньги", "sec:money"), BACK_MENU])
    await show(target, text, kb(rows))


@router.callback_query(F.data == "bka:menu")
async def cb_menu(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await _menu(cb)


@router.callback_query(F.data == "bka:reset")
async def cb_reset(cb: CallbackQuery) -> None:
    await bank.save_cfg(**bank.DEFAULTS)
    await cb.answer("Цифры банка как были")
    await _menu(cb)


@router.callback_query(F.data.startswith("bka:e:"))
async def cb_edit(cb: CallbackQuery, state: FSMContext) -> None:
    key = cb.data[6:]
    if key not in FIELDS:
        return await cb.answer()
    await state.set_state(BankEdit.value)
    await state.update_data(key=key)
    await show(cb, f"{FIELDS[key]}\nСейчас: <b>{bank.CFG[key]}</b>\n\nПришли новое число (можно 500к, 1кк).",
               kb([[("Отмена", "bka:menu")]]))


@router.message(BankEdit.value, F.text)
async def on_value(message: Message, state: FSMContext) -> None:
    from bot.economy.bets import parse_amount
    data = await state.get_data()
    value = parse_amount(message.text)
    if value is None or value < 0 or (data["key"].endswith(("_h", "_days")) and value < 1):
        return await message.answer("Нужно число, например 15 или 500к")
    await state.clear()
    await bank.save_cfg(**{data["key"]: value})
    await _menu(message)
