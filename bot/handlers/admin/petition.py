"""Админка → Реклама → ✍️ Петиция: пост, цель, интервал, срок, группа для ответов, запуск и остановка."""

import re

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from bot import db
from bot.handlers.admin.common import BACK_MENU, kb, show
from bot.services import petition
from bot.services.ads import extract_post
from bot.textutil import esc

router = Router(name="admin-petition")


class PetEdit(StatesGroup):
    post = State()
    group = State()


def _next(steps: tuple, cur) -> int:
    return next((v for v in steps if v > cur), steps[0])


def _days(n: int) -> str:
    return f"{n} {'день' if n == 1 else 'дня' if n in (2, 3, 4) else 'дней'}"


async def _screen(target) -> None:
    cfg = await petition.settings()
    post = cfg["post"]
    kind = {"photo": "фото", "video": "видео", "gif": "гифка"}.get((post or {}).get("kind"), "")
    post_line = ("задан (" + (f"{kind} + текст" if kind and post.get("html") else kind or "текст") + ")") if post \
        else "не задан"
    n = await db.petition_count(cfg["id"]) if cfg["id"] else 0
    group = f"<code>{cfg['reply_group']}</code>" if cfg["reply_group"] else "не задана"
    status = f"идёт до {petition.until_text(cfg)}" if cfg["running"] else "выключена"
    text = ("✍️ <b>Петиция</b>\n\n"
            f"Пост: {post_line}\n"
            f"Цель: {cfg['goal']} · подписей: {n}\n"
            f"Рассылка: каждые {cfg['every_h']} ч · {_days(cfg['days'])}\n"
            f"Группа для ответов: {group}\n"
            f"Статус: {status}\n\n"
            "Кнопку «✍️ Подписать · N из цели» бот добавляет к посту сам. На время петиции все автопосты на "
            "паузе, после окончания включаются обратно.")
    run_row = ([("⏹ Остановить", "pet:stop", "danger"), ("📤 Отправить сейчас", "pet:now")] if cfg["running"]
               else [("▶️ Запустить", "pet:start", "success")])
    await show(target, text, kb([
        [("✏️ Пост", "pet:post"), ("👁 Предпросмотр", "pet:view")],
        [(f"🎯 Цель: {cfg['goal']}", "pet:goal"), (f"⏱ Каждые {cfg['every_h']} ч", "pet:every")],
        [(f"📅 {_days(cfg['days'])}", "pet:days"), ("💬 Группа для ответов", "pet:group")],
        run_row,
        [("⬅️ Реклама", "sec:ads"), BACK_MENU],
    ]))


@router.callback_query(F.data.in_({"pet:menu", "pet:goal", "pet:every", "pet:days"}))
async def cb_menu(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    cfg = await petition.settings()
    if cb.data == "pet:goal":
        await petition.save(goal=_next(petition.GOALS, cfg["goal"]))
    elif cb.data == "pet:every":
        await petition.save(every_h=_next(petition.EVERY_H, cfg["every_h"]))
    elif cb.data == "pet:days":
        await petition.save(days=_next(petition.DAYS, cfg["days"]))
    await cb.answer()
    await _screen(cb)


@router.callback_query(F.data == "pet:post")
async def cb_post(cb: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(PetEdit.post)
    await cb.answer()
    await show(cb, "✏️ Пришли пост петиции: текст, фото, видео или гифку с подписью. Жирный, ссылки и "
                   "премиум-эмодзи сохранятся. Кнопку «Подписать» бот добавит сам.", kb([[("Отмена", "pet:menu")]]))


@router.message(PetEdit.post)
async def on_post(message: Message, state: FSMContext) -> None:
    post = extract_post(message)
    if isinstance(post, str):
        return await message.answer(post)
    kind, file_id, html = post
    await petition.save(post={"kind": kind, "file_id": file_id, "html": html})
    await state.clear()
    await message.answer("✅ Пост петиции сохранён.")
    await _screen(message)


@router.callback_query(F.data == "pet:view")
async def cb_view(cb: CallbackQuery, bot: Bot) -> None:
    cfg = await petition.settings()
    if not cfg["post"]:
        return await cb.answer("Сначала задай пост", show_alert=True)
    n = await db.petition_count(cfg["id"]) if cfg["id"] else 0
    try:
        await petition.send_post(bot, cb.from_user.id, cfg, n, preview=True)
    except Exception as exc:
        return await cb.answer(f"Не отправилось: {str(exc)[:150]}", show_alert=True)
    await cb.answer()


@router.callback_query(F.data == "pet:group")
async def cb_group(cb: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(PetEdit.group)
    await cb.answer()
    await show(cb, "💬 <b>Группа для ответов</b>\n\nСюда придут ответы людей на пост, итог и уведомление о цели. "
                   "Добавь бота в закрытую группу и пришли её ID (начинается с -100). Узнать ID можно, например, "
                   "через @getmyid_bot. Пришли <code>-</code>, чтобы убрать группу.", kb([[("Отмена", "pet:menu")]]))


@router.message(PetEdit.group, F.text)
async def on_group(message: Message, bot: Bot, state: FSMContext) -> None:
    raw = (message.text or "").strip()
    if raw == "-":
        await petition.save(reply_group=0)
        await state.clear()
        await message.answer("Группа для ответов убрана.")
        return await _screen(message)
    if not re.fullmatch(r"-100\d{6,}", raw):
        return await message.answer("Нужен ID группы вида -1001234567890.")
    gid = int(raw)
    try:
        await bot.send_message(gid, "✅ Сюда будут приходить ответы на петицию и её итог.")
    except Exception as exc:
        return await message.answer(f"Не могу написать в эту группу: {esc(str(exc)[:150])}\n"
                                    "Проверь, что бот в ней состоит и может писать.", parse_mode="HTML")
    await petition.save(reply_group=gid)
    await state.clear()
    await message.answer("✅ Группа для ответов сохранена, в неё ушло проверочное сообщение.")
    await _screen(message)


@router.callback_query(F.data == "pet:start")
async def cb_start(cb: CallbackQuery, bot: Bot) -> None:
    err = await petition.start(bot)
    if err:
        return await cb.answer(err, show_alert=True)
    await cb.answer("Петиция запущена, рассылаю по чатам")
    await _screen(cb)


@router.callback_query(F.data == "pet:stop")
async def cb_stop(cb: CallbackQuery, bot: Bot) -> None:
    await cb.answer("Останавливаю")
    await petition.stop(bot, "остановлена вручную")
    await _screen(cb)


@router.callback_query(F.data == "pet:now")
async def cb_now(cb: CallbackQuery, bot: Bot) -> None:
    cfg = await petition.settings()
    if not cfg["running"]:
        return await cb.answer("Сначала запусти петицию", show_alert=True)
    await cb.answer("Отправляю")
    sent, total = await petition.send_all(bot)
    await cb.message.answer(f"📤 Петиция ушла в {sent} из {total} чатов.")
