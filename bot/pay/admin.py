"""💲 Админка: /admin → Деньги → 💲 Ручная оплата. Кошельки без автопроверки, курс, цены, заявки.
Цифры в kv pay_cfg (bot/pay/logic.py). Нажал кнопку, прислал значение: сразу работает у всех."""

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from bot import config
from bot.economy import catalog
from bot.handlers.admin.common import BACK_MENU, kb, show
from bot.pay import logic
from bot.textutil import esc

router = Router(name="admin-pay")
router.message.filter(F.from_user.id.in_(config.OWNER_IDS))
router.callback_query.filter(F.from_user.id.in_(config.OWNER_IDS))

ASK = {"tron": "🔺 Адрес кошелька USDT в сети TRC20 (начинается с T). Пришли <code>-</code>, чтобы убрать",
       "ton": "💎 Адрес кошелька USDT в сети TON. Пришли <code>-</code>, чтобы убрать",
       "usd_per_star": "💲 Курс: сколько долларов стоит 1 ⭐, например <code>0,02</code>",
       "coins_per_star": "💵 Сколько монет за 1 ⭐, например <code>2000</code>",
       "min_coins": "✏️ Своя сумма монет: минимум, например <code>100к</code>",
       "own_car_usd": "💎 Цена своей машины в USDT, например <code>10</code>",
       "own_house_usd": "🏠 Цена своего дома в USDT, например <code>10</code>",
       "packs": "📦 Пакеты монет через пробел, например <code>100к 250к 500к 1кк</code>"}


class PayEdit(StatesGroup):
    value = State()


def _addr(a: str) -> str:
    return f"<code>{esc(a[:6])}…{esc(a[-4:])}</code>" if a else "не указан"


async def _menu(target) -> None:
    c = logic.CFG
    wait = await logic.waiting()
    text = ("💲 <b>Ручная оплата USDT</b>\nБез автопроверки: каждую заявку подтверждаешь сам, люди видят «проверка до 2 часов»\n\n"
            f"🔺 TRC20: {_addr(c['tron'])}\n💎 TON: {_addr(c['ton'])}\n\n"
            f"💵 Монеты: <b>{catalog.num(c['coins_per_star'])}</b> за 1 ⭐, своя сумма от {catalog.num(c['min_coins'])}\n"
            f"📦 Пакеты: {', '.join(catalog.short_money(p) for p in c['packs'])}\n"
            f"💲 Курс: <b>1 ⭐ = {logic.usd_text(c['usd_per_star'])} $</b> "
            f"(100 тыс. монет = {logic.usd_text(logic.usd_for(100_000))} $)\n"
            f"💎 Своя машина: <b>{logic.usd_text(c['own_car_usd'])} USDT</b> · 🏠 свой дом: <b>{logic.usd_text(c['own_house_usd'])} USDT</b>\n\n"
            f"⏳ Ждут проверки: <b>{len(wait)}</b> · ✅ оплачено всего: {await logic.paid_count()}"
            + ("" if logic.manual_on() else "\n\n<i>Пока нет ни одного адреса, ручная оплата выключена</i>"))
    rows = [[("🔺 TRC20 адрес", "pya:e:tron"), ("💎 TON адрес", "pya:e:ton")],
            [("💲 Курс", "pya:e:usd_per_star"), ("💵 Монет за ⭐", "pya:e:coins_per_star")],
            [("📦 Пакеты", "pya:e:packs"), ("✏️ Минимум", "pya:e:min_coins")],
            [("💎 Цена машины", "pya:e:own_car_usd"), ("🏠 Цена дома", "pya:e:own_house_usd")],
            [(f"⏳ Заявки · {len(wait)}", "pya:list", "primary" if wait else None)],
            [("⬅️ Деньги", "sec:money"), BACK_MENU]]
    await show(target, text, kb(rows))


@router.callback_query(F.data == "pya:menu")
async def cb_menu(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await _menu(cb)


@router.callback_query(F.data == "pya:list")
async def cb_list(cb: CallbackQuery) -> None:
    from bot.pay.handlers import _owner_card
    wait = await logic.waiting()
    if not wait:
        return await cb.answer("Заявок нет", show_alert=True)
    await cb.answer()
    for req in wait[:10]:
        text, rows = await _owner_card(req)
        await cb.message.answer(text, parse_mode="HTML", reply_markup=kb(rows))


@router.callback_query(F.data.startswith("pya:e:"))
async def cb_edit(cb: CallbackQuery, state: FSMContext) -> None:
    key = cb.data[6:]
    if key not in ASK:
        return await cb.answer()
    await state.set_state(PayEdit.value)
    await state.update_data(key=key)
    await show(cb, ASK[key], kb([[("Отмена", "pya:menu")]]))


@router.message(PayEdit.value, F.text)
async def on_value(message: Message, state: FSMContext) -> None:
    from bot.economy.bets import parse_amount
    key = (await state.get_data())["key"]
    t = message.text.strip()
    if key in ("tron", "ton"):
        value = "" if t == "-" else t
        if value and (len(value) < 30 or " " in value or (key == "tron" and not value.startswith("T"))):
            return await message.answer("Похоже, это не адрес кошелька. Пришли адрес целиком")
    elif key in ("usd_per_star", "own_car_usd", "own_house_usd"):
        try:
            value = float(t.replace(",", ".").replace("$", ""))
        except ValueError:
            value = 0
        if value <= 0 or value > 10_000:
            return await message.answer("Нужно число больше нуля, например 0,02 или 10")
    elif key == "packs":
        value = sorted({parse_amount(x) or 0 for x in t.replace(",", " ").split()} - {0})
        if not value or len(value) > 8 or value[0] < 1000:
            return await message.answer("Пришли от 1 до 8 сумм через пробел, например: 100к 250к 500к 1кк")
    else:
        value = parse_amount(t)
        if not value or value < 1:
            return await message.answer("Нужно число, например 2000 или 100к")
    await state.clear()
    await logic.save_cfg(**{key: value})
    await _menu(message)
