"""✍️ Петиция: рекламный пост с кнопкой «Подписать» и общим счётчиком на все чаты. Владелец узнаёт, хотят ли чаты
обновление. Настройки и состояние в kv «petition».

Запуск: все включённые автопосты на паузу (запоминаем, какие), пост сразу во все чаты с рекламой, дальше по
интервалу. В каждом чате одна живая копия: при новой отправке прошлая удаляется. Конец по сроку или ⏹:
автопосты возвращаются, итог владельцу и в группу ответов.

Подпись: один человек один раз на всю петицию, в каком бы чате ни нажал. В нажатом сообщении счётчик меняется
сразу, в остальных копиях раз в 10 минут и только если число изменилось (лимиты Telegram).
Ответы на пост (реплай на копию) уходят в группу ответов, сам бот в чате на них не отвечает."""

import asyncio
import json
import logging
import re
import time
from datetime import datetime

from aiogram import Bot
from aiogram.exceptions import TelegramForbiddenError, TelegramRetryAfter
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot import config, db

log = logging.getLogger(__name__)

GOALS = (50, 100, 200, 300, 500)
EVERY_H = (2, 3, 4)
DAYS = (1, 2, 3, 7)
REFRESH = 600           # сек: как часто обновлять счётчик в остальных копиях
DEFAULTS = {"id": 0, "post": None, "goal": 100, "every_h": 3, "days": 1, "reply_group": 0,
            "running": 0, "started": 0.0, "last_sent": 0.0, "last_refresh": 0.0, "paused_ads": [], "goal_hit": 0,
            "chats": []}   # chats: выбранные чаты; пусто = все чаты с рекламой
_lock = asyncio.Lock()


async def settings() -> dict:
    try:
        saved = json.loads(await db.kv_get("petition") or "{}")
    except ValueError:
        saved = {}
    return {**DEFAULTS, **{k: v for k, v in saved.items() if k in DEFAULTS}}


async def save(**changes) -> dict:
    cur = await settings()
    cur.update({k: v for k, v in changes.items() if k in DEFAULTS})
    await db.kv_set("petition", json.dumps(cur, ensure_ascii=False))
    return cur


def until(cfg: dict) -> float:
    return cfg["started"] + cfg["days"] * 86400


def until_text(cfg: dict) -> str:
    return datetime.fromtimestamp(until(cfg), config.TZ).strftime("%d.%m %H:%M")


def title(cfg: dict) -> str:
    """Первая строка поста без разметки: «🚀 Бакси растёт»."""
    html = (cfg.get("post") or {}).get("html") or ""
    plain = re.sub(r"<[^>]+>", "", html).strip()
    return (plain.splitlines()[0].strip() if plain else "петиция")[:60]


def markup(pid: int, n: int, goal: int, preview: bool = False) -> InlineKeyboardMarkup:
    data = "pet:pv" if preview else f"pet:s:{pid}"
    text = f"✍️ Подписать · {n} из {goal}"
    try:
        btn = InlineKeyboardButton(text=text, callback_data=data, style="success")
    except Exception:
        btn = InlineKeyboardButton(text=text, callback_data=data)
    return InlineKeyboardMarkup(inline_keyboard=[[btn]])


async def send_post(bot: Bot, chat_id: int, cfg: dict, n: int, preview: bool = False) -> int:
    """Отправить пост петиции с кнопкой. Текст как есть (RAW), как у рекламы."""
    from bot.services.out import RAW
    post = cfg["post"] or {}
    kb = markup(cfg["id"], n, cfg["goal"], preview)
    text = post.get("html") or None
    kind, fid = post.get("kind") or "", post.get("file_id") or ""
    token = RAW.set(True)
    try:
        if kind == "photo":
            msg = await bot.send_photo(chat_id, fid, caption=text, parse_mode="HTML", reply_markup=kb)
        elif kind == "video":
            msg = await bot.send_video(chat_id, fid, caption=text, parse_mode="HTML", reply_markup=kb)
        elif kind == "gif":
            msg = await bot.send_animation(chat_id, fid, caption=text, parse_mode="HTML", reply_markup=kb)
        else:
            msg = await bot.send_message(chat_id, text or "...", parse_mode="HTML", reply_markup=kb)
    finally:
        RAW.reset(token)
    return msg.message_id


async def ad_chats() -> list:
    """Чаты, где разрешена реклама (как у автопостов)."""
    return [c for c in await db.list_chats() if c["ads"]]


async def target_chats() -> list:
    """Куда слать: выбранные чаты из тех, где разрешена реклама; ничего не выбрано = все такие чаты."""
    from bot.services import license
    if license.sleeping():
        return []
    chats = await ad_chats()
    picked = set((await settings())["chats"])
    return [c for c in chats if c["chat_id"] in picked] if picked else chats


async def post_to_chat(bot: Bot, chat_id: int, cfg: dict, n: int) -> bool:
    prev = await db.petition_copy(cfg["id"], chat_id)
    if prev and prev["message_id"]:
        try:
            await bot.delete_message(chat_id, prev["message_id"])
        except Exception:
            pass   # удалили руками или прошло больше 48 часов
    try:
        mid = await send_post(bot, chat_id, cfg, n)
    except TelegramRetryAfter as exc:
        await asyncio.sleep(exc.retry_after + 1)
        return False
    except TelegramForbiddenError:
        await db.update_chat(chat_id, active=0)
        return False
    except Exception as exc:
        log.warning("Петиция не ушла в чат %s: %s", chat_id, exc)
        return False
    await db.petition_set_copy(cfg["id"], chat_id, mid, n)
    return True


async def send_all(bot: Bot) -> tuple[int, int]:
    """Отправить петицию во все чаты с рекламой. (ушло, всего чатов)."""
    cfg = await settings()
    if not cfg["running"] or not cfg["post"]:
        return 0, 0
    await save(last_sent=time.time())
    n = await db.petition_count(cfg["id"])
    chats = await target_chats()
    sent = 0
    for c in chats:
        sent += await post_to_chat(bot, c["chat_id"], cfg, n)
        await asyncio.sleep(1)
    return sent, len(chats)


async def start(bot: Bot) -> str | None:
    """Запустить. Ошибка строкой или None."""
    async with _lock:
        cfg = await settings()
        if cfg["running"]:
            return "Петиция уже идёт"
        if not cfg["post"]:
            return "Сначала задай пост"
        paused = [a["id"] for a in await db.list_ads(enabled_only=True)]
        for ad_id in paused:
            await db.update_ad(ad_id, enabled=0)
        await save(id=cfg["id"] + 1, running=1, started=time.time(), last_sent=time.time(), last_refresh=time.time(),
                   paused_ads=paused, goal_hit=0)
    asyncio.create_task(_send_all_safe(bot))
    return None


async def _send_all_safe(bot: Bot) -> None:
    try:
        await send_all(bot)
    except Exception:
        log.exception("Петиция: рассылка")


async def stop(bot: Bot, why: str = "остановлена") -> None:
    async with _lock:
        cfg = await settings()
        if not cfg["running"]:
            return
        await save(running=0)
        for ad_id in cfg["paused_ads"]:
            if await db.get_ad(ad_id):
                await db.update_ad(ad_id, enabled=1)
        await save(paused_ads=[])
    await refresh_all(bot)   # последнее число на кнопках
    await notify(bot, await summary(cfg, why))


async def wipe(bot: Bot) -> int:
    """Удалить петицию: стоп без итога, копии из чатов (боту-админу Telegram даёт удалять и старые),
    подписи, копии и ответы стираются из базы, настройки сбрасываются. Возвращает, из скольких чатов убрал."""
    cfg = await settings()
    if cfg["running"]:
        async with _lock:
            for ad_id in cfg["paused_ads"]:
                if await db.get_ad(ad_id):
                    await db.update_ad(ad_id, enabled=1)
    removed = 0
    for pid in range(max(0, cfg["id"] - 5), cfg["id"] + 1):
        for c in await db.petition_copies(pid):
            try:
                await bot.delete_message(c["chat_id"], c["message_id"])
                removed += 1
            except Exception:
                pass
    for table in ("petition_signs", "petition_copies", "petition_replies"):   # удалить значит удалить из базы
        await db.conn().execute(f"DELETE FROM {table}")
    await db.conn().commit()
    await db.kv_set("petition", json.dumps(DEFAULTS))
    return removed


async def summary(cfg: dict, why: str) -> str:
    from bot.textutil import esc
    pid = cfg["id"]
    n = await db.petition_count(pid)
    replies, plus = await db.petition_reply_stats(pid)
    top = []
    for chat_id, k in await db.petition_top_chats(pid):
        chat = await db.get_chat(chat_id)
        top.append(f"{esc((chat['title'] if chat else '') or str(chat_id))}: {k}")
    return (f"✍️ <b>Петиция {esc(title(cfg))} закончилась</b> ({why})\n\n"
            f"Подписей: <b>{n}</b> из {cfg['goal']}\n"
            f"Ответов: {replies}, из них плюсов: {plus}\n"
            + ("Больше всего подписей:\n" + "\n".join(f"{i}. {t}" for i, t in enumerate(top, 1)) if top
               else "Подписей пока нет"))


async def notify(bot: Bot, text: str) -> None:
    from bot import notify as nt
    await nt.owners(bot, text)
    cfg = await settings()
    if cfg["reply_group"]:
        try:
            await bot.send_message(cfg["reply_group"], text, parse_mode="HTML")
        except Exception as exc:
            log.warning("Петиция: группа ответов %s недоступна: %s", cfg["reply_group"], exc)


async def refresh_all(bot: Bot, force: bool = False) -> None:
    """Обновить число на кнопке в живых копиях, где оно устарело."""
    cfg = await settings()
    if not cfg["id"]:
        return
    n = await db.petition_count(cfg["id"])
    await save(last_refresh=time.time())
    for copy in await db.petition_copies(cfg["id"]):
        if copy["shown"] == n and not force:
            continue
        try:
            await bot.edit_message_reply_markup(chat_id=copy["chat_id"], message_id=copy["message_id"],
                                                reply_markup=markup(cfg["id"], n, cfg["goal"]))
        except TelegramRetryAfter as exc:
            await asyncio.sleep(exc.retry_after + 1)
            continue
        except Exception:
            pass   # сообщение удалили или число и так такое
        await db.petition_set_shown(cfg["id"], copy["chat_id"], n)
        await asyncio.sleep(0.5)


async def sign(bot: Bot, pid: int, user_id: int, chat_id: int, message: Message | None) -> str:
    """Нажали «Подписать». Возвращает текст всплывашки."""
    cfg = await settings()
    if not cfg["running"] or pid != cfg["id"]:
        return "Эта петиция уже закончилась"
    if not await db.petition_sign(pid, user_id, chat_id):
        return "Ты уже подписал"
    n = await db.petition_count(pid)
    if message is not None:
        try:
            await bot.edit_message_reply_markup(chat_id=chat_id, message_id=message.message_id,
                                                reply_markup=markup(pid, n, cfg["goal"]))
            await db.petition_set_shown(pid, chat_id, n)
        except Exception:
            pass
    if n >= cfg["goal"] and not cfg["goal_hit"]:
        await save(goal_hit=1)
        asyncio.create_task(notify(bot, f"🎉 Набрали {cfg['goal']} подписей"))
    return f"✅ Подпись учтена, ты {n}-й"


_PLUS = re.compile(r"^\s*(?:\+{1,3}1?(?!\w)|(?:за|да|хочу|ждём|ждем|давай|го)\b|👍|🔥)", re.I)


async def on_reply(bot: Bot, message: Message) -> bool:
    """Ответ на копию петиции: переслать в группу ответов. True, если это был ответ на петицию."""
    rt = message.reply_to_message
    if not rt:
        return False
    pid = await db.petition_is_copy(message.chat.id, rt.message_id)
    if not pid:
        return False
    from bot.textutil import esc
    cfg = await settings()
    text = message.text or message.caption or ""
    plus = bool(_PLUS.match(text))
    u = message.from_user
    await db.petition_add_reply(pid, message.chat.id, u.id if u else 0, text, plus)
    if not cfg["reply_group"]:
        return True
    chat = await db.get_chat(message.chat.id)
    members = chat["members"] if chat and chat["members"] else 0
    who = esc(u.full_name) if u else "кто-то"
    if u and u.username:
        who += f" (@{esc(u.username)})"
    head = (f"💬 <b>Ответ на пост</b> {esc(title(cfg))}\n"
            f"Чат: {esc(message.chat.title or '')}" + (f" · {members} участников" if members else "") + "\n"
            f"Кто: {who}")
    try:
        if message.text:
            await bot.send_message(cfg["reply_group"], f"{head}\n{esc(text)}", parse_mode="HTML")
        else:
            await bot.send_message(cfg["reply_group"], head, parse_mode="HTML")
            await bot.copy_message(cfg["reply_group"], message.chat.id, message.message_id)
    except Exception as exc:
        log.warning("Петиция: ответ не переслался в группу %s: %s", cfg["reply_group"], exc)
    return True


async def tick(bot: Bot) -> None:
    cfg = await settings()
    if not cfg["running"]:
        return
    now = time.time()
    if now >= until(cfg):
        return await stop(bot, "закончился срок")
    if now - cfg["last_sent"] >= cfg["every_h"] * 3600:
        await send_all(bot)
    elif now - cfg["last_refresh"] >= REFRESH:
        await refresh_all(bot)


async def run_scheduler(bot: Bot) -> None:
    while True:
        try:
            await tick(bot)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Петиция: планировщик")
        await asyncio.sleep(30)
