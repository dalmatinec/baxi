"""🎄 Новогодний пакет: ёлка чата (дальше мешок Деда Мороза, промокоды, снеговик).
Временный: после праздников выключается в /admin → Настройки → 🎄 Новый год или сам после даты «до».
Чтобы убрать совсем, удали эту папку и строку "newyear" в bot/seasonal/__init__.py."""

from bot import config

ROUTERS, ADMIN_ROUTERS, SETTINGS_BUTTONS, TASKS, WEB, HOOKS = [], [], [], [], [], []
if not config.LITE:
    from bot.seasonal.newyear import admin, bag, handlers, promo, snowman, tree
    ROUTERS = [promo.router, handlers.router]
    ADMIN_ROUTERS = [admin.router]
    SETTINGS_BUTTONS = [("🎄 Новый год", "ny:menu")]
    TASKS = [tree.run_scheduler, bag.run_scheduler, snowman.run_scheduler]
    HOOKS = [snowman.on_message]
    WEB = [bag.add_routes]
