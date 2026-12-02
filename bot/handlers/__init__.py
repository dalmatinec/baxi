from aiogram import Router

from bot.handlers import (adshop, admin, chatadmin, chatwizard, commands, economy, fun, games, group, members,
                          horo, owner_chat, private, stars, voicetext, weather)


def setup() -> Router:
    """Порядок важен: сначала админка и служебные события, потом игры, потом обычная болтовня."""
    root = Router(name="root")
    root.include_routers(admin.router, members.router, owner_chat.router, voicetext.router, economy.router, weather.router, horo.router, commands.router, fun.router, games.router, group.router, stars.router, adshop.router, chatadmin.router, chatwizard.router,
                         private.router)
    return root
