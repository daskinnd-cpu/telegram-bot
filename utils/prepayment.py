# -*- coding: utf-8 -*-
"""Расчёт суммы предоплаты по slug услуги и проценту."""
from __future__ import annotations

import config


def compute_prepayment_amount_rub(service_slug: str, percent: int) -> int:
    slug = (service_slug or "other").strip() or "other"
    base = config.SERVICE_PRICE_RUB.get(slug)
    if base is None:
        base = config.SERVICE_PRICE_RUB.get("other", 2000)
    p = max(10, min(50, int(percent)))
    return max(1, round(base * p / 100))
