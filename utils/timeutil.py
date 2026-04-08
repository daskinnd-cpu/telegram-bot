# -*- coding: utf-8 -*-
"""Парсинг времени и диапазона календаря."""
from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

_TIME_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


def parse_time_hhmm(s: str) -> time | None:
    s = s.strip()
    m = _TIME_RE.match(s)
    if not m:
        return None
    return time(hour=int(m.group(1)), minute=int(m.group(2)))


def combine_local(d: date, t: time, tz_name: str) -> datetime:
    return datetime.combine(d, t, tzinfo=ZoneInfo(tz_name))


def calendar_range(today: date, days_ahead: int) -> tuple[date, date]:
    end = today + timedelta(days=days_ahead)
    return today, end
