"""Контроль доступа к ИИ: бесплатный лимит / премиум."""
from aiogram.utils.keyboard import InlineKeyboardBuilder

from bot import db
from bot.config import config


async def ai_quota(user: dict) -> tuple[bool, int]:
    """Возвращает (можно ли использовать ИИ, сколько осталось сегодня)."""
    limit = config.premium_ai_per_day if db.is_premium(user) else config.free_ai_per_day
    left = limit - await db.ai_used(user["id"])
    return left > 0, max(left, 0)


def limit_text(user: dict) -> str:
    if db.is_premium(user):
        return "⏳ Дневной лимит ИИ-запросов исчерпан. Он обновится завтра."
    return (
        f"🔒 Бесплатный лимит — {config.free_ai_per_day} ИИ-запроса в день — исчерпан.\n\n"
        "💎 С <b>Премиумом</b> ИИ без ограничений: распознавание еды по фото и тексту, "
        "персональный тренер, планы питания и тренировок.\n\n"
        "Записывать КБЖУ вручную можно бесплатно: <code>ккал белки жиры углеводы</code>, "
        "например <code>450 30 15 40</code>."
    )


def premium_kb():
    kb = InlineKeyboardBuilder()
    kb.button(text="💎 Оформить Премиум", callback_data="premium")
    return kb.as_markup()
