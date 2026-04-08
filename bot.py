# -*- coding: utf-8 -*-
"""
Точка входа: polling или webhook + APScheduler (напоминания, follow-up 30 дней).
"""
from __future__ import annotations

import asyncio
import logging
import sys

from aiohttp import web
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from zoneinfo import ZoneInfo

import config
from database.db import Database
from handlers import setup_routers
from middlewares.deps import DependencyMiddleware
from utils.followup import run_return_visit_followups
from utils.reminders import build_scheduler, reconcile_missed_reminders, restore_reminders

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    stream=sys.stdout,
    force=True,
)
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(line_buffering=True)
    except Exception:
        pass

logger = logging.getLogger("belokovs_nail_booking_bot")
logging.getLogger("aiogram.dispatcher").setLevel(logging.INFO)


async def main() -> None:
    if not config.BOT_TOKEN:
        logger.error("Создайте .env из .env.example и укажите BOT_TOKEN.")
        sys.exit(1)
    if not config.ADMIN_ID:
        logger.error("Укажите ADMIN_ID в .env.")
        sys.exit(1)

    db = Database()
    await db.connect()

    scheduler = build_scheduler()
    scheduler.start()

    session = AiohttpSession(timeout=120.0)
    bot = Bot(
        token=config.BOT_TOKEN,
        session=session,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher(storage=MemoryStorage())
    dp.update.middleware(DependencyMiddleware(db, scheduler))
    dp.include_router(setup_routers())

    logger.info("Восстанавливаю напоминания из базы…")
    await restore_reminders(scheduler, bot, db)
    logger.info("Напоминания обработаны.")

    async def reminder_reconcile_tick() -> None:
        await reconcile_missed_reminders(bot, db)

    async def followup_daily_tick() -> None:
        await run_return_visit_followups(bot, db)

    scheduler.add_job(
        reminder_reconcile_tick,
        "interval",
        minutes=10,
        id="reminder_reconcile",
        replace_existing=True,
    )
    scheduler.add_job(
        followup_daily_tick,
        CronTrigger(hour=11, minute=0, timezone=ZoneInfo(config.TIMEZONE)),
        id="followup_30d",
        replace_existing=True,
    )

    api_timeout = 90.0
    try:
        logger.info("Соединение с api.telegram.org (проверка токена)…")
        me = await asyncio.wait_for(bot.get_me(), timeout=api_timeout)
        logger.info("Токен верный, бот: @%s (id=%s)", me.username or "—", me.id)
    except asyncio.TimeoutError:
        logger.error(
            "Таймаут Telegram API (%s с). Проверьте сеть/VPN.",
            int(api_timeout),
        )
        await bot.session.close()
        await db.close()
        scheduler.shutdown(wait=False)
        sys.exit(1)

    if config.BOT_MODE == "webhook":
        if not config.WEBHOOK_URL:
            logger.error("Для webhook укажите WEBHOOK_URL (https://...) в .env")
            sys.exit(1)
        await _run_webhook(bot, dp, scheduler, db)
    else:
        try:
            logger.info("Сброс webhook (режим polling)…")
            await asyncio.wait_for(
                bot.delete_webhook(drop_pending_updates=True),
                timeout=api_timeout,
            )
        except asyncio.TimeoutError:
            logger.error("Таймаут delete_webhook.")
            await bot.session.close()
            await db.close()
            scheduler.shutdown(wait=False)
            sys.exit(1)

        logger.info("Запуск long polling…")
        logger.info(
            "Бот в сети. Подстраховка напоминаний каждые 10 мин; follow-up в 11:00 (%s).",
            config.TIMEZONE,
        )
        try:
            await dp.start_polling(bot)
        finally:
            scheduler.shutdown(wait=False)
            await db.close()
            await bot.session.close()


async def _run_webhook(
    bot: Bot,
    dp: Dispatcher,
    scheduler: AsyncIOScheduler,
    db: Database,
) -> None:
    app = web.Application()

    secret = config.WEBHOOK_SECRET or None
    wh_handler = SimpleRequestHandler(
        dispatcher=dp,
        bot=bot,
        secret_token=secret,
    )
    wh_handler.register(app, path=config.WEBHOOK_PATH)
    setup_application(app, dp, bot=bot)

    full_url = config.WEBHOOK_URL.rstrip("/") + config.WEBHOOK_PATH

    async def on_startup(_: web.Application) -> None:
        await bot.set_webhook(
            url=full_url,
            drop_pending_updates=True,
            secret_token=secret,
            allowed_updates=dp.resolve_used_update_types(),
        )
        logger.info("Webhook установлен: %s", full_url)

    async def on_shutdown(_: web.Application) -> None:
        await bot.delete_webhook(drop_pending_updates=False)
        scheduler.shutdown(wait=False)
        await db.close()
        await bot.session.close()

    app.on_startup.append(on_startup)
    app.on_shutdown.append(on_shutdown)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, config.WEB_SERVER_HOST, config.WEB_SERVER_PORT)
    await site.start()
    logger.info(
        "HTTP для webhook: http://%s:%s → Cloudflare Tunnel сюда",
        config.WEB_SERVER_HOST,
        config.WEB_SERVER_PORT,
    )
    logger.info("Бот в сети (webhook). Follow-up: ежедневно 11:00 (%s).", config.TIMEZONE)

    stop = asyncio.Event()

    def _ask_stop(*_: object) -> None:
        stop.set()

    try:
        loop = asyncio.get_running_loop()
        if hasattr(loop, "add_signal_handler"):
            try:
                import signal

                loop.add_signal_handler(signal.SIGINT, _ask_stop)
                loop.add_signal_handler(signal.SIGTERM, _ask_stop)
            except NotImplementedError:
                pass
    except Exception:
        pass

    await stop.wait()
    await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
