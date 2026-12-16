import html
from datetime import date, timedelta

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.types import BufferedInputFile, CallbackQuery, InputMediaPhoto, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from bot import db, visuals
from bot.keyboards import BTN_TODAY, BTN_WEEK, BTN_WEIGHT, MENU_BUTTONS, react
from bot.nutrition import bar, day_report, fmt_kbju, fmt_tonnage
from bot.states import WeightStates

router = Router(name="stats")

WEEKDAYS = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]


def _day_label(day_iso: str) -> str:
    today_d = date.fromisoformat(db.today())
    d = date.fromisoformat(day_iso)
    if d == today_d:
        return f"Сегодня, {d:%d.%m}"
    if d == today_d - timedelta(days=1):
        return f"Вчера, {d:%d.%m}"
    return f"{WEEKDAYS[d.weekday()]}, {d:%d.%m}"


async def build_day_view(user: dict, day: str):
    meals = await db.meals_for_day(user["id"], day)
    workouts = await db.workouts_for_day(user["id"], day)
    totals = await db.day_totals(user["id"], day)
    water_ml = await db.get_water(user["id"], day)
    water_goal = db.water_target(user)
    streak = await db.user_streak(user["id"])
    label = _day_label(day)

    png = visuals.render_today_card(
        user, totals, water_ml, water_goal, label, meals_count=len(meals), streak=streak
    )

    parts = []
    if meals:
        m_lines = [
            f"{i}. {html.escape(m['description'][:48])} — <b>{m['calories']:.0f} ккал</b> "
            f"<i>(Б{m['protein']:.0f}/Ж{m['fat']:.0f}/У{m['carbs']:.0f})</i>"
            for i, m in enumerate(meals, 1)
        ]
        parts.append("🍽 <b>Приёмы пищи:</b>\n<blockquote expandable>" + "\n".join(m_lines) + "</blockquote>")
    else:
        parts.append("🍽 <i>Приёмов пищи пока нет — напиши что съел или пришли фото 📷</i>")

    if workouts:
        w_lines = [
            f"• {html.escape(w['description'][:70])}"
            + (f" ({fmt_tonnage(w['tonnage'])})" if w.get("tonnage") else "")
            for w in workouts
        ]
        parts.append("🏋️ <b>Тренировки:</b>\n<blockquote>" + "\n".join(w_lines) + "</blockquote>")

    caption = "\n\n".join(parts)
    if len(caption) > 1000:
        caption = caption[:990] + "…</blockquote>"

    # Клавиатура: вода + добавление + навигация по дням + удаление приёмов
    today_iso = db.today()
    d_obj = date.fromisoformat(day)
    prev_iso = (d_obj - timedelta(days=1)).isoformat()
    next_iso = (d_obj + timedelta(days=1)).isoformat()

    kb = InlineKeyboardBuilder()
    kb.button(text="💧 +250 мл", callback_data=f"water:{day}:250")
    kb.button(text="💧 +500 мл", callback_data=f"water:{day}:500")
    kb.button(text="➕ Еда", callback_data="food:prompt")

    nav_count = 2
    kb.button(text="◀️ Пред.", callback_data=f"day:{prev_iso}")
    kb.button(text="📅 Сегодня" if day != today_iso else "🔄 Обновить", callback_data=f"day:{today_iso}")
    if day < today_iso:
        kb.button(text="След. ▶️", callback_data=f"day:{next_iso}")
        nav_count = 3

    del_count = min(len(meals), 6)
    for i, m in enumerate(meals[:6], 1):
        kb.button(text=f"🗑 {i}", callback_data=f"meal:del:{day}:{m['id']}")

    rows_layout = [3, nav_count]
    if del_count:
        rows_layout.append(del_count)
    kb.adjust(*rows_layout)

    fallback_text = day_report(totals, user, water_ml, water_goal) + "\n\n" + caption
    return png, caption, fallback_text, kb.as_markup()


async def send_day(target: Message, user: dict, day: str | None = None):
    day = day or db.today()
    png, caption, fallback_text, markup = await build_day_view(user, day)
    if png:
        await target.answer_photo(
            BufferedInputFile(png, filename=f"day_{day}.png"),
            caption=caption,
            reply_markup=markup,
        )
    else:
        await target.answer(fallback_text, reply_markup=markup)


async def edit_day_message(call: CallbackQuery, user: dict, day: str):
    png, caption, fallback_text, markup = await build_day_view(user, day)
    try:
        if png and call.message.photo:
            media = InputMediaPhoto(
                media=BufferedInputFile(png, filename=f"day_{day}.png"),
                caption=caption,
            )
            await call.message.edit_media(media=media, reply_markup=markup)
        else:
            await call.message.edit_text(fallback_text, reply_markup=markup)
    except TelegramBadRequest:
        pass


@router.message(F.text == BTN_TODAY)
@router.message(Command("today"))
async def cmd_today(message: Message, state: FSMContext, user: dict):
    await state.clear()
    await send_day(message, user, db.today())


@router.callback_query(F.data == "today:open")
async def today_open_cb(call: CallbackQuery, state: FSMContext, user: dict):
    await state.clear()
    await call.answer()
    await send_day(call.message, user, db.today())


@router.callback_query(F.data.startswith("day:"))
async def day_nav(call: CallbackQuery, user: dict):
    day = call.data.split(":", 1)[1]
    await edit_day_message(call, user, day)
    await call.answer()


@router.callback_query(F.data.startswith("water:"))
async def water_add_cb(call: CallbackQuery, user: dict):
    _, day, ml_s = call.data.split(":")
    ml = int(ml_s)
    total_ml = await db.add_water(user["id"], ml, day)
    await edit_day_message(call, user, day)
    await call.answer(f"💧 +{ml} мл (итого {total_ml} мл)")


@router.callback_query(F.data.startswith("meal:del:"))
async def meal_delete(call: CallbackQuery, user: dict):
    parts = call.data.split(":")
    if len(parts) == 4:
        day, meal_id = parts[2], int(parts[3])
    else:
        day, meal_id = db.today(), int(parts[2])
    await db.delete_meal(user["id"], meal_id)
    await edit_day_message(call, user, day)
    await call.answer("Удалено 🗑")


@router.message(F.text == BTN_WEEK)
@router.message(Command("week"))
async def cmd_week(message: Message, state: FSMContext, user: dict):
    await state.clear()
    rows = {r["day"]: r for r in await db.totals_by_day(user["id"], 7)}
    target = user.get("cal_target") or 0
    start = date.fromisoformat(db.today()) - timedelta(days=6)
    workouts = [w for w in await db.recent_workouts(user["id"], 50) if w["day"] >= start.isoformat()]
    wk_days = {w["day"] for w in workouts}

    days_data = []
    logged = []
    text_lines = ["📈 <b>Последние 7 дней</b>\n"]
    for i in range(7):
        d = start + timedelta(days=i)
        d_iso = d.isoformat()
        r = rows.get(d_iso)
        kcal = r["calories"] if r else 0
        days_data.append({"day": d_iso, "calories": kcal, "has_workout": d_iso in wk_days})
        label = f"{WEEKDAYS[d.weekday()]} {d:%d.%m}"
        wk_mark = " 🏋️" if d_iso in wk_days else ""
        if r:
            logged.append(r)
            text_lines.append(f"<code>{label}</code> {kcal:>5.0f} {bar(kcal, target, 7) if target else ''}{wk_mark}")
        else:
            text_lines.append(f"<code>{label}</code>     — {wk_mark}")

    burned = sum(w["calories_burned"] for w in workouts)
    tonnage = sum(w.get("tonnage", 0) for w in workouts)

    caption_parts = ["📈 <b>Итоги недели</b>"]
    if logged:
        n = len(logged)
        avg = {k: sum(r[k] for r in logged) / n for k in ("calories", "protein", "fat", "carbs")}
        diff_txt = ""
        if target:
            diff = avg["calories"] - target
            diff_txt = f" ({'+' if diff >= 0 else ''}{diff:.0f} к норме)"
        caption_parts.append(
            "<blockquote>"
            f"<b>Среднее ({n} дн.):</b> {fmt_kbju(avg['calories'], avg['protein'], avg['fat'], avg['carbs'])}{diff_txt}\n"
            f"🏋️ Тренировок: <b>{len(workouts)}</b> · Тоннаж: <b>{fmt_tonnage(tonnage)}</b> · Сожжено: <b>~{burned:.0f} ккал</b>"
            "</blockquote>"
        )
    else:
        caption_parts.append("<blockquote>За последние 7 дней записей пока мало — веди дневник, и график заполнится!</blockquote>")

    weights = await db.weight_history(user["id"], 30)
    if len(weights) >= 2:
        delta = weights[-1]["weight"] - weights[0]["weight"]
        caption_parts.append(f"⚖️ Вес: <b>{weights[-1]['weight']:.1f} кг</b> ({'+' if delta >= 0 else ''}{delta:.1f} кг)")

    kb = InlineKeyboardBuilder()
    kb.button(text="💎 ИИ-анализ недели", callback_data="ask:week")
    kb.button(text="📓 Блокнот", callback_data="wk:open")
    kb.adjust(2)

    png = visuals.render_week_card(user, days_data, len(workouts), burned, tonnage)
    if png:
        await message.answer_photo(
            BufferedInputFile(png, filename="week.png"),
            caption="\n\n".join(caption_parts),
            reply_markup=kb.as_markup(),
        )
    else:
        await message.answer("\n".join(text_lines) + "\n\n" + "\n".join(caption_parts), reply_markup=kb.as_markup())


async def _save_weight(message: Message, user: dict, raw: str) -> bool:
    try:
        w = float(raw.replace(",", ".").replace("кг", "").strip())
    except ValueError:
        return False
    if not 30 <= w <= 300:
        return False
    prev = user.get("weight")
    await db.add_weight(user["id"], w)
    await react(message, "👍")
    text = f"✅ Вес <b>{w:.1f} кг</b> записан"
    if prev:
        d = w - prev
        if abs(d) >= 0.05:
            text += f" ({'+' if d > 0 else ''}{d:.1f} кг)"
    await message.answer(text)
    return True


@router.message(F.text == BTN_WEIGHT)
@router.message(Command("weight"))
async def cmd_weight(message: Message, state: FSMContext, user: dict, command: CommandObject | None = None):
    await state.clear()
    if command and command.args and await _save_weight(message, user, command.args):
        return
    hist = await db.weight_history(user["id"], 14)
    caption = "⚖️ <b>Динамика веса</b>\n\n"
    if hist:
        rows = "\n".join(f"• {h['day'][8:10]}.{h['day'][5:7]} — <b>{h['weight']:.1f} кг</b>" for h in hist[-8:])
        caption += f"<blockquote expandable>{rows}</blockquote>\n\n"
    caption += "Введи текущий вес, например <code>81.4</code>"
    await state.set_state(WeightStates.waiting)

    png = visuals.render_weight_card(user, hist) if hist else None
    if png:
        await message.answer_photo(BufferedInputFile(png, filename="weight.png"), caption=caption)
    else:
        await message.answer(caption)


@router.message(WeightStates.waiting, F.text, ~F.text.in_(MENU_BUTTONS))
async def weight_input(message: Message, state: FSMContext, user: dict):
    if await _save_weight(message, user, message.text):
        await state.clear()
    else:
        await message.answer("Введи вес числом, например <code>81.4</code>")
