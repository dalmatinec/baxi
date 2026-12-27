"""☢️ Последний день: выживание после катастрофы, 4-10 игроков.

5 игровых дней (по умолчанию по 2 минуты, день кончается раньше, если все походили).
У каждого в личке своё меню: ❤️ здоровье, 🍖 сытость, 💧 вода, 💰 деньги, 🎒 рюкзак, 📜 тайное задание.
3 действия в день: 🧭 экспедиция (больница, супермаркет, завод, вокзал, заправка) или 🔨 вклад в убежище.
Бесплатно: 🛒 магазин, 🛠 крафт, использовать и продать вещь, 🎁 передать вещь другому.
Каждое утро: сытость и вода падают, событие дня (метель, мародёры, болезнь, торговец, находка, тихая ночь).
Убежище общее: генератор, медпункт, кухня, огород, склад, стены. Каждая постройка что-то даёт всем.
Победа: общая, если выжила хотя бы половина, и личная по очкам. Всё считает сервер,
нейросеть только описывает утро."""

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
router = Router(name="play_survival")
ROUTERS = [router]

INFO = {
    "key": "survival", "emoji": "☢️", "title": "Последний день", "button": "Выживание",
    "words": {"последний день", "выживание", "/survival"}, "min": 4, "max": 10, "time": "около 12 минут",
    "wait": 120, "needs_dm": True,
    "short": "Мир рухнул. Ходим в вылазки, строим убежище и пытаемся прожить 7 дней.",
    "about": ("После катастрофы вы вместе в одном убежище. У каждого своё здоровье, еда, вода и рюкзак. "
              "Днём ходите в вылазки и строите убежище, утром приходят события. Надо прожить 7 дней."),
    "rules": ["📅 5 игровых дней, каждый день пара минут. Всё делается в личке с ботом.",
              "❤️ Следи за здоровьем, 🍖 сытостью и 💧 водой. Каждое утро сытость и вода падают. На нуле теряешь здоровье.",
              "🧭 3 действия в день: вылазка за вещами или вклад в убежище. В вылазке можно и пострадать.",
              "🛒 Магазин, 🛠 крафт, использовать вещь и 🎁 передать другу: бесплатно, без действий.",
              "🏚 Убежище общее: генератор, медпункт, кухня, огород, склад, стены. Каждая постройка помогает всем.",
              "🌅 Утром событие: метель, мародёры, болезнь, торговец или находка.",
              "📜 У каждого тайное задание за очки.",
              "🏆 Выжила половина: общая победа. Плюс личный зачёт по очкам, призёры получают монеты Бакси."],
    "images": [("places", "🧭 Места", "title"), ("shelter", "🏚 Убежище", "stage"),
               ("events", "⚡ События", "title")],
}
DEFAULTS = {"on": 1, "days": 5, "minutes": 2, "prize": [1000, 500, 250], "team": 300}
DAYS_STEPS, MINUTES_STEPS = (5, 7, 10), (1, 2, 3, 5)   # 28.12: быстрее, как мафия
PRIZE_STEPS = ([500, 250, 100], [1000, 500, 250], [2000, 1000, 500])
ACTIONS = 3

# вещь: (название, эмодзи, цена в магазине или 0, что даёт при использовании)
ITEMS = {
    "water": ("Вода", "💧", 30, {"water": 40}), "can": ("Консервы", "🥫", 35, {"food": 40}),
    "soup": ("Похлёбка", "🍲", 0, {"food": 60, "water": 20}), "bandage": ("Бинт", "🩹", 25, {"hp": 15}),
    "medkit": ("Аптечка", "💊", 0, {"hp": 40, "cure": 1}), "alcohol": ("Спирт", "🧴", 20, {}),
    "flashlight": ("Фонарь", "🔦", 60, {}), "axe": ("Топор", "🪓", 70, {}), "coat": ("Куртка", "🧥", 60, {}),
    "fuel": ("Бензин", "⛽", 0, {}), "scrap": ("Металл", "🔩", 25, {}), "wood": ("Доски", "🪵", 25, {}),
    "seeds": ("Семена", "🌱", 20, {}), "radio": ("Рация", "📻", 0, {}), "battery": ("Батарейки", "🔋", 0, {}),
}
SHOP = ["water", "can", "bandage", "alcohol", "seeds", "wood", "scrap", "flashlight", "coat", "axe"]
RECIPES = {"medkit": {"bandage": 1, "alcohol": 1}, "soup": {"can": 1, "water": 1}}
PLACES = {   # ключ: (название, эмодзи, риск %, добыча [(вещь, вес)], слово для картинки)
    "hospital": ("Больница", "🏥", 25, [("bandage", 5), ("alcohol", 4), ("medkit", 1), ("water", 2)], "больниц"),
    "market": ("Супермаркет", "🛒", 20, [("water", 5), ("can", 5), ("seeds", 3), ("battery", 1)], "супермаркет"),
    "factory": ("Завод", "🏭", 30, [("scrap", 6), ("wood", 5), ("axe", 1), ("fuel", 1)], "завод"),
    "station": ("Вокзал", "🚉", 25, [("radio", 1), ("battery", 3), ("can", 2), ("coat", 2), ("wood", 2)], "вокзал"),
    "gas": ("Заправка", "⛽", 20, [("fuel", 6), ("battery", 3), ("water", 2), ("scrap", 2)], "заправк"),
}
BUILDINGS = {   # ключ: (название, эмодзи, нужно, что даёт)
    "generator": ("Генератор", "⚡", {"fuel": 3, "scrap": 2}, "ночью свет: мародёры обходят стороной, темнота не страшна"),
    "medbay": ("Медпункт", "🏥", {"scrap": 2, "wood": 2, "medkit": 1}, "каждое утро +10 ❤️ всем и лечит болезнь"),
    "kitchen": ("Кухня", "🍳", {"wood": 2, "scrap": 2}, "сытость утром падает меньше"),
    "garden": ("Огород", "🌱", {"seeds": 2, "wood": 2}, "каждое утро +15 🍖 всем"),
    "storage": ("Склад", "📦", {"wood": 3}, "мародёры не могут украсть вещи"),
    "walls": ("Стены", "🧱", {"scrap": 3, "wood": 2}, "набег мародёров не ранит"),
}
EVENTS = [("calm", 25), ("blizzard", 15), ("raid", 15), ("sick", 15), ("trader", 15), ("cache", 10),
          ("dark", 10)]
EVENT_INFO = {
    "calm": ("Тихая ночь", "🌙", "Ночь прошла спокойно.", "ночь"),
    "blizzard": ("Метель", "❄️", "Метель: вылазки опаснее, если нет тёплой куртки.", "метел"),
    "raid": ("Мародёры", "🏴", "Ночью приходили мародёры.", "мародёр"),
    "sick": ("Болезнь", "🤒", "Кто-то заболел: −10 ❤️ каждое утро, пока не вылечит аптечка или медпункт.", "болезн"),
    "trader": ("Торговец", "🧳", "Пришёл торговец: сегодня в магазине всё на 30% дешевле.", "торгов"),
    "cache": ("Находка", "📦", "Нашли тайник: всем по воде и консервам.", "склад"),
    "dark": ("Темнота", "🌑", "Тьма накрыла город: без фонаря вылазки опаснее.", "темн"),
}
QUESTS = {
    "radio": ("📻 Найди рацию и держи её у себя до конца", 30),
    "money": ("💰 Накопи 300 денег к концу игры", 30),
    "medkits": ("💊 Держи 2 аптечки к концу игры", 30),
    "builder": ("🔨 Вложись в 3 постройки", 30),
    "giver": ("🎁 Передай другим 3 вещи", 30),
    "hospital": ("🏥 Сходи в больницу 3 раза", 30),
}


async def settings() -> dict:
    s = await store.settings("survival", DEFAULTS)
    if not s.get("fast"):   # 28.12: дни по 2 минуты вместо 8, один раз переводим старые настройки
        s["days"], s["minutes"], s["fast"] = 5, 2, 1
        await store.save_settings("survival", s)
    return s


def _cycle(steps, cur):
    steps = list(steps)
    return steps[(steps.index(cur) + 1) % len(steps)] if cur in steps else steps[0]


async def admin_view() -> tuple[str, list]:
    s = await settings()
    p = s["prize"]
    text = (f"⚙️ Дней: <b>{s['days']}</b> по <b>{s['minutes']} мин</b> (день кончается раньше, если все походили)\n"
            f"🏆 Призы монетами: <b>{p[0]} / {p[1]} / {p[2]}</b>, выжившим при общей победе +{s['team']}")
    rows = [[(f"{'✅ Включён' if s['on'] else '❌ Выключен'}", "pg:s:survival:on"),
             (f"📅 Дней: {s['days']}", "pg:s:survival:days")],
            [(f"⏱ День: {s['minutes']} мин", "pg:s:survival:minutes"), (f"🏆 Призы: {p[0]}",
                                                                        "pg:s:survival:prize")]]
    return text, rows


async def admin_toggle(field: str) -> None:
    s = await settings()
    if field == "on":
        s["on"] = 0 if s["on"] else 1
    elif field == "days":
        s["days"] = _cycle(DAYS_STEPS, s["days"])
    elif field == "minutes":
        s["minutes"] = _cycle(MINUTES_STEPS, s["minutes"])
    elif field == "prize":
        s["prize"] = _cycle(PRIZE_STEPS, s["prize"])
    await store.save_settings("survival", s)


def item(k: str) -> str:
    return f"{ITEMS[k][1]} {ITEMS[k][0]}"


def bar(v: int) -> str:
    v = max(0, min(100, v))
    full = round(v / 10)
    return "▓" * full + "░" * (10 - full)


# ---------- состояние ----------

class Player:
    def __init__(self, uid: int, name: str, quest: str):
        self.uid, self.name, self.quest = uid, name, quest
        self.hp, self.food, self.water, self.money = 100, 80, 80, 150
        self.inv: dict[str, int] = {"water": 1, "can": 1}
        self.actions = ACTIONS
        self.alive = True
        self.sick = False
        self.built = 0
        self.gave = 0
        self.hospital = 0
        self.died_day = 0

    def has(self, k: str, n: int = 1) -> bool:
        return self.inv.get(k, 0) >= n

    def take(self, k: str, n: int = 1) -> None:
        self.inv[k] = self.inv.get(k, 0) - n
        if self.inv[k] <= 0:
            self.inv.pop(k)

    def add(self, k: str, n: int = 1) -> None:
        self.inv[k] = self.inv.get(k, 0) + n


class Game:
    def __init__(self, lob: lb.Lobby, cfg: dict):
        self.lob, self.cfg = lob, cfg
        quests = list(QUESTS)
        random.shuffle(quests)
        self.p = {u: Player(u, lob.name(u), quests[i % len(quests)]) for i, u in enumerate(lob.players)}
        self.day = 0
        self.event = "calm"
        self.built: set[str] = set()
        self.progress: dict[str, dict[str, int]] = {b: {} for b in BUILDINGS}
        self.menus: dict[int, int] = {}
        self.screen: dict[int, str] = {}
        self.lock = asyncio.Lock()
        self.log: list[str] = []          # что случилось за день, для утренней сводки
        self.place_pics: dict[str, str] = {}
        self.event_pics: dict[str, str] = {}
        self.stage_pics: dict[int, str] = {}
        self.over = False

    def price(self, k: str) -> int:
        base = ITEMS[k][2]
        return max(1, round(base * 0.7)) if self.event == "trader" else base

    def alive(self) -> list[Player]:
        return [p for p in self.p.values() if p.alive]


async def _load_pics(g: Game) -> None:
    for row in await store.images("survival", "places"):
        for key, place in PLACES.items():
            if place[4] in (row["title"] or "").lower() and key not in g.place_pics:
                g.place_pics[key] = row["file_id"]
    for row in await store.images("survival", "events"):
        for key, ev in EVENT_INFO.items():
            if ev[3] in (row["title"] or "").lower() and key not in g.event_pics:
                g.event_pics[key] = row["file_id"]
    for row in await store.images("survival", "shelter"):
        if row["stage"] and row["stage"] not in g.stage_pics:
            g.stage_pics[row["stage"]] = row["file_id"]


# ---------- ход игры ----------

async def run(bot: Bot, lob: lb.Lobby) -> None:
    cfg = await settings()
    g = Game(lob, cfg)
    lob.data["game"] = g
    await _load_pics(g)
    await lob.send(bot, f"☢️ <b>Последний день начался</b>\n\nГород пал. Вас {len(g.p)} в старом подвале. "
                        f"Продержитесь {cfg['days']} дней.\n<i>Меню выживания у каждого в личке с ботом.</i>")
    for d in range(1, cfg["days"] + 1):
        g.day = d
        await _morning(bot, g)
        if not g.alive():
            break
        end = time.time() + cfg["minutes"] * 60
        early = 0.0
        while time.time() < end:
            await asyncio.sleep(2)
            if not early and all(p.actions == 0 for p in g.alive()):
                early = time.time() + 15
                await lob.send(bot, "🌆 Все сделали дела на сегодня. Через 15 секунд ночь.")
            if early and time.time() >= early:
                break
    g.over = True
    await _final(bot, g)


def _stage(g: Game) -> int:
    n = len(g.built)
    return 3 if n >= 4 else 2 if n >= 2 else 1


async def _morning(bot: Bot, g: Game) -> None:
    rnd = random.Random()
    g.event = "calm" if g.day == 1 else rnd.choices([e for e, _ in EVENTS], [w for _, w in EVENTS])[0]
    if g.event == "dark" and "generator" in g.built:
        g.event = "calm"
    news = []
    for p in g.alive():
        if g.day > 1:
            p.food -= 15 if "kitchen" in g.built else 25
            p.water -= 30
            if "garden" in g.built:
                p.food += 15
            if "medbay" in g.built:
                p.hp += 10
                p.sick = False
            if p.food <= 0:
                p.hp -= 20
            if p.water <= 0:
                p.hp -= 20
            if p.sick:
                p.hp -= 10
        p.food, p.water, p.hp = max(0, min(100, p.food)), max(0, min(100, p.water)), min(100, p.hp)
        p.actions = ACTIONS
    if g.event == "raid":
        if "generator" in g.built:
            news.append("Мародёры увидели свет генератора и ушли.")
        else:
            stolen = []
            for p in g.alive():
                if "walls" not in g.built:
                    p.hp -= 10
                if "storage" not in g.built and p.inv:
                    k = rnd.choice(list(p.inv))
                    p.take(k)
                    stolen.append(f"{esc(p.name)} ({item(k)})")
            if stolen:
                news.append("Украдено: " + ", ".join(stolen) + ".")
            if "walls" not in g.built:
                news.append("Без стен все ранены: −10 ❤️.")
            if "walls" in g.built:
                news.append("Стены выдержали, никто не ранен.")
    elif g.event == "sick":
        ill = rnd.sample(g.alive(), k=min(2, len(g.alive())))
        if "medbay" in g.built:
            news.append("Медпункт сразу вылечил простуду: " + ", ".join(esc(p.name) for p in ill) + ".")
        else:
            for p in ill:
                p.sick = True
            news.append("🤒 Заболели: " + ", ".join(esc(p.name) for p in ill) + ".")
    elif g.event == "cache":
        for p in g.alive():
            p.add("water")
            p.add("can")
    died = []
    for p in g.alive():
        if p.hp <= 0:
            p.alive, p.died_day, p.hp = False, g.day, 0
            died.append(p)
    name, icon, about, _ = EVENT_INFO[g.event]
    alive = g.alive()
    built = ", ".join(f"{BUILDINGS[b][1]} {BUILDINGS[b][0]}" for b in g.built) or "пока ничего"
    story = await _story(g, news, died)
    lines = [f"🌅 <b>День {g.day} из {g.cfg['days']}</b>", "", story, "", f"{icon} <b>{name}.</b> {about}"]
    lines += news
    if died:
        lines.append("💀 Не пережили ночь: " + ", ".join(esc(p.name) for p in died))
    lines += ["", f"🏚 Убежище: {built}", f"👥 Живы: <b>{len(alive)}</b> из {len(g.p)}"]
    text = "\n".join(x for x in lines if x is not None)
    pic = g.event_pics.get(g.event) or g.stage_pics.get(_stage(g))
    if pic and len(text) <= 1024:
        await g.lob.send_photo(bot, pic, text)
    else:
        await g.lob.send(bot, text)
    for p in g.p.values():
        if p in died:
            await g.lob.dm(bot, p.uid, "💀 <b>Эта ночь стала последней.</b> Можно дальше болеть за своих в чате.")
        elif p.alive:
            g.screen[p.uid] = "menu"
            await _show(bot, g, p, new=True)
    g.log = []


async def _story(g: Game, news: list[str], died: list[Player]) -> str:
    """Одна-две фразы атмосферы от нейросети. Нет нейросети: заготовка."""
    fallback = random.choice(["Над городом серое небо, где-то далеко воет сирена.",
                              "В подвале пахнет сыростью и остывшим супом.", "Ветер гоняет по улице пустые банки.",
                              "Радио шипит, но голосов не слышно.", "С утра тихо. Слишком тихо."])
    if not ai.enabled():
        return f"<i>{fallback}</i>"
    ev = EVENT_INFO[g.event][0]
    prompt = (f"Игра на выживание после катастрофы. Утро дня {g.day}. Событие: {ev}. "
              f"{' '.join(news)} {'Погибли: ' + ', '.join(p.name for p in died) if died else ''}\n"
              "Напиши 1-2 коротких атмосферных предложения на русском о том, каким выдалось утро. "
              "Без кавычек, звёздочек и длинных тире, без новых фактов, которых нет выше.")
    text = await ai.chat_as("game", [{"role": "user", "content": prompt}], max_tokens=120, temperature=1.0)
    if not text:
        return f"<i>{fallback}</i>"
    for a, b in (("—", ","), ("–", "-"), ("«", ""), ("»", ""), ('"', ""), ("*", "")):
        text = text.replace(a, b)
    return f"<i>{esc(text.strip()[:300])}</i>"


# ---------- личное меню ----------

def _menu_text(g: Game, p: Player) -> str:
    inv = ", ".join(f"{item(k)} ×{n}" for k, n in sorted(p.inv.items())) or "пусто"
    sick = " · 🤒 болен" if p.sick else ""
    return (f"☢️ <b>День {g.day} из {g.cfg['days']}</b> · действий: <b>{p.actions}</b> из {ACTIONS}{sick}\n\n"
            f"❤️ {bar(p.hp)} {p.hp}\n🍖 {bar(p.food)} {p.food}\n💧 {bar(p.water)} {p.water}\n💰 {p.money}\n\n"
            f"🎒 {inv}\n\n📜 <i>{QUESTS[p.quest][0]}</i>")


def _menu_kb(g: Game, p: Player):
    c = g.lob.chat_id
    return lb.kb([[("🧭 Вылазка", f"sv:go:{c}"), ("🔨 Убежище", f"sv:sh:{c}")],
                  [("🛒 Магазин", f"sv:shop:{c}"), ("🎒 Рюкзак", f"sv:inv:{c}")],
                  [("🛠 Крафт", f"sv:cr:{c}"), ("🎁 Передать", f"sv:gv:{c}")]])


async def _show(bot: Bot, g: Game, p: Player, text: str | None = None, markup=None, new: bool = False) -> None:
    text = text or _menu_text(g, p)
    markup = markup or _menu_kb(g, p)
    mid = g.menus.get(p.uid)
    if mid and not new:
        try:
            await bot.edit_message_text(text, chat_id=p.uid, message_id=mid, parse_mode="HTML", reply_markup=markup)
            return
        except Exception as exc:
            if "not modified" in str(exc):
                return
    try:
        msg = await bot.send_message(p.uid, text, parse_mode="HTML", reply_markup=markup)
        g.menus[p.uid] = msg.message_id
    except Exception:
        log.debug("Выживание: личка %s закрыта", p.uid)


def _game(cb: CallbackQuery) -> Game | None:
    try:
        lob = lb.get(int(cb.data.split(":")[2]))
    except (ValueError, IndexError):
        return None
    return lob.data.get("game") if lob and lob.key == "survival" else None


async def _me(cb: CallbackQuery) -> tuple[Game | None, Player | None]:
    g = _game(cb)
    p = g.p.get(cb.from_user.id) if g else None
    if g is None or g.over:
        await cb.answer("Игра закончилась")
        return None, None
    if p is None:
        await cb.answer("Ты не в этой игре")
        return None, None
    if not p.alive:
        await cb.answer("💀 Ты выбыл. Болей за своих в чате", show_alert=True)
        return None, None
    return g, p


def _back(g: Game):
    return ("⬅️ Меню", f"sv:m:{g.lob.chat_id}")


@router.callback_query(F.data.startswith("sv:m:"))
async def cb_menu(cb: CallbackQuery, bot: Bot) -> None:
    g, p = await _me(cb)
    if p:
        await cb.answer()
        await _show(bot, g, p)


# вылазка
@router.callback_query(F.data.startswith("sv:go:"))
async def cb_go(cb: CallbackQuery, bot: Bot) -> None:
    g, p = await _me(cb)
    if not p:
        return
    await cb.answer()
    c = g.lob.chat_id
    btns = [(f"{v[1]} {v[0]} · {_risk(g, p, k)}%", f"sv:ex:{c}:{k}") for k, v in PLACES.items()]
    lines = [f"🧭 <b>Куда идём?</b> Действий: {p.actions}\n"]
    for v in PLACES.values():
        loot = ", ".join(ITEMS[i][1] for i, _ in v[3])
        lines.append(f"{v[1]} <b>{v[0]}</b>: {loot}")
    lines.append("\n<i>Процент на кнопке: риск пострадать. 🔦 Фонарь и 🪓 топор снижают риск, в метель спасает "
                 "🧥 куртка.</i>")
    await _show(bot, g, p, "\n".join(lines), lb.kb([[b] for b in btns] + [[_back(g)]]))


def _risk(g: Game, p: Player, k: str) -> int:
    r = PLACES[k][2]
    if p.has("flashlight"):
        r -= 8
    if p.has("axe"):
        r -= 8
    if g.event == "blizzard" and not p.has("coat"):
        r += 15
    if g.event == "dark" and not p.has("flashlight"):
        r += 15
    return max(5, min(70, r))


@router.callback_query(F.data.startswith("sv:ex:"))
async def cb_expedition(cb: CallbackQuery, bot: Bot) -> None:
    g, p = await _me(cb)
    if not p:
        return
    if p.actions <= 0:
        return await cb.answer("Действия на сегодня закончились. Жди утра", show_alert=True)
    k = cb.data.split(":")[3]
    if k not in PLACES:
        return await cb.answer()
    rnd = random.Random()
    async with g.lock:
        p.actions -= 1
        name, icon, _, loot, _ = PLACES[k]
        if k == "hospital":
            p.hospital += 1
        got = []
        for _ in range(rnd.choice([1, 2, 2, 3])):
            it = rnd.choices([i for i, _ in loot], [w for _, w in loot])[0]
            p.add(it)
            got.append(item(it))
        cash = rnd.choice([0, 0, 10, 20, 40])
        p.money += cash
        hurt = ""
        if rnd.randint(1, 100) <= _risk(g, p, k):
            dmg = rnd.randint(10, 30)
            p.hp -= dmg
            danger = {"hospital": "заражённые в коридоре", "market": "мародёры у касс", "factory": "обвал балки",
                      "station": "стая бродячих собак", "gas": "вспышка паров бензина"}[k]
            hurt = f"\n⚠️ Беда: {danger}. <b>−{dmg} ❤️</b>"
            if k == "hospital" and rnd.random() < 0.3:
                p.sick = True
                hurt += ", ещё и зараза 🤒"
        died = p.hp <= 0
        if died:
            p.alive, p.hp, p.died_day = False, 0, g.day
    text = (f"{icon} <b>{name}</b>\n\nНашёл: {', '.join(got)}" + (f", 💰 {cash}" if cash else "") + hurt)
    await cb.answer()
    pic = g.place_pics.get(k)
    if pic:
        await g.lob.dm(bot, p.uid, text, photo=pic)
    else:
        await g.lob.dm(bot, p.uid, text)
    if died:
        await g.lob.dm(bot, p.uid, "💀 <b>Вылазка оказалась последней.</b> Игра для тебя окончена.")
        await g.lob.send(bot, f"💀 Не вернулись из вылазки ({name}): {g.lob.tag(p.uid)}")
        return
    await _show(bot, g, p, new=True)


# убежище
def _need_left(g: Game, b: str) -> dict[str, int]:
    need = BUILDINGS[b][2]
    have = g.progress[b]
    return {k: n - have.get(k, 0) for k, n in need.items() if n - have.get(k, 0) > 0}


@router.callback_query(F.data.startswith("sv:sh:"))
async def cb_shelter(cb: CallbackQuery, bot: Bot) -> None:
    g, p = await _me(cb)
    if not p:
        return
    await cb.answer()
    await _shelter(bot, g, p)


async def _shelter(bot: Bot, g: Game, p: Player) -> None:
    c = g.lob.chat_id
    lines = [f"🏚 <b>Убежище</b> · действий: {p.actions}\n<i>Вклад: отдаёшь подходящие вещи из рюкзака, 1 действие.</i>\n"]
    btns = []
    for b, (name, icon, _need, perk) in BUILDINGS.items():
        if b in g.built:
            lines.append(f"✅ {icon} <b>{name}</b>: {perk}")
            continue
        left = _need_left(g, b)
        lines.append(f"🔨 {icon} <b>{name}</b>: нужно {', '.join(f'{item(k)} {n}' for k, n in left.items())}\n"
                     f"   <i>{perk}</i>")
        btns.append((f"{icon} {name}", f"sv:bd:{c}:{b}"))
    rows = [btns[i:i + 2] for i in range(0, len(btns), 2)] + [[_back(g)]]
    await _show(bot, g, p, "\n".join(lines), lb.kb(rows))


@router.callback_query(F.data.startswith("sv:bd:"))
async def cb_build(cb: CallbackQuery, bot: Bot) -> None:
    g, p = await _me(cb)
    if not p:
        return
    b = cb.data.split(":")[3]
    if b not in BUILDINGS or b in g.built:
        return await cb.answer("Уже построено")
    if p.actions <= 0:
        return await cb.answer("Действия на сегодня закончились", show_alert=True)
    async with g.lock:
        left = _need_left(g, b)
        gave = []
        for k, n in left.items():
            put = min(n, p.inv.get(k, 0))
            if put:
                p.take(k, put)
                g.progress[b][k] = g.progress[b].get(k, 0) + put
                gave.append(f"{item(k)} {put}")
        if not gave:
            return await cb.answer("У тебя нет нужных вещей. Поищи в вылазках или в магазине", show_alert=True)
        p.actions -= 1
        p.built += 1
        done = not _need_left(g, b)
        if done:
            g.built.add(b)
    name, icon, _, perk = BUILDINGS[b]
    await cb.answer(f"Вклад: {', '.join(gave)}"[:190])
    if done:
        await g.lob.send(bot, f"🎉 Построено: {icon} <b>{name}</b>! {perk.capitalize()}.\n<i>Последний вклад: "
                              f"{g.lob.tag(p.uid)}</i>")
    await _shelter(bot, g, p)


# магазин
@router.callback_query(F.data.startswith("sv:shop:"))
async def cb_shop(cb: CallbackQuery, bot: Bot) -> None:
    g, p = await _me(cb)
    if not p:
        return
    await cb.answer()
    await _shop(bot, g, p)


async def _shop(bot: Bot, g: Game, p: Player) -> None:
    c = g.lob.chat_id
    sale = " 🧳 Торговец: всё на 30% дешевле!" if g.event == "trader" else ""
    btns = [(f"{ITEMS[k][1]} {ITEMS[k][0]} · {g.price(k)}", f"sv:buy:{c}:{k}") for k in SHOP]
    rows = [btns[i:i + 2] for i in range(0, len(btns), 2)] + [[_back(g)]]
    await _show(bot, g, p, f"🛒 <b>Магазин</b> · у тебя 💰 <b>{p.money}</b>{sale}\n\nПокупка бесплатная по действиям. "
                           "Продать вещь можно в рюкзаке.", lb.kb(rows))


@router.callback_query(F.data.startswith("sv:buy:"))
async def cb_buy(cb: CallbackQuery, bot: Bot) -> None:
    g, p = await _me(cb)
    if not p:
        return
    k = cb.data.split(":")[3]
    if k not in SHOP:
        return await cb.answer()
    price = g.price(k)
    if p.money < price:
        return await cb.answer(f"Не хватает: у тебя {p.money}", show_alert=True)
    p.money -= price
    p.add(k)
    await cb.answer(f"Купил {item(k)} за {price}")
    await _shop(bot, g, p)


# рюкзак: использовать и продать
@router.callback_query(F.data.startswith("sv:inv:"))
async def cb_inv(cb: CallbackQuery, bot: Bot) -> None:
    g, p = await _me(cb)
    if not p:
        return
    await cb.answer()
    await _inv(bot, g, p)


def _sell_price(k: str) -> int:
    return max(5, (ITEMS[k][2] or 40) // 2)


async def _inv(bot: Bot, g: Game, p: Player) -> None:
    c = g.lob.chat_id
    if not p.inv:
        return await _show(bot, g, p, "🎒 <b>Рюкзак пуст</b>\n\nСходи в вылазку или в магазин.", lb.kb([[_back(g)]]))
    btns = [(f"{ITEMS[k][1]} {ITEMS[k][0]} ×{n}", f"sv:it:{c}:{k}") for k, n in sorted(p.inv.items())]
    rows = [btns[i:i + 2] for i in range(0, len(btns), 2)] + [[_back(g)]]
    await _show(bot, g, p, "🎒 <b>Рюкзак</b>\n\nНажми вещь: использовать или продать.", lb.kb(rows))


def _effect(k: str) -> str:
    eff = ITEMS[k][3]
    parts = [f"+{v} {'❤️' if e == 'hp' else '🍖' if e == 'food' else '💧'}" for e, v in eff.items() if e != "cure"]
    if eff.get("cure"):
        parts.append("лечит болезнь")
    extra = {"flashlight": "снижает риск вылазок, спасает в темноте", "axe": "снижает риск вылазок",
             "coat": "спасает в метель", "radio": "нужна для задания"}.get(k, "")
    if extra:
        parts.append(extra)
    if not parts:
        parts.append("материал для убежища или крафта")
    return ", ".join(parts)


@router.callback_query(F.data.startswith("sv:it:"))
async def cb_item(cb: CallbackQuery, bot: Bot) -> None:
    g, p = await _me(cb)
    if not p:
        return
    k = cb.data.split(":")[3]
    if not p.has(k):
        return await cb.answer("Этого уже нет")
    await cb.answer()
    c = g.lob.chat_id
    row = []
    if ITEMS[k][3]:
        row.append(("✅ Использовать", f"sv:use:{c}:{k}"))
    row.append((f"💸 Продать · {_sell_price(k)}", f"sv:sell:{c}:{k}"))
    await _show(bot, g, p, f"{item(k)} ×{p.inv[k]}\n\n{_effect(k)}", lb.kb([row, [("⬅️ Рюкзак", f"sv:inv:{c}")]]))


@router.callback_query(F.data.startswith(("sv:use:", "sv:sell:")))
async def cb_use(cb: CallbackQuery, bot: Bot) -> None:
    g, p = await _me(cb)
    if not p:
        return
    k = cb.data.split(":")[3]
    if not p.has(k):
        return await cb.answer("Этого уже нет")
    if cb.data.startswith("sv:sell:"):
        p.take(k)
        p.money += _sell_price(k)
        await cb.answer(f"Продал за {_sell_price(k)}")
    else:
        eff = ITEMS[k][3]
        p.take(k)
        p.hp = min(100, p.hp + eff.get("hp", 0))
        p.food = min(100, p.food + eff.get("food", 0))
        p.water = min(100, p.water + eff.get("water", 0))
        if eff.get("cure"):
            p.sick = False
        await cb.answer(f"{item(k)}: {_effect(k)}")
    await _inv(bot, g, p)


# крафт
@router.callback_query(F.data.startswith("sv:cr:"))
async def cb_craft_menu(cb: CallbackQuery, bot: Bot) -> None:
    g, p = await _me(cb)
    if not p:
        return
    await cb.answer()
    await _craft(bot, g, p)


async def _craft(bot: Bot, g: Game, p: Player) -> None:
    c = g.lob.chat_id
    lines = ["🛠 <b>Крафт</b> · без действий\n"]
    btns = []
    for out, need in RECIPES.items():
        ok = all(p.has(k, n) for k, n in need.items())
        lines.append(f"{'✅' if ok else '▫️'} {item(out)} = " + " + ".join(item(k) for k in need) + f"\n   <i>{_effect(out)}</i>")
        btns.append((f"🛠 {ITEMS[out][0]}", f"sv:mk:{c}:{out}"))
    await _show(bot, g, p, "\n".join(lines), lb.kb([btns, [_back(g)]]))


@router.callback_query(F.data.startswith("sv:mk:"))
async def cb_make(cb: CallbackQuery, bot: Bot) -> None:
    g, p = await _me(cb)
    if not p:
        return
    out = cb.data.split(":")[3]
    need = RECIPES.get(out)
    if not need:
        return await cb.answer()
    if not all(p.has(k, n) for k, n in need.items()):
        return await cb.answer("Не хватает: " + ", ".join(item(k) for k, n in need.items() if not p.has(k, n)),
                               show_alert=True)
    for k, n in need.items():
        p.take(k, n)
    p.add(out)
    await cb.answer(f"Сделал: {item(out)}")
    await _craft(bot, g, p)


# передать
@router.callback_query(F.data.startswith("sv:gv:"))
async def cb_give_menu(cb: CallbackQuery, bot: Bot) -> None:
    g, p = await _me(cb)
    if not p:
        return
    await cb.answer()
    c = g.lob.chat_id
    if not p.inv:
        return await _show(bot, g, p, "🎁 Передавать нечего, рюкзак пуст.", lb.kb([[_back(g)]]))
    btns = [(f"{ITEMS[k][1]} {ITEMS[k][0]} ×{n}", f"sv:g1:{c}:{k}") for k, n in sorted(p.inv.items())]
    rows = [btns[i:i + 2] for i in range(0, len(btns), 2)] + [[_back(g)]]
    await _show(bot, g, p, "🎁 <b>Что передать?</b>", lb.kb(rows))


@router.callback_query(F.data.startswith("sv:g1:"))
async def cb_give_who(cb: CallbackQuery, bot: Bot) -> None:
    g, p = await _me(cb)
    if not p:
        return
    k = cb.data.split(":")[3]
    if not p.has(k):
        return await cb.answer("Этого уже нет")
    await cb.answer()
    c = g.lob.chat_id
    btns = [(f"👤 {o.name[:16]}", f"sv:g2:{c}:{k}:{o.uid}") for o in g.alive() if o.uid != p.uid]
    if not btns:
        return await _show(bot, g, p, "Некому передать: ты остался один.", lb.kb([[_back(g)]]))
    rows = [btns[i:i + 2] for i in range(0, len(btns), 2)] + [[_back(g)]]
    await _show(bot, g, p, f"🎁 Кому отдать {item(k)}?", lb.kb(rows))


@router.callback_query(F.data.startswith("sv:g2:"))
async def cb_give(cb: CallbackQuery, bot: Bot) -> None:
    g, p = await _me(cb)
    if not p:
        return
    _, _, _, k, to = cb.data.split(":")
    o = g.p.get(int(to))
    if not p.has(k) or o is None or not o.alive:
        return await cb.answer("Не получилось")
    p.take(k)
    o.add(k)
    p.gave += 1
    await cb.answer(f"Передал {item(k)}")
    await g.lob.dm(bot, o.uid, f"🎁 Подарок от {esc(p.name)}: {item(k)}")
    await g.lob.send(bot, f"🤝 {g.lob.tag(p.uid)} ➜ {g.lob.tag(o.uid)}: {item(k)}")
    await _show(bot, g, p)


# ---------- итоги ----------

def quest_done(p: Player) -> bool:
    return {"radio": p.has("radio"), "money": p.money >= 300, "medkits": p.has("medkit", 2), "builder": p.built >= 3,
            "giver": p.gave >= 3, "hospital": p.hospital >= 3}[p.quest]


def score(p: Player) -> tuple[int, list[str]]:
    pts, why = 0, []
    if p.alive:
        pts += 50 + p.hp // 2
        why.append(f"жив +{50 + p.hp // 2}")
    if quest_done(p):
        pts += QUESTS[p.quest][1]
        why.append(f"задание +{QUESTS[p.quest][1]}")
    if p.built:
        pts += 10 * p.built
        why.append(f"стройка +{10 * p.built}")
    if p.money >= 10:
        pts += p.money // 10
        why.append(f"деньги +{p.money // 10}")
    return pts, why


async def _final(bot: Bot, g: Game) -> None:
    alive = g.alive()
    team = len(alive) * 2 >= len(g.p) and alive
    from bot.economy import store as eco
    head = (f"🌄 <b>Прошло {g.day} дней. {'Вы выжили!' if team else 'Убежище пало.'}</b>\n"
            f"Выжили {len(alive)} из {len(g.p)}. Построено: {len(g.built)} из {len(BUILDINGS)}.")
    ranking = sorted(g.p.values(), key=lambda x: score(x)[0], reverse=True)
    prizes, medals = g.cfg["prize"], ["🥇", "🥈", "🥉"]
    lines = [head, "", "🏆 <b>Личный зачёт</b>"]
    for n, p in enumerate(ranking):
        pts, why = score(p)
        coins = 0
        if n < min(3, len(prizes)) and pts > 0 and len(ranking) >= 2:
            coins += prizes[n]
        if team and p.alive:
            coins += g.cfg["team"]
        if coins:
            await eco.add_coins(p.uid, coins, p.name)
        quest = "✅" if quest_done(p) else "❌"
        state = "" if p.alive else f" 💀 день {p.died_day}"
        lines.append(f"{medals[n] if n < 3 else '▫️'} {g.lob.tag(p.uid)}: <b>{pts}</b>{state} <i>({', '.join(why) or 'ничего'}"
                     f", задание {quest})</i>" + (f" · +{coins} 💵" if coins else ""))
        await store.stat(p.uid, "survival", p.name, won=bool(team and p.alive), score=pts)
    pic = g.stage_pics.get(_stage(g))
    text = "\n".join(lines)
    if pic and len(text) <= 1024:
        await g.lob.send_photo(bot, pic, text)
    else:
        await g.lob.send(bot, text)
    for p in g.p.values():
        await g.lob.dm(bot, p.uid, f"🏁 Игра окончена. Твой результат: <b>{score(p)[0]}</b> очков. Итоги в чате.")
