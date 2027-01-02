"""🎁 Конкурсы: условия, проверка подписок, тексты."""

import logging
import re
from datetime import datetime, timedelta

from aiogram import Bot

from bot import config
from bot.contest import store

log = logging.getLogger(__name__)

COND_TEXT = {"channel": "Подписаться на канал", "chat": "Вступить в чат Бакси", "bot": "Запустить бота",
             "site": "Открыть наш сайт"}
COND_ICON = {"channel": "📢", "chat": "💬", "bot": "🤖", "site": "🌐"}
TIMES = ("18:00", "19:00", "20:00", "21:00", "22:00", "завтра 21:00")   # время итогов по кругу


def chat_ref(link: str) -> str | None:
    """https://t.me/baksi_news → @baksi_news. Пригласительную ссылку (+...) проверить нельзя: None."""
    m = re.fullmatch(r"https?://t\.me/([A-Za-z]\w{3,31})/?", link or "")
    return "@" + m.group(1) if m else None


def ends_from(choice: str, now: datetime | None = None) -> float:
    now = now or datetime.now(config.TZ)
    tomorrow = choice.startswith("завтра")
    hh, mm = (int(x) for x in choice.split()[-1].split(":"))
    end = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if tomorrow or end <= now:
        end += timedelta(days=1)
    return end.timestamp()


def parse_when(text: str, now: datetime | None = None) -> float | None:
    """Своё время итогов: 24 или 24ч (через 24 часа), 3д (через 3 дня), 21:30 (сегодня или завтра),
    завтра 12:00, 31.12 20:00. Только в будущем и не дальше 60 дней."""
    now = now or datetime.now(config.TZ)
    t = " ".join((text or "").lower().replace("в ", "").split())
    end = None
    m = re.fullmatch(r"(\d{1,4})\s*(ч|h|час|часа|часов)?", t)
    if m:
        end = now + timedelta(hours=int(m.group(1)))
    m = m or re.fullmatch(r"(\d{1,2})\s*(д|d|дн|дня|дней|день)", t)
    if end is None and m:
        end = now + timedelta(days=int(m.group(1)))
    m2 = re.fullmatch(r"(завтра\s+)?(\d{1,2})[:.](\d{2})", t)
    if end is None and m2:
        hh, mm = int(m2.group(2)), int(m2.group(3))
        if hh > 23 or mm > 59:
            return None
        end = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if m2.group(1) or end <= now:
            end += timedelta(days=1)
    m3 = re.fullmatch(r"(\d{1,2})\.(\d{1,2})(?:\.\d{2,4})?\s+(\d{1,2})[:.](\d{2})", t)
    if end is None and m3:
        try:
            end = now.replace(month=int(m3.group(2)), day=int(m3.group(1)), hour=int(m3.group(3)),
                              minute=int(m3.group(4)), second=0, microsecond=0)
        except ValueError:
            return None
        if end <= now:
            end = end.replace(year=end.year + 1)
    if end is None or end <= now or end - now > timedelta(days=60):
        return None
    return end.timestamp()


def when_text(ts: float) -> str:
    end = datetime.fromtimestamp(ts, config.TZ)
    today = datetime.now(config.TZ).date()
    day = "сегодня" if end.date() == today else "завтра" if end.date() == today + timedelta(days=1) \
        else end.strftime("%d.%m")
    return f"{day} в {end:%H:%M}"


async def links() -> dict[str, str]:
    from bot.services import community
    return await community.links()


async def check(bot: Bot, row, user_id: int) -> dict[str, bool]:
    """Что выполнено: {условие: да/нет}. Не проверить подписку (бот не админ в канале): считаем выполненным."""
    have = await links()
    out = {}
    for c in store.conds_of(row):
        if c == "bot":
            out[c] = True
        elif c == "site":
            out[c] = await store.seen(row["id"], user_id)
        else:
            ref = chat_ref(have["channel" if c == "channel" else "chat"])
            out[c] = True if ref is None else await is_member(bot, ref, user_id)
    return out


async def is_member(bot: Bot, ref: str, user_id: int) -> bool:
    try:
        m = await bot.get_chat_member(ref, user_id)
    except Exception as exc:
        # не смогли проверить: НЕ засчитываем (раньше засчитывали, и в список попадали неподписанные)
        log.warning("Конкурс: не проверил %s в %s: %s", user_id, ref, exc)
        await _warn_owner(bot, ref, exc)
        return False
    if m.status in ("creator", "administrator", "member"):
        return True
    return m.status == "restricted" and bool(getattr(m, "is_member", False))


_warned: dict[str, float] = {}


async def _warn_owner(bot: Bot, ref: str, exc: Exception) -> None:
    """Раз в час говорим владельцу, что подписку в канале/чате проверить нельзя (обычно бот не админ)."""
    import time
    if time.time() - _warned.get(ref, 0) < 3600:
        return
    _warned[ref] = time.time()
    try:
        from bot import notify
        await notify.owners(bot, f"⚠️ <b>Конкурс:</b> не могу проверить подписку в {ref}. Сделай бота админом там, "
                                 f"иначе никто не сможет участвовать.\n<i>{str(exc)[:150]}</i>")
    except Exception:
        pass


async def can_check(bot: Bot) -> list[str]:
    """Чего не хватает боту для проверки: список предупреждений владельцу."""
    have = await links()
    warn = []
    for c, name in (("channel", "канал"), ("chat", "чат")):
        ref = chat_ref(have[c])
        if not ref:
            warn.append(f"{name}: ссылка не @username, подписку проверить нельзя")
            continue
        try:
            me = await bot.get_chat_member(ref, bot.id)
            if c == "channel" and me.status not in ("administrator", "creator"):
                warn.append(f"{name} {ref}: бот не админ, подписку проверить нельзя")
        except Exception:
            warn.append(f"{name} {ref}: бот там не состоит")
    return warn


def note_of(row) -> str:
    """Своё сообщение владельца (HTML), пусто если нет."""
    try:
        return (row["note"] or "").strip()
    except (KeyError, IndexError):
        return ""


def _note_block(row) -> str:
    n = note_of(row)
    return f"\n\n{n}" if n else ""


def post_text(row, people: int = 0) -> str:
    lines = [f"{COND_ICON[c]} {COND_TEXT[c]}" for c in store.conds_of(row)]
    return (f"🎁 <b>Розыгрыш {row['prize']}</b>" + _note_block(row) + "\n\nУсловия:\n" + "\n".join(lines) +
            f"\n\nИтоги {when_text(row['ends_at'])}, победителя выберет рандом 🎲"
            + (f"\nУчастников: {people}" if people else ""))


def status_text(row, done: dict[str, bool] | None) -> str:
    lines = []
    for c in store.conds_of(row):
        mark = "✅" if (done or {}).get(c) or c == "bot" else "❌"
        lines.append(f"{mark} {COND_TEXT[c]}")
    return (f"🎁 <b>Розыгрыш {row['prize']}</b>" + _note_block(row) + f"\nИтоги {when_text(row['ends_at'])}\n\nВыполни условия:\n"
            + "\n".join(lines))


def site_url(cid: int) -> str:
    return f"{config.SITE_URL}/baxi.html?cn={cid}" if config.SITE_URL else ""
