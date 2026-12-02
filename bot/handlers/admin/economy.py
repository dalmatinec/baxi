"""Админка → Экономика: цифры по деньгам и Жизни, выдача монет людям (сразу многим) и тесты на себе.

Тесты нужны, чтобы проверить всё руками: накрутить себе 💵, сбросить бонус, обнулить деньги."""


from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from bot import db
from bot.economy import catalog, store
from bot.handlers.admin.common import BACK_MENU, back_for, kb, show
from bot.textutil import esc

router = Router(name="admin-economy")


class GiveCoins(StatesGroup):
    who = State()
    amount = State()


async def _menu(target, user_id: int) -> None:
    t = await store.totals()
    w = await store.wallet(user_id)
    lt = await store.life_totals()
    await show(target, "💰 <b>Экономика</b>\n\n"
                       f"👥 Людей с кошельком: <b>{t['people']}</b>\n"
                       f"💵 Денег у всех: <b>{catalog.money(t['coins'])}</b>\n"
                       f"💍 Браков: <b>{lt['married']}</b> · 👶 детей: <b>{lt['kids']}</b> · "
                       f"🏠 домов: <b>{lt['houses']}</b> · 🐾 животных: <b>{lt['animals']}</b>\n\n"
                       f"🧪 <b>Ты:</b> {catalog.money(w['coins'])}, {w['level']} ур.\n\n"
                       "Цены и награды: bot/economy/catalog.py (в админку переедут отдельным шагом)",
               kb([[("🎁 Выдать монеты людям", "eca:give", "success")],
                   [("+1 000 мне", "eca:me:1000"), ("+10 000 мне", "eca:me:10000"), ("+100 000 мне", "eca:me:100000")],
                   [("🔄 Сбросить мой бонус", "eca:bonus"), ("0️⃣ Обнулить мои деньги", "eca:zero")],
                   [("👤 Открыть мой профиль", "pf:home", "primary"), (f"⏳ Итог ставки: {await _bet_label()}", "eca:bd")],
                   [back_for(user_id, "eca", ("⬅️ Деньги", "sec:money")), BACK_MENU]]))


async def _bet_label() -> str:
    from bot import db
    mode = await db.kv_get("bet_delay", "2-3") or "2-3"
    return "сразу" if mode == "0-0" else f"+{mode} сек"


@router.callback_query((F.data == "eca:bd") | F.data.startswith("eca:bd:"))
async def cb_bet_delay(cb: CallbackQuery) -> None:
    """⏳ Через сколько после анимации кубика или слотов бот пишет итог ставки."""
    from bot import db
    from bot.handlers.economy.bets import EXTRA_STEPS
    if cb.data.startswith("eca:bd:") and cb.data[7:] in EXTRA_STEPS:
        await db.kv_set("bet_delay", cb.data[7:])
    await cb.answer()
    mode = await db.kv_get("bet_delay", "2-3") or "2-3"
    opts = [(("✅ " if mode == m else "⏳ ") + ("Сразу" if m == "0-0" else f"+{m} сек"), f"eca:bd:{m}")
            for m in EXTRA_STEPS]
    await show(cb, "⏳ <b>Итог ставки</b>\n\n"
                   "Telegram знает, что выпало, сразу, а у людей анимация кубика или слотов доигрывает позже. "
                   "Чтобы итог не появлялся раньше анимации, бот ждёт, пока она крутится, и ещё столько секунд, "
                   "случайно от и до.\n\n"
                   f"Сейчас: <b>{await _bet_label()}</b>",
               kb([opts[:2], opts[2:], [("⬅️ Экономика", "eca:menu"), BACK_MENU]]))


@router.callback_query(F.data == "eca:menu")
async def cb_menu(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await cb.answer()
    await _menu(cb, cb.from_user.id)


@router.callback_query(F.data.startswith("eca:me:"))
async def cb_me(cb: CallbackQuery) -> None:
    balance = await store.add_coins(cb.from_user.id, int(cb.data[7:]), cb.from_user.full_name)
    await cb.answer(f"Готово, у тебя {catalog.money(balance)}")
    await _menu(cb, cb.from_user.id)


@router.callback_query(F.data.in_({"eca:bonus", "eca:zero"}))
async def cb_tests(cb: CallbackQuery) -> None:
    uid, action = cb.from_user.id, cb.data[4:]
    await store.wallet(uid, cb.from_user.full_name)
    if action == "bonus":
        await store.update_wallet(uid, bonus_day="")
        note = "Бонус можно забрать снова (серия сохранилась)"
    else:
        await store.update_wallet(uid, coins=0)
        note = "Деньги обнулены"
    await cb.answer(note, show_alert=True)
    await _menu(cb, uid)


@router.callback_query(F.data == "eca:give")
async def cb_give(cb: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(GiveCoins.who)
    await cb.answer()
    await show(cb, "🎁 <b>Выдать монеты</b>\n\nПришли, кому: <b>@username</b> или <b>ID</b>. Можно сразу многим через "
                   "запятую, пробел или с новой строки, например:\n<code>@kilka, @colos, 123456789</code>\n\n"
                   "Человек должен хоть раз писать в чате с ботом или в личку.",
               kb([[("Отмена", "eca:menu")]]))


@router.message(GiveCoins.who, F.text)
async def on_who(message: Message, state: FSMContext) -> None:
    found, missing = [], []
    for raw in message.text.replace(",", " ").replace(";", " ").split():
        person = await db.find_person(raw)
        (found.append(person) if person else missing.append(raw))
    if not found:
        return await message.answer("Никого не нашёл. Проверь @username или ID и пришли ещё раз.")
    await state.update_data(ids=[(p["user_id"], p["name"]) for p in found])
    await state.set_state(GiveCoins.amount)
    names = ", ".join(esc(p["name"] or str(p["user_id"])) for p in found)
    miss = f"\n⚠️ Не нашёл: {esc(', '.join(missing))}" if missing else ""
    await message.answer(f"Кому: {names}{miss}\n\nСколько монет каждому? Пришли число. "
                         "Минус, чтобы забрать, например <code>-500</code>.", parse_mode="HTML",
                         reply_markup=kb([[("Отмена", "eca:menu")]]))


@router.message(GiveCoins.amount, F.text)
async def on_amount(message: Message, state: FSMContext) -> None:
    raw = message.text.strip().replace(" ", "")
    if not raw.lstrip("-").isdigit() or not int(raw):
        return await message.answer("Пришли число, например 1000 или -500")
    amount = int(raw)
    ids = (await state.get_data())["ids"]
    await state.clear()
    lines = []
    for uid, name in ids:
        balance = await store.add_coins(uid, amount, name)
        lines.append(f"• {esc(name or str(uid))}: {'+' if amount > 0 else ''}{amount}, теперь {catalog.money(balance)}")
    await message.answer("✅ Готово\n\n" + "\n".join(lines), parse_mode="HTML",
                         reply_markup=kb([[("💰 Экономика", "eca:menu")]]))
