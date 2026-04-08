# -*- coding: utf-8 -*-
"""
Планировщик напоминаний за 24 часа до визита (APScheduler + AsyncIO).
После перезапуска задачи восстанавливаются из БД (restore_reminders).
Подстраховка: reconcile_missed_reminders каждые 10 минут.
"""
from __future__ import annotations

import html
import logging
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from aiogram import Bot
from apscheduler.jobstores.memory import MemoryJobStore
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from config import TIMEZONE
from database.db import Database

logger = logging.getLogger(__name__)

# Услуга подставляется из записи (название выбрал клиент)
REMINDER_HTML = (
    "🔔 <b>Напоминание</b>\n"
    "┏━━━━━━━━━━━━━━━━━━━━┓\n"
    "┗━━━━━━━━━━━━━━━━━━━━┛\n\n"
    "Напоминаем, что вы записаны на <b>{service}</b> завтра в <b>{time}</b>.\n\n"
    "Ждём вас 💖"
)

JOB_ID_PREFIX = "reminder_"


def reminder_job_id(booking_id: int) -> str:
    return f"{JOB_ID_PREFIX}{booking_id}"


def build_scheduler() -> AsyncIOScheduler:
    return AsyncIOScheduler(
        jobstores={"default": MemoryJobStore()},
        timezone=ZoneInfo(TIMEZONE),
        job_defaults={
            "misfire_grace_time": 86400 * 2,
            "coalesce": True,
            "max_instances": 1,
        },
    )


def _appointment_datetime(work_date: str, time_str: str) -> datetime:
    d = date.fromisoformat(work_date)
    hh, mm = map(int, time_str.split(":")[:2])
    return datetime.combine(d, time(hh, mm), tzinfo=ZoneInfo(TIMEZONE))


async def send_reminder_job(bot: Bot, db: Database, booking_id: int, user_id: int, time_str: str) -> None:
    """Отправка напоминания; дубли блокируются через try_claim_reminder_send."""
    claimed = await db.try_claim_reminder_send(booking_id)
    if not claimed:
        return
    row = await db.get_booking_by_id(booking_id)
    if not row or row.user_id != user_id:
        logger.warning("Несовпадение user_id в напоминании booking_id=%s", booking_id)
        await db.clear_reminder_sent(booking_id)
        return
    display_time = row.time_str
    svc = (row.service or "").strip() or "приём к мастеру"
    try:
        await bot.send_message(
            user_id,
            REMINDER_HTML.format(
                time=html.escape(display_time),
                service=html.escape(svc),
            ),
            parse_mode="HTML",
        )
        logger.info("Напоминание отправлено booking_id=%s user_id=%s", booking_id, user_id)
    except Exception:
        await db.clear_reminder_sent(booking_id)
        logger.exception("Не удалось отправить напоминание booking_id=%s", booking_id)


def remove_reminder_job(scheduler: AsyncIOScheduler, booking_id: int) -> None:
    jid = reminder_job_id(booking_id)
    try:
        scheduler.remove_job(jid)
    except Exception:
        pass


def schedule_booking_reminder(
    scheduler: AsyncIOScheduler,
    bot: Bot,
    db: Database,
    booking_id: int,
    user_id: int,
    work_date: str,
    time_str: str,
) -> None:
    """Задача на (визит − 24 ч). Если до визита меньше 24 ч — не создаём."""
    apt = _appointment_datetime(work_date, time_str)
    now = datetime.now(ZoneInfo(TIMEZONE))
    run_at = apt - timedelta(hours=24)

    if run_at <= now:
        return

    scheduler.add_job(
        send_reminder_job,
        "date",
        run_date=run_at,
        id=reminder_job_id(booking_id),
        kwargs={
            "bot": bot,
            "db": db,
            "booking_id": booking_id,
            "user_id": user_id,
            "time_str": time_str,
        },
        replace_existing=True,
        misfire_grace_time=86400 * 2,
    )
    logger.info(
        "Напоминание booking_id=%s на %s",
        booking_id,
        run_at.isoformat(),
    )


async def reconcile_missed_reminders(bot: Bot, db: Database) -> None:
    """Подстраховка: если APScheduler не сработал, догоняем по времени."""
    rows = await db.list_bookings_for_reminder_restore()
    now = datetime.now(ZoneInfo(TIMEZONE))
    for b in rows:
        apt = _appointment_datetime(b.work_date, b.time_str)
        if apt <= now:
            await db.mark_reminder_sent(b.id)
            continue
        run_at = apt - timedelta(hours=24)
        if now >= run_at:
            await send_reminder_job(bot, db, b.id, b.user_id, b.time_str)


async def restore_reminders(scheduler: AsyncIOScheduler, bot: Bot, db: Database) -> None:
    """После перезапуска: восстановить задачи по reminder_sent=0 (только будущие визиты)."""
    rows = await db.list_bookings_for_reminder_restore()
    now = datetime.now(ZoneInfo(TIMEZONE))

    for b in rows:
        apt = _appointment_datetime(b.work_date, b.time_str)
        if apt <= now:
            await db.mark_reminder_sent(b.id)
            continue

        run_at = apt - timedelta(hours=24)
        if run_at > now:
            schedule_booking_reminder(
                scheduler, bot, db, b.id, b.user_id, b.work_date, b.time_str
            )
        else:
            scheduler.add_job(
                send_reminder_job,
                "date",
                run_date=now + timedelta(seconds=5),
                id=reminder_job_id(b.id),
                kwargs={
                    "bot": bot,
                    "db": db,
                    "booking_id": b.id,
                    "user_id": b.user_id,
                    "time_str": b.time_str,
                },
                replace_existing=True,
                misfire_grace_time=86400 * 2,
            )
