"""🎁 Конкурс глазами участника: личка бота, условия с галочками, проверка и номер в списке.
Сюда же победитель присылает адрес USDT."""

from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message, WebAppInfo

from bot import config
from bot.contest import logic, store
from bot.textutil import esc

router = Router(name="contest_dm")
router.message.filter(F.chat.type == "private")

_wallet_wait: dict[int, int] = {}   # победитель → конкурс: ждём адрес кошелька


def _name(user) -> str:
    return " ".join(x for x in (user.first_name, user.last_name) if x) or (user.username or str(user.id))


async def _keyboard(row, done: dict[str, bool]) -> InlineKeyboardMarkup:
    have = await logic.links()
    rows, top = [], []
    for c, label in (("channel", "📢 Канал"), ("chat", "💬 Чат")):
        if c in store.conds_of(row) and have[c] and not done.get(c):
            top.append(InlineKeyboardButton(text=label, url=have[c], style="primary"))
    if top:
        rows.append(top)
    if "site" in store.conds_of(row) and not done.get("site") and logic.site_url(row["id"]):
        rows.append([InlineKeyboardButton(text="🌐 Открыть сайт", web_app=WebAppInfo(url=logic.site_url(row["id"])),
                                          style="primary")])
    rows.append([InlineKeyboardButton(text="✅ Проверить и участвовать", callback_data=f"cn:j:{row['id']}",
                                      style="success")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def open_contest(message: Message, bot: Bot, cid: int) -> None:
    """/start cn<id>: экран конкурса."""
    row = await store.get(cid)
    if row is None or row["status"] == "cancelled":
        return await message.answer("Такого конкурса нет.")
    mine = await store.member(cid, message.from_user.id)
    if mine:
        return await message.answer(f"🎉 Ты уже участвуешь в розыгрыше {esc(row['prize'])}!\nТвой номер: "
                                    f"<b>{mine['num']}</b>\n\nИтоги {logic.when_text(row['ends_at'])}.",
                                    parse_mode="HTML")
    if row["status"] != "open":
        return await message.answer("⏰ Приём участников в этом розыгрыше уже закончен. Следи за каналом, "
                                    "скоро будет новый 😉")
    done = await logic.check(bot, row, message.from_user.id)
    await message.answer(logic.status_text(row, done), parse_mode="HTML", reply_markup=await _keyboard(row, done))


@router.callback_query(F.data.startswith("cn:j:"))
async def cb_join(cb: CallbackQuery, bot: Bot) -> None:
    cid = int(cb.data.split(":")[2])
    row = await store.get(cid)
    if row is None or row["status"] != "open":
        return await cb.answer("⏰ Приём участников уже закончен", show_alert=True)
    if cb.from_user.is_bot:
        return await cb.answer()
    done = await logic.check(bot, row, cb.from_user.id)
    missing = [(logic.COND_TEXT[c][:1].lower() + logic.COND_TEXT[c][1:]) for c, ok in done.items() if not ok]
    if missing:
        await cb.answer("Осталось: " + ", ".join(missing), show_alert=True)
        try:
            await cb.message.edit_text(logic.status_text(row, done), parse_mode="HTML",
                                       reply_markup=await _keyboard(row, done))
        except Exception:
            pass
        return
    num, new = await store.add_member(cid, cb.from_user.id, _name(cb.from_user), cb.from_user.username or "")
    await cb.answer("🎉 Ты в списке!" if new else "Ты уже участвуешь")
    text = (f"🎉 <b>Ты участвуешь!</b>\nТвой номер: <b>{num}</b>\n\nИтоги {logic.when_text(row['ends_at'])}. "
            "Не отписывайся: перед объявлением проверю ещё раз 😉")
    try:
        await cb.message.edit_text(text, parse_mode="HTML")
    except Exception:
        await cb.message.answer(text, parse_mode="HTML")


def wait_wallet(user_id: int, cid: int) -> None:
    _wallet_wait[user_id] = cid


@router.message(F.text, F.from_user.id.func(lambda uid: uid in _wallet_wait))
async def on_wallet(message: Message, bot: Bot) -> None:
    """Победитель прислал адрес: пересылаем владельцам с кнопкой Выплачено."""
    cid = _wallet_wait.pop(message.from_user.id)
    row = await store.get(cid)
    from bot.handlers.admin.common import kb
    text = (f"💸 <b>Победитель конкурса {esc(row['prize'] if row else '')}</b> прислал адрес:\n"
            f"<code>{esc(message.text.strip()[:200])}</code>\n\nОт: {esc(_name(message.from_user))}"
            + (f" @{message.from_user.username}" if message.from_user.username else ""))
    for owner in config.OWNER_IDS:
        try:
            await bot.send_message(owner, text, parse_mode="HTML",
                                   reply_markup=kb([[("✅ Выплачено", f"cs:paid:{cid}", "success")]]))
        except Exception:
            pass
    await message.answer("✅ Адрес получил, передал организатору. Выплата придёт в ближайшее время 🎉")

