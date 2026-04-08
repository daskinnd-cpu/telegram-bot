# -*- coding: utf-8 -*-
"""
Старт, меню, прайс, портфолио, подписка, отмена.
Прайс и портфолио без FSM.
"""
from __future__ import annotations

import html
import logging
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from aiogram import F, Router
from aiogram.enums import ChatMemberStatus
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

import config
from keyboards.inline import (
    CB_BOOK,
    CB_CANCEL_BOOKING,
    CB_CHECK_SUB,
    CB_MY_BOOKINGS,
    CB_PORTFOLIO,
    CB_PRICES,
    admin_main_kb,
    main_menu_kb,
    portfolio_kb,
    subscription_kb,
    user_month_calendar_kb,
)
from states.states import AdminStates, BookingStates
from utils.reminders import remove_reminder_job

router = Router(name="common")
logger = logging.getLogger(__name__)


async def user_main_menu_kb(db: Any, user_id: int) -> InlineKeyboardMarkup:
    has_booking = await db.get_active_booking_for_user(user_id) is not None
    return main_menu_kb(
        is_admin=user_id == config.ADMIN_ID,
        has_active_booking=has_booking,
    )


async def is_subscribed(bot: Any, user_id: int) -> bool:
    """Проверка через getChatMember."""
    if config.SKIP_SUBSCRIPTION_CHECK:
        return True
    if not config.CHANNEL_ID or config.CHANNEL_ID in ("@your_channel",):
        logger.warning("CHANNEL_ID не настроен — подписка не проверяется.")
        return True
    try:
        m = await bot.get_chat_member(config.CHANNEL_ID, user_id)
    except TelegramBadRequest as e:
        logger.warning("get_chat_member: channel=%r user=%s — %s", config.CHANNEL_ID, user_id, e)
        return False
    except Exception as e:
        logger.warning("get_chat_member: %s", e)
        return False
    return m.status in (
        ChatMemberStatus.CREATOR,
        ChatMemberStatus.ADMINISTRATOR,
        ChatMemberStatus.MEMBER,
        ChatMemberStatus.RESTRICTED,
    )


def _range_dates() -> tuple[date, date]:
    tz = ZoneInfo(config.TIMEZONE)
    today = datetime.now(tz).date()
    end = today + timedelta(days=config.CALENDAR_DAYS_AHEAD)
    return today, end


async def show_main_menu(message: Message, *, db: Any, is_admin: bool) -> None:
    kb = await user_main_menu_kb(db, message.from_user.id)
    await message.answer(
        "╔══════════════════════╗\n"
        "║ ✨ <b>Добро пожаловать!</b> ✨ ║\n"
        "╚══════════════════════╝\n\n"
        "Здесь вы можете:\n"
        "┣ 📅 <b>записаться</b> к мастеру\n"
        "┣ 📋 посмотреть <b>ваши записи</b>\n"
        "┣ 💅 открыть <b>прайс</b>\n"
        "┗ ✨ заглянуть в <b>портфолио</b>\n\n"
        "👇 <i>Выберите действие:</i>",
        reply_markup=kb,
        parse_mode="HTML",
    )


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext, db: Any) -> None:
    await state.clear()
    is_admin = message.from_user.id == config.ADMIN_ID
    await show_main_menu(message, db=db, is_admin=is_admin)


@router.callback_query(F.data == "mm:home")
async def cb_home(query: CallbackQuery, state: FSMContext, db: Any) -> None:
    await state.clear()
    kb = await user_main_menu_kb(db, query.from_user.id)
    await query.message.edit_text(
        "🏠 <b>Главное меню</b>\n"
        "┏━━━━━━━━━━━━━━━━━━━━┓\n"
        "┗━━━━━━━━━━━━━━━━━━━━┛\n"
        "👇 <i>Выберите действие</i>",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await query.answer()


@router.callback_query(F.data == CB_MY_BOOKINGS)
async def cb_my_bookings(query: CallbackQuery, db: Any) -> None:
    b = await db.get_active_booking_for_user(query.from_user.id)
    if not b:
        await query.message.edit_text(
            "📋 <b>Ваши записи</b>\n"
            "┏━━━━━━━━━━━━━━━━━━━━┓\n"
            "┗━━━━━━━━━━━━━━━━━━━━┛\n\n"
            "Сейчас у вас <b>нет активных записей</b>.\n\n"
            "Нажмите <b>«Записаться»</b>, чтобы выбрать дату и время.",
            reply_markup=await user_main_menu_kb(db, query.from_user.id),
            parse_mode="HTML",
        )
        await query.answer()
        return

    d = date.fromisoformat(b.work_date)
    svc_line = f"💅 Услуга: <b>{html.escape(b.service)}</b>\n" if b.service else ""
    pay_line = (
        f"💳 Предоплата: <b>{b.prepayment_amount_rub} ₽</b>\n"
        f"🧾 Чек: {'✅ получен' if b.receipt_received else '⏳ ждём фото/PDF'}\n"
    )
    text = (
        "📋 <b>Ваши записи</b>\n"
        "┏━━━━━━━━━━━━━━━━━━━━┓\n"
        "┗━━━━━━━━━━━━━━━━━━━━┛\n\n"
        f"📅 Дата: <b>{d:%d.%m.%Y}</b>\n"
        f"🕒 Время: <b>{html.escape(b.time_str)}</b>\n"
        f"{svc_line}"
        f"{pay_line}"
        f"👤 Имя: {html.escape(b.client_name)}\n"
        f"📞 Контакт: {html.escape(b.client_phone)}\n\n"
        "<i>Чтобы изменить дату или время — отмените запись и создайте новую.</i>"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="❌ Отменить эту запись", callback_data=CB_CANCEL_BOOKING)],
            [InlineKeyboardButton(text="🏠 В меню", callback_data="mm:home")],
        ]
    )
    await query.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await query.answer()


@router.callback_query(F.data == CB_PRICES)
async def cb_prices(query: CallbackQuery, db: Any) -> None:
    text = (
        "💅 <b>Прайс</b> <i>(педикюр)</i>\n"
        "╔══════════════════════╗\n"
        "╚══════════════════════╝\n\n"
        f"{config.PRICES_HTML}"
    )
    await query.message.edit_text(
        text,
        reply_markup=await user_main_menu_kb(db, query.from_user.id),
        parse_mode="HTML",
    )
    await query.answer()


@router.callback_query(F.data == CB_PORTFOLIO)
async def cb_portfolio(query: CallbackQuery, db: Any) -> None:
    await query.message.edit_text(
        "✨ <b>Портфолио</b>\n"
        "┏━━━━━━━━━━━━━━━━━━━━┓\n"
        "┗━━━━━━━━━━━━━━━━━━━━┛\n\n"
        "Нажмите кнопку ниже, чтобы открыть работы мастера:",
        reply_markup=portfolio_kb(),
        parse_mode="HTML",
    )
    await query.answer()


@router.callback_query(F.data == "mm:admin")
async def cb_admin_entry(query: CallbackQuery, state: FSMContext) -> None:
    if query.from_user.id != config.ADMIN_ID:
        await query.answer("Нет доступа.", show_alert=True)
        return
    await state.set_state(AdminStates.menu)
    await query.message.edit_text(
        "🛠 <b>Админ-панель</b>\n┏━━━━━━━━━━━━━━━━━━━━┓\n┗━━━━━━━━━━━━━━━━━━━━┛\nВыберите действие:",
        reply_markup=admin_main_kb(),
        parse_mode="HTML",
    )
    await query.answer()


@router.callback_query(F.data == CB_CHECK_SUB)
async def cb_check_sub(query: CallbackQuery, state: FSMContext, db: Any) -> None:
    ok = await is_subscribed(query.bot, query.from_user.id)
    if not ok:
        await query.answer(
            "Подписка не найдена. Убедитесь, что вы подписались, и что бот — админ канала.",
            show_alert=True,
        )
        return
    await query.answer("Подписка подтверждена ✅")

    existing = await db.get_active_booking_for_user(query.from_user.id)
    if existing:
        await query.message.edit_text(
            "ℹ️ <b>У вас уже есть активная запись</b>\n"
            "┏━━━━━━━━━━━━━━━━━━━━┓\n"
            "┗━━━━━━━━━━━━━━━━━━━━┛\n"
            "Отмените её в меню, если нужна другая дата.",
            reply_markup=await user_main_menu_kb(db, query.from_user.id),
            parse_mode="HTML",
        )
        return

    range_start, range_end = _range_dates()
    work = await db.list_work_days_in_range(range_start, range_end)
    selectable: set[date] = set()
    for d in work:
        if await db.is_day_closed(d):
            continue
        free = await db.get_free_slots_for_day(d)
        if free:
            selectable.add(d)

    if not selectable:
        await query.message.edit_text(
            "✅ <b>Подписка подтверждена.</b>\n\n"
            "Сейчас нет свободных дней: добавьте рабочие дни в админ-панели.",
            reply_markup=await user_main_menu_kb(db, query.from_user.id),
            parse_mode="HTML",
        )
        return

    now = datetime.now(ZoneInfo(config.TIMEZONE)).date()
    y, m = now.year, now.month
    await state.set_state(BookingStates.choosing_date)
    await query.message.edit_text(
        "✅ <b>Подписка подтверждена.</b>\n"
        "┏━━━━━━━━━━━━━━━━━━━━┓\n"
        "┗━━━━━━━━━━━━━━━━━━━━┛\n\n"
        "📅 <b>Выберите дату</b>\n"
        f"Период: <code>{range_start:%d.%m.%Y}</code> — <code>{range_end:%d.%m.%Y}</code>",
        reply_markup=user_month_calendar_kb(y, m, selectable, range_start, range_end),
        parse_mode="HTML",
    )


@router.callback_query(F.data == CB_BOOK)
async def cb_book(query: CallbackQuery, state: FSMContext, db: Any) -> None:
    ok = await is_subscribed(query.bot, query.from_user.id)
    if not ok:
        await query.message.edit_text(
            "📢 <b>Для записи необходимо подписаться на канал</b>\n"
            "┏━━━━━━━━━━━━━━━━━━━━┓\n"
            "┗━━━━━━━━━━━━━━━━━━━━┛\n\n"
            "Нажмите <b>«Подписаться»</b>, затем — <b>«Проверить подписку»</b>.",
            reply_markup=subscription_kb(),
            parse_mode="HTML",
        )
        await query.answer()
        return

    existing = await db.get_active_booking_for_user(query.from_user.id)
    if existing:
        await query.answer("У вас уже есть запись.", show_alert=True)
        return

    range_start, range_end = _range_dates()
    work = await db.list_work_days_in_range(range_start, range_end)
    selectable: set[date] = set()
    for d in work:
        if await db.is_day_closed(d):
            continue
        free = await db.get_free_slots_for_day(d)
        if free:
            selectable.add(d)

    if not selectable:
        await query.message.edit_text(
            "😔 <b>Свободных дней пока нет</b>\n"
            "┏━━━━━━━━━━━━━━━━━━━━┓\n"
            "┗━━━━━━━━━━━━━━━━━━━━┛\n\n"
            "Мастер ещё не открыл запись или все слоты заняты.",
            reply_markup=await user_main_menu_kb(db, query.from_user.id),
            parse_mode="HTML",
        )
        await query.answer()
        return

    now = datetime.now(ZoneInfo(config.TIMEZONE)).date()
    y, m = now.year, now.month
    await state.set_state(BookingStates.choosing_date)
    await query.message.edit_text(
        "📅 <b>Выберите дату</b>\n"
        "┏━━━━━━━━━━━━━━━━━━━━┓\n"
        "┗━━━━━━━━━━━━━━━━━━━━┛\n"
        f"Окно: <code>{range_start:%d.%m.%Y}</code> — <code>{range_end:%d.%m.%Y}</code>",
        reply_markup=user_month_calendar_kb(y, m, selectable, range_start, range_end),
        parse_mode="HTML",
    )
    await query.answer()


@router.callback_query(F.data == CB_CANCEL_BOOKING)
async def cb_cancel_menu(query: CallbackQuery, db: Any) -> None:
    b = await db.get_active_booking_for_user(query.from_user.id)
    if not b:
        await query.answer("Активных записей нет.", show_alert=True)
        return
    d = date.fromisoformat(b.work_date)
    svc = f"Услуга: {html.escape(b.service)}\n" if b.service else ""
    text = (
        "❌ <b>Отмена записи</b>\n"
        "┏━━━━━━━━━━━━━━━━━━━━┓\n"
        "┗━━━━━━━━━━━━━━━━━━━━┛\n\n"
        f"📅 Дата: <b>{d:%d.%m.%Y}</b>\n"
        f"🕒 Время: <b>{html.escape(b.time_str)}</b>\n"
        f"{svc}"
        f"👤 Имя: {html.escape(b.client_name)}\n\n"
        "<i>Подтвердите отмену:</i>"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Да, отменить", callback_data=f"cx:{b.id}"),
                InlineKeyboardButton(text="🔙 Нет", callback_data="mm:home"),
            ]
        ]
    )
    await query.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await query.answer()


@router.callback_query(F.data.startswith("cx:"))
async def cb_cancel_confirm(query: CallbackQuery, db: Any, scheduler: Any) -> None:
    bid = int(query.data.split(":")[1])
    booking = await db.get_booking_by_id(bid)
    if not booking or booking.user_id != query.from_user.id:
        await query.answer("Запись не найдена.", show_alert=True)
        return

    removed = await db.delete_booking(bid)
    remove_reminder_job(scheduler, bid)

    if removed:
        admin_text = (
            "❌ <b>Клиент отменил запись</b>\n"
            "┏━━━━━━━━━━━━━━━━━━━━┓\n"
            "┗━━━━━━━━━━━━━━━━━━━━┛\n"
            f"👤 {html.escape(removed.client_name)}\n"
            f"📞 {html.escape(removed.client_phone)}\n"
            f"📅 {html.escape(removed.work_date)} 🕒 <b>{html.escape(removed.time_str)}</b>\n"
            f"💅 {html.escape(removed.service or '—')}\n"
            f"🆔 user_id: <code>{removed.user_id}</code>"
        )
        try:
            await query.bot.send_message(config.ADMIN_ID, admin_text, parse_mode="HTML")
        except Exception:
            logger.warning("Не удалось уведомить администратора об отмене")

    await query.answer("Запись отменена.")
    await query.message.edit_text(
        "✅ <b>Запись отменена</b>\n"
        "┏━━━━━━━━━━━━━━━━━━━━┓\n"
        "┗━━━━━━━━━━━━━━━━━━━━┛\n\n"
        "Слот снова <b>свободен</b>. Вы можете записаться снова.",
        reply_markup=await user_main_menu_kb(db, query.from_user.id),
        parse_mode="HTML",
    )


@router.callback_query(F.data.startswith("un:"))
async def cb_user_cal_nav(query: CallbackQuery, state: FSMContext, db: Any) -> None:
    payload = query.data.split(":", 1)[1]
    if payload == "noop":
        await query.answer()
        return

    current = await state.get_state()
    if current != BookingStates.choosing_date.state:
        await query.answer("Сессия устарела. Откройте запись снова.", show_alert=True)
        return

    range_start, range_end = _range_dates()
    work = await db.list_work_days_in_range(range_start, range_end)
    selectable: set[date] = set()
    for d in work:
        if await db.is_day_closed(d):
            continue
        free = await db.get_free_slots_for_day(d)
        if free:
            selectable.add(d)

    y_str, m_str = payload.split("-")
    y, m = int(y_str), int(m_str)
    await query.message.edit_reply_markup(
        reply_markup=user_month_calendar_kb(y, m, selectable, range_start, range_end)
    )
    await query.answer()
