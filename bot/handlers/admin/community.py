"""Админка: 📢 канал и 💬 чат Бакси. Ссылки становятся кнопками в главном меню бота."""

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from bot import db
from bot.handlers.admin.common import kb, show
from bot.services import community
from bot.textutil import esc

router = Router(name="admin_community")


class CommunityEdit(StatesGroup):
    link = State()


async def _menu(target) -> None:
    have = await community.links()
    lines = [f"{community.KEYS[k][1]}: " + (esc(url) if url else "не задан") for k, url in have.items()]
    text = ("📢 <b>Канал и чат Бакси</b>\n\n" + "\n".join(lines) +
            "\n\nВ главном меню бота кнопка 🚀 Проекты, внутри Baksi Cloud, канал, чат и сайт.\n"
            "<i>Пришлёшь ссылку вида @baksi_news, t.me/baksi_news или пригласительную t.me/+...</i>")
    rows = [[("✏️ Канал", "cm:set:channel", "primary"), ("✏️ Чат", "cm:set:chat", "primary")]]
    off = [(f"🗑 Убрать {'канал' if k == 'channel' else 'чат'}", f"cm:del:{k}") for k, url in have.items() if url]
    if off:
        rows.append(off)
    rows.append([("⬅️ Реклама", "sec:ads")])
    await show(target, text, kb(rows))


@router.callback_query(F.data == "cm:menu")
async def cb_menu(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await _menu(cb)


@router.callback_query(F.data.startswith("cm:set:"))
async def cb_set(cb: CallbackQuery, state: FSMContext) -> None:
    what = cb.data.split(":")[2]
    await state.set_state(CommunityEdit.link)
    await state.update_data(what=what)
    await show(cb, f"Пришли ссылку на {'канал' if what == 'channel' else 'чат'} Бакси.\n"
                   "Например: @baksi_news или https://t.me/+AbCdEf123", kb([[("Отмена", "cm:menu")]]))


@router.message(CommunityEdit.link, F.text)
async def on_link(message: Message, state: FSMContext) -> None:
    url = community.normalize(message.text)
    if not url:
        return await message.answer("Это не ссылка Telegram. Пришли @username или ссылку t.me/...")
    what = (await state.get_data())["what"]
    await db.kv_set(community.KEYS[what][0], url)
    await state.clear()
    await message.answer(f"✅ {community.KEYS[what][1]}: {esc(url)}", parse_mode="HTML")
    await _menu(message)


@router.callback_query(F.data.startswith("cm:del:"))
async def cb_del(cb: CallbackQuery, state: FSMContext) -> None:
    what = cb.data.split(":")[2]
    await db.kv_set(community.KEYS[what][0], "-")
    await cb.answer("Убрано")
    await _menu(cb)
