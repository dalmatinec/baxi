"""🔨 Аукцион: игроки торгуются за загадочные лоты, в конце бот вскрывает настоящие цены.

Ход игры: у каждого стартовые фишки (не монеты бота). 8 лотов по очереди:
  🔨 открытые торги: кнопки +100, +500, +1000, таймер сбрасывается после каждой ставки, «Раз... Два... Продано!»
  🤫 закрытые торги (один лот в середине): ставка кнопкой, сумму видишь только ты
  📦 тёмная лошадка (ближе к концу): без описания, внутри что угодно
У лота скрытая цена: обычный, редкий, легендарный или 🪤 подделка (0). Свойства: ✨ двойная цена, 💀 проклятие.
Три вещи одной серии: +50% к их цене. 🔍 Оценщик (раз за игру, 500 фишек): подсказка только тебе.
Итог: фишки плюс цена вещей. Призёры получают монеты бота.
Цены и победителя считает сервер. Нейросеть только пишет описания лотов."""

import asyncio
import logging
import random
import time

from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery

from bot import ai
from bot.play.core import lobby as lb
from bot.play.core import store
from bot.textutil import esc

log = logging.getLogger(__name__)
router = Router(name="play_auction")
ROUTERS = [router]

SERIES = ["Старина", "Искусство", "Техника", "Украшения", "Казахский колорит", "Транспорт"]
INFO = {
    "key": "auction", "emoji": "🔨", "title": "Аукцион", "button": "Аукцион",
    "words": {"аукцион", "/auction"}, "min": 3, "max": 10, "time": "15 минут",
    "wait": 90, "needs_dm": False,
    "short": "Торгуемся за загадочные лоты. Среди них подделки, проклятые вещи и редкие сокровища.",
    "about": ("Каждому даю стартовые фишки. Выставляю лоты, вы торгуетесь кнопками. Настоящую цену лота "
              "не знает никто, пока я не вскрою всё в конце. Побеждает тот, у кого больше фишек и дороже вещи."),
    "rules": ["💰 У каждого стартовые фишки, это игровые деньги партии.",
              "🔨 Открытые торги: жми +100, +500 или +1000. После каждой ставки таймер заново. "
              "Тишина: Раз... Два... Продано!",
              "🤫 Закрытые торги: выбираешь сумму кнопкой, твою ставку не видит никто. Кто дал больше, забирает.",
              "📦 Тёмная лошадка: лот без описания, внутри может быть и пусто, и сокровище.",
              "🪤 Бывают подделки за 0, ✨ вещи с двойной ценой и 💀 проклятые: минус 1 500 фишек владельцу.",
              "📚 Три вещи одной серии: их цена +50%.",
              "🔍 Оценщик: раз за игру за 500 фишек шепнёт тебе, сколько примерно стоит лот.",
              "🏆 В конце вскрываю цены. Итог: фишки плюс цена вещей. Призёры получают монеты Бакси."],
    "images": [("items", "🏺 Предметы", "lot"), ("chest", "📦 Сундук", "title")],
    "series": SERIES,
}
DEFAULTS = {"on": 1, "lots": 8, "capital": 10000, "prize": [1000, 500, 250], "timer": 15}
LOTS_STEPS, CAPITAL_STEPS, TIMER_STEPS = (6, 8, 10), (5000, 10000, 20000), (10, 15, 20)
PRIZE_STEPS = ([500, 250, 100], [1000, 500, 250], [2000, 1000, 500], [5000, 2500, 1000])
START_PRICE, APPRAISE, CURSE = 500, 500, 1500
RARITY = {"common": ("Обычный", "⚪"), "rare": ("Редкий", "🔵"), "legend": ("Легендарный", "💎"),
          "fake": ("Подделка", "🪤")}
BUILTIN = {   # лоты без картинок, если в библиотеке мало
    "Старина": ["карманные часы 1890 года", "серебряная монета", "медный самовар", "граммофон", "старая сабля",
                "бронзовый подсвечник"],
    "Искусство": ["картина маслом", "фарфоровая статуэтка", "расписная ваза", "старинная гравюра", "мраморный бюст",
                  "шкатулка с инкрустацией"],
    "Техника": ["дисковый телефон", "плёночная камера", "игровая приставка 90-х", "кассетный магнитофон",
                "ламповое радио", "печатная машинка"],
    "Украшения": ["золотое кольцо", "жемчужное колье", "серьги с камнями", "брошь", "серебряный браслет", "диадема"],
    "Казахский колорит": ["домбра мастера", "ручной ковёр", "статуэтка беркута", "камча с серебром",
                          "расписная пиала", "мини-юрта"],
    "Транспорт": ["модель ретро-авто", "мотоцикл Урал", "старый велосипед", "модель яхты", "игрушечный самолёт",
                  "резная карета"],
}


async def settings() -> dict:
    s = await store.settings("auction", DEFAULTS)
    if not s.get("off_1228"):   # 28.12: владелец убрал аукцион, включить обратно можно на экране игры
        s["on"], s["off_1228"] = 0, 1
        await store.save_settings("auction", s)
    return s


def _cycle(steps, cur):
    steps = list(steps)
    return steps[(steps.index(cur) + 1) % len(steps)] if cur in steps else steps[0]


async def admin_view() -> tuple[str, list]:
    s = await settings()
    p = s["prize"]
    text = (f"⚙️ Лотов за игру: <b>{s['lots']}</b> · старт: <b>{s['capital']:,}</b> фишек · таймер: "
            f"<b>{s['timer']} сек</b>\n🏆 Призы монетами: <b>{p[0]} / {p[1]} / {p[2]}</b>").replace(",", " ")
    rows = [[(f"{'✅ Включён' if s['on'] else '❌ Выключен'}", "pg:s:auction:on"), (f"📦 Лотов: {s['lots']}",
                                                                                   "pg:s:auction:lots")],
            [(f"💰 Старт: {s['capital'] // 1000}к", "pg:s:auction:capital"), (f"⏱ Таймер: {s['timer']}с",
                                                                              "pg:s:auction:timer")],
            [(f"🏆 Призы: {p[0]}", "pg:s:auction:prize")]]
    return text, rows


async def admin_toggle(field: str) -> None:
    s = await settings()
    if field == "on":
        s["on"] = 0 if s["on"] else 1
    elif field == "lots":
        s["lots"] = _cycle(LOTS_STEPS, s["lots"])
    elif field == "capital":
        s["capital"] = _cycle(CAPITAL_STEPS, s["capital"])
    elif field == "timer":
        s["timer"] = _cycle(TIMER_STEPS, s["timer"])
    elif field == "prize":
        s["prize"] = _cycle(PRIZE_STEPS, s["prize"])
    await store.save_settings("auction", s)


def money(n: int) -> str:
    return f"{n:,}".replace(",", " ")


# ---------- подготовка лотов ----------

def _roll(rnd: random.Random) -> tuple[str, int, str]:
    rarity = rnd.choices(["common", "rare", "legend", "fake"], [55, 28, 9, 8])[0]
    value = {"common": rnd.randint(8, 25), "rare": rnd.randint(25, 60), "legend": rnd.randint(60, 150),
             "fake": 0}[rarity] * 100
    prop = "none" if rarity == "fake" else rnd.choices(["none", "double", "curse"], [80, 10, 10])[0]
    return rarity, value, prop


async def make_lots(n: int, rnd: random.Random | None = None) -> list[dict]:
    rnd = rnd or random.Random()
    pics = await store.pick("auction", "items", n, rnd)
    lots = [{"title": p["title"] or "загадочная вещь", "series": p["series"] or rnd.choice(SERIES),
             "photo": p["file_id"]} for p in pics]
    pool = [(t, s) for s, items in BUILTIN.items() for t in items]
    rnd.shuffle(pool)
    used = {x["title"].lower() for x in lots}
    for title, series in pool:
        if len(lots) >= n:
            break
        if title.lower() not in used:
            lots.append({"title": title, "series": series, "photo": None})
    rnd.shuffle(lots)
    for lot in lots:
        lot["rarity"], lot["value"], lot["prop"] = _roll(rnd)
        lot["kind"] = "open"
    if n >= 4:
        lots[n // 2 - 1]["kind"] = "sealed"
    chest = await store.pick("auction", "chest", 1, rnd)
    dark = lots[n - 2] if n >= 5 else None
    if dark is not None:
        dark.update(kind="dark", title="тёмная лошадка", series="", prop="none", photo=chest[0]["file_id"]
                    if chest else None)
        dark["value"] = rnd.choices([0, 500, 3000, 8000, 15000], [25, 25, 25, 17, 8])[0]
        dark["rarity"] = "fake" if dark["value"] == 0 else ("legend" if dark["value"] >= 8000 else
                                                           "rare" if dark["value"] >= 3000 else "common")
    await _describe(lots)
    return lots


HINT = {"common": "обычная вещь, описывай честно и скромно", "rare": "ценная вещь, есть намёк на ценность",
        "legend": "очень ценная, но не говори прямо, что это сокровище",
        "fake": "это подделка, но описывай заманчиво, как будто ценная, с одной маленькой странностью"}
FALLBACK = ["Вещь с историей, бывший хозяин клялся, что она приносит удачу.",
            "Попала на аукцион из старой квартиры. Состояние хорошее, но кто знает.",
            "Продавец очень торопился от неё избавиться. Подозрительно или повезло?",
            "Говорят, такие уходят за большие деньги. А может, и нет.",
            "Немного потёртая, но с характером. Эксперты спорят о цене."]


async def _describe(lots: list[dict]) -> None:
    items = [f"{k + 1}. {x['title']} (серия {x['series'] or 'нет'}): {HINT[x['rarity']]}"
             for k, x in enumerate(lots) if x["kind"] != "dark"]
    data = None
    if ai.enabled():
        prompt = ("Ты ведущий аукциона в Telegram-чате. Для каждого лота напиши описание 1-2 коротких предложения, "
                  "живо и с интригой, на русском. Без кавычек, без звёздочек, без длинных тире. Не называй цену и "
                  "редкость прямо. Верни JSON {\"lots\": [\"описание 1\", \"описание 2\", ...]} в том же порядке.\n\n"
                  + "\n".join(items))
        data = await ai.chat_json_as("game", [{"role": "user", "content": prompt}], max_tokens=900, temperature=1.0)
    texts = data.get("lots") if isinstance(data, dict) else None
    k = 0
    for lot in lots:
        if lot["kind"] == "dark":
            lot["desc"] = "Что внутри, не знает никто. Может, пусто. Может, сокровище."
            continue
        text = texts[k] if isinstance(texts, list) and k < len(texts) and isinstance(texts[k], str) else None
        lot["desc"] = _clean(text) if text else random.choice(FALLBACK)
        k += 1


def _clean(text: str) -> str:
    for a, b in (("—", ","), ("–", "-"), ("«", ""), ("»", ""), ('"', ""), ("*", "")):
        text = text.replace(a, b)
    return text.strip()[:300]


# ---------- игра ----------

class Game:
    def __init__(self, lob: lb.Lobby, cfg: dict, lots: list[dict]):
        self.lob, self.cfg, self.lots = lob, cfg, lots
        self.cash = {u: cfg["capital"] for u in lob.players}
        self.items: dict[int, list[dict]] = {u: [] for u in lob.players}
        self.appraised: set[int] = set()
        self.cur: dict | None = None
        self.idx = 0
        self.lock = asyncio.Lock()
        self.dirty = False
        self.msg_id = 0
        self.photo = False


async def run(bot: Bot, lob: lb.Lobby) -> None:
    cfg = await settings()
    await lob.send(bot, "🔨 Готовлю лоты, секунду...")
    lots = await make_lots(cfg["lots"])
    g = Game(lob, cfg, lots)
    lob.data["game"] = g
    await lob.send(bot, f"🔨 <b>Аукцион открыт!</b>\n\nУ каждого <b>{money(cfg['capital'])}</b> фишек. "
                        f"Лотов: <b>{len(lots)}</b>. Настоящие цены вскрою в конце.\n<i>🔍 Оценщик: раз за игру "
                        f"за {APPRAISE} фишек, ответ видишь только ты.</i>")
    await asyncio.sleep(3)
    for i, lot in enumerate(lots):
        g.idx = i
        if lot["kind"] == "sealed":
            await _sealed(bot, g, lot)
        else:
            await _open(bot, g, lot)
        await asyncio.sleep(3)
    await _final(bot, g)


def _header(g: Game, lot: dict) -> str:
    n, total = g.idx + 1, len(g.lots)
    kind = {"open": "🔨", "sealed": "🤫 Закрытые торги.", "dark": "📦"}[lot["kind"]]
    title = lot["title"][:1].upper() + lot["title"][1:]
    series = f"\n<i>Серия: {lot['series']}</i>" if lot["series"] else ""
    return f"{kind} <b>Лот {n} из {total}. {esc(title)}</b>{series}\n\n{esc(lot['desc'])}"


def _open_text(g: Game, lot: dict, tail: str = "") -> str:
    c = g.cur
    who = f", {g.lob.tag(c['leader'])}" if c["leader"] else ""
    price = f"Ставка: <b>{money(c['bid'])}</b>{who}" if c["leader"] else f"Стартовая цена: <b>{money(c['bid'])}</b>"
    return f"{_header(g, lot)}\n\n{price}" + (f"\n{tail}" if tail else "")


def _open_kb(g: Game):
    c = g.lob.chat_id
    return lb.kb([[("+100", f"au:b:{c}:100"), ("+500", f"au:b:{c}:500")],
                  [("+1000", f"au:b:{c}:1000"), ("💰 Мои фишки", f"au:m:{c}")],
                  [(f"🔍 Оценщик {APPRAISE}", f"au:a:{c}")]])


async def _post(bot: Bot, g: Game, lot: dict, text: str, markup) -> None:
    if lot.get("photo"):
        msg = await g.lob.send_photo(bot, lot["photo"], text, markup)
        g.photo = True
    else:
        msg = await g.lob.send(bot, text, markup)
        g.photo = False
    g.msg_id = msg.message_id


async def _edit(bot: Bot, g: Game, text: str, markup) -> None:
    try:
        if g.photo:
            await bot.edit_message_caption(chat_id=g.lob.chat_id, message_id=g.msg_id, caption=text,
                                           parse_mode="HTML", reply_markup=markup)
        else:
            await bot.edit_message_text(text, chat_id=g.lob.chat_id, message_id=g.msg_id, parse_mode="HTML",
                                        reply_markup=markup)
    except Exception as exc:
        if "not modified" not in str(exc):
            log.debug("Аукцион: правка не прошла: %s", exc)


async def _open(bot: Bot, g: Game, lot: dict) -> None:
    timer = g.cfg["timer"]
    g.cur = {"lot": lot, "bid": START_PRICE, "leader": None, "last": time.time(), "mode": "open", "said": ""}
    await _post(bot, g, lot, _open_text(g, lot, f"<i>Жми кнопку, чтобы поднять ставку. Таймер {timer} сек.</i>"),
                _open_kb(g))
    shown_at = 0.0
    while True:
        await asyncio.sleep(0.5)
        c = g.cur
        idle = time.time() - c["last"]
        limit = timer if c["leader"] else timer * 2
        stage = "Два..." if idle >= limit - 3 else "Раз..." if idle >= limit - 7 else ""
        if idle >= limit:
            break
        if (g.dirty or stage != c["said"]) and time.time() - shown_at >= 1.2:
            g.dirty, c["said"], shown_at = False, stage, time.time()
            await _edit(bot, g, _open_text(g, lot, f"⏳ <b>{stage}</b>" if stage else ""), _open_kb(g))
    await _sold(bot, g, lot)


async def _sold(bot: Bot, g: Game, lot: dict) -> None:
    async with g.lock:
        c, g.cur = g.cur, None
    if not c["leader"]:
        await _edit(bot, g, f"{_header(g, lot)}\n\n🤷 Никто не взял. Лот уходит со сцены.", None)
        return
    winner, price = c["leader"], c["bid"]
    g.cash[winner] -= price
    g.items[winner].append({**lot, "paid": price})
    await _edit(bot, g, f"{_header(g, lot)}\n\n🔨 <b>Продано!</b> {g.lob.tag(winner)} забирает за "
                        f"<b>{money(price)}</b>.\n<i>Сокровище или подделка, узнаем в финале.</i>", None)


def _sealed_text(g: Game, lot: dict, tail: str = "") -> str:
    n = len(g.cur["bids"])
    return (f"{_header(g, lot)}\n\nВыбери сумму кнопкой, её увидишь только ты. Можно передумать.\n"
            f"Ставок: <b>{n}</b>" + (f"\n{tail}" if tail else ""))


def _sealed_kb(g: Game):
    c = g.lob.chat_id
    return lb.kb([[("1 000", f"au:s:{c}:1000"), ("2 000", f"au:s:{c}:2000")],
                  [("3 000", f"au:s:{c}:3000"), ("5 000", f"au:s:{c}:5000")],
                  [("8 000", f"au:s:{c}:8000"), ("Всё", f"au:s:{c}:all")],
                  [(f"🔍 Оценщик {APPRAISE}", f"au:a:{c}"), ("💰 Фишки", f"au:m:{c}")]])


async def _sealed(bot: Bot, g: Game, lot: dict) -> None:
    g.cur = {"lot": lot, "bids": {}, "mode": "sealed", "order": []}
    secs = max(20, g.cfg["timer"] + 10)
    await _post(bot, g, lot, _sealed_text(g, lot, f"⏳ {secs} сек"), _sealed_kb(g))
    end = time.time() + secs
    shown = -1
    while time.time() < end:
        await asyncio.sleep(1)
        if g.dirty or (shown != int((end - time.time()) // 5)):
            g.dirty, shown = False, int((end - time.time()) // 5)
            await _edit(bot, g, _sealed_text(g, lot, f"⏳ {max(0, int(end - time.time()))} сек"), _sealed_kb(g))
    async with g.lock:
        c, g.cur = g.cur, None
    if not c["bids"]:
        await _edit(bot, g, f"{_header(g, lot)}\n\n🤷 Никто не поставил. Лот уходит со сцены.", None)
        return
    best = max(c["bids"].values())
    winner = next(u for u in c["order"] if c["bids"].get(u) == best)
    g.cash[winner] -= best
    g.items[winner].append({**lot, "paid": best})
    others = sorted((v for u, v in c["bids"].items() if u != winner), reverse=True)
    second = f" Вторая ставка была {money(others[0])}." if others else ""
    await _edit(bot, g, f"{_header(g, lot)}\n\n🤫 Конверты вскрыты! {g.lob.tag(winner)} забирает за "
                        f"<b>{money(best)}</b>.{second}", None)


def _bonus(items: list[dict]) -> tuple[int, list[str]]:
    """+50% к цене трёх и больше вещей одной серии."""
    by: dict[str, list[dict]] = {}
    for x in items:
        if x["series"]:
            by.setdefault(x["series"], []).append(x)
    extra, notes = 0, []
    for s, xs in by.items():
        if len(xs) >= 3:
            add = sum(_worth(x) for x in xs) // 2
            extra += add
            notes.append(f"серия {s} +{money(add)}")
    return extra, notes


def _worth(x: dict) -> int:
    return x["value"] * (2 if x["prop"] == "double" else 1)


def score(g: Game, u: int) -> tuple[int, int, int, list[str]]:
    things = sum(_worth(x) for x in g.items[u])
    extra, notes = _bonus(g.items[u])
    curse = CURSE * sum(1 for x in g.items[u] if x["prop"] == "curse")
    return g.cash[u] + things + extra - curse, things, curse, notes


async def _final(bot: Bot, g: Game) -> None:
    lines = ["🎭 <b>Вскрываем лоты!</b>\n"]
    msg = await g.lob.send(bot, lines[0])
    for u, things in g.items.items():
        for x in things:
            name, icon = RARITY[x["rarity"]]
            prop = " ✨ двойная цена!" if x["prop"] == "double" else " 💀 проклятие!" if x["prop"] == "curse" else ""
            lines.append(f"{icon} {esc(x['title'][:1].upper() + x['title'][1:])} ({g.lob.tag(u)}, цена покупки "
                         f"{money(x['paid'])}) → <b>{name}, {money(_worth(x))}</b>{prop}")
            await asyncio.sleep(1.6)
            try:
                await bot.edit_message_text("\n".join(lines), chat_id=g.lob.chat_id, message_id=msg.message_id,
                                            parse_mode="HTML")
            except Exception:
                pass
    if len(lines) == 1:
        lines.append("Никто ничего не купил 🤷")
    ranking = sorted(g.lob.players, key=lambda u: score(g, u)[0], reverse=True)
    prizes = g.cfg["prize"]
    medals = ["🥇", "🥈", "🥉"]
    res = ["\n🏆 <b>Итоги</b>"]
    from bot.economy import store as eco
    for k, u in enumerate(ranking):
        total, things, curse, notes = score(g, u)
        extra = (", " + ", ".join(notes)) if notes else ""
        cur = f", проклятие −{money(curse)}" if curse else ""
        prize = ""
        if k < min(3, len(prizes)) and len(ranking) >= 2:
            await eco.add_coins(u, prizes[k], g.lob.name(u))
            prize = f" · +{money(prizes[k])} 💵"
        res.append(f"{medals[k] if k < 3 else '▫️'} {g.lob.tag(u)}: <b>{money(total)}</b> "
                   f"<i>(фишки {money(g.cash[u])}, вещи {money(things)}{extra}{cur})</i>{prize}")
        await store.stat(u, "auction", g.lob.name(u), won=k == 0, score=total)
    await asyncio.sleep(1)
    await g.lob.send(bot, "\n".join(res))


# ---------- кнопки ----------

def _game(cb: CallbackQuery) -> Game | None:
    try:
        lob = lb.get(int(cb.data.split(":")[2]))
    except (ValueError, IndexError):
        return None
    return lob.data.get("game") if lob and lob.key == "auction" else None


@router.callback_query(F.data.startswith("au:b:"))
async def cb_bid(cb: CallbackQuery) -> None:
    g = _game(cb)
    u = cb.from_user.id
    if g is None or g.cur is None or g.cur["mode"] != "open":
        return await cb.answer("Торги по этому лоту закончились")
    if u not in g.cash:
        return await cb.answer("Ты не в игре. Жди следующий аукцион 🔨")
    inc = int(cb.data.split(":")[3])
    async with g.lock:
        c = g.cur
        if c is None:
            return await cb.answer("Не успел, лот продан")
        if c["leader"] == u:
            return await cb.answer("Ты и так лидер")
        new = c["bid"] + inc
        if new > g.cash[u]:
            return await cb.answer(f"Не хватает фишек: у тебя {money(g.cash[u])}", show_alert=True)
        c["bid"], c["leader"], c["last"], c["said"] = new, u, time.time(), ""
        g.dirty = True
    await cb.answer(f"Твоя ставка {money(new)}")


@router.callback_query(F.data.startswith("au:s:"))
async def cb_sealed(cb: CallbackQuery) -> None:
    g = _game(cb)
    u = cb.from_user.id
    if g is None or g.cur is None or g.cur["mode"] != "sealed":
        return await cb.answer("Приём ставок закрыт")
    if u not in g.cash:
        return await cb.answer("Ты не в игре")
    val = cb.data.split(":")[3]
    amount = g.cash[u] if val == "all" else int(val)
    if amount > g.cash[u] or amount <= 0:
        return await cb.answer(f"Не хватает фишек: у тебя {money(g.cash[u])}", show_alert=True)
    async with g.lock:
        c = g.cur
        if c is None:
            return await cb.answer("Приём ставок закрыт")
        if u not in c["bids"]:
            g.dirty = True
        c["bids"][u] = amount
        c["order"] = [x for x in c["order"] if x != u] + [u]
    await cb.answer(f"🤫 Твоя ставка {money(amount)}. Её видишь только ты", show_alert=True)


def _bracket(v: int) -> str:
    if v < 1000:
        return "меньше 1 000"
    if v < 3000:
        return "от 1 000 до 3 000"
    if v < 8000:
        return "от 3 000 до 8 000"
    return "больше 8 000"


@router.callback_query(F.data.startswith("au:a:"))
async def cb_appraise(cb: CallbackQuery) -> None:
    g = _game(cb)
    u = cb.from_user.id
    if g is None or g.cur is None:
        return await cb.answer("Сейчас нечего оценивать")
    if u not in g.cash:
        return await cb.answer("Ты не в игре")
    if u in g.appraised:
        return await cb.answer("Оценщик уже помог тебе в этой игре", show_alert=True)
    if g.cash[u] < APPRAISE:
        return await cb.answer("Не хватает фишек на оценщика", show_alert=True)
    lot = g.cur["lot"]
    g.appraised.add(u)
    g.cash[u] -= APPRAISE
    await cb.answer(f"🔍 Оценщик шепчет: этот лот стоит {_bracket(_worth(lot))}.\n\nС тебя {APPRAISE} фишек. "
                    f"Осталось {money(g.cash[u])}.", show_alert=True)


@router.callback_query(F.data.startswith("au:m:"))
async def cb_mine(cb: CallbackQuery) -> None:
    g = _game(cb)
    u = cb.from_user.id
    if g is None or u not in g.cash:
        return await cb.answer("Ты не в игре")
    things = ", ".join(x["title"] for x in g.items[u]) or "пока ничего"
    await cb.answer(f"💰 Фишки: {money(g.cash[u])}\n🎒 Купил: {things}"[:195], show_alert=True)
