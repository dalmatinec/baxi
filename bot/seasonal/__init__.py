"""Сезонные фишки (новый год и т.п.). Каждая живёт в своей папке. Удалить папку: фишка пропадёт,
всё остальное работает, здесь ничего менять не нужно."""

import importlib
import logging

log = logging.getLogger(__name__)
PACKAGES = ["newyear"]


def _mods():
    for name in PACKAGES:
        try:
            yield importlib.import_module(f"bot.seasonal.{name}")
        except ImportError:
            continue


def routers() -> list:
    return [r for m in _mods() for r in getattr(m, "ROUTERS", [])]


def admin_routers() -> list:
    return [r for m in _mods() for r in getattr(m, "ADMIN_ROUTERS", [])]


def settings_buttons() -> list[tuple]:
    """Кнопки в /admin → Настройки."""
    return [b for m in _mods() for b in getattr(m, "SETTINGS_BUTTONS", [])]


def web_routes(app) -> None:
    """Входы для страниц на сайте (через тот же 127.0.0.1 и Caddy /api)."""
    for m in _mods():
        for add in getattr(m, "WEB", []):
            add(app)


async def on_message(chat_id: int, user_id: int, name: str) -> None:
    """Каждое сообщение человека в группе (снеговик и т.п.)."""
    for m in _mods():
        for hook in getattr(m, "HOOKS", []):
            try:
                await hook(chat_id, user_id, name)
            except Exception:
                log.exception("Сезонный обработчик сообщений")


def start_tasks(bot) -> list:
    import asyncio
    return [asyncio.create_task(t(bot)) for m in _mods() for t in getattr(m, "TASKS", [])]
