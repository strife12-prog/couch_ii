import asyncio
import logging
from datetime import datetime, timedelta

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand, MenuButtonDefault

from bot import db
from bot.config import config
from bot.handlers import setup_routers
from bot.middlewares import UserMiddleware

REMINDER_HOUR = 20  # во сколько напоминать, если за день ничего не записано


async def reminder_loop(bot: Bot) -> None:
    while True:
        now = datetime.now(config.tz)
        target = now.replace(hour=REMINDER_HOUR, minute=0, second=0, microsecond=0)
        if target <= now:
            target += timedelta(days=1)
        await asyncio.sleep((target - now).total_seconds())
        for uid in await db.users_without_meals_today():
            try:
                await bot.send_message(
                    uid,
                    "👋 Сегодня ты ещё ничего не записал. Напиши, как прошла тренировка или что ел, "
                    "или пришли фото 📷 — я всё сам внесу в дневник!",
                )
            except Exception:  # noqa: BLE001 — пользователь мог заблокировать бота
                pass
            await asyncio.sleep(0.05)


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if not config.bot_token or config.bot_token.startswith("123456:"):
        raise SystemExit("Укажи настоящий BOT_TOKEN в файле .env (получить у @BotFather)")

    await db.init()
    if config.proxy:
        logging.getLogger(__name__).info("Using proxy: %s", config.proxy)
    session = AiohttpSession(proxy=config.proxy) if config.proxy else None
    bot = Bot(config.bot_token, session=session, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher(storage=MemoryStorage())
    dp.message.outer_middleware(UserMiddleware())
    dp.callback_query.outer_middleware(UserMiddleware())
    dp.pre_checkout_query.outer_middleware(UserMiddleware())
    dp.include_router(setup_routers())

    await bot.set_chat_menu_button(menu_button=MenuButtonDefault())
    await bot.set_my_commands([
        BotCommand(command="start", description="Начать / главное меню"),
        BotCommand(command="notebook", description="Блокнот тренировок и рекорды PR"),
        BotCommand(command="plan", description="Моя программа тренировок"),
        BotCommand(command="coach", description="Персональный ИИ-тренер"),
        BotCommand(command="today", description="Карточка дня (КБЖУ и вода)"),
        BotCommand(command="week", description="График за неделю"),
        BotCommand(command="weight", description="График и запись веса"),
        BotCommand(command="memory", description="Что ИИ помнит обо мне"),
        BotCommand(command="profile", description="Профиль и норма КБЖУ"),
        BotCommand(command="premium", description="Премиум-подписка"),
        BotCommand(command="help", description="Помощь"),
    ])

    reminder = asyncio.create_task(reminder_loop(bot))
    try:
        await dp.start_polling(bot)
    finally:
        reminder.cancel()
        await db.close()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
