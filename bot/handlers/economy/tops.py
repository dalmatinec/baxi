"""🏆 Все топы чата в одном месте. У каждого две кнопки: 💬 Этот чат и 🌍 Все чаты, переключаются на месте.

Кнопки tp:<топ>:<c|g>, меню топов tp:menu. Топы: ranks ранги, rich богачи, marr пары, rep репутация,
quiz викторина, bank банк, race гонщики (когда гонки включены для всех)."""

import logging

from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery

from bot.db import conn
from bot.economy import catalog, store
from bot.handlers.economy.common import MEDALS, clean_name, kb
from bot.middlewares import GROUPS
from bot.textutil import esc, mention

log = logging.getLogger(__name__)
router = Router(name="economy_tops")

TITLES = {"ranks": ("🏅", "Ранги"), "rich": ("💵", "Богачи"), "marr": ("💍", "Пары"), "rep": ("💜", "Репутация"),
          "quiz": ("🧠", "Викторина"), "bank": ("🏦", "Банк"), "race": ("🏁", "Гонщики"), "rec": ("⏱", "Рекорды гонок")}


async def _race_on() -> bool:
    try:
        from bot.cars import logic
        return await logic.is_public() and await logic.race_public()
    except ImportError:
        return False


async def menu_rows() -> list:
    keys = ["ranks", "rich", "marr", "rep", "quiz", "bank"] + (["race"] if await _race_on() else [])   # ⏱ рекорды убраны 02.01
    btns = [(f"{TITLES[k][0]} {TITLES[k][1]}", f"tp:{k}:c") for k in keys]
    return [btns[i:i + 2] for i in range(0, len(btns), 2)]


async def _points(table: str, chat_id: int | None) -> list:
    """Репутация и викторина: в чате или сумма по всем чатам."""
    if chat_id:
        sql = (f"SELECT t.user_id, t.points, COALESCE(u.name, 'кто-то') AS name FROM {table} t LEFT JOIN users u "
               "ON u.chat_id = t.chat_id AND u.user_id = t.user_id WHERE t.chat_id = ? AND t.points != 0 "
               "ORDER BY t.points DESC LIMIT 10")
        args = (chat_id,)
    else:
        sql = (f"SELECT t.user_id, SUM(t.points) AS points, COALESCE(MAX(e.name), MAX(u.name), 'кто-то') AS name "
               f"FROM {table} t LEFT JOIN eco_users e ON e.user_id = t.user_id LEFT JOIN users u "
               "ON u.chat_id = t.chat_id AND u.user_id = t.user_id GROUP BY t.user_id HAVING SUM(t.points) != 0 "
               "ORDER BY points DESC LIMIT 10")
        args = ()
    async with conn().execute(sql, args) as cur:
        return list(await cur.fetchall())


async def render(kind: str, chat_id: int, scope: str) -> tuple[str, object]:
    """Текст топа и кнопки (этот чат / все чаты, назад к топам)."""
    here = scope == "c"
    cid = chat_id if here else None
    emoji, name = TITLES.get(kind, ("🏆", "Топ"))
    title = f"{emoji} <b>{name}</b> · {'этот чат' if here else 'все чаты'}"
    lines: list[str] = []
    if kind == "marr":
        from bot.handlers.economy.common import marriages_text
        text = await marriages_text(cid)
    elif kind == "bank":
        from bot.handlers.economy import bank as bank_h
        text = await bank_h.top_text(cid)
    else:
        if kind == "ranks":
            rows = await (store.chat_rank_top(chat_id) if here else store.global_top())
            lines = [f"{mention(r['user_id'], clean_name(r['name']))} · <b>{r['level']}</b> {catalog.title_for(r['level'])}"
                     for r in rows]
        elif kind == "rich":
            if here:
                rows = await store.rich_top(chat_id)
            else:
                async with conn().execute("SELECT * FROM eco_users WHERE coins > 0 ORDER BY coins DESC LIMIT 10") as cur:
                    rows = list(await cur.fetchall())
            lines = [f"{mention(r['user_id'], clean_name(r['name']))} · <b>{catalog.money(r['coins'])}</b>" for r in rows]
        elif kind in ("rep", "quiz"):
            rows = await _points("rep_points" if kind == "rep" else "quiz_scores", cid)
            lines = [f"{mention(r['user_id'], clean_name(r['name']))} · <b>{r['points']}</b>" for r in rows]
        elif kind == "race":
            from bot.cars import store as cars_store
            rows = await cars_store.racers_top(cid)
            lines = [f"{mention(r['user_id'], clean_name(r['name']))} · <b>{r['wins']}</b> из {r['races']}" for r in rows]
        elif kind == "rec":
            from bot.cars import store as cars_store
            rows = await cars_store.records_top(cid)
            lines = [f"{mention(r['user_id'], clean_name(r['name']))} · <b>{int(r['best'] // 60)}:{r['best'] % 60:04.1f}</b> · "
                     f"{esc(r['car'])}" for r in rows]
        text = title + "\n\n" + ("\n".join(f"{MEDALS[i] if i < 3 else f'{i + 1}.'} {x}" for i, x in enumerate(lines))
                                 if lines else "Пока пусто")
    markup = kb([[("💬 Этот чат", f"tp:{kind}:c", "primary" if here else ""),
                  ("🌍 Все чаты", f"tp:{kind}:g", "" if here else "primary")],
                 [("⬅️ Все топы", "tp:menu")]])
    return text, markup


@router.callback_query(F.data.startswith("tp:"))
async def on_button(cb: CallbackQuery, bot: Bot) -> None:
    if not cb.message or cb.message.chat.type not in GROUPS:
        return await cb.answer()
    parts = cb.data.split(":")
    try:
        if parts[1] == "menu":
            text, markup = "🏆 <b>Топы</b>: выбирай 👇", kb(await menu_rows())
        else:
            text, markup = await render(parts[1], cb.message.chat.id, parts[2] if len(parts) > 2 else "c")
        await cb.answer()
        try:   # переключаем на месте
            await cb.message.edit_text(text, parse_mode="HTML", reply_markup=markup, disable_web_page_preview=True)
        except Exception as exc:
            if "not modified" not in str(exc):
                from bot.services.out import say
                await say(bot, cb.message.chat.id, text, markup=markup)
    except Exception:
        log.exception("Топы: кнопка %s", cb.data)
        await cb.answer("Что-то пошло не так", show_alert=True)

