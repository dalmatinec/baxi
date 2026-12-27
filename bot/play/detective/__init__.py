"""🔍 Кто убийца: детектив на 3-8 игроков.

Сервер сам выбирает убийцу до начала. Нейросеть один раз пишет дело (жертва, подозреваемые, улики,
как всё было) под этого убийцу, дальше ответ не меняется. Если нейросеть недоступна, дело собирается из заготовок.
Раунды (по умолчанию 3 по 1 минуте), в каждом у игрока 2 действия в личке:
  🔎 осмотреть место: улика приходит только тебе, её можно показать чату (+5 очков за каждую показанную)
  ❓ допросить: пишешь вопрос, подозреваемый отвечает в чате в своём характере (убийца врёт по заготовке)
Финал: тайное обвинение в личке (кто и зачем). Очки: убийца +50, мотив +20, первый верный +10.
Развязка из заранее написанной правды, призёры получают монеты Бакси."""

import asyncio
import logging
import random
import time

from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery, InputMediaPhoto, Message

from bot import ai
from bot.play.core import lobby as lb
from bot.play.core import store
from bot.textutil import esc

log = logging.getLogger(__name__)
router = Router(name="play_detective")
ROUTERS = [router]

INFO = {
    "key": "detective", "emoji": "🔍", "title": "Кто убийца", "button": "Детектив",
    "words": {"детектив", "кто убийца", "/detective"}, "min": 3, "max": 8, "time": "около 7 минут",
    "wait": 90, "needs_dm": True,
    "short": "Совершено убийство. Осматриваем места, допрашиваем подозреваемых и вычисляем убийцу.",
    "about": ("Я загадываю преступление: жертва, четыре подозреваемых, улики. Убийца выбран заранее и не меняется. "
              "Вы ищете улики и допрашиваете подозреваемых, а в конце каждый тайно называет убийцу."),
    "rules": ["🕵️ Убийца выбран до начала игры, по ходу он не меняется.",
              "⏱ 3 раунда по минуте, как в мафии. В каждом раунде у тебя 2 действия, они в личке с ботом.",
              "🔎 Осмотреть место: улика приходит только тебе. Можешь показать её чату (+5 очков) или приберечь.",
              "❓ Допросить: пишешь вопрос, подозреваемый отвечает в чате. Убийца врёт, но без противоречий с делом.",
              "💬 Обсуждайте версии прямо в чате.",
              "⚖️ В конце каждый тайно выбирает убийцу и мотив. Убийца +50, мотив +20, кто первым верно +10.",
              "🏆 Призёры получают монеты Бакси."],
    "images": [("men", "👨 Мужчины", "person"), ("women", "👩 Женщины", "person"), ("places", "📍 Места", "title")],
    # запуск из админки: Бакси сам зовёт чат (одна фраза наугад) и объясняет, как играть
    "invite": ["Народ, кто со мной в детектива? 🕵️ Случилось убийство, и убийца среди подозреваемых.",
               "Скучно? Давайте сыграем в детектива 🔍 Дело уже готово, ищу сыщиков.",
               "Кто хочет поймать убийцу? 🕵️ Собираю команду сыщиков прямо сейчас.",
               "Есть свежее дело об убийстве 🔍 Нужны сыщики, кто со мной?"],
    "how": ["1. Жми ✋ Играю под следующим сообщением. Я напишу тебе в личку: там твои улики и ходы.",
            "2. Несколько раундов: осматриваешь места и допрашиваешь подозреваемых. Версии обсуждаем здесь.",
            "3. В конце каждый тайно выбирает убийцу. Угадал: получаешь очки и монеты Бакси."],
}
DEFAULTS = {"on": 1, "rounds": 3, "minutes": 1, "prize": [1000, 500, 250]}
ROUNDS_STEPS, MINUTES_STEPS = (2, 3, 4), (1, 2, 3, 5)   # 28.12: по минуте, как мафия
PRIZE_STEPS = ([500, 250, 100], [1000, 500, 250], [2000, 1000, 500])
ACTIONS = 2
ACCUSE_SECONDS = 60

MEN = ["Арман", "Ерлан", "Данияр", "Тимур", "Сергей", "Марат", "Олжас", "Игорь", "Руслан", "Бауыржан"]
WOMEN = ["Динара", "Жанна", "Айгерим", "Ольга", "Камила", "Асель", "Марина", "Салтанат", "Алия", "Елена"]
JOBS_M = ["шеф-повар", "бизнес-партнёр", "охранник", "водитель", "бухгалтер", "сосед", "племянник", "врач"]
JOBS_W = ["официантка", "жена", "секретарь", "певица", "администратор", "сестра", "врач", "бухгалтер"]
AGES = ["young", "mid", "old"]
SETTINGS_PLACES = [("ресторан на Достык", ["кухня", "кабинет владельца", "зал", "склад"]),
                   ("загородная дача", ["гостиная", "кабинет", "сад", "гараж"]),
                   ("гостиница в центре", ["номер 305", "ресепшен", "бар", "служебная лестница"]),
                   ("ночной клуб", ["VIP-комната", "барная стойка", "гримёрка", "чёрный ход"])]


async def settings() -> dict:
    s = await store.settings("detective", DEFAULTS)
    if not s.get("fast"):   # 28.12: раунды по минуте вместо 5, один раз переводим старые настройки
        s["minutes"], s["fast"] = 1, 1
        await store.save_settings("detective", s)
    return s


def _cycle(steps, cur):
    steps = list(steps)
    return steps[(steps.index(cur) + 1) % len(steps)] if cur in steps else steps[0]


async def admin_view() -> tuple[str, list]:
    s = await settings()
    p = s["prize"]
    text = (f"⚙️ Раундов: <b>{s['rounds']}</b> по <b>{s['minutes']} мин</b>\n"
            f"🏆 Призы монетами: <b>{p[0]} / {p[1]} / {p[2]}</b>")
    rows = [[(f"{'✅ Включён' if s['on'] else '❌ Выключен'}", "pg:s:detective:on"),
             (f"🔁 Раундов: {s['rounds']}", "pg:s:detective:rounds")],
            [(f"⏱ Раунд: {s['minutes']} мин", "pg:s:detective:minutes"), (f"🏆 Призы: {p[0]}",
                                                                          "pg:s:detective:prize")]]
    return text, rows


async def admin_toggle(field: str) -> None:
    s = await settings()
    if field == "on":
        s["on"] = 0 if s["on"] else 1
    elif field == "rounds":
        s["rounds"] = _cycle(ROUNDS_STEPS, s["rounds"])
    elif field == "minutes":
        s["minutes"] = _cycle(MINUTES_STEPS, s["minutes"])
    elif field == "prize":
        s["prize"] = _cycle(PRIZE_STEPS, s["prize"])
    await store.save_settings("detective", s)


def clean(text) -> str:
    text = str(text or "")
    for a, b in (("—", ","), ("–", "-"), ("«", ""), ("»", ""), ('"', ""), ("*", ""), ("_", " ")):
        text = text.replace(a, b)
    return text.strip()


# ---------- дело ----------

async def _cast(rnd: random.Random, avoid: set[str] | None = None) -> list[dict]:
    """4 подозреваемых: портреты из библиотеки (если есть), имена и пол. Имена игроков не берём."""
    avoid = {a.lower() for a in (avoid or set())}
    men = list(await store.images("detective", "men"))
    women = list(await store.images("detective", "women"))
    rnd.shuffle(men)
    rnd.shuffle(women)
    names_m = [n for n in rnd.sample(MEN, len(MEN)) if n.lower() not in avoid]
    names_w = [n for n in rnd.sample(WOMEN, len(WOMEN)) if n.lower() not in avoid]
    taken = {(i["job"] or "").lower() for i in men + women}
    jobs_m = [j for j in rnd.sample(JOBS_M, len(JOBS_M)) if j not in taken]
    jobs_w = [j for j in rnd.sample(JOBS_W, len(JOBS_W)) if j not in taken]
    out = []
    genders = rnd.sample(["m", "m", "w", "w"], 4)
    for g in genders:
        pool = men if g == "m" else women
        img = pool.pop() if pool else None
        out.append({"gender": g, "name": (names_m if g == "m" else names_w).pop(),
                    "age": img["age"] if img and img["age"] else rnd.choice(AGES),
                    "job": img["job"] if img and img["job"] else (jobs_m if g == "m" else jobs_w).pop(),
                    "marks": img["marks"] if img else "", "photo": img["file_id"] if img else None})
    return out


def _who(s: dict) -> str:
    age = store.age_text(s["age"], s["gender"] == "w")
    sep = ", " if str(s["age"]).isdigit() else " "
    text = f"{s['name']}, {age}{sep if age else ''}{s['job']}"
    return text + (f", приметы: {s['marks']}" if s["marks"] else "")


async def make_case(rnd: random.Random | None = None, avoid: set[str] | None = None) -> dict:
    rnd = rnd or random.Random()
    cast = await _cast(rnd, avoid)
    killer = rnd.randrange(4)
    place_img = (await store.pick("detective", "places", 1, rnd)) or [None]
    place_name, spots = rnd.choice(SETTINGS_PLACES)
    if place_img[0] is not None and place_img[0]["title"]:
        place_name = place_img[0]["title"]
    case = None
    if ai.enabled():
        case = await _ai_case(cast, killer, place_name, spots)
    if case is None:
        case = _template_case(cast, killer, place_name, spots, rnd)
    case.update(cast=cast, killer=killer, place_photo=place_img[0]["file_id"] if place_img[0] else None)
    return case


async def _ai_case(cast: list[dict], killer: int, place: str, spots: list[str]) -> dict | None:
    people = "\n".join(f"{k + 1}. {_who(s)}" for k, s in enumerate(cast))
    prompt = (
        "Придумай дело для детективной игры в Telegram-чате, на русском. Место действия: " + place + ".\n"
        "Подозреваемые (имена и описания не меняй):\n" + people + "\n"
        f"Убийца: подозреваемый номер {killer + 1}. Это решено, не меняй.\n"
        "Требования: жертва и обстоятельства правдоподобные, без жестоких подробностей и без 18+. У каждого "
        "подозреваемого свой мотив, алиби и секрет. Убийца лжёт об одном факте (поле lie), остальные невиновны, но "
        "скрывают безобидный секрет. Места осмотра: 4 места внутри локации. Улик ровно 8, по 2 на место. Из них 3 "
        "указывают на убийцу (но не прямо, нужно сопоставить), 3 на других подозреваемых (ложный след) и 2 общие. "
        "Без кавычек, звёздочек и длинных тире. Ответ только JSON:\n"
        '{"title": "Дело о ...", "victim": "имя и кто это, одной фразой", "intro": "2-3 предложения, что случилось", '
        '"spots": ["место 1", "место 2", "место 3", "место 4"], '
        '"suspects": [{"motive": "...", "alibi": "...", "secret": "...", "lie": "..."}, ... ровно 4 в том же порядке], '
        '"clues": [{"spot": 0, "text": "...", "about": 0}, ... ровно 8, spot номер места 0-3, about номер подозреваемого '
        '0-3 или -1], "truth": "как всё было на самом деле, 3-4 предложения"}')
    data = await ai.chat_json_as("game", [{"role": "user", "content": prompt}], max_tokens=1800, temperature=0.9)
    try:
        sus = data["suspects"]
        clues = data["clues"]
        assert isinstance(sus, list) and len(sus) == 4 and isinstance(clues, list) and len(clues) >= 6
        spots_ai = [clean(x) for x in data.get("spots", [])][:4]
        if len(spots_ai) == 4:
            spots = spots_ai
        out_clues = []
        for c in clues[:8]:
            spot = int(c.get("spot", 0)) % 4
            about = int(c.get("about", -1))
            out_clues.append({"spot": spot, "text": clean(c["text"])[:350], "about": about if 0 <= about < 4 else -1})
        if sum(1 for c in out_clues if c["about"] == killer) < 2:
            return None
        return {"title": clean(data.get("title") or "Дело без названия")[:80],
                "victim": clean(data.get("victim"))[:150], "intro": clean(data.get("intro"))[:600],
                "spots": spots, "truth": clean(data.get("truth"))[:900],
                "suspects": [{k: clean(s.get(k))[:250] for k in ("motive", "alibi", "secret", "lie")} for s in sus],
                "clues": out_clues}
    except Exception:
        log.warning("Детектив: нейросеть вернула кривое дело, беру заготовку")
        return None


MOTIVES = ["долг, который жертва требовала вернуть", "ревность", "наследство", "жертва узнала о краже",
           "старая обида из-за увольнения", "шантаж: жертва знала тайну"]
ALIBIS = ["весь вечер на кухне, свидетелей нет", "домой в 23:00 на такси", "в зале с гостями, отлучка на пару минут",
          "на улице покурить, видно было только такси", "в машине, разговор по телефону", "в подсобке, поиск документов"]
SECRETS = ["понемногу брать деньги из кассы", "тайный роман с коллегой", "долги по кредиту",
           "поиски новой работы", "увольнение с прошлой работы", "поддельная справка"]


def _template_case(cast: list[dict], killer: int, place: str, spots: list[str], rnd: random.Random) -> dict:
    motives, alibis, secrets = rnd.sample(MOTIVES, 4), rnd.sample(ALIBIS, 4), rnd.sample(SECRETS, 4)
    k = cast[killer]
    sus = [{"motive": motives[i], "alibi": alibis[i], "secret": secrets[i],
            "lie": alibis[i] if i == killer else ""} for i in range(4)]
    mark = k["marks"].split(",")[0].strip() if k["marks"] else ""
    seen = (f"Свидетель запомнил у двери человека, особая примета: {mark}." if mark else
            f"Свидетель видел у двери человека, по виду {k['job']}.")
    others = [i for i in range(4) if i != killer]
    clues = [
        {"spot": 0, "about": killer, "text": seen},
        {"spot": 1, "about": killer, "text": f"В бумагах жертвы запись: разобраться с тем, что касается мотива: "
                                             f"{motives[killer]}."},
        {"spot": 2, "about": killer, "text": f"Алиби не сходится: {k['name']} говорит {alibis[killer]}, "
                                             f"но камера у входа показывает другое время."},
        {"spot": 0, "about": others[0], "text": f"Найдена записка: {cast[others[0]]['name']} просит вернуть деньги."},
        {"spot": 1, "about": others[1], "text": f"У {cast[others[1]]['name']} на рукаве пятно, похожее на вино."},
        {"spot": 3, "about": others[2], "text": f"{cast[others[2]]['name']} в тот вечер звонил жертве три раза."},
        {"spot": 2, "about": -1, "text": "Окно в соседней комнате было приоткрыто, но следов на подоконнике нет."},
        {"spot": 3, "about": -1, "text": "Часы жертвы остановились в 23:40, стекло разбито."},
    ]
    return {"title": "Дело о смерти хозяина", "victim": "хозяин заведения",
            "intro": f"Место: {place}. Хозяина нашли мёртвым в 23:40. Дверь была заперта изнутри, гости уже "
                     "расходились.",
            "spots": spots, "suspects": sus, "clues": clues,
            "truth": (f"Убийца: {k['name']}. Мотив: {motives[killer]}. Алиби было ложью: камера и свидетель "
                      f"выдали правду.")}


# ---------- игра ----------

class Game:
    def __init__(self, lob: lb.Lobby, cfg: dict, case: dict):
        self.lob, self.cfg, self.case = lob, cfg, case
        self.round = 0
        self.actions = {u: ACTIONS for u in lob.players}
        self.found: dict[int, list[int]] = {u: [] for u in lob.players}
        self.shared: dict[int, int] = {}            # улика → кто показал первым
        self.asking: dict[int, int] = {}            # игрок → кого допрашивает (ждём вопрос)
        self.accuse: dict[int, dict] = {}           # игрок → {"who", "motive", "at"}
        self.phase = "play"
        self.menus: dict[int, int] = {}             # игрок → id сообщения меню в личке
        self.motive_order = random.sample(range(4), 4)
        self.lock = asyncio.Lock()


def _names(g: Game) -> str:
    return ", ".join(s["name"] for s in g.case["cast"])


async def run(bot: Bot, lob: lb.Lobby) -> None:
    cfg = await settings()
    await lob.send(bot, "🔍 Готовлю дело, полминуты...")
    case = await make_case(avoid={n.split()[0] for n in lob.players.values() if n})
    g = Game(lob, cfg, case)
    lob.data["game"] = g
    cast = case["cast"]
    album = [InputMediaPhoto(media=s["photo"], caption=f"{k + 1}. {s['name']}") for k, s in enumerate(cast)
             if s["photo"]]
    if len(album) >= 2:
        try:
            await bot.send_media_group(lob.chat_id, album, message_thread_id=lob.thread)
        except Exception:
            log.debug("Детектив: альбом подозреваемых не ушёл")
    people = "\n".join(f"{k + 1}. <b>{esc(s['name'])}</b>: {esc(_who(s).split(', ', 1)[1])}" for k, s in
                       enumerate(cast))
    spots = ", ".join(case["spots"])
    text = (f"🔍 <b>{esc(case['title'])}</b>\n\n{esc(case['intro'])}\n\n🧍 <b>Подозреваемые</b>\n{people}\n\n"
            f"📍 Где искать: {esc(spots)}\n\n<i>Действия в личке с ботом. Обсуждайте прямо здесь.</i>")
    if case.get("place_photo"):
        await lob.send_photo(bot, case["place_photo"], text[:1020] if len(text) > 1024 else text)
        if len(text) > 1024:
            await lob.send(bot, text)
    else:
        await lob.send(bot, text)
    for r in range(cfg["rounds"]):
        g.round = r + 1
        g.actions = {u: ACTIONS for u in lob.players}
        if r:
            await lob.send(bot, f"🔔 <b>Раунд {g.round} из {cfg['rounds']}</b>. У каждого снова {ACTIONS} действия "
                                f"в личке.")
        for u in lob.players:
            await _menu(bot, g, u, new=True)
        end = time.time() + cfg["minutes"] * 60
        early = 0.0
        while time.time() < end:
            await asyncio.sleep(2)
            if not early and all(v == 0 for v in g.actions.values()) and not g.asking:
                early = time.time() + 20   # все походили: чуть обсудить и дальше
                await lob.send(bot, "⏳ Все сделали ходы. Через 20 секунд следующий шаг, обсуждайте!")
            if early and time.time() >= early:
                break
    await _final(bot, g)


def _menu_text(g: Game, u: int) -> str:
    left = g.actions.get(u, 0)
    found = g.found.get(u, [])
    clues = "\n".join(f"🧩 {k + 1}. {esc(g.case['clues'][i]['text'])}" + (" 📢" if i in g.shared else "")
                      for k, i in enumerate(found)) or "пока нет"
    return (f"🔍 <b>{esc(g.case['title'])}</b>\nРаунд {g.round} из {g.cfg['rounds']} · действий: <b>{left}</b>\n\n"
            f"<b>Твои улики:</b>\n{clues}\n\n<i>Осмотри место или допроси подозреваемого.</i>")


def _menu_kb(g: Game, u: int):
    c = g.lob.chat_id
    spots = [(f"🔎 {s}", f"dt:l:{c}:{k}") for k, s in enumerate(g.case["spots"])]
    per = 2 if all(len(s) <= 12 for s in g.case["spots"]) else 1   # длинные места по одному в ряд, чтобы не обрезались
    sus = [(f"❓ {s['name']}", f"dt:q:{c}:{k}") for k, s in enumerate(g.case["cast"])]
    rows = [spots[i:i + per] for i in range(0, 4, per)] + [sus[i:i + 2] for i in range(0, 4, 2)]
    share = [i for i in g.found.get(u, []) if i not in g.shared]
    if share:
        rows.append([("📢 Показать улику чату", f"dt:sm:{c}")])
    return lb.kb(rows)


async def _menu(bot: Bot, g: Game, u: int, new: bool = False) -> None:
    text, markup = _menu_text(g, u), _menu_kb(g, u)
    mid = g.menus.get(u)
    if mid and not new:
        try:
            await bot.edit_message_text(text, chat_id=u, message_id=mid, parse_mode="HTML", reply_markup=markup)
            return
        except Exception as exc:
            if "not modified" in str(exc):
                return
    try:
        msg = await bot.send_message(u, text, parse_mode="HTML", reply_markup=markup)
        g.menus[u] = msg.message_id
    except Exception:
        log.debug("Детектив: личка игрока %s закрыта", u)


def _game(cb_or_chat) -> Game | None:
    try:
        cid = int(cb_or_chat.data.split(":")[2]) if hasattr(cb_or_chat, "data") else int(cb_or_chat)
        lob = lb.get(cid)
    except (ValueError, IndexError):
        return None
    return lob.data.get("game") if lob and lob.key == "detective" else None


async def _spend(cb: CallbackQuery, g: Game) -> bool:
    u = cb.from_user.id
    if g is None or g.phase != "play":
        await cb.answer("Сейчас не время для этого", show_alert=True)
        return False
    if u not in g.actions:
        await cb.answer("Ты не в этой игре")
        return False
    if g.actions[u] <= 0:
        await cb.answer("Действия в этом раунде закончились. Обсуждай в чате и жди следующий раунд", show_alert=True)
        return False
    return True


@router.callback_query(F.data.startswith("dt:l:"))
async def cb_look(cb: CallbackQuery, bot: Bot) -> None:
    g = _game(cb)
    if not await _spend(cb, g):
        return
    u, spot = cb.from_user.id, int(cb.data.split(":")[3])
    async with g.lock:
        here = [i for i, c in enumerate(g.case["clues"]) if c["spot"] == spot and i not in g.found[u]]
        if not here:
            return await cb.answer("Здесь больше ничего нет. Попробуй другое место", show_alert=True)
        i = here[0]
        g.found[u].append(i)
        g.actions[u] -= 1
    await cb.answer("🧩 Нашёл улику!")
    await bot.send_message(u, f"🧩 <b>{esc(g.case['spots'][spot])}</b>\n\n{esc(g.case['clues'][i]['text'])}\n\n"
                              "<i>Её видишь только ты. Показать чату: +5 очков.</i>", parse_mode="HTML",
                           reply_markup=lb.kb([[("📢 Показать чату", f"dt:sh:{g.lob.chat_id}:{i}")]]))
    await _menu(bot, g, u, new=True)


@router.callback_query(F.data.startswith("dt:sm:"))
async def cb_share_menu(cb: CallbackQuery) -> None:
    g = _game(cb)
    u = cb.from_user.id
    if g is None or u not in g.found:
        return await cb.answer()
    items = [i for i in g.found[u] if i not in g.shared]
    if not items:
        return await cb.answer("Нечего показывать")
    await cb.answer()
    rows = [[(f"📢 Улика {g.found[u].index(i) + 1}", f"dt:sh:{g.lob.chat_id}:{i}") for i in items[k:k + 2]]
            for k in range(0, len(items), 2)]
    await cb.message.answer("Какую улику показать чату?", reply_markup=lb.kb(rows))


@router.callback_query(F.data.startswith("dt:sh:"))
async def cb_share(cb: CallbackQuery, bot: Bot) -> None:
    g = _game(cb)
    u, i = cb.from_user.id, int(cb.data.split(":")[3])
    if g is None or u not in g.found or i not in g.found[u]:
        return await cb.answer("Игра уже закончилась")
    if i in g.shared:
        return await cb.answer("Эту улику уже показали")
    g.shared[i] = u
    await cb.answer("📢 Показал чату, +5 очков")
    clue = g.case["clues"][i]
    await g.lob.send(bot, f"📢 Улика от {g.lob.tag(u)} ({esc(g.case['spots'][clue['spot']])}):\n\n"
                          f"🧩 {esc(clue['text'])}")
    try:
        await cb.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await _menu(bot, g, u)


@router.callback_query(F.data.startswith("dt:q:"))
async def cb_ask(cb: CallbackQuery, bot: Bot) -> None:
    g = _game(cb)
    if not await _spend(cb, g):
        return
    u, k = cb.from_user.id, int(cb.data.split(":")[3])
    g.asking[u] = k
    await cb.answer()
    await bot.send_message(u, f"❓ Что спросить у <b>{esc(g.case['cast'][k]['name'])}</b>? Напиши вопрос одним "
                              "сообщением. Ответ прозвучит в чате.", parse_mode="HTML")


def _asking(message: Message) -> bool:
    if message.chat.type != "private" or not message.from_user:
        return False
    for lob in lb.ACTIVE.values():
        g = lob.data.get("game")
        if isinstance(g, Game) and message.from_user.id in g.asking:
            return True
    return False


@router.message(F.text, _asking)
async def on_question(message: Message, bot: Bot) -> None:
    u = message.from_user.id
    g = next(lob.data["game"] for lob in lb.ACTIVE.values() if isinstance(lob.data.get("game"), Game)
             and u in lob.data["game"].asking)
    k = g.asking.pop(u)
    if g.phase != "play" or g.actions.get(u, 0) <= 0:
        return await message.answer("Раунд закончился, вопрос не засчитан.")
    g.actions[u] -= 1
    q = clean(message.text)[:300]
    await message.answer("✅ Спросил. Ответ смотри в чате.")
    answer = await _reply(g, k, q)
    s = g.case["cast"][k]
    await g.lob.send(bot, f"🕵️ {g.lob.tag(u)} ➜ <b>{esc(s['name'])}</b>: {esc(q)}\n\n"
                          f"🗣 <b>{esc(s['name'])}</b>: {esc(answer)}")
    await _menu(bot, g, u, new=True)


async def _reply(g: Game, k: int, question: str) -> str:
    s, d = g.case["cast"][k], g.case["suspects"][k]
    guilty = k == g.case["killer"]
    role = (f"Ты убийца, но скрываешь это. Придерживайся своей лжи: {d['lie'] or d['alibi']}. Не признавайся, "
            "можешь нервничать или переводить тему.") if guilty else \
        ("Ты невиновен и говоришь правду о деле, но свой секрет выдаёшь, только если прямо прижали.")
    prompt = (f"Детективная игра. Дело: {g.case['title']}. {g.case['intro']} Жертва: {g.case['victim']}.\n"
              f"Ты {_who(s)}. Твой мотив (о нём молчишь, если не спросили прямо): {d['motive']}. Алиби: {d['alibi']}. "
              f"Секрет: {d['secret']}.\n{role}\nДругие подозреваемые: {_names(g)}.\n"
              f"Вопрос детектива: {question}\nОтветь от первого лица, 1-3 коротких предложения, живо и в характере, "
              "по-русски. Без кавычек, звёздочек и длинных тире. Не выдумывай новых улик.")
    text = await ai.chat_as("game", [{"role": "user", "content": prompt}], max_tokens=200, temperature=0.9)
    if text:
        return clean(text)[:500]
    said = "сказала" if s["gender"] == "w" else "сказал"
    return f"Я же {said}: {d['lie'] if guilty and d['lie'] else d['alibi']}. Больше мне нечего добавить."


# ---------- финал ----------

async def _final(bot: Bot, g: Game) -> None:
    g.phase = "accuse"
    await g.lob.send(bot, f"⚖️ <b>Время обвинения!</b>\nВ личке выберите убийцу и мотив. На это "
                          f"{ACCUSE_SECONDS // 60} мин {ACCUSE_SECONDS % 60} сек.")
    c = g.lob.chat_id
    rows = [[(f"🔪 {s['name']}", f"dt:a:{c}:{k}") for k, s in enumerate(g.case["cast"])][i:i + 2] for i in (0, 2)]
    for u in g.lob.players:
        try:
            await bot.send_message(u, "⚖️ <b>Кто убийца?</b> Выбирай, менять нельзя.", parse_mode="HTML",
                                   reply_markup=lb.kb(rows))
        except Exception:
            pass
    end = time.time() + ACCUSE_SECONDS
    while time.time() < end and any("motive" not in g.accuse.get(u, {}) for u in g.lob.players):
        await asyncio.sleep(2)
    g.phase = "done"
    await _reveal(bot, g)


@router.callback_query(F.data.startswith("dt:a:"))
async def cb_accuse(cb: CallbackQuery) -> None:
    g = _game(cb)
    u = cb.from_user.id
    if g is None or g.phase != "accuse" or u not in g.lob.players:
        return await cb.answer("Обвинение уже закрыто")
    if u in g.accuse:
        return await cb.answer("Ты уже выбрал")
    k = int(cb.data.split(":")[3])
    g.accuse[u] = {"who": k, "at": time.time()}
    await cb.answer()
    c = g.lob.chat_id
    listing = "\n".join(f"{n + 1}. {esc(g.case['suspects'][m]['motive'])}" for n, m in enumerate(g.motive_order))
    opts = [(f"{n + 1}", f"dt:m:{c}:{m}") for n, m in enumerate(g.motive_order)]
    await cb.message.edit_text(f"🔪 Обвинение: <b>{esc(g.case['cast'][k]['name'])}</b>\n\n<b>Какой был мотив?</b>\n"
                               f"{listing}\n\nНажми номер:", parse_mode="HTML",
                               reply_markup=lb.kb([opts[:2], opts[2:]]))


@router.callback_query(F.data.startswith("dt:m:"))
async def cb_motive(cb: CallbackQuery) -> None:
    g = _game(cb)
    u = cb.from_user.id
    if g is None or g.phase != "accuse" or u not in g.accuse or "motive" in g.accuse[u]:
        return await cb.answer("Уже записал")
    g.accuse[u]["motive"] = int(cb.data.split(":")[3])
    await cb.answer("✅ Записал")
    await cb.message.edit_text("✅ Обвинение записано. Развязка в чате.")


def scores(g: Game) -> dict[int, tuple[int, list[str]]]:
    killer = g.case["killer"]
    right = sorted((a["at"], u) for u, a in g.accuse.items() if a["who"] == killer)
    first = right[0][1] if right else None
    out = {}
    for u in g.lob.players:
        pts, why = 0, []
        a = g.accuse.get(u)
        if a and a["who"] == killer:
            pts += 50
            why.append("убийца +50")
            if a.get("motive") == killer:
                pts += 20
                why.append("мотив +20")
            if u == first:
                pts += 10
                why.append("первый +10")
        sh = sum(1 for x in g.shared.values() if x == u)
        if sh:
            pts += 5 * sh
            why.append(f"улики +{5 * sh}")
        out[u] = (pts, why)
    return out


async def _reveal(bot: Bot, g: Game) -> None:
    k = g.case["killer"]
    s = g.case["cast"][k]
    await g.lob.send(bot, f"🎭 <b>Развязка</b>\n\n{esc(g.case['truth'])}\n\n🔪 Убийца: <b>{esc(s['name'])}</b>\n"
                          f"💭 Мотив: {esc(g.case['suspects'][k]['motive'])}")
    await asyncio.sleep(2)
    sc = scores(g)
    ranking = sorted(g.lob.players, key=lambda u: sc[u][0], reverse=True)
    from bot.economy import store as eco
    prizes, medals = g.cfg["prize"], ["🥇", "🥈", "🥉"]
    lines = ["🏆 <b>Детективы</b>"]
    for n, u in enumerate(ranking):
        pts, why = sc[u]
        a = g.accuse.get(u)
        guess = f"версия: {esc(g.case['cast'][a['who']]['name'])}" if a else "без обвинения"
        prize = ""
        if n < min(3, len(prizes)) and pts > 0 and len(ranking) >= 2:
            await eco.add_coins(u, prizes[n], g.lob.name(u))
            prize = f" · +{prizes[n]} 💵"
        lines.append(f"{medals[n] if n < 3 else '▫️'} {g.lob.tag(u)}: <b>{pts}</b> <i>({guess}"
                     f"{', ' + ', '.join(why) if why else ''})</i>{prize}")
        await store.stat(u, "detective", g.lob.name(u), won=bool(a and a["who"] == k), score=pts)
    await g.lob.send(bot, "\n".join(lines))
