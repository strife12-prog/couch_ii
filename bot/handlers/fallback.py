from aiogram import Bot, F, Router
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from bot import catalog
from bot.handlers.coach import run_coach_agent, transcribe_message_voice
from bot.handlers.food import MANUAL_RE, food_text

router = Router(name="fallback")


@router.message(StateFilter(None), F.text, ~F.text.startswith("/"))
async def free_text(message: Message, state: FSMContext, user: dict, bot: Bot):
    if not user.get("cal_target"):
        await message.answer("Сначала давай заполним профиль 👉 /start")
        return
    if MANUAL_RE.match(message.text) or catalog.match_local_food(message.text):
        await food_text(message, state, user, bot)
        return
    # Свободный текст сразу идёт персональному ИИ-тренеру с автозаписью и личной памятью
    await run_coach_agent(message, state, user, bot, message.text)


@router.message(StateFilter(None), F.voice | F.audio)
async def free_voice(message: Message, state: FSMContext, user: dict, bot: Bot):
    if not user.get("cal_target"):
        await message.answer("Сначала давай заполним профиль 👉 /start")
        return
    text = await transcribe_message_voice(message, user, bot)
    if text:
        await run_coach_agent(message, state, user, bot, text)


@router.message()
async def unknown(message: Message):
    await message.answer("Не понял 🤔 Напиши текстом, запиши голосовое 🎙, пришли фото еды или воспользуйся /help")
