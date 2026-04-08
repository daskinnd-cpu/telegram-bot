# -*- coding: utf-8 -*-
"""Inline-клавиатуры: меню, календарь, подтверждение, админка."""
from __future__ import annotations

import calendar
from datetime import date, timedelta
from typing import Iterable

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from config import BOOKING_SERVICES, CHANNEL_LINK, PORTFOLIO_URL

CB_BOOK = "mm:book"
CB_PRICES = "mm:prices"
CB_PORTFOLIO = "mm:portfolio"
CB_CANCEL_BOOKING = "mm:cancel"
CB_CHECK_SUB = "mm:chksub"
CB_MY_BOOKINGS = "mm:mybookings"


def main_menu_kb(is_admin: bool = False, has_active_booking: bool = False) -> InlineKeyboardMarkup:
    """При активной записи кнопка «Записаться» скрыта."""
    rows = []
    if not has_active_booking:
        rows.append([InlineKeyboardButton(text="📅 Записаться", callback_data=CB_BOOK)])
    rows.extend(
        [
            [InlineKeyboardButton(text="📋 Ваши записи", callback_data=CB_MY_BOOKINGS)],
            [InlineKeyboardButton(text="💅 Прайс", callback_data=CB_PRICES)],
            [InlineKeyboardButton(text="✨ Портфолио", callback_data=CB_PORTFOLIO)],
            [InlineKeyboardButton(text="❌ Отменить запись", callback_data=CB_CANCEL_BOOKING)],
        ]
    )
    if is_admin:
        rows.append([InlineKeyboardButton(text="🛠 Админ-панель", callback_data="mm:admin")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def subscription_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📢 Подписаться", url=CHANNEL_LINK)],
            [InlineKeyboardButton(text="✅ Проверить подписку", callback_data=CB_CHECK_SUB)],
        ]
    )


MONTH_NAMES_RU = (
    "",
    "Январь",
    "Февраль",
    "Март",
    "Апрель",
    "Май",
    "Июнь",
    "Июль",
    "Август",
    "Сентябрь",
    "Октябрь",
    "Ноябрь",
    "Декабрь",
)

WEEK_RU = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]


def _in_range(d: date, start: date, end: date) -> bool:
    return start <= d <= end


def user_month_calendar_kb(
    year: int,
    month: int,
    selectable: set[date],
    range_start: date,
    range_end: date,
    prefix_day: str = "ud",
    prefix_nav: str = "un",
) -> InlineKeyboardMarkup:
    cal = calendar.Calendar(firstweekday=0)
    month_days = cal.monthdatescalendar(year, month)
    builder = InlineKeyboardBuilder()

    title = f"{MONTH_NAMES_RU[month]} {year}"
    builder.row(InlineKeyboardButton(text=f"━━ {title} ━━", callback_data=f"{prefix_nav}:noop"))

    builder.row(
        *[InlineKeyboardButton(text=d, callback_data=f"{prefix_nav}:noop") for d in WEEK_RU]
    )

    for week in month_days:
        row_buttons = []
        for day in week:
            if day.month != month:
                row_buttons.append(InlineKeyboardButton(text=" ", callback_data=f"{prefix_nav}:noop"))
            else:
                if day in selectable and _in_range(day, range_start, range_end):
                    row_buttons.append(
                        InlineKeyboardButton(
                            text=str(day.day),
                            callback_data=f"{prefix_day}:{day.isoformat()}",
                        )
                    )
                else:
                    row_buttons.append(
                        InlineKeyboardButton(
                            text=f"·{day.day}",
                            callback_data=f"{prefix_nav}:noop",
                        )
                    )
        builder.row(*row_buttons)

    nav_row = []
    first = date(year, month, 1)
    if first > range_start:
        prev_m = (first.replace(day=1) - timedelta(days=1)).replace(day=1)
        nav_row.append(
            InlineKeyboardButton(
                text="« Назад",
                callback_data=f"{prefix_nav}:{prev_m.year}-{prev_m.month:02d}",
            )
        )
    last_day = calendar.monthrange(year, month)[1]
    last = date(year, month, last_day)
    if last < range_end:
        if month == 12:
            nxt = date(year + 1, 1, 1)
        else:
            nxt = date(year, month + 1, 1)
        nav_row.append(
            InlineKeyboardButton(
                text="Вперёд »",
                callback_data=f"{prefix_nav}:{nxt.year}-{nxt.month:02d}",
            )
        )
    if nav_row:
        builder.row(*nav_row)

    builder.row(InlineKeyboardButton(text="🏠 В меню", callback_data="mm:home"))
    return builder.as_markup()


def admin_month_calendar_kb(
    year: int,
    month: int,
    range_start: date,
    range_end: date,
    prefix_day: str,
    prefix_nav: str,
) -> InlineKeyboardMarkup:
    cal = calendar.Calendar(firstweekday=0)
    month_days = cal.monthdatescalendar(year, month)
    builder = InlineKeyboardBuilder()
    title = f"{MONTH_NAMES_RU[month]} {year}"
    builder.row(InlineKeyboardButton(text=f"━━ {title} ━━", callback_data=f"{prefix_nav}:noop"))
    builder.row(*[InlineKeyboardButton(text=d, callback_data=f"{prefix_nav}:noop") for d in WEEK_RU])

    for week in month_days:
        row_buttons = []
        for day in week:
            if day.month != month:
                row_buttons.append(InlineKeyboardButton(text=" ", callback_data=f"{prefix_nav}:noop"))
            else:
                if _in_range(day, range_start, range_end):
                    row_buttons.append(
                        InlineKeyboardButton(
                            text=str(day.day),
                            callback_data=f"{prefix_day}:{day.isoformat()}",
                        )
                    )
                else:
                    row_buttons.append(
                        InlineKeyboardButton(text=f"·{day.day}", callback_data=f"{prefix_nav}:noop")
                    )
        builder.row(*row_buttons)

    nav_row = []
    first = date(year, month, 1)
    if first > range_start:
        prev_m = (first.replace(day=1) - timedelta(days=1)).replace(day=1)
        nav_row.append(
            InlineKeyboardButton(
                text="« Назад",
                callback_data=f"{prefix_nav}:{prev_m.year}-{prev_m.month:02d}",
            )
        )
    last_day = calendar.monthrange(year, month)[1]
    last = date(year, month, last_day)
    if last < range_end:
        if month == 12:
            nxt = date(year + 1, 1, 1)
        else:
            nxt = date(year, month + 1, 1)
        nav_row.append(
            InlineKeyboardButton(
                text="Вперёд »",
                callback_data=f"{prefix_nav}:{nxt.year}-{nxt.month:02d}",
            )
        )
    if nav_row:
        builder.row(*nav_row)

    builder.row(InlineKeyboardButton(text="⬅️ В админ-меню", callback_data="ad:back"))
    return builder.as_markup()


def booking_services_kb() -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text=title[:64], callback_data=f"sv:{slug}")]
        for slug, title in BOOKING_SERVICES
    ]
    rows.append([InlineKeyboardButton(text="🔙 Другое время", callback_data="sv:back_time")])
    rows.append([InlineKeyboardButton(text="🏠 В меню", callback_data="mm:home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def slot_times_kb(slots: Iterable[tuple[int, str]], prefix: str = "ut") -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    row = []
    for sid, tstr in slots:
        row.append(InlineKeyboardButton(text=tstr, callback_data=f"{prefix}:{sid}"))
        if len(row) >= 3:
            builder.row(*row)
            row = []
    if row:
        builder.row(*row)
    builder.row(InlineKeyboardButton(text="🔙 Другая дата", callback_data="mm:book"))
    builder.row(InlineKeyboardButton(text="🏠 В меню", callback_data="mm:home"))
    return builder.as_markup()


def booking_confirm_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Подтвердить", callback_data="bc:yes"),
                InlineKeyboardButton(text="✏️ Изменить", callback_data="bc:no"),
            ],
            [InlineKeyboardButton(text="🏠 В меню", callback_data="mm:home")],
        ]
    )


def phone_skip_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📱 Использовать Telegram", callback_data="bc:phone_tg")],
        ]
    )


CB_ADMIN_ADD_DAY = "ad:addday"
CB_ADMIN_ADD_SLOT = "ad:addslot"
CB_ADMIN_DEL_SLOT = "ad:delslot"
CB_ADMIN_CANCEL_BOOK = "ad:cancelb"
CB_ADMIN_CLOSE_DAY = "ad:closeday"
CB_ADMIN_VIEW = "ad:view"
CB_ADMIN_PREPAYMENT = "ad:prepay"


def admin_main_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="➕ Добавить рабочий день", callback_data=CB_ADMIN_ADD_DAY)],
            [InlineKeyboardButton(text="🕒 Добавить слот", callback_data=CB_ADMIN_ADD_SLOT)],
            [InlineKeyboardButton(text="🗑 Удалить слот", callback_data=CB_ADMIN_DEL_SLOT)],
            [InlineKeyboardButton(text="🚫 Отменить запись клиента", callback_data=CB_ADMIN_CANCEL_BOOK)],
            [InlineKeyboardButton(text="🔒 Закрыть день полностью", callback_data=CB_ADMIN_CLOSE_DAY)],
            [InlineKeyboardButton(text="📋 Расписание на дату", callback_data=CB_ADMIN_VIEW)],
            [InlineKeyboardButton(text="💳 Предоплата и реквизиты", callback_data=CB_ADMIN_PREPAYMENT)],
            [InlineKeyboardButton(text="🏠 В главное меню", callback_data="mm:home")],
        ]
    )


def prepayment_percent_kb(current: int) -> InlineKeyboardMarkup:
    """Процент предоплаты 10–50, текущий отмечен в тексте кнопок."""
    percents = [10, 15, 20, 25, 30, 35, 40, 45, 50]
    rows = []
    row = []
    for p in percents:
        label = f"{'✓ ' if p == current else ''}{p}%"
        row.append(InlineKeyboardButton(text=label[:64], callback_data=f"pp:{p}"))
        if len(row) >= 3:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([InlineKeyboardButton(text="✏️ Текст реквизитов", callback_data="pp:req")])
    rows.append([InlineKeyboardButton(text="⬅️ В админ-меню", callback_data="ad:back")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def portfolio_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✨ Смотреть портфолио",
                    url=PORTFOLIO_URL,
                )
            ],
            [InlineKeyboardButton(text="🏠 В меню", callback_data="mm:home")],
        ]
    )
