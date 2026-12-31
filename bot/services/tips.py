"""Подсказки Бакси: пару раз в день в живых чатах Бакси сам рассказывает о фишках в своём стиле
(«а ты знал, что…»), иногда с кнопкой в личку. Подсказки и частоту владелец меняет: /admin → Реклама → 💡 Подсказки.

Хранятся в kv «tips» списком {"html", "buttons"}: кнопки в формате рекламы, в ссылке можно писать {bot},
бот подставит свой юзернейм (https://t.me/{bot}?start=look откроет оформление профиля).
Когда: раз в N часов (по умолчанию 2, меняется в админке) с 12 до 22, только если в чате писали последние полчаса,
но не в разгар разговора (последняя реплика минимум 3 минуты назад), не в тихие часы и не во время «помолчи».
Подсказки про игры только где включены игры. По кругу, без повторов подряд."""

import json
import logging
import time
from datetime import datetime

from aiogram import Bot

from bot import config, db, presets

log = logging.getLogger(__name__)

REF_TIP = {"html": "💸 Зарабатывай с Бакси: <b>30%</b> с каждой оплаты по твоей ссылке. Ссылка в личке у бота",
           "buttons": [[["💸 Получить ссылку", "https://t.me/{bot}?start=ref", "success"]]], "main": True}
TR_TIP = {"html": "🌐 Не понял сообщение? Ответь на него словом <b>переведи</b>, и я переведу на русский. "
                  "Можно и <b>переведи на английский</b>. Казахский без казахских букв тоже пойму и покажу правильными буквами",
          "buttons": [], "paid": True}
# 29.12: семья, дома, дуэль и топ пар (eco: только где включены Монеты и Жизнь)
FAMILY_TIPS = [
    {"html": "👨‍👩‍👧 Женись прямо в чате: <b>/marry</b> ответом на сообщение. Брак один на все чаты, "
             "карточка семьи: напиши <b>семья</b>", "buttons": [], "eco": True},
    {"html": "🏠 Детям и питомцам нужен дом. Купи его: <b>/house</b>. Чем дороже дом, тем больше мест, "
             "а Частный дом, Вилла и Особняк дают прибавку к доходу", "buttons": [], "eco": True},
    {"html": "⚔️ Сразись в кости: ответь сопернику <b>/dice 1000</b>. Оба кидаете 🎲, у кого больше, "
             "тот забирает банк", "buttons": [], "eco": True},
    {"html": "💍 Кто дольше всех вместе? Напиши <b>браки</b>: топ-10 пар этого чата и всех чатов", "buttons": [],
     "eco": True},
    {"html": "🏦 Боишься, что ограбят? Напиши <b>сейф 500к</b>: из сейфа не украдут. А <b>сутки 1кк</b> "
             "даст +15% за 24 ч. Всё о банке: <b>банк</b>", "buttons": [], "eco": True},
]
# 30.12: машины, гонки и своё (cars: только когда машины включены для всех, и где включены Монеты и Жизнь)
CARS_TIPS = [
    {"html": "🚘 В Автосалоне 10 машин: от ВАЗ 2107 до Rolls-Royce. Лучшая даёт прибавку к зарплате. "
             "Покажи свою: <b>авто</b>, весь гараж: <b>гараж</b>",
     "buttons": [[["🚘 Автосалон", "https://t.me/{bot}?start=cars", "success"]]], "eco": True, "cars": True},
    {"html": "🏁 Гонки на монеты: напиши <b>гонка 10к</b>, до 6 человек. Ответом на сообщение: дуэль. "
             "В игре рулишь сам, от первого лица", "buttons": [], "eco": True, "cars": True, "race": True},
    {"html": "💎 Хочешь машину или дом, каких больше нет ни у кого? Своё название и свой стикер: "
             "Автосалон → 💎 Своя машина",
     "buttons": [[["💎 Своя машина", "https://t.me/{bot}?start=cars", "success"]]], "eco": True, "cars": True},
]
# 2026-12: старые подсказки убраны, теперь про игры и новые фишки (см. load: один раз заменяет список)
DEFAULT = [
    {"html": "⚔️ Хотите поспорить? Напиши <b>спор дня</b>, и я устрою голосование. Через час объявлю, кто победил",
     "buttons": [], "spor": True},
    {"html": "💌 Хочешь анонимно признаться кому-то из чата? Напиши мне в личку слово <b>валентинка</b>. "
             "Кто отправил, не узнает никто",
     "buttons": [[["💌 Валентинка", "https://t.me/{bot}?start=val", "success"]]]},
    {"html": "🔮 Гороскоп на сегодня: общее, любовь, деньги и работа. Просто напиши <b>гороскоп</b>", "buttons": []},
    REF_TIP,
    TR_TIP,
    *FAMILY_TIPS,
    *CARS_TIPS,
]
TIPS_VERSION = "v4"
QUIET_GAP = 3 * 60       # не влезаем посреди разговора: последняя реплика человека была минимум 3 минуты назад
FROM_HOUR, TO_HOUR = 12, 22
ACTIVE = 30 * 60         # «живой» чат: писали за последние полчаса


async def load() -> list[dict]:
    if await db.kv_get("tips_version") != TIPS_VERSION:   # новый набор подсказок: старые убираем один раз
        await db.kv_set("tips", json.dumps(DEFAULT, ensure_ascii=False))
        await db.kv_set("tips_version", TIPS_VERSION)
    raw = await db.kv_get("tips")
    if raw and ("аукцион" in raw or "/play" in raw or "детектив" in raw or "последний день" in raw.lower()):
        try:   # 28.12: большие игры удалены, их подсказки тоже
            raw = json.dumps([t for t in json.loads(raw) if not any(w in t.get("html", "").lower() for w in (
                "аукцион", "/play", "детектив", "последний день", "кто убийца"))], ensure_ascii=False)
            await db.kv_set("tips", raw)
        except ValueError:
            pass
    if raw and "а Дом, Вилла и Особняк" in raw:   # 30.12: новые дома
        raw = raw.replace("а Дом, Вилла и Особняк", "а Частный дом, Вилла и Особняк")
        await db.kv_set("tips", raw)
    if raw and "<b>игры</b> или /games" in raw:   # 27.12.2026: слово «игры» и /games больше не про большие игры
        raw = raw.replace("напиши <b>игры</b> или /games", "напиши /games")
        await db.kv_set("tips", raw)
    if raw and await db.kv_get("tip_family") == "1" and await db.kv_get("tip_bank") != "1":   # 29.12: банк
        try:
            have = json.loads(raw)
            raw = json.dumps(have + [dict(FAMILY_TIPS[-1])], ensure_ascii=False)
            await db.kv_set("tips", raw)
        except ValueError:
            pass
        await db.kv_set("tip_bank", "1")
    if raw and await db.kv_get("tip_family") != "1":   # 29.12: подсказки про семью, дома, кости и топ пар
        try:
            have = json.loads(raw)
            raw = json.dumps(have + [dict(t) for t in FAMILY_TIPS if t["html"] not in {x.get("html") for x in have}],
                             ensure_ascii=False)
            await db.kv_set("tips", raw)
            await db.kv_set("tip_family", "1")
            await db.kv_set("tip_bank", "1")   # банк уже среди этих подсказок
        except ValueError:
            pass
    if raw and await db.kv_get("tip_cars") != "1":   # 30.12: машины, гонки, своё
        try:
            have = json.loads(raw)
            raw = json.dumps(have + [dict(t) for t in CARS_TIPS if t["html"] not in {x.get("html") for x in have}],
                             ensure_ascii=False)
            await db.kv_set("tips", raw)
            await db.kv_set("tip_cars", "1")
        except ValueError:
            pass
    if raw and "<b>гонка 10к</b>" in raw and await db.kv_get("tip_race_flag") != "1":   # 30.12: гонки отдельным тумблером
        try:
            items = json.loads(raw)
            for t in items:
                if "<b>гонка 10к</b>" in t.get("html", ""):
                    t["race"] = True
            raw = json.dumps(items, ensure_ascii=False)
            await db.kv_set("tips", raw)
            await db.kv_set("tip_race_flag", "1")
        except ValueError:
            pass
    if raw and "<b>транслит</b>" in raw and await db.kv_get("tip_translit_gone") != "1":   # 31.12: транслит слит с «переведи»
        raw = raw.replace("Можно и <b>переведи на английский</b>, а <b>транслит</b> исправит казахский без казахских букв", "Можно и <b>переведи на английский</b>. Казахский без казахских букв тоже пойму и покажу правильными буквами")
        await db.kv_set("tips", raw)
        await db.kv_set("tip_translit_gone", "1")
    if raw and "<b>переведи</b>" not in raw and await db.kv_get("tip_translate") != "1":   # 28.12: 🌐 переводчик
        try:
            raw = json.dumps(json.loads(raw) + [dict(TR_TIP)], ensure_ascii=False)
            await db.kv_set("tips", raw)
            await db.kv_set("tip_translate", "1")
        except ValueError:
            pass
    if raw and "start=ref" not in raw and await db.kv_get("tip_ref") != "1":   # 💸 рефералка: добавить один раз
        try:
            items = json.loads(raw) + [dict(REF_TIP)]
            raw = json.dumps(items, ensure_ascii=False)
            await db.kv_set("tips", raw)
        except ValueError:
            pass
    await db.kv_set("tip_ref", "1")
    try:
        return json.loads(raw) if raw else [dict(t) for t in DEFAULT]
    except ValueError:
        return [dict(t) for t in DEFAULT]


async def save(items: list[dict]) -> None:
    await db.kv_set("tips", json.dumps(items, ensure_ascii=False))
    await db.kv_set("tips_version", TIPS_VERSION)


async def chosen_chats() -> set[int]:
    """Чаты, куда слать подсказки. Пусто: во все живые чаты."""
    raw = await db.kv_get("tips_chats")
    try:
        return {int(x) for x in json.loads(raw)} if raw else set()
    except ValueError:
        return set()


async def every_hours() -> int:
    """Раз в сколько часов подсказка в одном чате, 0: выключены."""
    return int(await db.kv_get("tips_every_h", "2") or 2)


def _with_bot(buttons: list, username: str) -> list:
    return [[[b[0], b[1].replace("{bot}", username), *b[2:]] for b in row] for row in buttons or []]


async def send(bot: Bot, chat, tip: dict) -> None:
    """Подсказка в чат: текст (обычные эмодзи из пака станут премиум), картинка, видео или гифка, кнопки."""
    from bot.services import ads, emoji
    from bot.services.out import say
    me = await bot.me()
    markup = ads.markup(_with_bot(tip.get("buttons") or [], me.username or ""))
    kind, file_id = tip.get("media_kind", ""), tip.get("file_id", "")
    if not kind:
        await say(bot, chat["chat_id"], tip["html"], markup=markup)
        return
    caption = emoji.decorate(tip["html"])[:1024] or None
    send_media = {"photo": bot.send_photo, "video": bot.send_video, "gif": bot.send_animation}[kind]
    await send_media(chat["chat_id"], file_id, caption=caption, parse_mode="HTML", reply_markup=markup)


async def tick(bot: Bot) -> None:
    """Раз в N часов (по умолчанию 2) в каждом живом чате следующая подсказка по кругу."""
    hours = await every_hours()
    if hours <= 0:
        return
    now = time.time()
    hour = datetime.now(config.TZ).hour
    if not FROM_HOUR <= hour < TO_HOUR:
        return
    from bot.services import talk, voice, websearch
    items = await load()
    search_on = bool((await websearch.settings())["on"])
    from bot import ai
    from bot.services import openrouter as orr
    ocfg = await orr.settings()
    draw_on, vision_on = orr.available() and ocfg["draw_on"], orr.available() and ocfg["vision_on"]
    if not items:
        return
    only = await chosen_chats()
    try:   # 🚘 подсказки про машины только когда машины включены для всех
        from bot.cars import logic as cars_logic
        cars_on = await cars_logic.is_public()
        race_on = cars_on and await cars_logic.race_public()
    except ImportError:
        cars_on = race_on = False
    for chat in await db.list_chats():
        if not chat["approved"] or (only and chat["chat_id"] not in only):
            continue
        quiet_for = now - talk.LAST_HUMAN.get(chat["chat_id"], 0)
        from bot.economy import hooks as eco_hooks
        eco_on = eco_hooks.enabled(chat)
        if quiet_for > ACTIVE or quiet_for < QUIET_GAP:
            continue   # чат уснул или прямо сейчас идёт разговор: не мешаем
        if presets.in_quiet(hour, chat["quiet_from"], chat["quiet_to"]) or chat["quiet_until"] > now:
            continue
        key = f"tips_last_{chat['chat_id']}"
        if now - float(await db.kv_get(key, "0") or 0) < hours * 3600:
            continue
        pool = [t for t in items if (not t.get("voice") or voice.enabled(chat)) and (not t.get("paid") or not chat["free"])
                and (not t.get("games") or (chat["games"] and not chat["free"])) and (not t.get("spor") or (chat["spor"] and not chat["free"]))
                and (not t.get("news") or chat["news"]) and (not t.get("search") or search_on)
                and (not (t.get("draw") or t.get("vision")) or ai.gate is None or ai.gate(chat))
                and (not t.get("draw") or (draw_on and chat["draw"])) and (not t.get("vision") or vision_on)
                and (not t.get("main") or (config.IS_MAIN and not config.LITE))
                and (not t.get("eco") or eco_on) and (not t.get("cars") or cars_on)
                and (not t.get("race") or race_on)]
        if not pool:
            continue
        idx = int(await db.kv_get(f"tips_idx_{chat['chat_id']}", "0") or 0)
        await db.kv_set(key, str(now))
        await db.kv_set(f"tips_idx_{chat['chat_id']}", str(idx + 1))
        try:
            await send(bot, chat, pool[idx % len(pool)])
        except Exception as exc:
            log.info("Подсказка в %s не ушла: %s", chat["chat_id"], exc)
