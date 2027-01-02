from aiogram import Router

from bot.handlers import (adshop, admin, bottom, chatadmin, chatwizard, commands, dossier, economy, extras, fun, games,
                          group, members, horo, itogi, owner_chat, private, rand, stars, voicetext, weather)


from bot import seasonal  # noqa: E402  🎄 сезонные фишки (новый год): удалить папку, и их нет


def _guard_routers() -> tuple[list, list]:
    """🛡 bot/guard: (ранние: настройки и автозащита, после members: команды, игры с записью, ФК). Нет папки: пусто."""
    try:
        from bot.guard.fc.handlers import router as fc
        from bot.guard.lobby.handlers import router as lobby
        from bot.guard.moderation.admin import router as moderation_admin
        from bot.guard.moderation.autoprotect.handlers import router as autoprotect
        from bot.guard.moderation.handlers import router as moderation
        from bot.guard.moderation.help import router as moderation_help
        from bot.guard.moderation.settings import router as moderation_settings
        from bot.guard.promote import router as promote
    except ImportError:
        return [], []
    return [moderation_admin, moderation_settings, autoprotect], [moderation, promote, moderation_help, lobby, fc]


def _contest_routers() -> list:
    """🎁 Конкурсы (bot/contest): личка участника. Нет папки: конкурсов нет, остальное работает."""
    try:
        from bot.contest import dm
        return [dm.router]
    except ImportError:
        return []


def _cars_routers() -> list:
    """🚘 Машины и гонки (bot/cars). Нет папки: их нет, остальное работает."""
    try:
        from bot.cars import handlers as cars
        from bot.cars import race_chat
        return [race_chat.router, cars.router]
    except ImportError:
        return []


def _pay_routers() -> list:
    """💳 Ввод своей суммы монет, скрин оплаты и пожелание к своей машине: первыми, ловят только тех, кого ждут."""
    try:
        from bot.cars import own_admin
        from bot.pay import handlers as pay
        return [pay.router, own_admin.public]
    except ImportError:
        return []


def _rp_routers() -> list:
    """🤗 Обнять, поцеловать... ответом (bot/rp) и 🎡 колесо (bot/wheel). Нет папки: фишки нет."""
    out = []
    try:
        from bot.rp import handlers as rp
        out.append(rp.router)
    except ImportError:
        pass
    try:
        from bot.wheel import handlers as wheel
        out.append(wheel.router)
    except ImportError:
        pass
    try:   # 🥊 файтинг (тест): /fight в личке
        from bot.fight import handlers as fight
        out.append(fight.router)
    except ImportError:
        pass
    return out


def _from_human(message) -> bool:
    return not (message.from_user and message.from_user.is_bot)


_OTHER_CMD = __import__("re").compile(r"^\s*/\w+@(\w+)")


async def _not_other_bots_command(message, bot) -> bool:
    """/start@crocodile_bot и любые команды другим ботам: не наши, ни один раздел на них не отвечает."""
    m = _OTHER_CMD.match(message.text or message.caption or "")
    if not m:
        return True
    me = await bot.me()
    return m.group(1).lower() == (me.username or "").lower()


def setup() -> Router:
    """Порядок важен: сначала админка и служебные события, потом игры, потом обычная болтовня."""
    from bot import config
    root = Router(name="root")
    full = not config.LITE   # облегчённая версия «для актива»: без денег, игр и гороскопа
    early, mod = _guard_routers()
    routers = [*(_pay_routers() if full else []), bottom.router, *early, admin.router, members.router, *mod, owner_chat.router, voicetext.router,
               economy.router if full else None, *(_cars_routers() if full else []), weather.router if full else None, horo.router if full else None,
               commands.router, extras.router, itogi.router if full else None, *_contest_routers(),
               *seasonal.routers(), rand.router if full else None, dossier.router, *_rp_routers(),
               fun.router, games.router if full else None, group.router, stars.router, adshop.router,
               chatadmin.router, chatwizard.router, private.router]
    for r in routers:
        if r is not None:
            r.message.filter(_not_other_bots_command)
    for r in routers:   # игры, деньги, погода, команды: только для людей. Сообщения ботов (и бота-друга) видит
        if r is not None and r is not group.router:   # только болтовня, там у бота-друга свои правила
            r.message.filter(_from_human)
    root.include_routers(*[r for r in routers if r is not None])
    return root
