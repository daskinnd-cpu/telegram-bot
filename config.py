# -*- coding: utf-8 -*-
"""
Настройки бота. Скопируйте .env.example в .env и заполните значения.
Никогда не публикуйте BOT_TOKEN и не коммитьте файл .env.
"""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent / ".env")


def _normalize_channel_ref(raw: str) -> str:
    """@username или -100... Поддержка ссылок https://t.me/name."""
    s = (raw or "").strip()
    if not s:
        return s
    for prefix in ("https://t.me/", "http://t.me/", "t.me/"):
        if s.lower().startswith(prefix):
            tail = s[len(prefix) :].strip().strip("/")
            tail = tail.split("/")[0].split("?")[0]
            if tail and not tail.startswith("+"):
                return "@" + tail.lstrip("@")
            return s
    return s


# Токен от @BotFather (только через .env)
BOT_TOKEN: str = os.getenv("BOT_TOKEN", "")

# ID администратора (узнать: @userinfobot)
ADMIN_ID: int = int(os.getenv("ADMIN_ID", "0"))

# Канал для проверки подписки
CHANNEL_ID: str = _normalize_channel_ref(os.getenv("CHANNEL_ID", "@your_channel"))
CHANNEL_LINK: str = os.getenv("CHANNEL_LINK", "https://t.me/your_channel")

# Канал для публикации новых записей (бот — администратор канала)
SCHEDULE_CHANNEL_ID: str = _normalize_channel_ref(
    os.getenv("SCHEDULE_CHANNEL_ID", "@your_schedule_channel")
)

DB_PATH: Path = Path(__file__).resolve().parent / "data" / "bot.db"

TIMEZONE: str = os.getenv("TIMEZONE", "Europe/Moscow")
CALENDAR_DAYS_AHEAD: int = int(os.getenv("CALENDAR_DAYS_AHEAD", "31"))

# Только для локальной отладки (не в продакшене)
SKIP_SUBSCRIPTION_CHECK: bool = os.getenv("SKIP_SUBSCRIPTION_CHECK", "0").strip().lower() in (
    "1",
    "true",
    "yes",
)

PORTFOLIO_URL: str = os.getenv("PORTFOLIO_URL", "https://t.me/viksnailsspb")

# polling (по умолчанию) | webhook — для Cloudflare Tunnel / VPS с HTTPS
BOT_MODE: str = os.getenv("BOT_MODE", "polling").strip().lower()
WEBHOOK_URL: str = os.getenv("WEBHOOK_URL", "").rstrip("/")
WEBHOOK_PATH: str = os.getenv("WEBHOOK_PATH", "/webhook")
WEB_SERVER_HOST: str = os.getenv("WEB_SERVER_HOST", "0.0.0.0")
WEB_SERVER_PORT: int = int(os.getenv("WEB_SERVER_PORT", "8080"))
WEBHOOK_SECRET: str = os.getenv("WEBHOOK_SECRET", "").strip()

# Базовая цена услуги (₽) для расчёта предоплаты по проценту из админки
SERVICE_PRICE_RUB: dict[str, int] = {
    "classic": 1800,
    "gel": 2800,
    "apparatus": 2000,
    "combo": 2200,
    "pedicure": 2500,
    "other": 2000,
}

# HTML прайса «Педикюр» (название + цена)
PRICES_HTML: str = """
• <b>Аппаратный педикюр</b> — <b>2 500 ₽</b>
• <b>Классический педикюр</b> — <b>2 500 ₽</b>
• <b>Комбинированный педикюр</b> — <b>2 500 ₽</b>
• <b>Коррекция вросшего ногтя</b> — <b>цена договорная</b>
• <b>Педикюр с покрытием гель-лаком</b> — <b>2 500 ₽</b>
• <b>Лечебный педикюр</b> — <b>3 000 ₽</b>
• <b>Массаж стоп</b> — <b>500 ₽</b>
• <b>SPA-уход для ног</b> — <b>400 ₽</b>
• <b>SMART-педикюр</b> — <b>2 500 ₽</b>
• <b>Обработка стоп</b> — <b>1 000 ₽</b>
""".strip()

BOOKING_SERVICES: list[tuple[str, str]] = [
    ("classic", "Классический маникюр"),
    ("gel", "Маникюр + гель-лак"),
    ("apparatus", "Аппаратный маникюр"),
    ("combo", "Комбинированный маникюр"),
    ("pedicure", "Педикюр"),
    ("other", "Другое / уточню у мастера"),
]


def service_title_by_slug(slug: str) -> str | None:
    for sid, title in BOOKING_SERVICES:
        if sid == slug:
            return title
    return None
