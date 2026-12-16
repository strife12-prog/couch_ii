from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from bot import catalog, db
from bot.config import config
from bot.keyboards import BTN_PROFILE, activity_kb, gender_kb, goal_kb, main_menu
from bot.nutrition import ACTIVITY_LEVELS, GOALS, calc_targets, step_bar
from bot.states import Onboarding

router = Router(name="start")

HELP_TEXT = (
    "💪 <b>FitCoach AI — твой фитнес-блокнот и ИИ-тренер</b>\n\n"
    "<blockquote>"
    "Просто пиши текстом или 🎙 <b>надиктовывай голосом</b> — ИИ <b>сам всё запишет</b> и запомнит твой контекст:\n"
    "• 🏋️ <i>«Жим лёжа 4×8 80кг, подтягивания 4×10»</i> → блокнот + проверка PR\n"
    "• 🍽 <i>«Гречка 150г, курица 150г»</i> или 📷 <b>фото</b> → КБЖУ за день\n"
    "• 💧 <i>«Выпил 500 мл воды»</i> / ⚖️ <i>«Утром вес 82.4»</i> → дневник\n"
    "• 🧠 <i>«Болит правое плечо, тренируюсь дома с гантелями»</i> → личная память тренера"
    "</blockquote>\n\n"
    "<b>Главные разделы:</b>\n"
    "🏋️ <b>Блокнот</b> — подходы, тоннаж, рекорды (PR) и график прогресса\n"
    "📊 <b>Сегодня</b> — карточка КБЖУ, вода +250/+500 мл и листание дней\n"
    "📈 <b>Неделя</b> и ⚖️ <b>Вес</b> — наглядные графики\n"
    "🤖 <b>ИИ-тренер</b> — персональный чат, планы, прогрессия весов и твоя память\n"
    "✍️ Вручную без ИИ: <code>450 30 15 40 обед</code>"
)


def _num(text: str | None) -> float | None:
    try:
        return float((text or "").replace(",", ".").strip())
    except ValueError:
        return None


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext, user: dict):
    await state.clear()
    if user.get("cal_target"):
        await message.answer(
            f"С возвращением, <b>{message.from_user.first_name}</b>! 💪\n\n{HELP_TEXT}",
            reply_markup=main_menu(),
        )
        return
    await message.answer(
        f"Привет, <b>{message.from_user.first_name}</b>! 👋\n\n"
        "Я — <b>FitCoach AI</b>: твой персональный ИИ-тренер, силовой блокнот и трекер питания.\n"
        "Я запоминаю твои веса, рекорды, особенности и сам записываю результаты из переписки.\n\n"
        f"{step_bar(1)}\n"
        "Для начала рассчитаем норму калорий и БЖУ. <b>Укажи пол:</b>",
        reply_markup=gender_kb(),
    )
    await state.set_state(Onboarding.gender)


@router.message(Command("help"))
async def cmd_help(message: Message):
    await message.answer(HELP_TEXT, reply_markup=main_menu())


@router.callback_query(Onboarding.gender, F.data.startswith("gender:"))
async def on_gender(call: CallbackQuery, state: FSMContext):
    await state.update_data(gender=call.data.split(":")[1])
    await call.message.edit_text(f"{step_bar(2)}\n\nСколько тебе лет? <i>(например: 28)</i>")
    await state.set_state(Onboarding.age)
    await call.answer()


@router.message(Onboarding.age)
async def on_age(message: Message, state: FSMContext):
    age = _num(message.text)
    if not age or not 12 <= age <= 100:
        return await message.answer("Введи возраст числом, например <code>28</code>")
    await state.update_data(age=int(age))
    await message.answer(f"{step_bar(3)}\n\nТвой рост в см? <i>(например: 180)</i>")
    await state.set_state(Onboarding.height)


@router.message(Onboarding.height)
async def on_height(message: Message, state: FSMContext):
    h = _num(message.text)
    if not h or not 120 <= h <= 230:
        return await message.answer("Введи рост в сантиметрах, например <code>178</code>")
    await state.update_data(height=h)
    await message.answer(f"{step_bar(4)}\n\nТекущий вес в кг? <i>(например: 82.5)</i>")
    await state.set_state(Onboarding.weight)


@router.message(Onboarding.weight)
async def on_weight(message: Message, state: FSMContext):
    w = _num(message.text)
    if not w or not 30 <= w <= 300:
        return await message.answer("Введи вес в килограммах, например <code>82.5</code>")
    await state.update_data(weight=w)
    await message.answer(f"{step_bar(5)}\n\nВыбери уровень активности:", reply_markup=activity_kb())
    await state.set_state(Onboarding.activity)


@router.callback_query(Onboarding.activity, F.data.startswith("activity:"))
async def on_activity(call: CallbackQuery, state: FSMContext):
    await state.update_data(activity=float(call.data.split(":")[1]))
    await call.message.edit_text(f"{step_bar(6)}\n\nКакая у тебя главная цель?", reply_markup=goal_kb())
    await state.set_state(Onboarding.goal)
    await call.answer()


@router.callback_query(Onboarding.goal, F.data.startswith("goal:"))
async def on_goal(call: CallbackQuery, state: FSMContext, user: dict):
    data = await state.get_data()
    goal = call.data.split(":")[1]
    targets = calc_targets(data["gender"], data["age"], data["height"], data["weight"], data["activity"], goal)
    await db.update_user(
        user["id"],
        gender=data["gender"], age=data["age"], height=data["height"],
        weight=data["weight"], activity=data["activity"], goal=goal, **targets,
    )
    await db.add_weight(user["id"], data["weight"])
    await state.clear()

    w_goal = db.water_target({"weight": data["weight"]})
    text = (
        "✅ <b>Профиль готов! Твоя дневная норма:</b>\n\n"
        "<blockquote>"
        f"🔥 Калории: <b>{targets['cal_target']} ккал</b>\n"
        f"🥩 Белки: <b>{targets['protein_target']} г</b>\n"
        f"🧈 Жиры: <b>{targets['fat_target']} г</b>\n"
        f"🍞 Углеводы: <b>{targets['carbs_target']} г</b>\n"
        f"💧 Вода: <b>{w_goal} мл</b>"
        "</blockquote>\n"
    )
    if config.trial_days and not user.get("trial_used") and not db.is_premium(user):
        await db.extend_premium(user["id"], config.trial_days)
        await db.update_user(user["id"], trial_used=1)
        text += f"\n🎁 Дарю <b>{config.trial_days} дня Премиума</b> — попробуй ИИ-тренера и автозапись без ограничений!\n"

    await call.message.edit_text(text)
    await call.message.answer(HELP_TEXT, reply_markup=main_menu())
    await call.answer()


@router.message(F.text == BTN_PROFILE)
@router.message(Command("profile"))
async def cmd_profile(message: Message, state: FSMContext, user: dict):
    await state.clear()
    if not user.get("cal_target"):
        return await cmd_start(message, state, user)
    until = db.premium_until(user)
    premium = (
        f"💎 Премиум до <b>{until.astimezone(config.tz):%d.%m.%Y}</b>"
        if db.is_premium(user)
        else "🆓 Бесплатный тариф"
    )
    mems = await db.get_user_memories(user["id"])
    w_goal = db.water_target(user)
    life = await db.lifetime_stats(user["id"])
    rank_title, rank_hint = catalog.athlete_rank(life["workouts"], life["tonnage"])
    ton_str = f"{life['tonnage'] / 1000:.1f} т" if life["tonnage"] >= 1000 else f"{life['tonnage']:.0f} кг"
    text = (
        "👤 <b>Твой профиль</b>\n\n"
        "<blockquote>"
        f"Пол: {'мужской' if user['gender'] == 'm' else 'женский'} · Возраст: {user['age']}\n"
        f"Рост: {user['height']:.0f} см · Вес: <b>{user['weight']:.1f} кг</b>\n"
        f"Активность: {ACTIVITY_LEVELS.get(str(user['activity']), user['activity'])}\n"
        f"Цель: {GOALS.get(user['goal'], user['goal'])}"
        "</blockquote>\n\n"
        "<blockquote>"
        f"🏅 Ранг: <b>{rank_title}</b> <i>({rank_hint})</i>\n"
        f"🔥 Серия дней подряд: <b>{life['streak']}</b> · Тренировок: <b>{life['workouts']}</b> · Тоннаж: <b>{ton_str}</b>"
        "</blockquote>\n\n"
        f"🎯 <b>Норма:</b> {user['cal_target']} ккал · Б {user['protein_target']} · "
        f"Ж {user['fat_target']} · У {user['carbs_target']} · 💧 {w_goal} мл\n"
        f"🧠 Фактов в памяти ИИ: <b>{len(mems)}</b>\n"
        f"{premium}"
    )
    kb = InlineKeyboardBuilder()
    kb.button(text="🧠 Память ИИ обо мне", callback_data="coach:memory")
    kb.button(text="🔄 Пройти анкету заново", callback_data="profile:reset")
    kb.button(
        text=f"🔔 Напоминания: {'вкл' if user.get('reminders') else 'выкл'}",
        callback_data="profile:reminders",
    )
    kb.adjust(1)
    await message.answer(text, reply_markup=kb.as_markup())


@router.callback_query(F.data == "profile:reset")
async def profile_reset(call: CallbackQuery, state: FSMContext):
    await call.message.answer(f"{step_bar(1)}\n\n<b>Укажи пол:</b>", reply_markup=gender_kb())
    await state.set_state(Onboarding.gender)
    await call.answer()


@router.callback_query(F.data == "profile:reminders")
async def profile_reminders(call: CallbackQuery, user: dict):
    new = 0 if user.get("reminders") else 1
    await db.update_user(user["id"], reminders=new)
    await call.answer("Напоминания включены 🔔" if new else "Напоминания выключены 🔕")
    await call.message.delete()
