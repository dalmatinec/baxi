"""Подсказки Бакси: пару раз в день в живых чатах Бакси сам рассказывает о фишках в своём стиле
(«а ты знал, что…»), иногда с кнопкой в личку. Подсказки и частоту владелец меняет: /admin → Реклама → 💡 Подсказки.

Хранятся в kv «tips» списком {"html", "buttons"}: кнопки в формате рекламы, в ссылке можно писать {bot},
бот подставит свой юзернейм (https://t.me/{bot}?start=look откроет оформление профиля).
Когда: от 12 до 22 часов, в случайные минуты (у каждого чата свои), только если в чате писали последние полчаса,
не в тихие часы и только где включены деньги и Жизнь. По кругу, без повторов подряд."""

import json
import logging
import random
import time
from datetime import datetime

from aiogram import Bot

from bot import config, db, presets

log = logging.getLogger(__name__)

DEFAULT = [
    {"html": "🤔 А ты знал, что в профиль можно поставить свой стикер? Его увидят все, когда откроешь кошелёк",
     "buttons": [[["🖼 Поставить стикер", "https://t.me/{bot}?start=look", "success"]]]},
    {"html": "😎 Хочешь ник с премиум-эмодзи, как у королей чата? Делается за минуту",
     "buttons": [[["✨ Свой ник", "https://t.me/{bot}?start=look"]]]},
    {"html": "💍 Скучно одному? Ответь на сообщение командой /marry, и устроим свадьбу на весь чат", "buttons": []},
    {"html": "🏠 Без дома ни детей, ни кота. Дома и животные в магазине",
     "buttons": [[["🛒 Магазин", "https://t.me/{bot}?start=shop"]]]},
    {"html": "🎁 Бонус дня сам себя не заберёт. Пиши /bonus, каждый день подряд он больше", "buttons": []},
    {"html": "🎙 Лень печатать? Кидай голосовое, я пойму. А ответишь на голосовое словом текст, расшифрую",
     "buttons": [], "voice": True},
]
FROM_HOUR, TO_HOUR = 12, 22
WINDOW = 120 * 60        # если в минуту подсказки чат молчал, ждём оживления ещё 2 часа
ACTIVE = 30 * 60         # «живой» чат: писали за последние полчаса


async def load() -> list[dict]:
    raw = await db.kv_get("tips")
    if not raw:
        return [dict(t) for t in DEFAULT]
    try:
        return json.loads(raw)
    except ValueError:
        return [dict(t) for t in DEFAULT]


async def save(items: list[dict]) -> None:
    await db.kv_set("tips", json.dumps(items, ensure_ascii=False))


async def per_day() -> int:
    return int(await db.kv_get("tips_per_day", "2") or 2)


def slots(chat_id: int, day: str, n: int) -> list[float]:
    """Во сколько сегодня подсказки в этом чате: n случайных моментов между 12 и 22 часами, у каждого чата свои."""
    rnd = random.Random(f"tips:{chat_id}:{day}")
    base = datetime.now(config.TZ).replace(hour=FROM_HOUR, minute=0, second=0, microsecond=0).timestamp()
    span = (TO_HOUR - FROM_HOUR) * 3600
    return sorted(base + rnd.uniform(0, span) for _ in range(n))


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
    n = await per_day()
    if n <= 0:
        return
    now = time.time()
    hour = datetime.now(config.TZ).hour
    if not FROM_HOUR <= hour < TO_HOUR + 2:
        return
    from bot.services import talk, voice
    items = await load()
    if not items:
        return
    day = db.today()
    for chat in await db.list_chats():
        if not chat["approved"] or not chat["shop"]:
            continue
        if now - talk.LAST_HUMAN.get(chat["chat_id"], 0) > ACTIVE:
            continue
        if presets.in_quiet(hour, chat["quiet_from"], chat["quiet_to"]) or chat["quiet_until"] > now:
            continue
        key = f"tips_sent_{chat['chat_id']}"
        sent_day, sent = (await db.kv_get(key, ":0")).split(":")
        sent = int(sent) if sent_day == day else 0
        due = [s for s in slots(chat["chat_id"], day, n) if s <= now <= s + WINDOW]
        passed = len([s for s in slots(chat["chat_id"], day, n) if s <= now])
        if sent >= n or not due or sent >= passed:
            continue
        pool = [t for t in items if not t.get("voice") or voice.enabled(chat)]
        if not pool:
            continue
        idx = int(await db.kv_get(f"tips_idx_{chat['chat_id']}", "0") or 0)
        tip = pool[idx % len(pool)]
        await db.kv_set(key, f"{day}:{sent + 1}")
        await db.kv_set(f"tips_idx_{chat['chat_id']}", str(idx + 1))
        try:
            await send(bot, chat, tip)
        except Exception as exc:
            log.info("Подсказка в %s не ушла: %s", chat["chat_id"], exc)
