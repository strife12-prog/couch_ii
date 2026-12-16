from aiogram.types import KeyboardButton, Message, ReactionTypeEmoji, ReplyKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from bot.nutrition import ACTIVITY_LEVELS, GOALS

BTN_WORKOUT = "🏋️ Блокнот"
BTN_COACH = "🤖 ИИ-тренер"
BTN_FOOD = "🍽 Еда"
BTN_TODAY = "📊 Сегодня"
BTN_WEEK = "📈 Неделя"
BTN_WEIGHT = "⚖️ Вес"
BTN_PROFILE = "👤 Профиль"
BTN_PREMIUM = "💎 Премиум"

MENU_BUTTONS = {
    BTN_WORKOUT, BTN_COACH, BTN_FOOD, BTN_TODAY, BTN_WEEK, BTN_WEIGHT, BTN_PROFILE, BTN_PREMIUM,
    "🍽 Записать еду", "🏋️ Тренировка",
}


async def react(message: Message, emoji: str) -> None:
    """Ставит эмодзи-реакцию на сообщение (тихо игнорирует ошибки в тестах/старых клиентах)."""
    try:
        await message.react([ReactionTypeEmoji(emoji=emoji)])
    except Exception:  # noqa: BLE001
        pass


def main_menu() -> ReplyKeyboardMarkup:
    rows = [
        [BTN_WORKOUT, BTN_COACH],
        [BTN_TODAY, BTN_FOOD],
        [BTN_WEEK, BTN_WEIGHT],
        [BTN_PROFILE, BTN_PREMIUM],
    ]
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=t) for t in row] for row in rows],
        resize_keyboard=True,
        input_field_placeholder="Напиши или надиктуй голосом 🎙 тренировку, еду, вес...",
    )


def gender_kb():
    kb = InlineKeyboardBuilder()
    kb.button(text="👨 Мужской", callback_data="gender:m")
    kb.button(text="👩 Женский", callback_data="gender:f")
    return kb.as_markup()


def activity_kb():
    kb = InlineKeyboardBuilder()
    for value, title in ACTIVITY_LEVELS.items():
        kb.button(text=title, callback_data=f"activity:{value}")
    kb.adjust(1)
    return kb.as_markup()


def goal_kb():
    kb = InlineKeyboardBuilder()
    for value, title in GOALS.items():
        kb.button(text=title, callback_data=f"goal:{value}")
    kb.adjust(1)
    return kb.as_markup()


def confirm_kb(prefix: str):
    kb = InlineKeyboardBuilder()
    kb.button(text="✅ Записать", callback_data=f"{prefix}:save")
    if prefix == "food":
        kb.button(text="½ порции", callback_data="food:half")
        kb.button(text="×1.5", callback_data="food:more")
    kb.button(text="❌ Отмена", callback_data=f"{prefix}:cancel")
    kb.adjust(1, 2, 1) if prefix == "food" else kb.adjust(2)
    return kb.as_markup()


def notebook_kb():
    kb = InlineKeyboardBuilder()
    kb.button(text="➕ По кнопкам (бесплатно)", callback_data="wk:builder")
    kb.button(text="✨ Текстом / 🎙 Голосом", callback_data="wk:add")
    kb.button(text="🔁 Повторить прошлую", callback_data="wk:repeat")
    kb.button(text="⏱ Таймер отдыха", callback_data="wk:timer")
    kb.button(text="🏆 Рекорды (PR)", callback_data="wk:prs")
    kb.button(text="📋 История", callback_data="wk:history")
    kb.button(text="📚 Готовые программы", callback_data="wk:free_plans")
    kb.button(text="📋 Моя программа", callback_data="coach:myplan")
    kb.button(text="📐 Калькулятор 1ПМ", callback_data="wk:1rm")
    kb.button(text="💎 ИИ-прогрессия", callback_data="ask:progress")
    kb.adjust(2, 2, 2, 2, 2)
    return kb.as_markup()


def timer_kb():
    kb = InlineKeyboardBuilder()
    for sec, lbl in [(60, "⏱ 60с"), (90, "⏱ 90с"), (120, "⏱ 2 мин"), (180, "⏱ 3 мин")]:
        kb.button(text=lbl, callback_data=f"timer:{sec}")
    kb.adjust(4)
    return kb.as_markup()


def coach_kb():
    kb = InlineKeyboardBuilder()
    kb.button(text="📋 Моя программа", callback_data="coach:myplan")
    kb.button(text="🗓 Составить план", callback_data="ask:plan")
    kb.button(text="💎 Прогрессия весов", callback_data="ask:progress")
    kb.button(text="💎 Меню под КБЖУ", callback_data="ask:menu")
    kb.button(text="🔍 Разбор дня", callback_data="ask:review")
    kb.button(text="🧠 Память обо мне", callback_data="coach:memory")
    kb.button(text="🧹 Новый диалог", callback_data="coach:clear")
    kb.adjust(2, 2, 2, 1)
    return kb.as_markup()
