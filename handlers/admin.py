# -*- coding: utf-8 -*-
"""
Админ-панель: рабочие дни, слоты, закрытие дня, отмена записей, просмотр расписания.
"""
from __future__ import annotations

import html
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

import config
from keyboards.inline import (
    CB_ADMIN_ADD_DAY,
    CB_ADMIN_ADD_SLOT,
    CB_ADMIN_CANCEL_BOOK,
    CB_ADMIN_CLOSE_DAY,
    CB_ADMIN_DEL_SLOT,
    CB_ADMIN_PREPAYMENT,
    CB_ADMIN_VIEW,
    admin_main_kb,
    admin_month_calendar_kb,
    prepayment_percent_kb,
)
from states.states import AdminStates
from utils.reminders import remove_reminder_job
from utils.timeutil import parse_time_hhmm

router = Router(name="admin")


def _admin_only() -> Any:
    return F.from_user.id == config.ADMIN_ID


router.message.filter(_admin_only())
router.callback_query.filter(_admin_only())


def _range() -> tuple[date, date]:
    tz = ZoneInfo(config.TIMEZONE)
    today = datetime.now(tz).date()
    end = today + timedelta(days=config.CALENDAR_DAYS_AHEAD)
    return today, end


@router.callback_query(F.data == "ad:back")
async def cb_admin_back(query: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(AdminStates.menu)
    await query.message.edit_text(
        "🛠 <b>Админ-панель</b>\nВыберите действие:",
        reply_markup=admin_main_kb(),
        parse_mode="HTML",
    )
    await query.answer()


@router.callback_query(F.data == CB_ADMIN_ADD_DAY)
async def cb_add_day_start(query: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(AdminStates.add_work_day_pick)
    rs, re = _range()
    now = datetime.now(ZoneInfo(config.TIMEZONE)).date()
    await query.message.edit_text(
        "➕ <b>Добавить рабочий день</b>\nВыберите дату в доступном окне:",
        reply_markup=admin_month_calendar_kb(now.year, now.month, rs, re, "awd", "awn"),
        parse_mode="HTML",
    )
    await query.answer()


@router.callback_query(F.data.startswith("awn:"))
async def cb_add_day_nav(query: CallbackQuery, state: FSMContext) -> None:
    if await state.get_state() != AdminStates.add_work_day_pick.state:
        await query.answer()
        return
    payload = query.data.split(":", 1)[1]
    if payload == "noop":
        await query.answer()
        return
    y, m = map(int, payload.split("-"))
    rs, re = _range()
    await query.message.edit_reply_markup(
        reply_markup=admin_month_calendar_kb(y, m, rs, re, "awd", "awn")
    )
    await query.answer()


@router.callback_query(F.data.startswith("awd:"))
async def cb_add_day_pick(query: CallbackQuery, state: FSMContext, db: Any) -> None:
    if await state.get_state() != AdminStates.add_work_day_pick.state:
        await query.answer()
        return
    d = date.fromisoformat(query.data.split(":", 1)[1])
    ok = await db.add_work_day(d)
    await state.set_state(AdminStates.menu)
    msg = (
        f"✅ Рабочий день <code>{d:%d.%m.%Y}</code> добавлен."
        if ok
        else "ℹ️ Этот день уже был в списке рабочих."
    )
    await query.message.edit_text(msg, reply_markup=admin_main_kb(), parse_mode="HTML")
    await query.answer()


@router.callback_query(F.data == CB_ADMIN_ADD_SLOT)
async def cb_add_slot_start(query: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(AdminStates.add_slot_pick_day)
    rs, re = _range()
    now = datetime.now(ZoneInfo(config.TIMEZONE)).date()
    await query.message.edit_text(
        "🕒 <b>Добавить временной слот</b>\nВыберите дату рабочего дня:",
        reply_markup=admin_month_calendar_kb(now.year, now.month, rs, re, "asd", "asn"),
        parse_mode="HTML",
    )
    await query.answer()


@router.callback_query(F.data.startswith("asn:"))
async def cb_add_slot_nav(query: CallbackQuery, state: FSMContext) -> None:
    if await state.get_state() != AdminStates.add_slot_pick_day.state:
        await query.answer()
        return
    payload = query.data.split(":", 1)[1]
    if payload == "noop":
        await query.answer()
        return
    y, m = map(int, payload.split("-"))
    rs, re = _range()
    await query.message.edit_reply_markup(
        reply_markup=admin_month_calendar_kb(y, m, rs, re, "asd", "asn")
    )
    await query.answer()


@router.callback_query(F.data.startswith("asd:"))
async def cb_add_slot_day(query: CallbackQuery, state: FSMContext) -> None:
    if await state.get_state() != AdminStates.add_slot_pick_day.state:
        await query.answer()
        return
    d = date.fromisoformat(query.data.split(":", 1)[1])
    await state.update_data(admin_slot_date=d.isoformat())
    await state.set_state(AdminStates.add_slot_enter_time)
    await query.message.edit_text(
        f"✏️ Введите время слота для <code>{d:%d.%m.%Y}</code> в формате <b>ЧЧ:ММ</b> "
        f"(например, <code>10:30</code>):",
        parse_mode="HTML",
    )
    await query.answer()


@router.message(AdminStates.add_slot_enter_time, F.text)
async def msg_add_slot_time(message: Message, state: FSMContext, db: Any) -> None:
    data = await state.get_data()
    ds = data.get("admin_slot_date")
    if not ds:
        await state.set_state(AdminStates.menu)
        await message.answer("Сессия сброшена.", reply_markup=admin_main_kb())
        return
    t = parse_time_hhmm(message.text or "")
    if not t:
        await message.answer("Неверный формат. Пример: <code>09:00</code>", parse_mode="HTML")
        return
    time_str = f"{t.hour:02d}:{t.minute:02d}"
    ok, err = await db.add_slot(date.fromisoformat(ds), time_str)
    await state.set_state(AdminStates.menu)
    if ok:
        await message.answer(
            f"✅ Слот <b>{html.escape(time_str)}</b> добавлен на <code>{date.fromisoformat(ds):%d.%m.%Y}</code>.",
            reply_markup=admin_main_kb(),
            parse_mode="HTML",
        )
    else:
        await message.answer(
            f"⚠️ {html.escape(err)}",
            reply_markup=admin_main_kb(),
            parse_mode="HTML",
        )


@router.callback_query(F.data == CB_ADMIN_DEL_SLOT)
async def cb_del_slot_start(query: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(AdminStates.del_slot_pick_day)
    rs, re = _range()
    now = datetime.now(ZoneInfo(config.TIMEZONE)).date()
    await query.message.edit_text(
        "🗑 <b>Удалить слот</b>\nВыберите дату:",
        reply_markup=admin_month_calendar_kb(now.year, now.month, rs, re, "dsd", "dsn"),
        parse_mode="HTML",
    )
    await query.answer()


@router.callback_query(F.data.startswith("dsn:"))
async def cb_del_slot_nav(query: CallbackQuery, state: FSMContext) -> None:
    if await state.get_state() != AdminStates.del_slot_pick_day.state:
        await query.answer()
        return
    payload = query.data.split(":", 1)[1]
    if payload == "noop":
        await query.answer()
        return
    y, m = map(int, payload.split("-"))
    rs, re = _range()
    await query.message.edit_reply_markup(
        reply_markup=admin_month_calendar_kb(y, m, rs, re, "dsd", "dsn")
    )
    await query.answer()


@router.callback_query(F.data.startswith("dsd:"))
async def cb_del_slot_day(query: CallbackQuery, state: FSMContext, db: Any) -> None:
    if await state.get_state() != AdminStates.del_slot_pick_day.state:
        await query.answer()
        return
    d = date.fromisoformat(query.data.split(":", 1)[1])
    slots = await db.list_slots_for_day(d)
    if not slots:
        await query.answer("На этот день нет слотов.", show_alert=True)
        return
    await state.set_state(AdminStates.del_slot_pick_slot)
    rows = [
        [InlineKeyboardButton(text=s.time_str, callback_data=f"dst:{s.id}")]
        for s in slots
    ]
    rows.append([InlineKeyboardButton(text="⬅️ Назад", callback_data=CB_ADMIN_DEL_SLOT)])
    rows.append([InlineKeyboardButton(text="🏠 Админ-меню", callback_data="ad:back")])
    await query.message.edit_text(
        f"Выберите слот для удаления (<code>{d:%d.%m.%Y}</code>):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        parse_mode="HTML",
    )
    await query.answer()


@router.callback_query(F.data.startswith("dst:"))
async def cb_del_slot_pick(query: CallbackQuery, state: FSMContext, db: Any) -> None:
    if await state.get_state() != AdminStates.del_slot_pick_slot.state:
        await query.answer()
        return
    sid = int(query.data.split(":", 1)[1])
    ok, err = await db.delete_slot(sid)
    await state.set_state(AdminStates.menu)
    if ok:
        await query.message.edit_text("✅ Слот удалён.", reply_markup=admin_main_kb(), parse_mode="HTML")
    else:
        await query.message.edit_text(
            f"⚠️ {html.escape(err)}",
            reply_markup=admin_main_kb(),
            parse_mode="HTML",
        )
    await query.answer()


@router.callback_query(F.data == CB_ADMIN_CANCEL_BOOK)
async def cb_cancel_book_start(query: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(AdminStates.cancel_booking_pick_day)
    rs, re = _range()
    now = datetime.now(ZoneInfo(config.TIMEZONE)).date()
    await query.message.edit_text(
        "🚫 <b>Отменить запись клиента</b>\nВыберите дату:",
        reply_markup=admin_month_calendar_kb(now.year, now.month, rs, re, "abd", "abn"),
        parse_mode="HTML",
    )
    await query.answer()


@router.callback_query(F.data.startswith("abn:"))
async def cb_cancel_book_nav(query: CallbackQuery, state: FSMContext) -> None:
    if await state.get_state() != AdminStates.cancel_booking_pick_day.state:
        await query.answer()
        return
    payload = query.data.split(":", 1)[1]
    if payload == "noop":
        await query.answer()
        return
    y, m = map(int, payload.split("-"))
    rs, re = _range()
    await query.message.edit_reply_markup(
        reply_markup=admin_month_calendar_kb(y, m, rs, re, "abd", "abn")
    )
    await query.answer()


@router.callback_query(F.data.startswith("abd:"))
async def cb_cancel_book_day(query: CallbackQuery, state: FSMContext, db: Any) -> None:
    if await state.get_state() != AdminStates.cancel_booking_pick_day.state:
        await query.answer()
        return
    d = date.fromisoformat(query.data.split(":", 1)[1])
    bookings = await db.list_bookings_for_day(d)
    if not bookings:
        await query.answer("На эту дату нет записей.", show_alert=True)
        return
    await state.set_state(AdminStates.cancel_booking_pick_booking)
    rows = []
    for b in bookings:
        svc = (b.get("service") or "")[:20]
        suf = f" ({svc})" if svc else ""
        label = f"{b['time_str']} — {b['client_name']}{suf}"
        rows.append([InlineKeyboardButton(text=label[:64], callback_data=f"abb:{b['booking_id']}")])
    rows.append([InlineKeyboardButton(text="⬅️ Назад", callback_data=CB_ADMIN_CANCEL_BOOK)])
    rows.append([InlineKeyboardButton(text="🏠 Админ-меню", callback_data="ad:back")])
    await query.message.edit_text(
        f"Записи на <code>{d:%d.%m.%Y}</code>:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        parse_mode="HTML",
    )
    await query.answer()


@router.callback_query(F.data.startswith("abb:"))
async def cb_cancel_booking_do(query: CallbackQuery, state: FSMContext, db: Any, scheduler: Any) -> None:
    if await state.get_state() != AdminStates.cancel_booking_pick_booking.state:
        await query.answer()
        return
    bid = int(query.data.split(":", 1)[1])
    row = await db.get_booking_by_id(bid)
    if not row:
        await query.answer("Запись не найдена.", show_alert=True)
        return
    await db.delete_booking(bid)
    remove_reminder_job(scheduler, bid)
    await state.set_state(AdminStates.menu)
    try:
        await query.bot.send_message(
            row.user_id,
            "ℹ️ Ваша запись была отменена администратором. Вы можете записаться снова через меню.",
        )
    except Exception:
        pass
    await query.message.edit_text(
        "✅ Запись клиента отменена, слот освобождён.",
        reply_markup=admin_main_kb(),
        parse_mode="HTML",
    )
    await query.answer()


@router.callback_query(F.data == CB_ADMIN_CLOSE_DAY)
async def cb_close_day_start(query: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(AdminStates.close_day_pick)
    rs, re = _range()
    now = datetime.now(ZoneInfo(config.TIMEZONE)).date()
    await query.message.edit_text(
        "🔒 <b>Закрыть день полностью</b>\nКлиенты не смогут записаться на выбранную дату:",
        reply_markup=admin_month_calendar_kb(now.year, now.month, rs, re, "cld", "cln"),
        parse_mode="HTML",
    )
    await query.answer()


@router.callback_query(F.data.startswith("cln:"))
async def cb_close_day_nav(query: CallbackQuery, state: FSMContext) -> None:
    if await state.get_state() != AdminStates.close_day_pick.state:
        await query.answer()
        return
    payload = query.data.split(":", 1)[1]
    if payload == "noop":
        await query.answer()
        return
    y, m = map(int, payload.split("-"))
    rs, re = _range()
    await query.message.edit_reply_markup(
        reply_markup=admin_month_calendar_kb(y, m, rs, re, "cld", "cln")
    )
    await query.answer()


@router.callback_query(F.data.startswith("cld:"))
async def cb_close_day_pick(query: CallbackQuery, state: FSMContext, db: Any) -> None:
    if await state.get_state() != AdminStates.close_day_pick.state:
        await query.answer()
        return
    d = date.fromisoformat(query.data.split(":", 1)[1])
    await db.close_day(d)
    await state.set_state(AdminStates.menu)
    await query.message.edit_text(
        f"🔒 День <code>{d:%d.%m.%Y}</code> закрыт для записи.",
        reply_markup=admin_main_kb(),
        parse_mode="HTML",
    )
    await query.answer()


@router.callback_query(F.data == CB_ADMIN_VIEW)
async def cb_view_start(query: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(AdminStates.view_schedule_pick)
    rs, re = _range()
    now = datetime.now(ZoneInfo(config.TIMEZONE)).date()
    await query.message.edit_text(
        "📋 <b>Расписание на дату</b>\nВыберите день:",
        reply_markup=admin_month_calendar_kb(now.year, now.month, rs, re, "svd", "svn"),
        parse_mode="HTML",
    )
    await query.answer()


@router.callback_query(F.data.startswith("svn:"))
async def cb_view_nav(query: CallbackQuery, state: FSMContext) -> None:
    if await state.get_state() != AdminStates.view_schedule_pick.state:
        await query.answer()
        return
    payload = query.data.split(":", 1)[1]
    if payload == "noop":
        await query.answer()
        return
    y, m = map(int, payload.split("-"))
    rs, re = _range()
    await query.message.edit_reply_markup(
        reply_markup=admin_month_calendar_kb(y, m, rs, re, "svd", "svn")
    )
    await query.answer()


@router.callback_query(F.data.startswith("svd:"))
async def cb_view_day(query: CallbackQuery, state: FSMContext, db: Any) -> None:
    if await state.get_state() != AdminStates.view_schedule_pick.state:
        await query.answer()
        return
    d = date.fromisoformat(query.data.split(":", 1)[1])
    slots = await db.list_slots_for_day(d)
    bookings = {b["time_str"]: b for b in await db.list_bookings_for_day(d)}
    closed = await db.is_day_closed(d)

    lines = [
        f"📅 <b>{d:%d.%m.%Y}</b>",
        f"Статус дня: {'🔒 закрыт' if closed else '🟢 открыт'}",
        "",
    ]
    if not slots:
        lines.append("<i>Слотов нет.</i>")
    else:
        lines.append("<b>Слоты:</b>")
        for s in slots:
            b = bookings.get(s.time_str)
            if b:
                svc = html.escape(b.get("service") or "—")
                lines.append(
                    f"• <b>{html.escape(s.time_str)}</b> — "
                    f"занято: {html.escape(b['client_name'])} "
                    f"({html.escape(b['client_phone'])}) "
                    f"💅 <i>{svc}</i> "
                    f"<code>uid:{b['user_id']}</code>"
                )
            else:
                lines.append(f"• <b>{html.escape(s.time_str)}</b> — <i>свободно</i>")

    await state.set_state(AdminStates.menu)
    await query.message.edit_text(
        "\n".join(lines),
        reply_markup=admin_main_kb(),
        parse_mode="HTML",
    )
    await query.answer()


@router.callback_query(F.data == CB_ADMIN_PREPAYMENT)
async def cb_prepay_entry(query: CallbackQuery, state: FSMContext, db: Any) -> None:
    await state.set_state(AdminStates.prepayment_menu)
    pct = await db.get_prepayment_percent()
    raw_req = await db.get_payment_requisites()
    req_preview = html.escape((raw_req[:400] + "…") if len(raw_req) > 400 else raw_req)
    await query.message.edit_text(
        "💳 <b>Предоплата и реквизиты</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n\n"
        f"Процент предоплаты: <b>{pct}%</b>\n"
        "<i>От базовой цены услуги (см. <code>config.py</code> → SERVICE_PRICE_RUB)</i>\n\n"
        f"<b>Реквизиты (начало):</b>\n<pre>{req_preview or '—'}</pre>",
        reply_markup=prepayment_percent_kb(pct),
        parse_mode="HTML",
    )
    await query.answer()


@router.callback_query(F.data.startswith("pp:"))
async def cb_prepay_pick(query: CallbackQuery, state: FSMContext, db: Any) -> None:
    if await state.get_state() != AdminStates.prepayment_menu.state:
        await query.answer()
        return
    payload = query.data.split(":", 1)[1]
    if payload == "req":
        await state.set_state(AdminStates.edit_payment_requisites)
        full = html.escape(await db.get_payment_requisites() or "—")
        await query.message.edit_text(
            "✏️ <b>Текст реквизитов</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            f"<pre>{full}</pre>\n\n"
            "Отправьте <b>одним сообщением</b> новый текст (карта, СБП, получатель).",
            parse_mode="HTML",
        )
        await query.answer()
        return
    p = int(payload)
    await db.set_prepayment_percent(p)
    pct = await db.get_prepayment_percent()
    await query.message.edit_reply_markup(reply_markup=prepayment_percent_kb(pct))
    await query.answer(f"Установлено {pct}%")


@router.message(AdminStates.edit_payment_requisites, F.text)
async def msg_save_requisites(message: Message, state: FSMContext, db: Any) -> None:
    await db.set_payment_requisites(message.text)
    await state.set_state(AdminStates.prepayment_menu)
    pct = await db.get_prepayment_percent()
    await message.answer(
        "✅ <b>Реквизиты сохранены.</b>\nНиже — снова меню предоплаты.",
        reply_markup=prepayment_percent_kb(pct),
        parse_mode="HTML",
    )


@router.message(Command("admin"))
async def cmd_admin(message: Message, state: FSMContext) -> None:
    await state.set_state(AdminStates.menu)
    await message.answer(
        "🛠 <b>Админ-панель</b>",
        reply_markup=admin_main_kb(),
        parse_mode="HTML",
    )
