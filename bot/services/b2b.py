"""Общение с другими ботами (например, Бакси и Карамелька в одном чате).

Telegram показывает ботам сообщения других ботов только в режиме Bot-to-Bot Communication (включается в
@BotFather у каждого бота), и в группе бот должен быть админом с выключенным Group Privacy. Тогда сообщение
другого бота приходит как обычное. Чужих ботов мы по-прежнему не видим: только «ботов-друзей» из списка
владельца (/admin → 🧠 ИИ и голос → 🤝 Боты-друзья), хранится в kv «friend_bots».

Защита от бесконечного диалога (kv «b2b_cfg», меняется в той же админке):
- отвечаем другу, если он ответил нам, назвал по имени, или иногда сами (30%);
- разговор между ботами не длиннее N сообщений (по умолчанию 3), на последнее ставим реакцию, потом пауза;
- не больше K ответов другу в день на чат; только пока в чате есть живые люди (писали за полчаса);
- другу только текстом, голосом нет; в чатах без ИИ только реакции.
Чтобы не дублировать друг друга (приветствия, вопрос дня, погода, расшифровка): my_turn() по очереди."""

import json
import random
import time

from aiogram import Bot

from bot import db

DEFAULTS = {"on": 1, "turns": 3, "pause_min": 15, "day_cap": 100}
TURN_STEPS = (2, 3, 5)
PAUSE_STEPS = (5, 15, 30)
CAP_STEPS = (30, 100, 300, 0)      # 0: без лимита
JUMP_CHANCE = 0.3                  # отвечаем другу, даже если он писал не нам
HUMANS_ACTIVE = 30 * 60            # «живые люди в чате»: писали за последние полчаса
CONV_IDLE = 10 * 60                # тишина между ботами дольше: разговор начинается заново
PRESENT_TTL = 3600

_conv: dict[int, dict] = {}        # чат → {"n": сообщений в разговоре, "last": когда, "pause_until": до когда}
_day: dict[int, tuple[str, int]] = {}   # чат → (день, ответов другу)
_present: dict[int, tuple[float, dict | None]] = {}   # чат → (когда проверили, друг или None)
_cfg: dict = dict(DEFAULTS)
_friends: list[dict] = []
_loaded = False


async def load() -> None:
    global _cfg, _friends, _loaded
    try:
        saved = json.loads(await db.kv_get("b2b_cfg", "{}") or "{}")
    except ValueError:
        saved = {}
    _cfg = {**DEFAULTS, **{k: v for k, v in saved.items() if k in DEFAULTS}}
    try:
        _friends = json.loads(await db.kv_get("friend_bots", "[]") or "[]")
    except ValueError:
        _friends = []
    _loaded = True


async def _ensure() -> None:
    if not _loaded:
        await load()


async def cfg() -> dict:
    await _ensure()
    return dict(_cfg)


async def set_cfg(**changes) -> None:
    await _ensure()
    _cfg.update({k: v for k, v in changes.items() if k in DEFAULTS})
    await db.kv_set("b2b_cfg", json.dumps(_cfg))


async def friends() -> list[dict]:
    await _ensure()
    return [dict(f) for f in _friends]


async def save_friends(items: list[dict]) -> None:
    global _friends
    _friends = items
    _present.clear()
    await db.kv_set("friend_bots", json.dumps(items, ensure_ascii=False))


async def friend_of(user) -> dict | None:
    """Это бот-друг? По ID или юзернейму. Увидели по юзернейму впервые: запоминаем его ID."""
    if not user or not user.is_bot:
        return None
    await _ensure()
    uname = (user.username or "").lower()
    for f in _friends:
        if f.get("id") == user.id or (uname and f.get("username", "").lower() == uname):
            if not f.get("id"):
                f["id"] = user.id
                await save_friends(_friends)
            return f
    return None


async def present(bot: Bot, chat_id: int) -> dict | None:
    """Бот-друг сейчас в этом чате? Проверяем у Telegram раз в час."""
    await _ensure()
    cached = _present.get(chat_id)
    if cached and time.time() - cached[0] < PRESENT_TTL:
        return cached[1]
    found = None
    for f in _friends:
        if not f.get("id"):
            continue
        try:
            member = await bot.get_chat_member(chat_id, f["id"])
            if member.status not in ("left", "kicked"):
                found = f
                break
        except Exception:
            continue
    _present[chat_id] = (time.time(), found)
    return found


async def my_turn(bot: Bot, chat_id: int, key: int) -> bool:
    """Кто из двух ботов делает общее дело (приветствие, вопрос дня, погода): по очереди, без договорённостей.
    Друга в чате нет: всегда мы. Есть: у бота с меньшим ID чётные ключи, у второго нечётные."""
    f = await present(bot, chat_id)
    if not f:
        return True
    first = bot.id < f["id"]
    return (key % 2 == 0) == first


def on_human(chat_id: int) -> None:
    """Написал человек: разговор ботов начинается заново."""
    c = _conv.get(chat_id)
    if c:
        c["n"] = 0


def about_cached(chat_id: int) -> str:
    """Строка для нейросети: кто этот бот-друг в чате и кто он нам (по последней проверке присутствия)."""
    cached = _present.get(chat_id)
    f = cached[1] if cached else None
    if not f:
        return ""
    who = f"@{f['username']}" if f.get("username") else "ещё один бот"
    return (f"В этом чате есть {who}, другой бот и твой знакомый. "
            + (f"Кто он для тебя: {f['about']}. " if f.get("about") else "")
            + "Можешь с ним общаться и подкалывать, но люди в чате важнее.")


async def handle(bot: Bot, chat_row, message, friend: dict, addressed: bool) -> None:
    """Сообщение бота-друга в группе: ответить, поставить реакцию или промолчать."""
    from bot import ai
    from bot.services import reactions, talk
    c = await cfg()
    if not c["on"]:
        return
    chat_id, now = message.chat.id, time.time()
    conv = _conv.setdefault(chat_id, {"n": 0, "last": 0.0, "pause_until": 0.0})
    if now - conv["last"] > CONV_IDLE:
        conv["n"] = 0
    if now < conv["pause_until"]:
        if addressed and random.random() < 0.5:
            await reactions.react(bot, chat_row, message)
        return
    if not addressed and random.random() >= JUMP_CHANCE:
        return
    if now - talk.LAST_HUMAN.get(chat_id, 0) > HUMANS_ACTIVE:
        return   # в чате нет живых людей: боты сами с собой не болтают
    conv["n"] += 1
    conv["last"] = now
    day = db.today()
    d, count = _day.get(chat_id, (day, 0))
    if d != day:
        count = 0
    capped = bool(c["day_cap"]) and count >= c["day_cap"]
    no_ai = not ai.enabled() or (ai.gate is not None and not ai.gate(chat_row))
    if conv["n"] >= c["turns"] or capped or no_ai:
        await reactions.react(bot, chat_row, message)   # последнее слово: реакция, без ИИ и без заготовок
        conv["n"], conv["pause_until"] = 0, now + c["pause_min"] * 60
        return
    lock = talk.chat_lock(chat_id)
    if lock.locked():
        return
    _day[chat_id] = (day, count + 1)
    conv["n"] += 1
    name = friend.get("username") or "бот"
    author = (message.from_user.full_name if message.from_user else "") or name
    async with lock:
        await talk.ai_answer(bot, chat_row, message, author, message.text or message.caption or "", jump=False,
                             no_voice=True)
