"""♻️ Ставки «в воздухе» переживают перезапуск бота (обновление, сбой).

Когда ставка уже списана, а итога ещё нет (слоты крутятся, ждём бросок кубика, идёт дуэль в кости), она лежит
здесь и в базе (kv escrow). Итог подвели: запись убираем. Бот перезапустился посреди игры: при старте
refund_all() возвращает такие ставки и пишет в чат, кому сколько вернул. Так деньги не пропадают.

Ключи: s:<чат>:<человек>:<сообщение> слоты, b:<чат>:<человек> бросок по ставке, d:<игра>:<человек> кости."""

import json
import logging

from bot import db

log = logging.getLogger(__name__)
KEY = "escrow"
ESC: dict[str, list] = {}   # ключ → [чат, человек, сумма]


async def _save() -> None:
    try:
        await db.kv_set(KEY, json.dumps(ESC))
    except Exception as exc:
        log.warning("Ставки в воздухе не сохранились: %s", exc)


async def hold(key: str, chat_id: int, user_id: int, amount: int) -> None:
    ESC[key] = [chat_id, user_id, amount]
    await _save()


async def release(*keys: str) -> None:
    changed = False
    for k in keys:
        changed |= ESC.pop(k, None) is not None
    if changed:
        await _save()


async def refund_all(bot) -> None:
    """При запуске: всё, что осталось от прошлого запуска, вернуть людям и коротко сказать в чат."""
    from bot.economy import catalog, store
    from bot.services.out import say
    from bot.textutil import mention
    try:
        left = json.loads(await db.kv_get(KEY) or "{}")
    except ValueError:
        left = {}
    ESC.clear()
    await db.kv_set(KEY, "{}")
    by_chat: dict[int, dict[int, int]] = {}
    for chat_id, user_id, amount in left.values():
        await store.add_coins(int(user_id), int(amount))
        people = by_chat.setdefault(int(chat_id), {})
        people[int(user_id)] = people.get(int(user_id), 0) + int(amount)   # одному человеку одной строкой
    for chat_id, people in by_chat.items():
        lines = []
        for user_id, amount in people.items():
            w = await store.wallet(user_id)
            lines.append(f"{mention(user_id, w['name'] or 'игрок')}: {catalog.money(amount)}")
        try:
            await say(bot, chat_id, "♻️ Бот обновлялся, незаконченные ставки вернул\n" + "\n".join(lines))
        except Exception as exc:
            log.info("Не написал про возврат ставок в %s: %s", chat_id, exc)
    if left:
        log.info("Вернул ставки после перезапуска: %s", len(left))
