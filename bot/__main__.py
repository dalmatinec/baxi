"""Запуск: python -m bot"""

import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage

from bot import ai, config, db, handlers
from bot.middlewares import CommandResetsState, GroupTracker, SkipStale
from bot.services.out import sanitize_requests
from bot.services import adorders, ads, daily, emoji, stars
from bot.services.commands_menu import set_commands

log = logging.getLogger("bot")

async def main() -> None:
    config.check()
    logging.basicConfig(level=config.LOG_LEVEL,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("aiogram.event").setLevel(logging.WARNING)

    await db.connect()
    from bot.economy import store as economy_store
    await economy_store.init()  # таблицы кошельков, детей и животных
    await db.rescale_old_spend()   # один раз: старые дни по старым ценам приводим к реальным
    limit = await db.kv_get("daily_limit")
    if limit:
        config.DAILY_LIMIT_USD = float(limit)  # лимит, заданный в админке, главнее .env
    from bot.services import plans
    await plans.load()
    from bot.services import maint
    await maint.load()  # режим «меня обновляют» переживает перезапуск
    from bot.services import out
    await out.load_tags()  # чаты, где бот тегает человека в каждом сообщении
    from bot.services import menu
    await menu.upgrade_start()  # новый порядок кнопок главного меню
    await stars.refresh_looks()
    bot = Bot(config.BOT_TOKEN, session=_session())
    bot.session.middleware(sanitize_requests)  # никаких длинных тире и ёлочек ни в одном сообщении
    from bot.services.fitkb import fit_requests
    bot.session.middleware(fit_requests)       # кнопки никогда не обрезаются: раскладка и ширина пузыря
    from bot.services.out import auto_retry
    bot.session.middleware(auto_retry)         # лимиты Telegram (429): подождать и отправить ещё раз
    from bot.services import bottom
    await bottom.load()
    bot.session.middleware(bottom.track_requests)   # ⌨️ последний экран в личке; эмодзи на кнопках не прошли: без них
    dp = Dispatcher(storage=MemoryStorage())
    from bot.services.dmban import DmBan
    dp.message.outer_middleware(DmBan())          # 🚫 бан в личке: спамерам бот в личке молчит
    dp.callback_query.outer_middleware(DmBan())
    dp.message.outer_middleware(CommandResetsState())
    dp.message.outer_middleware(GroupTracker())
    dp.message.outer_middleware(SkipStale())   # после перезапуска отвечаем только на сообщения не старше 30 сек
    from bot.handlers.bottom import ButtonGuard
    dp.callback_query.outer_middleware(ButtonGuard())   # ⌨️ кнопки в личке: одно действие за раз, без долбёжки
    dp.include_router(handlers.setup())

    me = None
    for attempt in range(30):   # Telegram не отвечает (сеть сервера): ждём и пробуем, а не падаем
        try:
            me = await bot.me()
            break
        except Exception as exc:
            logging.getLogger(__name__).warning("Telegram не отвечает (%s), попытка %s из 30", exc, attempt + 1)
            await asyncio.sleep(10)
    if me is None:
        raise SystemExit("Telegram не отвечает 5 минут: проверь сеть сервера (curl https://api.telegram.org)")
    if not config.DEFAULT_NAME:
        config.DEFAULT_NAME = me.first_name or "бот"
        fixed = await db.fix_legacy_name(config.DEFAULT_NAME)
        if fixed:
            log.info("Переименовал бота из «%s» в «%s» в %s чатах", config.LEGACY_NAME, config.DEFAULT_NAME, fixed)
    if config.RENAME_FROM and config.DEFAULT_NAME:
        renamed = await db.rename_default(config.RENAME_FROM, config.DEFAULT_NAME)
        if renamed:
            log.info("Переименовал бота из «%s» в «%s» в %s чатах", config.RENAME_FROM[0], config.DEFAULT_NAME, renamed)
    log.info("Бот @%s запущен. ИИ: %s", me.username,
             "включён" if ai.enabled() else "выключен (нет AI_API_KEY)")
    await set_commands(bot)
    from bot.economy import escrow
    await escrow.refund_all(bot)   # ♻️ ставки, оставшиеся «в воздухе» с прошлого запуска, вернуть людям
    from bot.services import community
    await community.apply_description(bot)   # описание бота в Telegram, один раз на версию текста
    await emoji.load()
    from bot.services import creator
    await creator.refresh(bot, force=True)   # все юзернеймы создателя, в том числе NFT

    scheduler = asyncio.create_task(ads.run_scheduler(bot))
    planner = asyncio.create_task(daily.run_scheduler(bot))
    orders = asyncio.create_task(adorders.run_scheduler(bot))
    from bot.services import itogi_card, itogi_web
    itogi_runner = await itogi_web.run(bot)   # 🎁 итоги года: вход для мини-аппа на 127.0.0.1
    year_card = asyncio.create_task(itogi_card.run_scheduler(bot))
    from bot import seasonal
    try:   # 🛡 bot/guard: таймеры ходов в перестрелке после перезапуска
        from bot.guard.lobby import handlers as guard_lobby
        await guard_lobby.resume(bot)
    except ImportError:
        pass
    season_tasks = seasonal.start_tasks(bot)   # 🎄 новый год: ёлки зажигаются сами в заданный час
    try:   # 🎁 конкурсы: в назначенное время закрыть приём и написать владельцу
        from bot.contest import admin as contest_admin
        season_tasks.append(asyncio.create_task(contest_admin.run_scheduler(bot)))
    except ImportError:
        pass
    try:
        await bot.delete_webhook(drop_pending_updates=False)   # пришедшее за время перезапуска: свежее до 30 сек
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        scheduler.cancel()
        planner.cancel()
        orders.cancel()
        year_card.cancel()
        for t in season_tasks:
            t.cancel()
        if itogi_runner:
            await itogi_runner.cleanup()
        await ai.close()
        await db.close()
        await bot.session.close()


def _session():
    """Сессия Telegram. Есть orjson: JSON в 3-5 раз быстрее. Нет: обычный json, всё работает как раньше."""
    from aiogram.client.session.aiohttp import AiohttpSession
    try:
        import orjson
        return AiohttpSession(json_loads=orjson.loads, json_dumps=lambda o: orjson.dumps(o).decode())
    except ImportError:
        return AiohttpSession()


def _fast_loop() -> None:
    """uvloop: цикл событий в 2-4 раза быстрее стандартного (так по умолчанию делают, например, Azure Functions).
    Не установлен: работаем на обычном asyncio."""
    try:
        import uvloop
        asyncio.set_event_loop_policy(uvloop.EventLoopPolicy())
    except ImportError:
        pass


if __name__ == "__main__":
    _fast_loop()
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit) as exc:
        if isinstance(exc, SystemExit) and exc.code not in (None, 0):
            raise
