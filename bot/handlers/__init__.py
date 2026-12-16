from aiogram import Router

from bot.handlers import coach, fallback, food, payments, start, stats, workouts


def setup_routers() -> Router:
    root = Router()
    # Порядок важен: fallback — последним
    root.include_routers(
        payments.router,
        start.router,
        stats.router,
        workouts.router,
        coach.router,
        food.router,
        fallback.router,
    )
    return root
