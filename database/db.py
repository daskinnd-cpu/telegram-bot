# -*- coding: utf-8 -*-
"""
Асинхронная работа с SQLite: рабочие дни, слоты, записи, настройки предоплаты.

Важно: у пользователя может быть несколько записей в истории; «активная» запись —
только с датой/временем в будущем. Один пользователь не может иметь две
будущие записи (проверка в транзакции reserve_booking).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time
from pathlib import Path
from typing import Any, Optional
from zoneinfo import ZoneInfo

import aiosqlite

from config import DB_PATH, TIMEZONE


@dataclass
class SlotRow:
    id: int
    work_date: str
    time_str: str


@dataclass
class BookingRow:
    id: int
    user_id: int
    slot_id: int
    work_date: str
    time_str: str
    client_name: str
    client_phone: str
    service: str
    reminder_sent: int
    service_slug: str = ""
    prepayment_amount_rub: int = 0
    receipt_file_id: Optional[str] = None
    receipt_received: int = 0
    followup_sent: int = 0


def _row_to_booking(row: aiosqlite.Row) -> BookingRow:
    return BookingRow(
        id=row[0],
        user_id=row[1],
        slot_id=row[2],
        work_date=row[3],
        time_str=row[4],
        client_name=row[5],
        client_phone=row[6],
        service=row[7] or "",
        reminder_sent=row[8],
        service_slug=row[9] or "",
        prepayment_amount_rub=int(row[10] or 0),
        receipt_file_id=row[11],
        receipt_received=int(row[12] or 0),
        followup_sent=int(row[13] or 0),
    )


_BOOKING_SELECT = """
            SELECT b.id, b.user_id, b.slot_id, s.work_date, s.time_str,
                   b.client_name, b.client_phone, b.service, b.reminder_sent,
                   b.service_slug, b.prepayment_amount_rub, b.receipt_file_id,
                   b.receipt_received, b.followup_sent
            FROM bookings b
            JOIN slots s ON s.id = b.slot_id
"""


def _appointment_datetime(work_date: str, time_str: str) -> datetime:
    d = date.fromisoformat(work_date)
    parts = time_str.strip().split(":")
    hh, mm = int(parts[0]), int(parts[1]) if len(parts) > 1 else 0
    return datetime.combine(d, time(hh, mm), tzinfo=ZoneInfo(TIMEZONE))


class Database:
    """Обёртка над aiosqlite с инициализацией схемы."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path or DB_PATH

    async def connect(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._db = await aiosqlite.connect(self._path)
        self._db.row_factory = aiosqlite.Row
        await self._db.execute("PRAGMA foreign_keys = ON;")
        await self._init_schema()

    async def close(self) -> None:
        await self._db.close()

    async def _init_schema(self) -> None:
        await self._db.executescript(
            """
            CREATE TABLE IF NOT EXISTS work_days (
                work_date TEXT PRIMARY KEY
            );

            CREATE TABLE IF NOT EXISTS closed_days (
                work_date TEXT PRIMARY KEY
            );

            CREATE TABLE IF NOT EXISTS slots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                work_date TEXT NOT NULL,
                time_str TEXT NOT NULL,
                UNIQUE(work_date, time_str),
                FOREIGN KEY (work_date) REFERENCES work_days(work_date)
            );

            CREATE TABLE IF NOT EXISTS bookings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                slot_id INTEGER NOT NULL UNIQUE,
                client_name TEXT NOT NULL,
                client_phone TEXT NOT NULL,
                service TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                reminder_sent INTEGER NOT NULL DEFAULT 0,
                FOREIGN KEY (slot_id) REFERENCES slots(id)
            );

            CREATE TABLE IF NOT EXISTS app_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_bookings_user ON bookings(user_id);
            CREATE INDEX IF NOT EXISTS idx_slots_date ON slots(work_date);
            """
        )
        await self._db.commit()
        await self._migrate_bookings_service_column()
        await self._migrate_bookings_v2()
        await self._migrate_drop_user_unique_if_needed()
        await self._seed_default_settings()

    async def _migrate_drop_user_unique_if_needed(self) -> None:
        """Старые БД имели UNIQUE(user_id) — мешало истории и follow-up."""
        cur = await self._db.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='bookings'"
        )
        row = await cur.fetchone()
        if not row or not row[0]:
            return
        create_sql = row[0]
        if re.search(r"user_id\s+INTEGER\s+NOT\s+NULL\s+UNIQUE", create_sql, re.I):
            await self._db.executescript(
                """
                CREATE TABLE IF NOT EXISTS bookings_new (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    slot_id INTEGER NOT NULL UNIQUE,
                    client_name TEXT NOT NULL,
                    client_phone TEXT NOT NULL,
                    service TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    reminder_sent INTEGER NOT NULL DEFAULT 0,
                    service_slug TEXT NOT NULL DEFAULT '',
                    prepayment_amount_rub INTEGER NOT NULL DEFAULT 0,
                    receipt_file_id TEXT,
                    receipt_received INTEGER NOT NULL DEFAULT 0,
                    followup_sent INTEGER NOT NULL DEFAULT 0,
                    FOREIGN KEY (slot_id) REFERENCES slots(id)
                );
                INSERT INTO bookings_new SELECT
                    id, user_id, slot_id, client_name, client_phone, service, created_at,
                    reminder_sent,
                    COALESCE(service_slug, ''),
                    COALESCE(prepayment_amount_rub, 0),
                    receipt_file_id,
                    COALESCE(receipt_received, 0),
                    COALESCE(followup_sent, 0)
                FROM bookings;
                DROP TABLE bookings;
                ALTER TABLE bookings_new RENAME TO bookings;
                CREATE INDEX IF NOT EXISTS idx_bookings_user ON bookings(user_id);
                """
            )
            await self._db.commit()

    async def _migrate_bookings_service_column(self) -> None:
        cur = await self._db.execute("PRAGMA table_info(bookings)")
        cols = {row[1] for row in await cur.fetchall()}
        if "service" not in cols:
            await self._db.execute(
                "ALTER TABLE bookings ADD COLUMN service TEXT NOT NULL DEFAULT ''"
            )
            await self._db.commit()

    async def _migrate_bookings_v2(self) -> None:
        cur = await self._db.execute("PRAGMA table_info(bookings)")
        cols = {row[1] for row in await cur.fetchall()}
        alters = [
            ("service_slug", "ALTER TABLE bookings ADD COLUMN service_slug TEXT NOT NULL DEFAULT ''"),
            (
                "prepayment_amount_rub",
                "ALTER TABLE bookings ADD COLUMN prepayment_amount_rub INTEGER NOT NULL DEFAULT 0",
            ),
            ("receipt_file_id", "ALTER TABLE bookings ADD COLUMN receipt_file_id TEXT"),
            (
                "receipt_received",
                "ALTER TABLE bookings ADD COLUMN receipt_received INTEGER NOT NULL DEFAULT 0",
            ),
            ("followup_sent", "ALTER TABLE bookings ADD COLUMN followup_sent INTEGER NOT NULL DEFAULT 0"),
        ]
        for name, sql in alters:
            if name not in cols:
                await self._db.execute(sql)
                await self._db.commit()

    async def _seed_default_settings(self) -> None:
        await self._db.execute(
            "INSERT OR IGNORE INTO app_settings(key, value) VALUES ('prepayment_percent', '20')"
        )
        await self._db.execute(
            "INSERT OR IGNORE INTO app_settings(key, value) VALUES ('payment_requisites', "
            "'Укажите реквизиты в админ-панели: «Предоплата» → «Текст реквизитов».')"
        )
        await self._db.commit()

    async def get_setting(self, key: str, default: str = "") -> str:
        cur = await self._db.execute("SELECT value FROM app_settings WHERE key = ?", (key,))
        row = await cur.fetchone()
        return row[0] if row else default

    async def set_setting(self, key: str, value: str) -> None:
        await self._db.execute(
            "INSERT INTO app_settings(key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
        await self._db.commit()

    async def get_prepayment_percent(self) -> int:
        raw = await self.get_setting("prepayment_percent", "20")
        try:
            p = int(raw)
        except ValueError:
            p = 20
        return max(10, min(50, p))

    async def set_prepayment_percent(self, percent: int) -> None:
        p = max(10, min(50, int(percent)))
        await self.set_setting("prepayment_percent", str(p))

    async def get_payment_requisites(self) -> str:
        return await self.get_setting("payment_requisites", "")

    async def set_payment_requisites(self, text: str) -> None:
        await self.set_setting("payment_requisites", text.strip())

    # --- Рабочие дни ---
    async def add_work_day(self, d: date) -> bool:
        ds = d.isoformat()
        try:
            await self._db.execute("INSERT INTO work_days(work_date) VALUES (?)", (ds,))
            await self._db.commit()
            return True
        except aiosqlite.IntegrityError:
            return False

    async def remove_work_day(self, d: date) -> None:
        ds = d.isoformat()
        await self._db.execute(
            "DELETE FROM bookings WHERE slot_id IN (SELECT id FROM slots WHERE work_date = ?)",
            (ds,),
        )
        await self._db.execute("DELETE FROM slots WHERE work_date = ?", (ds,))
        await self._db.execute("DELETE FROM closed_days WHERE work_date = ?", (ds,))
        await self._db.execute("DELETE FROM work_days WHERE work_date = ?", (ds,))
        await self._db.commit()

    async def list_work_days_in_range(self, start: date, end: date) -> list[date]:
        cur = await self._db.execute(
            "SELECT work_date FROM work_days WHERE work_date >= ? AND work_date <= ? ORDER BY work_date",
            (start.isoformat(), end.isoformat()),
        )
        rows = await cur.fetchall()
        return [date.fromisoformat(r[0]) for r in rows]

    async def close_day(self, d: date) -> None:
        await self._db.execute(
            "INSERT OR IGNORE INTO closed_days(work_date) VALUES (?)", (d.isoformat(),)
        )
        await self._db.commit()

    async def open_day(self, d: date) -> None:
        await self._db.execute("DELETE FROM closed_days WHERE work_date = ?", (d.isoformat(),))
        await self._db.commit()

    async def is_day_closed(self, d: date) -> bool:
        cur = await self._db.execute(
            "SELECT 1 FROM closed_days WHERE work_date = ?", (d.isoformat(),)
        )
        return await cur.fetchone() is not None

    async def add_slot(self, d: date, time_str: str) -> tuple[bool, str]:
        ds = d.isoformat()
        cur = await self._db.execute("SELECT 1 FROM work_days WHERE work_date = ?", (ds,))
        if await cur.fetchone() is None:
            return False, "Сначала добавьте этот день как рабочий."
        if await self.is_day_closed(d):
            return False, "День закрыт — сначала откройте день."
        try:
            await self._db.execute(
                "INSERT INTO slots(work_date, time_str) VALUES (?, ?)", (ds, time_str)
            )
            await self._db.commit()
            return True, ""
        except aiosqlite.IntegrityError:
            return False, "Такой слот уже есть."

    async def delete_slot(self, slot_id: int) -> tuple[bool, str]:
        cur = await self._db.execute("SELECT 1 FROM bookings WHERE slot_id = ?", (slot_id,))
        if await cur.fetchone():
            return False, "На слот есть запись — сначала отмените запись."
        await self._db.execute("DELETE FROM slots WHERE id = ?", (slot_id,))
        await self._db.commit()
        return True, ""

    async def list_slots_for_day(self, d: date) -> list[SlotRow]:
        ds = d.isoformat()
        cur = await self._db.execute(
            "SELECT id, work_date, time_str FROM slots WHERE work_date = ? ORDER BY time_str",
            (ds,),
        )
        rows = await cur.fetchall()
        return [SlotRow(id=r[0], work_date=r[1], time_str=r[2]) for r in rows]

    async def get_free_slots_for_day(self, d: date) -> list[SlotRow]:
        ds = d.isoformat()
        cur = await self._db.execute(
            """
            SELECT s.id, s.work_date, s.time_str FROM slots s
            LEFT JOIN bookings b ON b.slot_id = s.id
            WHERE s.work_date = ? AND b.id IS NULL
            ORDER BY s.time_str
            """,
            (ds,),
        )
        rows = await cur.fetchall()
        return [SlotRow(id=r[0], work_date=r[1], time_str=r[2]) for r in rows]

    def _is_future_booking_row(self, b: BookingRow) -> bool:
        now = datetime.now(ZoneInfo(TIMEZONE))
        return _appointment_datetime(b.work_date, b.time_str) >= now

    async def get_active_booking_for_user(self, user_id: int) -> Optional[BookingRow]:
        """Ближайшая будущая запись (для меню / одна запись на пользователя вперёд)."""
        cur = await self._db.execute(
            _BOOKING_SELECT
            + " WHERE b.user_id = ? ORDER BY s.work_date ASC, s.time_str ASC",
            (user_id,),
        )
        rows = await cur.fetchall()
        for r in rows:
            b = _row_to_booking(r)
            if self._is_future_booking_row(b):
                return b
        return None

    async def reserve_booking(
        self,
        user_id: int,
        slot_id: int,
        client_name: str,
        client_phone: str,
        service: str,
        created_at: datetime,
        service_slug: str = "",
        prepayment_amount_rub: int = 0,
    ) -> tuple[Optional[int], str]:
        """
        Атомарно: нет второй будущей записи у того же user_id, слот свободен.
        Коды ошибок: user_busy, slot_taken, db_error
        """
        await self._db.execute("BEGIN IMMEDIATE")
        try:
            now = datetime.now(ZoneInfo(TIMEZONE))
            cur = await self._db.execute(
                """
                SELECT s.work_date, s.time_str FROM bookings b
                JOIN slots s ON s.id = b.slot_id
                WHERE b.user_id = ?
                """,
                (user_id,),
            )
            for r in await cur.fetchall():
                if _appointment_datetime(r[0], r[1]) >= now:
                    await self._db.rollback()
                    return None, "user_busy"

            cur = await self._db.execute(
                """
                SELECT s.id FROM slots s
                LEFT JOIN bookings b ON b.slot_id = s.id
                WHERE s.id = ? AND b.id IS NULL
                """,
                (slot_id,),
            )
            if await cur.fetchone() is None:
                await self._db.rollback()
                return None, "slot_taken"

            cur = await self._db.execute(
                """
                INSERT INTO bookings(
                    user_id, slot_id, client_name, client_phone, service, created_at,
                    service_slug, prepayment_amount_rub
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    slot_id,
                    client_name,
                    client_phone,
                    service,
                    created_at.isoformat(),
                    service_slug,
                    prepayment_amount_rub,
                ),
            )
            await self._db.commit()
            return int(cur.lastrowid), ""
        except aiosqlite.IntegrityError:
            await self._db.rollback()
            return None, "slot_taken"
        except Exception:
            await self._db.rollback()
            return None, "db_error"

    async def create_booking(
        self,
        user_id: int,
        slot_id: int,
        client_name: str,
        client_phone: str,
        service: str,
        created_at: datetime,
        service_slug: str = "",
        prepayment_amount_rub: int = 0,
    ) -> int:
        """Прямая вставка (для тестов); в продакшене используйте reserve_booking."""
        bid, err = await self.reserve_booking(
            user_id,
            slot_id,
            client_name,
            client_phone,
            service,
            created_at,
            service_slug=service_slug,
            prepayment_amount_rub=prepayment_amount_rub,
        )
        if bid is None:
            raise RuntimeError(err)
        return bid

    async def delete_booking(self, booking_id: int) -> Optional[BookingRow]:
        cur = await self._db.execute(_BOOKING_SELECT + " WHERE b.id = ?", (booking_id,))
        row = await cur.fetchone()
        if not row:
            return None
        booking = _row_to_booking(row)
        await self._db.execute("DELETE FROM bookings WHERE id = ?", (booking_id,))
        await self._db.commit()
        return booking

    async def delete_booking_by_user(self, user_id: int) -> Optional[BookingRow]:
        b = await self.get_active_booking_for_user(user_id)
        if not b:
            return None
        return await self.delete_booking(b.id)

    async def list_bookings_for_day(self, d: date) -> list[dict[str, Any]]:
        ds = d.isoformat()
        cur = await self._db.execute(
            """
            SELECT b.id, b.user_id, s.time_str, b.client_name, b.client_phone, b.service
            FROM bookings b
            JOIN slots s ON s.id = b.slot_id
            WHERE s.work_date = ?
            ORDER BY s.time_str
            """,
            (ds,),
        )
        rows = await cur.fetchall()
        return [
            {
                "booking_id": r[0],
                "user_id": r[1],
                "time_str": r[2],
                "client_name": r[3],
                "client_phone": r[4],
                "service": r[5] or "",
            }
            for r in rows
        ]

    async def mark_reminder_sent(self, booking_id: int) -> None:
        await self._db.execute(
            "UPDATE bookings SET reminder_sent = 1 WHERE id = ?", (booking_id,)
        )
        await self._db.commit()

    async def try_claim_reminder_send(self, booking_id: int) -> bool:
        cur = await self._db.execute(
            "UPDATE bookings SET reminder_sent = 1 WHERE id = ? AND reminder_sent = 0",
            (booking_id,),
        )
        await self._db.commit()
        return (cur.rowcount or 0) > 0

    async def clear_reminder_sent(self, booking_id: int) -> None:
        await self._db.execute(
            "UPDATE bookings SET reminder_sent = 0 WHERE id = ?", (booking_id,)
        )
        await self._db.commit()

    async def get_booking_by_id(self, booking_id: int) -> Optional[BookingRow]:
        cur = await self._db.execute(_BOOKING_SELECT + " WHERE b.id = ?", (booking_id,))
        row = await cur.fetchone()
        if not row:
            return None
        return _row_to_booking(row)

    async def list_bookings_for_reminder_restore(self) -> list[BookingRow]:
        """Только будущие визиты с неотправленным напоминанием."""
        cur = await self._db.execute(
            _BOOKING_SELECT + " WHERE b.reminder_sent = 0"
        )
        rows = await cur.fetchall()
        out: list[BookingRow] = []
        now = datetime.now(ZoneInfo(TIMEZONE))
        for r in rows:
            b = _row_to_booking(r)
            if _appointment_datetime(b.work_date, b.time_str) >= now:
                out.append(b)
        return out

    async def mark_receipt_received(self, booking_id: int, file_id: str) -> None:
        await self._db.execute(
            "UPDATE bookings SET receipt_received = 1, receipt_file_id = ? WHERE id = ?",
            (file_id, booking_id),
        )
        await self._db.commit()

    async def list_bookings_followup_candidates(self) -> list[BookingRow]:
        cur = await self._db.execute(_BOOKING_SELECT + " WHERE b.followup_sent = 0")
        rows = await cur.fetchall()
        return [_row_to_booking(r) for r in rows]

    async def mark_followup_sent(self, booking_id: int) -> None:
        await self._db.execute(
            "UPDATE bookings SET followup_sent = 1 WHERE id = ?", (booking_id,)
        )
        await self._db.commit()
