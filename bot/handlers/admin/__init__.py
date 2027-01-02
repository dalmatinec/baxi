"""Админка в личке с ботом. Доступна только владельцам из OWNER_IDS."""

from aiogram import F, Router

from bot import config
from bot.handlers.admin import (ads, bank, bottom, chats, clients, common, community, economy, guard, library, orders,
                                owner_cmds, people, phrases, products, screens, settings, shop, support, tips)

router = Router(name="admin")
_owner = F.from_user.id.in_(config.OWNER_IDS)
router.message.filter(F.chat.type == "private", _owner)
router.callback_query.filter(_owner)
try:   # 🚘 машины и дома (bot/cars): ввод стикера и цифр раньше других разделов
    from bot.cars import admin as cars_admin
    from bot.cars import own_admin
    from bot.pay import admin as pay_admin
    router.include_routers(cars_admin.router, own_admin.router, pay_admin.router)
except ImportError:
    pass
try:   # 🎁 конкурсы (bot/contest): первым, чтобы ввод приза и номера не перехватили другие разделы
    from bot.contest import admin as contest_admin
    router.include_router(contest_admin.router)
except ImportError:
    pass
router.include_routers(common.router, owner_cmds.router, chats.router, phrases.router, ads.router, support.router,
                      screens.router, bottom.router, bank.router, orders.router, products.router, shop.router, people.router, settings.router, economy.router,
                      tips.router, guard.router, library.router, community.router)
from bot import seasonal  # noqa: E402

from bot.handlers.admin import thanks  # noqa: E402

from bot.handlers.admin import itogi as itogi_admin  # noqa: E402

router.include_routers(thanks.router, itogi_admin.router, *seasonal.admin_routers())
try:   # 🎡 колесо фортуны
    from bot.wheel import admin as wheel_admin
    router.include_router(wheel_admin.router)
except ImportError:
    pass
if config.IS_MAIN:
    router.include_router(clients.router)

