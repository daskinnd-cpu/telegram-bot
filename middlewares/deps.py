# -*- coding: utf-8 -*-
"""Проброс зависимостей (БД, планировщик) в хендлеры."""
from __future__ import annotations

from typing import Any, Awaitable, Callable, Dict

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from database.db import Database


class DependencyMiddleware(BaseMiddleware):
    def __init__(self, db: Database, scheduler: AsyncIOScheduler) -> None:
        self.db = db
        self.scheduler = scheduler

    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any],
    ) -> Any:
        data["db"] = self.db
        data["scheduler"] = self.scheduler
        return await handler(event, data)
