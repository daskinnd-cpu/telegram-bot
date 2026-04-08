# -*- coding: utf-8 -*-
"""FSM записи: дата → время → услуга → имя → телефон → подтверждение → предоплата → чек."""
from __future__ import annotations

import asyncio
import html
import logging
from datetime import date, datetime
from typing import Any

from aiogram import F, Router
from aiogram.filters import Filter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from zoneinfo import ZoneInfo

import config
from database.db import BookingRow
from handlers.common import user_main_menu_kb
from keyboards.inline import (
    booking_confirm_kb,
    booking_services_kb,
    phone_skip_kb,
    slot_times_kb,
    user_month_calendar_kb,
)
from states.states import BookingStates
from utils.prepayment import compute_prepayment_amount_rub
from utils.reminders import schedule_booking_reminder
from utils.timeutil import calendar_range

router = Router(name="user")
logger = logging.getLogger(__name__)


class _LooseReceiptFilter(Filter):
    """Фото/файл вне FSM waiting_receipt, но есть запись без чека."""

    async def __call__(self, message: Message, state: FSMContext, **data: Any) -> bool:
        db = data.get("db")
        if db is None:
            return False
        st = await state.get_state()
        if st == BookingStates.waiting_receipt.state:
            return False
        b = await db.get_active_booking_for_user(message.from_user.id)
        return bool(b and not b.receipt_received)


def _tz() -> ZoneInfo:
    return ZoneInfo(config.TIMEZONE)


def _schedule_channel_configured() -> bool:
    sid = (config.SCHEDULE_CHANNEL_ID or "").strip()
    return bool(sid) and sid not in ("@your_schedule_channel", "@your_channel")


async def _notify_admin_and_channel(
    bot: Any,
    *,
    admin_text: str,
    channel_text: str,
) -> None:
    """Фоновая отправка админу и в канал (не блокирует ответ пользователю)."""
    try:
        await bot.send_message(config.ADMIN_ID, admin_text, parse_mode="HTML")
    except Exception:
        logger.warning("Не удалось уведомить администратора", exc_info=True)
    if _schedule_channel_configured():
        try:
            await bot.send_message(config.SCHEDULE_CHANNEL_ID, channel_text, parse_mode="HTML")
        except Exception:
            logger.warning("Не удалось отправить в канал расписания", exc_info=True)


@router.callback_query(F.data.startswith("ud:"), BookingStates.choosing_date)
async def cb_pick_date(query: CallbackQuery, state: FSMContext, db: Any) -> None:
    ds = query.data.split(":", 1)[1]
    picked = date.fromisoformat(ds)
    today, end = calendar_range(datetime.now(_tz()).date(), config.CALENDAR_DAYS_AHEAD)
    if picked < today or picked > end:
        await query.answer("Дата вне доступного периода.", show_alert=True)
        return

    if await db.is_day_closed(picked):
        await query.answer("Этот день закрыт.", show_alert=True)
        return

    free = await db.get_free_slots_for_day(picked)
    if not free:
        await query.answer("Нет свободных слотов.", show_alert=True)
        return

    await state.update_data(picked_date=ds, picked_date_human=picked.strftime("%d.%m.%Y"))
    await state.set_state(BookingStates.choosing_time)
    pairs = [(s.id, s.time_str) for s in free]
    await query.message.edit_text(
        "🕒 <b>Выберите время</b>\n"
        "┏━━━━━━━━━━━━━━━━━━━━┓\n"
        "┗━━━━━━━━━━━━━━━━━━━━┛\n"
        f"📅 Дата: <code>{picked:%d.%m.%Y}</code>",
        reply_markup=slot_times_kb(pairs, prefix="ut"),
        parse_mode="HTML",
    )
    await query.answer()


@router.callback_query(F.data.startswith("ut:"), BookingStates.choosing_time)
async def cb_pick_time(query: CallbackQuery, state: FSMContext, db: Any) -> None:
    slot_id = int(query.data.split(":", 1)[1])
    free = await db.get_free_slots_for_day(date.fromisoformat((await state.get_data())["picked_date"]))
    if not any(s.id == slot_id for s in free):
        await query.answer("Слот уже занят. Выберите другое время.", show_alert=True)
        return

    time_str = next(s.time_str for s in free if s.id == slot_id)
    await state.update_data(slot_id=slot_id, time_str=time_str)
    await state.set_state(BookingStates.choosing_service)
    picked = date.fromisoformat((await state.get_data())["picked_date"])
    await query.message.edit_text(
        "💅 <b>Выберите услугу</b>\n"
        "┏━━━━━━━━━━━━━━━━━━━━┓\n"
        "┗━━━━━━━━━━━━━━━━━━━━┛\n"
        f"📅 <code>{picked:%d.%m.%Y}</code> 🕒 <b>{html.escape(time_str)}</b>",
        reply_markup=booking_services_kb(),
        parse_mode="HTML",
    )
    await query.answer()


@router.callback_query(F.data.startswith("sv:"), BookingStates.choosing_service)
async def cb_pick_service(query: CallbackQuery, state: FSMContext, db: Any) -> None:
    payload = query.data.split(":", 1)[1]
    data = await state.get_data()
    ds = data.get("picked_date")
    if not ds:
        await state.clear()
        await query.message.edit_text("Сессия сброшена. Нажмите «Записаться» снова.")
        await query.answer()
        return

    if payload == "back_time":
        picked = date.fromisoformat(ds)
        free = await db.get_free_slots_for_day(picked)
        pairs = [(s.id, s.time_str) for s in free]
        await state.set_state(BookingStates.choosing_time)
        await query.message.edit_text(
            "🕒 <b>Выберите время</b>\n"
            "┏━━━━━━━━━━━━━━━━━━━━┓\n"
            "┗━━━━━━━━━━━━━━━━━━━━┛\n"
            f"📅 Дата: <code>{picked:%d.%m.%Y}</code>",
            reply_markup=slot_times_kb(pairs, prefix="ut"),
            parse_mode="HTML",
        )
        await query.answer()
        return

    title = config.service_title_by_slug(payload)
    if not title:
        await query.answer("Неизвестная услуга.", show_alert=True)
        return

    await state.update_data(service_name=title, service_slug=payload)
    await state.set_state(BookingStates.entering_name)
    await query.message.edit_text(
        "👤 <b>Как вас зовут?</b>\n"
        "┏━━━━━━━━━━━━━━━━━━━━┓\n"
        "┗━━━━━━━━━━━━━━━━━━━━┛\n"
        "Напишите <b>имя</b> одним сообщением.",
        parse_mode="HTML",
    )
    await query.answer()


@router.message(BookingStates.entering_name, F.text)
async def msg_name(message: Message, state: FSMContext) -> None:
    name = (message.text or "").strip()
    if len(name) < 2:
        await message.answer("Пожалуйста, укажите имя (минимум 2 символа).")
        return
    await state.update_data(client_name=name)
    await state.set_state(BookingStates.entering_phone)
    await message.answer(
        "📞 <b>Номер телефона</b>\n"
        "┏━━━━━━━━━━━━━━━━━━━━┓\n"
        "┗━━━━━━━━━━━━━━━━━━━━┛\n"
        "Отправьте номер (<code>+7XXXXXXXXXX</code>) или нажмите кнопку ниже.",
        reply_markup=phone_skip_kb(),
        parse_mode="HTML",
    )


@router.callback_query(F.data == "bc:phone_tg", BookingStates.entering_phone)
async def cb_phone_tg(query: CallbackQuery, state: FSMContext) -> None:
    u = query.from_user
    phone_raw = f"@{u.username}" if u.username else f"tg:{u.id}"
    await state.update_data(client_phone=phone_raw)
    await state.set_state(BookingStates.confirm)
    await _show_confirm(query.message, state)
    await query.answer()


@router.message(BookingStates.entering_phone, F.text)
async def msg_phone(message: Message, state: FSMContext) -> None:
    raw = (message.text or "").strip()
    if len(raw) < 5:
        await message.answer("Укажите корректный номер или кнопку «Использовать Telegram».")
        return
    await state.update_data(client_phone=raw)
    await state.set_state(BookingStates.confirm)
    await _show_confirm(message, state)


async def _show_confirm(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    phone_raw = data.get("client_phone", "")
    svc = data.get("service_name", "")
    text = (
        "📝 <b>Проверьте данные</b>\n"
        "┏━━━━━━━━━━━━━━━━━━━━┓\n"
        "┗━━━━━━━━━━━━━━━━━━━━┛\n\n"
        f"📅 Дата: <b>{html.escape(str(data.get('picked_date_human', '')))}</b>\n"
        f"🕒 Время: <b>{html.escape(str(data.get('time_str', '')))}</b>\n"
        f"💅 Услуга: <b>{html.escape(svc)}</b>\n"
        f"👤 Имя: <b>{html.escape(data['client_name'])}</b>\n"
        f"📞 Телефон: <b>{html.escape(phone_raw)}</b>\n\n"
        "<i>Всё верно? Подтвердите запись.</i>"
    )
    await message.answer(text, reply_markup=booking_confirm_kb(), parse_mode="HTML")


@router.callback_query(F.data == "bc:no", BookingStates.confirm)
async def cb_confirm_no(query: CallbackQuery, state: FSMContext, db: Any) -> None:
    data = await state.get_data()
    ds = data.get("picked_date")
    if not ds:
        await state.clear()
        await query.message.edit_text("Сессия сброшена. Откройте запись снова.")
        await query.answer()
        return
    picked = date.fromisoformat(ds)
    await state.set_state(BookingStates.choosing_service)
    time_h = html.escape(str(data.get("time_str", "")))
    await query.message.edit_text(
        "💅 <b>Выберите услугу</b>\n"
        "┏━━━━━━━━━━━━━━━━━━━━┓\n"
        "┗━━━━━━━━━━━━━━━━━━━━┛\n"
        f"📅 <code>{picked:%d.%m.%Y}</code> 🕒 <b>{time_h}</b>",
        reply_markup=booking_services_kb(),
        parse_mode="HTML",
    )
    await query.answer()


@router.callback_query(F.data == "bc:yes", BookingStates.confirm)
async def cb_confirm_yes(query: CallbackQuery, state: FSMContext, db: Any, scheduler: Any) -> None:
    """
    Сразу отвечаем на callback (чтобы не было «вечной загрузки» у Telegram),
    показываем экран «Оформляем…», затем атомарно бронируем слот.
    """
    await query.answer("⏳ Оформляем запись…")

    data = await state.get_data()
    user_id = query.from_user.id

    try:
        await query.message.edit_text(
            "⏳ <b>Оформляем запись…</b>\n"
            "┏━━━━━━━━━━━━━━━━━━━━┓\n"
            "┗━━━━━━━━━━━━━━━━━━━━┛\n"
            "<i>Подождите пару секунд — сохраняем слот и готовим реквизиты.</i>",
            parse_mode="HTML",
        )
    except Exception:
        logger.debug("Не удалось показать «Оформляем» — продолжаем.", exc_info=True)

    busy = await db.get_active_booking_for_user(user_id)
    if busy:
        await state.clear()
        await query.message.edit_text(
            "ℹ️ <b>У вас уже есть активная запись</b>\n"
            "┏━━━━━━━━━━━━━━━━━━━━┓\n"
            "┗━━━━━━━━━━━━━━━━━━━━┛\n\n"
            "Откройте <b>«Ваши записи»</b> или отмените текущую запись в меню.",
            reply_markup=await user_main_menu_kb(db, user_id),
            parse_mode="HTML",
        )
        return

    try:
        slot_id = int(data["slot_id"])
    except (KeyError, TypeError, ValueError):
        await state.clear()
        await query.message.edit_text(
            "⚠️ Сессия устарела. Начните запись снова из меню.",
            reply_markup=await user_main_menu_kb(db, user_id),
            parse_mode="HTML",
        )
        return

    picked_date = data.get("picked_date")
    if not picked_date:
        await state.clear()
        await query.message.edit_text(
            "⚠️ Сессия устарела.",
            reply_markup=await user_main_menu_kb(db, user_id),
            parse_mode="HTML",
        )
        return

    name = data.get("client_name")
    phone_raw = data.get("client_phone")
    if not name or not phone_raw:
        await state.clear()
        await query.message.edit_text(
            "⚠️ Не хватает данных. Начните запись снова.",
            reply_markup=await user_main_menu_kb(db, user_id),
            parse_mode="HTML",
        )
        return

    service_name = (data.get("service_name") or "").strip() or "Не указано"
    service_slug = (data.get("service_slug") or "other").strip() or "other"

    free = await db.get_free_slots_for_day(date.fromisoformat(picked_date))
    if not any(s.id == slot_id for s in free):
        await state.set_state(BookingStates.choosing_time)
        pairs = [(s.id, s.time_str) for s in free]
        await query.message.edit_text(
            "⚠️ <b>Слот только что заняли</b>\n"
            "Выберите другое время:",
            reply_markup=slot_times_kb(pairs, prefix="ut"),
            parse_mode="HTML",
        )
        return

    pct = await db.get_prepayment_percent()
    prepay_rub = compute_prepayment_amount_rub(service_slug, pct)
    requisites = await db.get_payment_requisites()

    created = datetime.now(_tz())
    booking_id, err = await db.reserve_booking(
        user_id,
        slot_id,
        name,
        phone_raw,
        service_name,
        created,
        service_slug=service_slug,
        prepayment_amount_rub=prepay_rub,
    )

    if booking_id is None:
        await state.clear()
        if err == "user_busy":
            text = (
                "ℹ️ <b>У вас уже есть активная запись</b>\n"
                "Если только что нажали «Подтвердить» дважды — первая заявка уже принята.\n"
                "Смотрите раздел <b>«Ваши записи»</b>."
            )
        elif err == "slot_taken":
            text = "⚠️ Слот занят. Выберите другое время в меню «Записаться»."
        else:
            text = "⚠️ Не удалось сохранить запись. Попробуйте позже или напишите мастеру."
        await query.message.edit_text(
            text,
            reply_markup=await user_main_menu_kb(db, user_id),
            parse_mode="HTML",
        )
        return

    slot_row = None
    for s in await db.list_slots_for_day(date.fromisoformat(picked_date)):
        if s.id == slot_id:
            slot_row = s
            break
    time_display = slot_row.time_str if slot_row else "?"

    try:
        schedule_booking_reminder(
            scheduler,
            query.bot,
            db,
            booking_id,
            user_id,
            picked_date,
            time_display,
        )
    except Exception:
        logger.exception("Не удалось запланировать напоминание")

    admin_text = (
        "🆕 <b>Новая запись</b>\n"
        "┏━━━━━━━━━━━━━━━━━━━━┓\n"
        "┗━━━━━━━━━━━━━━━━━━━━┛\n"
        f"💅 Услуга: {html.escape(service_name)}\n"
        f"👤 Имя: {html.escape(name)}\n"
        f"📞 Телефон: {html.escape(phone_raw)}\n"
        f"📅 Дата: <code>{html.escape(picked_date)}</code>\n"
        f"🕒 Время: <b>{html.escape(time_display)}</b>\n"
        f"💳 Предоплата: <b>{prepay_rub} ₽</b> ({pct}%)\n"
        f"🧾 Чек: <i>ожидаем от клиента</i>\n"
        f"🆔 user_id: <code>{user_id}</code>\n"
        f"🔖 booking_id: <code>{booking_id}</code>"
    )
    channel_text = (
        "📋 <b>Обновление расписания</b>\n"
        "┏━━━━━━━━━━━━━━━━━━━━┓\n"
        "┗━━━━━━━━━━━━━━━━━━━━┛\n"
        f"💅 {html.escape(service_name)}\n"
        f"🕒 <b>{html.escape(time_display)}</b> на <code>{html.escape(picked_date)}</code>\n"
        f"👤 Клиент: {html.escape(name)}"
    )
    asyncio.create_task(_notify_admin_and_channel(query.bot, admin_text=admin_text, channel_text=channel_text))

    await state.set_state(BookingStates.waiting_receipt)
    await state.update_data(pending_booking_id=booking_id)

    req_safe = html.escape(requisites or "Реквизиты уточняйте у мастера.")
    prepay_kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📋 Ваши записи", callback_data="mm:mybookings")],
            [InlineKeyboardButton(text="🏠 В меню", callback_data="mm:home")],
        ]
    )
    pay_text = (
        "🎉 <b>Запись создана!</b>\n"
        "╔══════════════════════╗\n"
        "║  ✨ До встречи! ✨  ║\n"
        "╚══════════════════════╝\n\n"
        f"📅 <b>{html.escape(str(data.get('picked_date_human', '')))}</b>\n"
        f"🕒 <b>{html.escape(time_display)}</b>\n"
        f"💅 {html.escape(service_name)}\n\n"
        "💳 <b>Предоплата</b>\n"
        f"Сумма: <b>{prepay_rub} ₽</b> <i>({pct}% от базовой цены услуги)</i>\n\n"
        "🏦 <b>Реквизиты для перевода</b>\n"
        f"<pre>{req_safe}</pre>\n\n"
        "📎 <b>Пришлите чек</b> ответом на это сообщение:\n"
        "• фото скриншота оплаты\n"
        "• или PDF/файл квитанции\n\n"
        "<i>Чек увидит мастер в личных сообщениях. Можно отправить и из главного меню.</i>"
    )
    await query.message.edit_text(pay_text, reply_markup=prepay_kb, parse_mode="HTML")


async def _extract_receipt_file_id(message: Message) -> str | None:
    if message.photo:
        return message.photo[-1].file_id
    if message.document:
        mt = (message.document.mime_type or "").lower()
        if mt.startswith("image/") or mt == "application/pdf":
            return message.document.file_id
    return None


async def _process_receipt(
    message: Message,
    db: Any,
    booking: BookingRow,
    state: FSMContext,
) -> None:
    fid = await _extract_receipt_file_id(message)
    if not fid:
        await message.answer(
            "📎 Нужно <b>фото</b> чека или <b>PDF</b>.\nПопробуйте ещё раз.",
            parse_mode="HTML",
        )
        return

    await db.mark_receipt_received(booking.id, fid)
    await state.clear()

    cap = (
        "🧾 <b>Чек предоплаты</b>\n"
        "┏━━━━━━━━━━━━━━━━━━━━┓\n"
        "┗━━━━━━━━━━━━━━━━━━━━┛\n"
        f"🔖 booking_id: <code>{booking.id}</code>\n"
        f"👤 {html.escape(booking.client_name)}\n"
        f"📞 {html.escape(booking.client_phone)}\n"
        f"💅 {html.escape(booking.service)}\n"
        f"📅 <code>{html.escape(booking.work_date)}</code> 🕒 <b>{html.escape(booking.time_str)}</b>\n"
        f"💳 Предоплата: <b>{booking.prepayment_amount_rub} ₽</b>\n"
        f"🆔 user_id: <code>{message.from_user.id}</code>"
    )
    try:
        await message.bot.send_message(config.ADMIN_ID, cap, parse_mode="HTML")
        await message.forward(config.ADMIN_ID)
    except Exception:
        logger.warning("Не удалось отправить чек админу", exc_info=True)

    await message.answer(
        "✅ <b>Спасибо!</b>\n"
        "┏━━━━━━━━━━━━━━━━━━━━┓\n"
        "┗━━━━━━━━━━━━━━━━━━━━┛\n"
        "Чек получен и передан мастеру.\n"
        "Ждём вас на приёме 💖",
        reply_markup=await user_main_menu_kb(db, message.from_user.id),
        parse_mode="HTML",
    )


@router.message(BookingStates.waiting_receipt, F.photo | F.document)
async def msg_receipt_in_state(message: Message, state: FSMContext, db: Any) -> None:
    data = await state.get_data()
    bid = data.get("pending_booking_id")
    if not bid:
        await state.clear()
        return
    booking = await db.get_booking_by_id(int(bid))
    if not booking or booking.user_id != message.from_user.id:
        await state.clear()
        return
    await _process_receipt(message, db, booking, state)


@router.message(BookingStates.waiting_receipt)
async def msg_waiting_receipt_hint(message: Message) -> None:
    await message.answer(
        "📎 Пришлите <b>фото чека</b> или <b>документ PDF</b>.\n"
        "Текстом оплату подтвердить нельзя — только чек.",
        parse_mode="HTML",
    )


@router.message(_LooseReceiptFilter(), F.photo | F.document)
async def msg_receipt_outside_state(message: Message, state: FSMContext, db: Any) -> None:
    booking = await db.get_active_booking_for_user(message.from_user.id)
    if not booking or booking.receipt_received:
        return
    await _process_receipt(message, db, booking, state)
