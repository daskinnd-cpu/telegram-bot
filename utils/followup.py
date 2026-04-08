# -*- coding: utf-8 -*-
"""Напоминание через 30 дней после визита: «можно снова записаться»."""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from aiogram import Bot

import config
from database.db import Database

logger = logging.getLogger(__name__)

FOLLOWUP_HTML = (
    "💫 <b>Давно не виделись!</b>\n"
    "╔══════════════════════╗\n"
    "║ ✨ Пора за красотой ✨ ║\n"
    "╚══════════════════════╝\n\n"
    "Прошёл <b>месяц</b> после вашего визита — самое время снова побаловать себя 💅\n\n"
    "📅 Запишитесь удобным временем через меню бота.\n"
    "💅 Загляните в <b>прайс</b> — актуальные цены.\n\n"
    "Будем рады видеть вас снова ✨"
)


async def run_return_visit_followups(bot: Bot, db: Database) -> None:
    tz = ZoneInfo(config.TIMEZONE)
    today = datetime.now(tz).date()

    candidates = await db.list_bookings_followup_candidates()
    for b in candidates:
        visit = date.fromisoformat(b.work_date)
        if visit + timedelta(days=30) != today:
            continue
        if visit > today:
            continue
        try:
            await bot.send_message(b.user_id, FOLLOWUP_HTML, parse_mode="HTML")
            await db.mark_followup_sent(b.id)
            logger.info("Follow-up 30d отправлен booking_id=%s user=%s", b.id, b.user_id)
        except Exception:
            logger.warning("Не удалось отправить follow-up user_id=%s", b.user_id, exc_info=True)
