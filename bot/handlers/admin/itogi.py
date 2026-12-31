"""🎄 Итоги чатов: /admin → Чаты и люди → 🎄 Итоги чатов. Список групп, где есть итоги года (от 50 сообщений,
каналов тут нет), по нажатию бот присылает сюда ту же картинку, что ушла в чат. «📥 Все» присылает все подряд,
альбомами по 10. Картинка рисуется заново по тем же цифрам."""

import asyncio

from aiogram import Bot, F, Router
from aiogram.types import BufferedInputFile, CallbackQuery, InputMediaPhoto

from bot import db
from bot.handlers.admin.common import kb, show
from bot.services import itogi, itogi_card
from bot.textutil import esc

router = Router(name="admin-itogi")
PAGE = 12


async def _chats() -> list[tuple[int, str, int]]:
    """(чат, название, сообщений за год) для групп с итогами, больше сообщений выше."""
    rows = await db.fetch_all("SELECT chat_id, SUM(msgs) AS n FROM daily_stats WHERE day >= ? AND day < ? "
                              "GROUP BY chat_id HAVING n >= 50 ORDER BY n DESC", (itogi.START, itogi.END))
    out = []
    for r in rows:
        chat = await db.get_chat(r["chat_id"])
        if chat:
            out.append((r["chat_id"], chat["title"] or str(r["chat_id"]), r["n"]))
    return out


def _short(t: str, n: int = 22) -> str:
    return t if len(t) <= n else t[: n - 1] + "…"


@router.callback_query(F.data.startswith("ity:list"))
async def cb_list(cb: CallbackQuery) -> None:
    page = int(cb.data.split(":")[2]) if cb.data.count(":") == 2 else 0
    chats = await _chats()
    part = chats[page * PAGE:(page + 1) * PAGE]
    rows, row = [], []
    for cid, title, _ in part:
        row.append((_short(title), f"ity:one:{cid}"))
        if len(row) == 2:
            rows.append(row); row = []
    if row:
        rows.append(row)
    nav = []
    if page:
        nav.append(("⬅️", f"ity:list:{page - 1}"))
    if (page + 1) * PAGE < len(chats):
        nav.append(("➡️", f"ity:list:{page + 1}"))
    if nav:
        rows.append(nav)
    rows.append([("📥 Все сюда", "ity:all", "success"), ("⬅️ Чаты и люди", "sec:people")])
    await show(cb, f"🎄 <b>Итоги чатов {itogi.YEAR}</b>\n\nГрупп с итогами: <b>{len(chats)}</b> (каналов тут нет)\n"
                   "Жми на чат: пришлю его картинку, как она ушла в чат", kb(rows))


async def _send(bot: Bot, to: int, cid: int) -> bool:
    img, caption = await itogi_card.render_for(cid)
    if not img:
        return False
    chat = await db.get_chat(cid)
    await bot.send_photo(to, BufferedInputFile(img, "itogi.jpg"), parse_mode="HTML",
                         caption=f"💬 <b>{esc(chat['title'] if chat else str(cid))}</b>\n\n{caption}")
    return True


@router.callback_query(F.data.startswith("ity:one:"))
async def cb_one(cb: CallbackQuery, bot: Bot) -> None:
    await cb.answer("🎨 Рисую...")
    if not await _send(bot, cb.from_user.id, int(cb.data.split(":")[2])):
        await bot.send_message(cb.from_user.id, "У этого чата итогов нет: меньше 50 сообщений за год")


@router.callback_query(F.data == "ity:all")
async def cb_all(cb: CallbackQuery, bot: Bot) -> None:
    chats = await _chats()
    await cb.answer(f"🎨 Рисую {len(chats)} картинок, это займёт пару минут", show_alert=True)
    album = []
    for cid, title, _ in chats:
        try:
            img, _ = await itogi_card.render_for(cid)
        except Exception:
            img = None
        if img:
            album.append(InputMediaPhoto(media=BufferedInputFile(img, "itogi.jpg"), caption=_short(title, 60)))
        if len(album) == 10:
            await bot.send_media_group(cb.from_user.id, album); album = []
            await asyncio.sleep(1.5)
    if len(album) == 1:   # альбом из одной картинки Telegram не принимает
        await bot.send_photo(cb.from_user.id, album[0].media, caption=album[0].caption)
    elif album:
        await bot.send_media_group(cb.from_user.id, album)
    await bot.send_message(cb.from_user.id, f"✅ Итоги {len(chats)} чатов здесь")
