"""🎮 Большие игры Бакси: детектив, последний день. Всё в этой папке.

Убрать игры целиком: удалить папку bot/play, остальной бот работает (места подключения обёрнуты в try).
Откатить к состоянию до игр: ветка before-games в GitHub.

Каждая игра: своя папка с INFO (название, сколько игроков, правила) и функцией run(bot, lobby).
core/ общее: лобби (набор игроков), библиотека картинок, статистика, админка игр."""

import importlib
import logging

log = logging.getLogger(__name__)
GAMES = ["detective", "survival"]   # 🔨 auction убран 28.12 (код в папке остался)


def _mods():
    for name in GAMES:
        try:
            yield importlib.import_module(f"bot.play.{name}")
        except ImportError:
            log.exception("Игра %s не загрузилась", name)


def games() -> list:
    """Модули игр, у которых есть INFO."""
    return [m for m in _mods() if hasattr(m, "INFO")]


def game(key: str):
    for m in games():
        if m.INFO["key"] == key:
            return m
    return None


def routers() -> list:
    from bot.play.core import handlers
    return [handlers.router, *[r for m in games() for r in getattr(m, "ROUTERS", [])]]


def admin_routers() -> list:
    from bot.play.core import admin
    return [admin.router, *[r for m in games() for r in getattr(m, "ADMIN_ROUTERS", [])]]
