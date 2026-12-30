"""🚫 Бан в личке: кто спамит боту, тому бот в личке больше не отвечает (в чатах всё как было).

Владелец: /ban 123456 или /ban @ник, /unban 123456, /bans (список с кнопками разбана).
Хранится в kv dm_ban (JSON: id → имя). Проверка: DmBan, внешний фильтр сообщений и кнопок в личке (__main__)."""

import json

from bot import config, db

_cache: dict[str, str] | None = None


async def banned() -> dict[str, str]:
    global _cache
    if _cache is None:
        try:
            _cache = json.loads(await db.kv_get("dm_ban", "{}"))
        except ValueError:
            _cache = {}
    return _cache


async def is_banned(user_id: int) -> bool:
    return user_id not in config.OWNER_IDS and str(user_id) in await banned()


async def ban(user_id: int, name: str) -> None:
    d = await banned()
    d[str(user_id)] = name
    await db.kv_set("dm_ban", json.dumps(d, ensure_ascii=False))


async def unban(user_id: int) -> bool:
    d = await banned()
    had = d.pop(str(user_id), None) is not None
    await db.kv_set("dm_ban", json.dumps(d, ensure_ascii=False))
    return had


class DmBan:
    """Забаненному в личке бот молчит: сообщения и кнопки в личке не доходят до обработчиков."""

    async def __call__(self, handler, event, data: dict):
        msg = getattr(event, "message", None) if hasattr(event, "data") else event
        user = getattr(event, "from_user", None)
        if msg is not None and user is not None and msg.chat.type == "private" and await is_banned(user.id):
            if hasattr(event, "data"):
                try:
                    await event.answer()
                except Exception:
                    pass
            return None
        return await handler(event, data)
