"""Супер-админка → Деньги → 🧾 Платежи: последние платежи звёздами и возврат. Товары: handlers/admin/products.py."""

from datetime import datetime

from aiogram import Bot, F, Router
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery

from bot import config, db
from bot.handlers.admin.common import BACK_MENU, kb, show
from bot.services import stars
from bot.textutil import esc, short

router = Router(name="admin-shop")


class StarPrice(StatesGroup):
    value = State()


@router.callback_query(F.data == "sh:pay")
async def cb_payments(cb: CallbackQuery) -> None:
    rows = []
    for p in await db.star_payments(20):
        when = datetime.fromtimestamp(p["ts"], config.TZ).strftime("%d.%m %H:%M")
        mark = "↩️ " if p["refunded"] else ""
        rows.append([(f"{mark}{when} {short(p['name'], 14)} · {p['stars']}⭐ · {p['item']}", f"sh:o:{p['id']}")])
    await show(cb, "🧾 <b>Последние платежи звёздами</b>" if rows else "Платежей пока нет.",
               kb(rows + [[("⬅️ Деньги", "sec:money"), BACK_MENU]]))


@router.callback_query(F.data.startswith("sh:o:"))
async def cb_payment(cb: CallbackQuery) -> None:
    p = await db.get_star_payment(int(cb.data[5:]))
    if not p:
        return await cb.answer()
    await show(cb, f"⭐ <b>{p['stars']} звёзд</b> за {esc(p['item'])}\nОт: {esc(p['name'])} (<code>{p['user_id']}</code>)\n"
                   f"Статус: {'возвращено' if p['refunded'] else 'получено'}",
               kb([[("↩️ Вернуть звёзды", f"sh:r:{p['id']}", "danger")] if not p["refunded"] else [],
                   [("⬅️ Платежи", "sh:pay")]]))


@router.callback_query(F.data.startswith("sh:r:"))
async def cb_refund(cb: CallbackQuery, bot: Bot) -> None:
    p = await db.get_star_payment(int(cb.data[5:]))
    if not p or p["refunded"]:
        return await cb.answer()
    try:
        await bot.refund_star_payment(p["user_id"], p["charge_id"])
    except Exception as exc:
        return await cb.answer(f"Не вышло: {str(exc)[:150]}", show_alert=True)
    await db.mark_refunded(p["id"])
    if p["item"] == "shield":
        await db.set_perks(p["user_id"], shield_until=0)
    elif p["item"] == "vip":
        await db.set_perks(p["user_id"], vip_until=0)
        await stars.refresh_looks()
    elif p["item"] == "title":
        await db.set_perks(p["user_id"], title="", title_until=0)
    await cb.answer("↩️ Звёзды возвращены")
    await cb_payments(cb)
