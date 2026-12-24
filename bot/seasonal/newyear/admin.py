"""🎄 Админка нового года: /admin → Настройки → 🎄 Новый год. Ёлка: лимит в день, бонус, час автозажжения,
цены, спонсорские игрушки (картинка → игрушка-медальон, до 5 на спонсора), предпросмотр."""

import asyncio
import time

from aiogram import Bot, F, Router
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import BufferedInputFile, CallbackQuery, Message

from bot import db
from bot.handlers.admin.common import BACK_MENU, kb, show
from bot.seasonal.newyear import art, tree
from bot.textutil import esc

router = Router(name="admin-newyear")
BACK = ("⬅️ Новый год", "ny:menu")


class NyEdit(StatesGroup):
    name = State()
    pic = State()


def _next(steps, cur):
    steps = list(steps)
    return steps[(steps.index(cur) + 1) % len(steps)] if cur in steps else steps[0]


def _until(day: str) -> str:
    y, m, d = day.split("-")
    return f"{d}.{m}"


UNTILS = ("2027-01-07", "2027-01-10", "2027-01-15", "2027-01-31")


async def _menu(target) -> None:
    cfg = await tree.settings()
    sp = await tree.sponsors()
    by: dict[str, int] = {}
    for s in sp:
        by[s["name"]] = by.get(s["name"], 0) + 1
    hour = "выкл" if cfg["hour"] < 0 else f"{cfg['hour']:02d}:00"
    prices = " · ".join(f"{tree.TOYS[k][0]} {tree.price(k, cfg)}" for k in tree.ORDER)
    text = ("🎄 <b>Новый год</b>\n\n"
            f"Статус: <b>{'включён' if cfg['on'] else 'выключен'}</b>, до {_until(cfg['until'])}\n\n"
            "<b>Ёлка чата</b> (в чате: ёлка или /tree)\n"
            f"Игрушек на человека в день: {cfg['limit']}\n"
            f"Бонус украшателю при зажжении: {cfg['bonus']} 💵\n"
            f"Сама зажигается в: {hour}, если полная\n"
            f"Цены ×{cfg['mult']:g}: {prices}\n"
            f"Спонсоры: {', '.join(f'{esc(k)} {v}' for k, v in by.items()) or 'нет'}")
    await show(target, text, kb([
        [("✅ Вкл" if cfg["on"] else "⛔ Выкл", "ny:on"), (f"📅 До {_until(cfg['until'])}", "ny:until")],
        [(f"🎯 Лимит: {cfg['limit']}", "ny:limit"), (f"🎁 Бонус: {cfg['bonus']}", "ny:bonus")],
        [(f"🕚 Зажечь: {hour}", "ny:hour"), (f"💵 Цены ×{cfg['mult']:g}", "ny:mult")],
        [("🤝 Спонсоры", "ny:sp"), ("👁 Предпросмотр", "ny:view")],
        [("⬅️ Настройки", "cfg:menu"), BACK_MENU],
    ]))


@router.callback_query(F.data == "ny:menu")
async def cb_menu(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await cb.answer()
    await _menu(cb)


@router.callback_query(F.data.in_({"ny:on", "ny:until", "ny:limit", "ny:bonus", "ny:hour", "ny:mult"}))
async def cb_cycle(cb: CallbackQuery) -> None:
    cfg = await tree.settings()
    key = cb.data.split(":")[1]
    if key == "on":
        await tree.save(on=0 if cfg["on"] else 1)
    elif key == "until":
        await tree.save(until=_next(UNTILS, cfg["until"]))
    elif key == "limit":
        await tree.save(limit=_next(tree.LIMITS, cfg["limit"]))
    elif key == "bonus":
        await tree.save(bonus=_next(tree.BONUSES, cfg["bonus"]))
    elif key == "hour":
        await tree.save(hour=_next(tree.HOURS, cfg["hour"]))
    else:
        await tree.save(mult=_next(tree.MULTS, cfg["mult"]))
    await cb.answer()
    await _menu(cb)


@router.callback_query(F.data == "ny:view")
async def cb_view(cb: CallbackQuery, bot: Bot) -> None:
    """Пример ёлки со всеми спонсорами: половина игрушек и полная зажжённая."""
    await cb.answer("Рисую...")
    sp = await tree.sponsors()
    spots = tree.sponsor_slots(len(sp))
    items = [{"slot": s, "kind": "sponsor", "file": str(art.sponsor_path(r["file"])), "name": r["name"],
              "user_id": 0} for r, s in zip(sp, spots, strict=False)]
    kinds = ["ball", "flake", "ball", "candy", "bow", "ball", "bell"]
    rest = [i for i in range(art.FIRST_TOY, art.SLOTS) if i not in spots]
    half = items + [{"slot": s, "kind": kinds[i % len(kinds)], "color": i, "user_id": 1} for i, s in enumerate(rest[:20])]
    full = items + [{"slot": s, "kind": kinds[i % len(kinds)], "color": i, "user_id": 1} for i, s in enumerate(rest)]
    full += [{"slot": i, "kind": "garland", "user_id": 1} for i in range(1, art.GARLANDS + 1)]
    full += [{"slot": art.STAR, "kind": "star", "user_id": 1}]
    for items_, lit, cap in ((half, False, "Ёлка в процессе"), (full, True, "Полная, зажжена")):
        img = await asyncio.to_thread(art.render, items_, lit)
        await bot.send_photo(cb.from_user.id, BufferedInputFile(img, "tree.jpg"), caption=cap)


# ---------- спонсоры ----------

async def _sponsors(target) -> None:
    sp = await tree.sponsors()
    rows = [[(f"🗑 {r['name']} #{r['id']}", f"ny:spd:{r['id']}")] for r in sp]
    text = ("🤝 <b>Спонсоры ёлки</b>\n\nИгрушки спонсоров висят на ёлках во всех чатах, на видных местах, а имена "
            "спонсоров видны под ёлкой. До 5 игрушек на спонсора, всего до 20.\n\n"
            "Картинка подойдёт любая: аватарка чата, логотип магазина. Лучше квадратная, от 256 px. Бот сам "
            "сделает из неё блестящую игрушку с золотым ободком. Логотип на прозрачном фоне (PNG файлом) "
            "ляжет на белый шар.\n\nНажми на игрушку, чтобы убрать её.")
    await show(target, text, kb(rows + [[("➕ Добавить", "ny:spa", "success"), BACK]]))


@router.callback_query(F.data == "ny:sp")
async def cb_sp(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await cb.answer()
    await _sponsors(cb)


@router.callback_query(F.data.startswith("ny:spd:"))
async def cb_sp_del(cb: CallbackQuery) -> None:
    sid = int(cb.data.split(":")[2])
    rows = await db.fetch_all("SELECT file FROM ny_sponsors WHERE id = ?", (sid,))
    await db.conn().execute("DELETE FROM ny_sponsors WHERE id = ?", (sid,))
    await db.conn().commit()
    if rows:
        art.sponsor_path(rows[0]["file"]).unlink(missing_ok=True)
    await cb.answer("Убрал")
    await _sponsors(cb)


@router.callback_query(F.data == "ny:spa")
async def cb_sp_add(cb: CallbackQuery, state: FSMContext) -> None:
    if len(await tree.sponsors()) >= tree.SPONSOR_TOTAL:
        return await cb.answer(f"Уже {tree.SPONSOR_TOTAL} спонсорских игрушек, это максимум", show_alert=True)
    await state.set_state(NyEdit.name)
    await cb.answer()
    await show(cb, "➕ Как зовут спонсора? Это имя будет видно под ёлкой, например: Круиз", kb([[("Отмена", "ny:sp")]]))


@router.message(StateFilter(NyEdit.name), F.text)
async def on_sp_name(message: Message, state: FSMContext) -> None:
    name = message.text.strip()[:30]
    have = sum(1 for r in await tree.sponsors() if r["name"].lower() == name.lower())
    if have >= tree.SPONSOR_MAX:
        return await message.answer(f"У {esc(name)} уже {tree.SPONSOR_MAX} игрушек, это максимум.",
                                    reply_markup=kb([[("⬅️ Спонсоры", "ny:sp")]]))
    await state.update_data(name=name)
    await state.set_state(NyEdit.pic)
    await message.answer(f"Пришли картинку для игрушки {esc(name)}: фото или PNG файлом. Можно несколько по одной, "
                         f"всего до {tree.SPONSOR_MAX - have}.", reply_markup=kb([[("Готово", "ny:sp")]]))


@router.message(StateFilter(NyEdit.pic), F.photo | F.document)
async def on_sp_pic(message: Message, state: FSMContext, bot: Bot) -> None:
    name = (await state.get_data()).get("name", "Спонсор")
    have = sum(1 for r in await tree.sponsors() if r["name"].lower() == name.lower())
    if have >= tree.SPONSOR_MAX or len(await tree.sponsors()) >= tree.SPONSOR_TOTAL:
        await state.clear()
        return await message.answer("Больше нельзя, это максимум.", reply_markup=kb([[("⬅️ Спонсоры", "ny:sp")]]))
    file_id = message.photo[-1].file_id if message.photo else message.document.file_id
    if message.document and not (message.document.mime_type or "").startswith("image/"):
        return await message.answer("Это не картинка. Пришли фото или PNG файлом.")
    fname = f"{int(time.time() * 1000)}.png"
    path = art.sponsor_path(fname)
    path.parent.mkdir(parents=True, exist_ok=True)
    await bot.download(file_id, destination=path)
    try:
        from PIL import Image
        Image.open(path).convert("RGBA").save(path)
    except Exception:
        path.unlink(missing_ok=True)
        return await message.answer("Не смог открыть эту картинку, пришли другую.")
    await db.conn().execute("INSERT INTO ny_sponsors (name, file, created) VALUES (?, ?, ?)", (name, fname, time.time()))
    await db.conn().commit()
    left = tree.SPONSOR_MAX - have - 1
    await message.answer(f"✅ Игрушка {esc(name)} добавлена." + (f" Можно ещё {left}." if left else ""),
                         reply_markup=kb([[("👁 Предпросмотр", "ny:view"), ("⬅️ Спонсоры", "ny:sp")]]))
