"""Админка в личке с ботом. Доступна только владельцам из OWNER_IDS."""

from aiogram import F, Router

from bot import config
from bot.handlers.admin import (ads, chats, clients, common, community, economy, guard, library, orders, owner_cmds,
                                people, petition, phrases, screens, settings, shop, support, tips)

router = Router(name="admin")
_owner = F.from_user.id.in_(config.OWNER_IDS)
router.message.filter(F.chat.type == "private", _owner)
router.callback_query.filter(_owner)
try:   # 🎁 конкурсы (bot/contest): первым, чтобы ввод приза и номера не перехватили другие разделы
    from bot.contest import admin as contest_admin
    router.include_router(contest_admin.router)
except ImportError:
    pass
router.include_routers(common.router, owner_cmds.router, chats.router, phrases.router, ads.router, support.router,
                      screens.router, orders.router, shop.router, people.router, settings.router, economy.router,
                      tips.router, guard.router, library.router, petition.router, community.router)
from bot import seasonal  # noqa: E402

from bot.handlers.admin import thanks  # noqa: E402

router.include_routers(thanks.router, *seasonal.admin_routers())
try:   # 🎮 большие игры: настройки и картинки (bot/play)
    from bot import play
    if not config.LITE:
        router.include_routers(*play.admin_routers())
except ImportError:
    pass
if config.IS_MAIN:
    router.include_router(clients.router)

