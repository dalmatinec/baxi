"""📢 Канал и 💬 чат Бакси: ссылки задаёт владелец в админке (Реклама → Канал и чат), в главном меню
кнопка 🌐 Сообщество, внутри канал, чат и сайт. Плюс описание бота в Telegram (то, что видно до /start и в профиле бота)."""

import logging
import re

from aiogram import Bot

from bot import config, db

log = logging.getLogger(__name__)

KEYS = {"channel": ("baksi_channel", "📢 Канал Бакси"), "chat": ("baksi_chat", "💬 Чат Бакси")}
# созданные владельцем 27.12.2026; в админке можно заменить или убрать (убранное хранится как «-»)
DEFAULTS = {"channel": "https://t.me/baksi_news", "chat": "https://t.me/baksi_chat"}


def normalize(text: str) -> str | None:
    """@name, t.me/name, https://t.me/+invite → https-ссылка. Не похоже на ссылку Telegram: None."""
    t = (text or "").strip()
    if re.fullmatch(r"@[A-Za-z][\w]{3,31}", t):
        return "https://t.me/" + t[1:]
    m = re.fullmatch(r"(?:https?://)?(?:t\.me|telegram\.me)/(\+?[\w-]{4,64})/?", t)
    return f"https://t.me/{m.group(1)}" if m else None


async def links() -> dict[str, str]:
    out = {}
    for k, (key, _) in KEYS.items():
        v = await db.kv_get(key)
        if v is None or v == "":   # не задавали: ссылка по умолчанию (у Нелли и своих ботов своих нет)
            v = DEFAULTS[k] if config.IS_MAIN and not config.LITE else ""
        out[k] = "" if v == "-" else v
    return out


async def menu_row() -> list[tuple[str, str]]:
    """Кнопки для экрана 🌐 Сообщество: только те, что заданы."""
    have = await links()
    return [(KEYS[k][1], url) for k, url in have.items() if url]


# ---------- описание бота в Telegram ----------
DESC_VERSION = "1"   # поднять, когда меняем текст ниже: при запуске бот обновит описание сам
SHORT = "Бакси + Гард: живой участник и полноценный модератор для Telegram-чатов. Игры, приветствия, антиспам."
DESCRIPTION = (
    "😼 Бакси: бот, который свой в каждом чате\n\n"
    "💬 Общается как живой участник и помнит людей\n"
    "🛡 Полноценный модератор: мут, бан, преды, антиспам, режим атаки\n"
    "👋 Встречает новичков и показывает правила\n"
    "🏆 Большие игры, спор дня, итоги и человек недели\n"
    "🤝 Спонсоры под приветствием: чат начинает зарабатывать\n\n"
    "Добавь в группу и настрой кнопками за минуту. Первые 3 дня бесплатно."
)


async def apply_description(bot: Bot) -> None:
    """Один раз на версию текста: описание и короткое описание бота. Только у главного Бакси."""
    if not config.IS_MAIN or config.LITE or config.FEMALE:
        return
    if await db.kv_get("bot_desc_version") == DESC_VERSION:
        return
    try:
        await bot.set_my_description(description=DESCRIPTION[:512])
        await bot.set_my_short_description(short_description=SHORT[:120])
        await db.kv_set("bot_desc_version", DESC_VERSION)
        log.info("Описание бота обновлено (версия %s)", DESC_VERSION)
    except Exception as exc:
        log.warning("Описание бота не обновилось: %s", exc)
