# -*- coding: utf-8 -*-
"""Группы состояний FSM для записи клиента и админ-панели."""
from aiogram.fsm.state import State, StatesGroup


class BookingStates(StatesGroup):
    """Пошаговая запись."""

    choosing_date = State()
    choosing_time = State()
    choosing_service = State()
    entering_name = State()
    entering_phone = State()
    confirm = State()
    waiting_receipt = State()


class AdminStates(StatesGroup):
    """Админ-панель (inline + FSM)."""

    menu = State()
    add_work_day_pick = State()
    add_slot_pick_day = State()
    add_slot_enter_time = State()
    del_slot_pick_day = State()
    del_slot_pick_slot = State()
    cancel_booking_pick_day = State()
    cancel_booking_pick_booking = State()
    close_day_pick = State()
    view_schedule_pick = State()
    prepayment_menu = State()
    edit_payment_requisites = State()
