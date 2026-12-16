from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject

from bot import db


class UserMiddleware(BaseMiddleware):
    """Создаёт пользователя в БД и передаёт его в хендлеры как `user`."""

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        tg_user = data.get("event_from_user")
        if tg_user:
            data["user"] = await db.ensure_user(tg_user.id, tg_user.username, tg_user.first_name)
        return await handler(event, data)
