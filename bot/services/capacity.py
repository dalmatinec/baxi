"""📈 Запас сервера: сколько чатов и памяти. Чтобы владелец вовремя понял, что пора увеличивать сервер.

Лимит чатов (kv «max_chats», по умолчанию 150, меняется в /admin → ⚙️ Система): на 80% бот предупреждает,
на 100% новые чаты не включаются сами, а ждут владельца (заявка с пометкой о лимите).
Память: если бот занимает больше 1 ГБ (из 1.5 ГБ лимита сервиса), предупреждение владельцу. Не чаще раза в сутки."""

import time

from aiogram import Bot

from bot import config, db, notify

DEFAULT_MAX, STEPS = 150, (100, 150, 250, 400, 600)
MEM_WARN_MB = 1024
WARN_GAP = 86400


async def max_chats() -> int:
    return int(await db.kv_get("max_chats") or DEFAULT_MAX)


async def active_count() -> int:
    rows = await db.fetch_all("SELECT COUNT(*) AS n FROM chats WHERE active = 1 AND approved = 1")
    return rows[0]["n"] if rows else 0


async def full() -> bool:
    return await active_count() >= await max_chats()


def rss_mb() -> int:
    try:
        for line in open("/proc/self/status"):
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) // 1024
    except OSError:
        pass
    return 0


async def _warn_once(bot: Bot, key: str, text: str) -> None:
    last = float(await db.kv_get(key) or 0)
    if time.time() - last < WARN_GAP:
        return
    await db.kv_set(key, str(time.time()))
    await notify.owners(bot, text)


async def tick(bot: Bot) -> None:
    """Раз в минуту из планировщика, проверки дешёвые."""
    n, cap = await active_count(), await max_chats()
    if n >= cap * 0.8:
        await _warn_once(bot, "cap_warn_chats",
                         f"📈 <b>Чатов уже {n} из {cap}</b> (лимит в /admin → Система).\n"
                         + ("Новые чаты сейчас ждут тебя. " if n >= cap else "")
                         + "Перед тем как поднимать лимит, посмотри память в 🩺 Сервер и при необходимости увеличь сервер.")
    mem = rss_mb()
    if mem >= MEM_WARN_MB:
        await _warn_once(bot, "cap_warn_mem",
                         f"🧠 <b>Бот занимает {mem} МБ</b> из {config.MEM_LIMIT_MB} МБ лимита.\n"
                         "Пора увеличить сервер или лимит памяти, иначе при пиках он будет перезапускаться.")
