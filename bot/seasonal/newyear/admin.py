"""🎄 Админка нового года: /admin → Реклама → Автопосты → 🎄 Новый год. Ёлка: лимит в день, бонус, час автозажжения,
цены, спонсорские игрушки (картинка → игрушка-медальон, до 5 на спонсора), предпросмотр."""

import asyncio
import json
import time

from aiogram import Bot, F, Router
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import BufferedInputFile, CallbackQuery, Message

from bot import db
from bot.handlers.admin.common import BACK_MENU, kb, show
from bot.seasonal.newyear import art, bag, promo, snowman, tree
from bot.textutil import esc

router = Router(name="admin-newyear")
BACK = ("⬅️ Новый год", "ny:menu")


class NyEdit(StatesGroup):
    name = State()
    pic = State()
    coins = State()
    promo = State()
    title = State()
    text = State()
    sponsor = State()
    channel = State()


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
        [("🎁 Мешки", "ny:bag"), ("🎟 Промокоды", "ny:pr")],
        [("⛄ Снеговик", "ny:sn")],
        [("⬅️ Автопосты", "ad:list"), BACK_MENU],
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
        if not img:
            return await bot.send_message(cb.from_user.id, "Не смог нарисовать ёлку: на сервере нет Pillow или numpy. "
                                                           "Запусти обновление: bash deploy/update.sh")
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


# ---------- 🎁 мешки Деда Мороза ----------

async def _bags(target) -> None:
    cfg = await bag.settings()
    lo, hi = cfg["coins"]
    await bag.ensure()
    last = await db.fetch_all("SELECT * FROM ny_bags ORDER BY id DESC LIMIT 5")
    lines = [f"• {esc(bag.prize_text(json.loads(b['prize'])))}: "
             + (f"забрал {esc(b['winner_name'])} за {round(b['won_at'] - b['created'], 1)} сек" if b["winner_id"]
                else "ещё лежит") for b in last]
    text = ("🎁 <b>Мешки Деда Мороза</b>\n\nВ чат падает мешок с кнопкой, она открывает страницу на сайте. Кто первый, "
            "тот забрал, остальным Опоздал.\n\n"
            f"Авто-мешки с монетами: <b>{'вкл' if cfg['auto'] else 'выкл'}</b>, {cfg['per_day']} в день с 10 до 23, "
            f"{lo}-{hi} 💵, во все чаты с монетами\n\n"
            "Розыгрыш спонсора: свой приз, спонсор со ссылкой и условие (подписка на канал или ранг).\n\n"
            + ("<b>Последние:</b>\n" + "\n".join(lines) if lines else ""))
    await show(target, text, kb([
        [("✅ Авто" if cfg["auto"] else "⛔ Авто", "ny:ba"), (f"🔁 В день: {cfg['per_day']}", "ny:bd")],
        [(f"💵 {lo}-{hi}", "ny:bc"), ("🎁 Кинуть сейчас", "ny:bn")],
        [("➕ Розыгрыш спонсора", "ny:g", "success")],
        [BACK, BACK_MENU],
    ]))


@router.callback_query(F.data == "ny:bag")
async def cb_bag(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await cb.answer()
    await _bags(cb)


@router.callback_query(F.data.in_({"ny:ba", "ny:bd", "ny:bc"}))
async def cb_bag_cycle(cb: CallbackQuery) -> None:
    cfg = await bag.settings()
    if cb.data == "ny:ba":
        await bag.save(auto=0 if cfg["auto"] else 1)
    elif cb.data == "ny:bd":
        await bag.save(per_day=_next(bag.PER_DAY, cfg["per_day"]))
    else:
        await bag.save(coins=_next(bag.COINS, cfg["coins"]))
    await cb.answer("Новое расписание с завтрашнего дня" if cb.data == "ny:bd" else None)
    await _bags(cb)


@router.callback_query(F.data == "ny:bn")
async def cb_bag_now(cb: CallbackQuery, bot: Bot) -> None:
    import random
    cfg = await bag.settings()
    lo, hi = cfg["coins"]
    chats = await bag.chats()
    await cb.answer(f"Кидаю в {len(chats)} чатов")
    n = 0
    for c in chats:
        n += await bag.drop(bot, c["chat_id"], {"kind": "coins", "coins": random.randint(lo, hi) // 50 * 50})
        await asyncio.sleep(1)
    await bot.send_message(cb.from_user.id, f"🎁 Мешки упали в {n} чатов.")


# ---------- ➕ розыгрыш спонсора: приз → спонсор → условие → куда ----------

async def _g_show(target, state: FSMContext) -> None:
    d = await state.get_data()
    g = d.get("g", {})
    prize = g.get("prize")
    cond = f"подписка на {g['channel']}" if g.get("channel") else f"ранг от {g['level']}" if g.get("level") else "нет"
    text = ("➕ <b>Розыгрыш спонсора</b>\n\n"
            f"🎁 Приз: <b>{esc(bag.prize_text(prize)) if prize else 'не задан'}</b>"
            + (f"\nПобедитель получит: {esc(prize['text'])}" if prize and prize.get("text") else "")
            + ("\nПобедителю: спонсор свяжется, тебе придёт его контакт" if prize and prize["kind"] == "contact" else "")
            + f"\n🤝 Спонсор: {esc(g.get('sponsor') or 'нет')}" + (f" ({esc(g['link'])})" if g.get("link") else "")
            + f"\n🔒 Условие: {esc(cond)}\n\n"
            "Один розыгрыш: один победитель, даже если мешок упал во все чаты.")
    rows = [[("💵 Монеты", "ny:gp:coins"), ("🎟 Код/текст", "ny:gp:text")],
            [("📞 Со связью", "ny:gp:contact"), ("🤝 Спонсор", "ny:gs")],
            [("📢 Подписка", "ny:gch"), (f"🔒 Ранг: {g.get('level') or 'нет'}", "ny:gl")]]
    if prize:
        rows.append([("🎁 Во все чаты", "ny:gw:all", "success"), ("🎯 В один чат", "ny:gw:one")])
    rows.append([("⬅️ Мешки", "ny:bag")])
    await show(target, text, kb(rows))


async def _g_set(state: FSMContext, **changes) -> None:
    d = await state.get_data()
    await state.update_data(g={**d.get("g", {}), **changes})


@router.callback_query(F.data == "ny:g")
async def cb_g(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await state.update_data(g={})
    await cb.answer()
    await _g_show(cb, state)


@router.callback_query(F.data.startswith("ny:gp:"))
async def cb_g_prize(cb: CallbackQuery, state: FSMContext) -> None:
    kind = cb.data.split(":")[2]
    await _g_set(state, kind=kind)
    await cb.answer()
    if kind == "coins":
        await state.set_state(NyEdit.coins)
        return await show(cb, "💵 Сколько монет в мешке? Пришли число, например 5000", kb([[("Отмена", "ny:gb")]]))
    await state.set_state(NyEdit.title)
    await show(cb, "🎁 Как назвать приз? Это увидят в чате, например: Скидка 20% в X-Men",
               kb([[("Отмена", "ny:gb")]]))


@router.callback_query(F.data == "ny:gb")
async def cb_g_back(cb: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(None)
    await cb.answer()
    await _g_show(cb, state)


@router.message(StateFilter(NyEdit.coins), F.text)
async def on_g_coins(message: Message, state: FSMContext) -> None:
    if not message.text.strip().isdigit() or not 1 <= int(message.text) <= 1_000_000:
        return await message.answer("Пришли число от 1 до 1 000 000")
    await _g_set(state, prize={"kind": "coins", "coins": int(message.text)})
    await state.set_state(None)
    await _g_show(message, state)


@router.message(StateFilter(NyEdit.title), F.text)
async def on_g_title(message: Message, state: FSMContext) -> None:
    kind = (await state.get_data()).get("g", {}).get("kind", "text")
    title = message.text.strip()[:60]
    if kind == "contact":
        await _g_set(state, prize={"kind": "contact", "title": title})
        await state.set_state(None)
        return await _g_show(message, state)
    await _g_set(state, title=title)
    await state.set_state(NyEdit.text)
    await message.answer("🎟 Что получит победитель? Пришли код или текст (покажется только ему), например: "
                         "промокод XMEN20 на сайте xmen.kz", reply_markup=kb([[("Отмена", "ny:gb")]]))


@router.message(StateFilter(NyEdit.text), F.text)
async def on_g_text(message: Message, state: FSMContext) -> None:
    g = (await state.get_data()).get("g", {})
    await _g_set(state, prize={"kind": "text", "title": g.get("title", "Приз"), "text": message.text.strip()[:500]})
    await state.set_state(None)
    await _g_show(message, state)


@router.callback_query(F.data == "ny:gs")
async def cb_g_sponsor(cb: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(NyEdit.sponsor)
    await cb.answer()
    await show(cb, "🤝 Пришли имя спонсора и ссылку через пробел, например:\nX-Men https://t.me/xmen_shop\n\n"
                   "Ссылку можно не писать. Минус уберёт спонсора.", kb([[("Отмена", "ny:gb")]]))


@router.message(StateFilter(NyEdit.sponsor), F.text)
async def on_g_sponsor(message: Message, state: FSMContext) -> None:
    raw = message.text.strip()
    if raw == "-":
        await _g_set(state, sponsor="", link="")
    else:
        parts = raw.rsplit(" ", 1)
        url = parts[1] if len(parts) == 2 and parts[1].startswith(("https://", "http://", "t.me/")) else ""
        name = parts[0] if url else raw
        await _g_set(state, sponsor=name[:40], link=("https://" + url) if url.startswith("t.me/") else url)
    await state.set_state(None)
    await _g_show(message, state)


@router.callback_query(F.data == "ny:gch")
async def cb_g_channel(cb: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(NyEdit.channel)
    await cb.answer()
    await show(cb, "📢 Пришли @канал, на который нужно подписаться. Бакси должен быть админом этого канала, "
                   "иначе проверить подписку нельзя. Минус уберёт условие.", kb([[("Отмена", "ny:gb")]]))


@router.message(StateFilter(NyEdit.channel), F.text)
async def on_g_channel(message: Message, state: FSMContext, bot: Bot) -> None:
    raw = message.text.strip()
    if raw == "-":
        await _g_set(state, channel="")
    else:
        ch = "@" + raw.split("/")[-1].lstrip("@")
        try:
            await bot.get_chat_member(ch, (await bot.me()).id)
        except Exception:
            return await message.answer(f"Не вижу {esc(ch)}. Добавь Бакси админом в канал и пришли ещё раз, "
                                        "или минус, чтобы без условия.")
        await _g_set(state, channel=ch)
    await state.set_state(None)
    await _g_show(message, state)


@router.callback_query(F.data == "ny:gl")
async def cb_g_level(cb: CallbackQuery, state: FSMContext) -> None:
    g = (await state.get_data()).get("g", {})
    await _g_set(state, level=_next((0, 3, 5, 8), g.get("level", 0)))
    await cb.answer()
    await _g_show(cb, state)


@router.callback_query(F.data.startswith("ny:gw:") | F.data.startswith("ny:gc:"))
async def cb_g_where(cb: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    g = (await state.get_data()).get("g", {})
    if not g.get("prize"):
        return await cb.answer("Сначала задай приз", show_alert=True)
    chats = await bag.chats()
    if cb.data == "ny:gw:one":
        btns = [(short_title(c), f"ny:gc:{c['chat_id']}") for c in chats[:40]]
        await cb.answer()
        return await show(cb, "🎯 В какой чат кинуть?", kb([btns[i:i + 2] for i in range(0, len(btns), 2)]
                                                           + [[("⬅️ Назад", "ny:gb")]]))
    targets = chats if cb.data == "ny:gw:all" else [c for c in chats if c["chat_id"] == int(cb.data.split(":")[2])]
    await cb.answer(f"Кидаю в {len(targets)}")
    n = await bag.drop(bot, [c["chat_id"] for c in targets], g["prize"], g.get("sponsor", ""), g.get("link", ""),
                       g.get("channel", ""), int(g.get("level") or 0))
    await state.clear()
    await show(cb, f"🎁 Розыгрыш запущен: один мешок упал в {n} чатов, победитель будет один. "
                   "Кто забрал, видно в 🎁 Мешки.",
               kb([[("⬅️ Мешки", "ny:bag"), BACK_MENU]]))


def short_title(c) -> str:
    t = c["title"] or str(c["chat_id"])
    return t if len(t) <= 18 else t[:17] + "…"


# ---------- 🎟 промокоды ----------

async def _promos(target) -> None:
    rows = await promo.codes()
    lines = [f"• <code>{esc(r['code'])}</code>: {r['days']} дн., применён {r['used']} из {r['max_uses']}" for r in rows]
    text = ("🎟 <b>Промокоды</b>\n\nАдмин чата пишет в чате: промокод КОД. Чат получает полного Бакси на N дней "
            "(если аренда уже идёт, она продлится). Один код на один чат.\n\n" + ("\n".join(lines) or "Кодов пока нет"))
    rows_kb = [[(f"🗑 {r['code']}", f"ny:prd:{r['code']}")] for r in rows[:10]]
    await show(target, text, kb(rows_kb + [[("➕ Новый код", "ny:pra", "success"), BACK]]))


@router.callback_query(F.data == "ny:pr")
async def cb_promo(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await cb.answer()
    await _promos(cb)


@router.callback_query(F.data.startswith("ny:prd:"))
async def cb_promo_del(cb: CallbackQuery) -> None:
    await promo.delete(cb.data.split(":", 2)[2])
    await cb.answer("Удалил")
    await _promos(cb)


@router.callback_query(F.data == "ny:pra")
async def cb_promo_add(cb: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(NyEdit.promo)
    await cb.answer()
    await show(cb, "➕ Пришли через пробел: код, на сколько дней, сколько чатов могут применить. Например:\n"
                   "<code>БАКСИ2027 30 100</code>", kb([[("Отмена", "ny:pr")]]))


@router.message(StateFilter(NyEdit.promo), F.text)
async def on_promo_add(message: Message, state: FSMContext) -> None:
    parts = message.text.split()
    if len(parts) != 3 or not parts[1].isdigit() or not parts[2].isdigit() or not 3 <= len(parts[0]) <= 30:
        return await message.answer("Нужно три части: код дни сколько, например БАКСИ2027 30 100")
    await promo.create(parts[0], int(parts[1]), int(parts[2]))
    await state.clear()
    await message.answer(f"✅ Промокод <code>{esc(promo.norm(parts[0]))}</code> создан: {parts[1]} дн., до {parts[2]} чатов.",
                         parse_mode="HTML", reply_markup=kb([[("⬅️ Промокоды", "ny:pr")]]))


# ---------- ⛄ снеговик ----------

async def _snow(target) -> None:
    cfg = await snowman.settings()
    hours = ", ".join(f"{h:02d}:00" for h in cfg["hours"]) or "только вручную"
    goal = "сама по чату +30%" if not cfg["goal"] else f"{cfg['goal']} сообщений"
    live = len(snowman._live)
    text = ("⛄ <b>Снеговик на время</b>\n\nБот объявляет: лепим снеговика, нужно N сообщений за время. Шкала растёт "
            "от сообщений и обновляется раз в 5 минут. Успели: награда всем, кто написал от 5 сообщений, "
            "тройке самых активных бонус.\n\n"
            f"Статус: <b>{'вкл' if cfg['on'] else 'выкл'}</b>\nКогда: {hours}"
            f" и ещё {cfg.get('random', 0)} раз в день в случайное время с 12 до 22\nВремя: {cfg['minutes']} мин\n"
            f"Цель: {goal}\nНаграда: {cfg['reward']} 💵, тройке ещё {cfg['top']} 💵\nИдёт сейчас: {live} чатов")
    await show(target, text, kb([
        [("✅ Вкл" if cfg["on"] else "⛔ Выкл", "ny:sn:on"), (f"🕙 {hours if len(hours) < 12 else 'Когда'}", "ny:sn:h")],
        [(f"⏱ {cfg['minutes']} мин", "ny:sn:m"), (f"🎯 Цель: {cfg['goal'] or 'авто'}", "ny:sn:g")],
        [(f"💵 Всем: {cfg['reward']}", "ny:sn:r"), (f"🏅 Тройке: {cfg['top']}", "ny:sn:t")],
        [(f"🎲 Случайно: {cfg.get('random', 0)}", "ny:sn:x")],
        [("▶️ Запустить сейчас", "ny:sn:go", "success")],
        [BACK, BACK_MENU],
    ]))


@router.callback_query(F.data == "ny:sn")
async def cb_snow(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await cb.answer()
    await _snow(cb)


@router.callback_query(F.data.startswith("ny:sn:"))
async def cb_snow_set(cb: CallbackQuery, bot: Bot) -> None:
    cfg = await snowman.settings()
    key = cb.data.split(":")[2]
    if key == "go":
        n = 0
        await cb.answer("Запускаю")
        for c in await bag.chats():
            n += bool(await snowman.start(bot, c["chat_id"]))
            await asyncio.sleep(1)
        await bot.send_message(cb.from_user.id, f"⛄ Снеговик начался в {n} чатах.")
        return await _snow(cb)
    change = {"on": {"on": 0 if cfg["on"] else 1}, "h": {"hours": _next(snowman.HOURS, cfg["hours"])},
              "m": {"minutes": _next(snowman.MINUTES, cfg["minutes"])}, "g": {"goal": _next(snowman.GOALS, cfg["goal"])},
              "r": {"reward": _next(snowman.REWARDS, cfg["reward"])}, "t": {"top": _next(snowman.TOPS, cfg["top"])},
              "x": {"random": _next(snowman.RANDOMS, cfg.get("random", 0))}}
    await snowman.save(**change[key])
    await cb.answer()
    await _snow(cb)
