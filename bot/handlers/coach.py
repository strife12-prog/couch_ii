import html

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from bot import ai, db
from bot.access import ai_quota, limit_text, premium_kb
from bot.keyboards import BTN_COACH, MENU_BUTTONS, coach_kb, react
from bot.nutrition import GOALS, calc_targets, fmt_kbju, fmt_tonnage
from bot.states import CoachStates

router = Router(name="coach")

QUICK_QUESTIONS = {
    "plan": "Составь мне персональную программу тренировок на неделю под мою цель, рекорды и особенности из памяти "
            "(и сохрани её как мою активную программу). Укажи упражнения, подходы, повторения и ориентировочные веса.",
    "progress": "Проанализируй мои личные рекорды (PR) и последние тренировки в блокноте. "
                "Распиши конкретную прогрессию нагрузок: какие веса и повторения брать на следующих 2 тренировках.",
    "menu": "Составь меню на один день (завтрак, обед, ужин, перекус), которое укладывается в мою норму КБЖУ "
            "с учётом моих пищевых предпочтений из памяти. Укажи граммовки и КБЖУ каждого приёма.",
    "review": "Разбери мой сегодняшний рацион, воду и тренировки: что хорошо, что улучшить, чем добрать норму до конца дня?",
}

MEM_ICONS = {
    "injury": "🩹",
    "equipment": "🏋️",
    "preference": "🍽",
    "schedule": "📅",
    "goal": "🎯",
    "note": "📝",
}


def _profile(user: dict) -> str:
    if not user.get("cal_target"):
        return "не заполнен"
    return (
        f"{'мужчина' if user['gender'] == 'm' else 'женщина'}, {user['age']} лет, рост {user['height']:.0f} см, "
        f"вес {user['weight']:.1f} кг, активность {user['activity']}, цель: {GOALS.get(user['goal'], user['goal'])}. "
        f"Норма: {user['cal_target']} ккал, Б {user['protein_target']} г, Ж {user['fat_target']} г, "
        f"У {user['carbs_target']} г, вода {db.water_target(user)} мл, "
        f"напоминания: {'вкл' if user.get('reminders') else 'выкл'}"
    )


async def _full_context(user: dict) -> tuple[str, str, str, str, str]:
    uid = user["id"]
    day = db.today()
    meals = await db.meals_for_day(uid, day)
    today = "; ".join(
        f"[#{m['id']}] {m['description']} ({fmt_kbju(m['calories'], m['protein'], m['fat'], m['carbs'])})"
        for m in meals
    ) or "ничего"
    t = await db.day_totals(uid, day)
    water = await db.get_water(uid, day)
    today += f". Итого: {fmt_kbju(t['calories'], t['protein'], t['fat'], t['carbs'])}, вода: {water} мл"

    wk = await db.recent_workouts(uid, 6)
    wk_parts = []
    for w in wk:
        if w.get("sets"):
            ex = ", ".join(
                f"{s['exercise']} {s['sets']}×{s['reps']}" + (f" {s['weight_kg']:g}кг" if s["weight_kg"] else "")
                for s in w["sets"]
            )
            wk_parts.append(f"[#{w['id']}] {w['day']}: {ex}")
        else:
            wk_parts.append(f"[#{w['id']}] {w['day']}: {w['description']}")
    workouts = "; ".join(wk_parts) or "нет данных"

    prs_rows = await db.exercise_prs(uid, 12)
    prs = "; ".join(
        f"{p['exercise']}: {p['best_weight']:g}кг×{p['best_reps']}" if p["best_weight"] > 0
        else f"{p['exercise']}: {p['best_reps']} повт."
        for p in prs_rows
    ) or "пока нет рекордов"

    mems_rows = await db.get_user_memories(uid, 25)
    memories = "; ".join(f"[#{m['id']}] [{m['category']}] {m['fact']}" for m in mems_rows) or "пока нет заметок"

    workout_plan = await db.get_workout_plan(uid)
    return memories, today, workouts, prs, workout_plan


async def _week_question(user: dict) -> str:
    rows = await db.totals_by_day(user["id"], 7)
    days = "\n".join(f"{r['day']}: {fmt_kbju(r['calories'], r['protein'], r['fat'], r['carbs'])}" for r in rows)
    weights = await db.weight_history(user["id"], 14)
    w = ", ".join(f"{x['day']}: {x['weight']}" for x in weights)
    return (
        "Проанализируй мою неделю питания, силовых тренировок и веса. Оцени соблюдение нормы, прогресс к цели, "
        "дай 3 конкретные рекомендации на следующую неделю.\n\n"
        f"Питание по дням:\n{days or 'нет записей'}\n\nВес: {w or 'нет данных'}"
    )


async def send_long(message: Message, text: str, reply_markup=None) -> None:
    chunks, buf = [], ""
    for para in text.split("\n"):
        if len(buf) + len(para) + 1 > 3800:
            chunks.append(buf)
            buf = ""
        buf += para + "\n"
    if buf.strip():
        chunks.append(buf)
    for idx, chunk in enumerate(chunks):
        rm = reply_markup if idx == len(chunks) - 1 else None
        try:
            await message.answer(chunk, reply_markup=rm)
        except TelegramBadRequest:
            await message.answer(chunk, parse_mode=None, reply_markup=rm)


async def _apply_actions(user: dict, actions: dict) -> dict:
    """Применяет все автодействия ИИ (добавление, правка, удаление, программа, профиль, память)."""
    uid = user["id"]
    notes: list[str] = []
    flags = {"food": False, "wk": False, "plan": False, "profile": False}

    # 1. Добавление еды
    for m in (actions.get("meals") or []):
        if not isinstance(m, dict) or not m.get("description"):
            continue
        try:
            cal = float(m.get("calories") or 0)
            p = float(m.get("protein") or 0)
            f = float(m.get("fat") or 0)
            c = float(m.get("carbs") or 0)
        except (TypeError, ValueError):
            continue
        if cal <= 0 and p <= 0 and f <= 0 and c <= 0:
            continue
        desc = str(m["description"])[:200]
        await db.add_meal(uid, desc, cal, p, f, c)
        notes.append(f"🍽 Записал: {html.escape(desc)} — <b>{cal:.0f} ккал</b> (Б{p:.0f}/Ж{f:.0f}/У{c:.0f})")
        flags["food"] = True

    # 2. Редактирование еды
    for m in (actions.get("update_meals") or []):
        if not isinstance(m, dict) or not m.get("id"):
            continue
        try:
            mid = int(m["id"])
            cal = float(m.get("calories") or 0)
            p = float(m.get("protein") or 0)
            f = float(m.get("fat") or 0)
            c = float(m.get("carbs") or 0)
        except (TypeError, ValueError):
            continue
        desc = str(m.get("description") or "Приём пищи")[:200]
        if await db.update_meal(uid, mid, desc, cal, p, f, c):
            notes.append(f"✏️ Обновил еду: {html.escape(desc)} — <b>{cal:.0f} ккал</b> (Б{p:.0f}/Ж{f:.0f}/У{c:.0f})")
            flags["food"] = True

    # 3. Удаление еды
    for mid in (actions.get("delete_meal_ids") or []):
        try:
            if await db.delete_meal(uid, int(mid)):
                notes.append(f"🗑 Удалил приём пищи #{int(mid)}")
                flags["food"] = True
        except (TypeError, ValueError):
            pass

    # 4. Добавление тренировки + подходы + PR
    wk = actions.get("workout")
    if isinstance(wk, dict) and wk.get("description"):
        desc = str(wk["description"])[:500]
        try:
            dur = int(float(wk.get("duration_min") or 0))
            burned = float(wk.get("calories_burned") or 0)
        except (TypeError, ValueError):
            dur, burned = 0, 0.0
        exercises = wk.get("exercises") if isinstance(wk.get("exercises"), list) else []
        wid = await db.add_workout(uid, desc, dur, burned)
        new_prs = await db.add_workout_sets(uid, wid, exercises)
        ton = sum(
            max(1, int(float(e.get("sets") or 1)))
            * max(0, int(float(e.get("reps") or 0)))
            * max(0.0, float(e.get("weight_kg") or 0))
            for e in exercises
            if isinstance(e, dict)
        )
        extra = []
        if ton > 0:
            extra.append(f"тоннаж {fmt_tonnage(ton)}")
        if burned > 0:
            extra.append(f"~{burned:.0f} ккал")
        sfx = f" ({' · '.join(extra)})" if extra else ""
        notes.append(f"🏋️ Записал: {html.escape(desc[:140])}{sfx}")
        for pr in new_prs:
            val = f"{pr['weight_kg']:g} кг" if pr["weight_kg"] > 0 else f"{pr['reps']} повт."
            notes.append(f"🏆 <b>Новый рекорд (PR):</b> {html.escape(pr['name'])} — {val}!")
        flags["wk"] = True

    # 5. Редактирование тренировки
    uwk = actions.get("update_workout")
    if isinstance(uwk, dict) and uwk.get("id"):
        try:
            wid = int(uwk["id"])
            desc = str(uwk.get("description") or "")[:500]
            dur = int(float(uwk["duration_min"])) if uwk.get("duration_min") is not None else None
            burned = float(uwk["calories_burned"]) if uwk.get("calories_burned") is not None else None
            exercises = uwk.get("exercises") if isinstance(uwk.get("exercises"), list) else None
            ok, new_prs = await db.update_workout(uid, wid, desc, dur, burned, exercises)
            if ok:
                notes.append(f"✏️ Обновил тренировку #{wid}: {html.escape(desc[:120])}")
                for pr in new_prs:
                    val = f"{pr['weight_kg']:g} кг" if pr["weight_kg"] > 0 else f"{pr['reps']} повт."
                    notes.append(f"🏆 <b>Новый рекорд (PR):</b> {html.escape(pr['name'])} — {val}!")
                flags["wk"] = True
        except (TypeError, ValueError):
            pass

    # 6. Удаление тренировок
    for wid in (actions.get("delete_workout_ids") or []):
        try:
            if await db.delete_workout(uid, int(wid)):
                notes.append(f"🗑 Удалил тренировку #{int(wid)}")
                flags["wk"] = True
        except (TypeError, ValueError):
            pass

    # 7. Сохранение / редактирование программы тренировок
    plan_txt = actions.get("workout_plan")
    if isinstance(plan_txt, str) and len(plan_txt.strip()) >= 20:
        await db.set_workout_plan(uid, plan_txt.strip())
        notes.append("📋 Обновил твою личную <b>программу тренировок</b>")
        flags["plan"] = True

    # 8. Обновление профиля и норм КБЖУ
    prof = actions.get("profile_update")
    if isinstance(prof, dict):
        fresh = await db.get_user(uid) or user
        upd = {}
        recalc_needed = False

        if prof.get("goal") in ("lose", "keep", "gain"):
            upd["goal"] = prof["goal"]
            recalc_needed = True
        for k, lo, hi, cast in (
            ("age", 12, 100, int),
            ("height", 120, 230, float),
            ("weight", 30, 300, float),
            ("activity", 1.1, 2.2, float),
        ):
            if prof.get(k) is not None:
                try:
                    v = cast(float(prof[k]))
                    if lo <= v <= hi:
                        upd[k] = v
                        recalc_needed = True
                except (TypeError, ValueError):
                    pass
        if prof.get("reminders") is not None:
            upd["reminders"] = 1 if int(bool(prof["reminders"])) else 0

        # Если изменились параметры тела/цель и явные КБЖУ не заданы — пересчитываем норму
        explicit_targets = any(
            prof.get(k) is not None for k in ("cal_target", "protein_target", "fat_target", "carbs_target")
        )
        if recalc_needed and not explicit_targets:
            g = upd.get("gender", fresh.get("gender") or "m")
            a = upd.get("age", fresh.get("age") or 28)
            h = upd.get("height", fresh.get("height") or 175)
            w = upd.get("weight", fresh.get("weight") or 75)
            act = upd.get("activity", fresh.get("activity") or 1.55)
            gl = upd.get("goal", fresh.get("goal") or "keep")
            upd.update(calc_targets(g, a, h, w, act, gl))

        for k, lo, hi in (
            ("cal_target", 900, 7000),
            ("protein_target", 30, 400),
            ("fat_target", 20, 250),
            ("carbs_target", 20, 900),
        ):
            if prof.get(k) is not None:
                try:
                    v = round(float(prof[k]))
                    if lo <= v <= hi:
                        upd[k] = v
                except (TypeError, ValueError):
                    pass

        if upd:
            await db.update_user(uid, **upd)
            if "weight" in upd:
                await db.add_weight(uid, upd["weight"])
            summary_bits = []
            if "goal" in upd:
                summary_bits.append(GOALS.get(upd["goal"], upd["goal"]))
            if "cal_target" in upd:
                summary_bits.append(f"{upd['cal_target']} ккал")
            if "protein_target" in upd:
                summary_bits.append(f"Б {upd['protein_target']}г")
            if "reminders" in upd:
                summary_bits.append("напоминания " + ("вкл" if upd["reminders"] else "выкл"))
            notes.append("🎯 Обновил профиль: " + (", ".join(summary_bits) or "параметры сохранены"))
            flags["profile"] = True

    # 9. Вес тела (если не обновили через profile_update)
    w_kg = actions.get("weight_kg")
    if w_kg is not None and not (isinstance(prof, dict) and prof.get("weight") is not None):
        try:
            w_val = float(w_kg)
            if 30 <= w_val <= 300:
                await db.add_weight(uid, w_val)
                notes.append(f"⚖️ Вес: <b>{w_val:.1f} кг</b>")
        except (TypeError, ValueError):
            pass

    # 10. Вода (точное значение или добавка)
    set_w = actions.get("set_water_ml")
    w_ml = actions.get("water_ml")
    if set_w is not None:
        try:
            val = await db.set_water(uid, int(float(set_w)))
            notes.append(f"💧 Вода за день установлена: <b>{val} мл</b>")
            flags["food"] = True
        except (TypeError, ValueError):
            pass
    elif w_ml:
        try:
            ml_val = int(float(w_ml))
            if -3000 <= ml_val <= 5000 and ml_val != 0:
                total_w = await db.add_water(uid, ml_val)
                sign = "+" if ml_val > 0 else ""
                notes.append(f"💧 Вода: {sign}{ml_val} мл (за день {total_w} мл)")
                flags["food"] = True
        except (TypeError, ValueError):
            pass

    # 11. Удаление устаревших фактов памяти
    for mid in (actions.get("delete_memory_ids") or []):
        try:
            await db.delete_user_memory(uid, int(mid))
            notes.append(f"🧠 Убрал устаревшую заметку #{int(mid)} из памяти")
        except (TypeError, ValueError):
            pass

    # 12. Добавление новых фактов в память
    for mem in (actions.get("memories") or []):
        if not isinstance(mem, dict) or not mem.get("fact"):
            continue
        cat = str(mem.get("category") or "note")
        fact = str(mem["fact"])
        if await db.upsert_user_memory(uid, cat, fact):
            icon = MEM_ICONS.get(cat, "📝")
            notes.append(f"🧠 Запомнил ({icon}): <i>{html.escape(fact)}</i>")

    return {"notes": notes, **flags}


async def run_coach_agent(
    message: Message, state: FSMContext, user: dict, bot: Bot, user_text: str
) -> None:
    """Персональный чат с ИИ-тренером: своя история, память, автозапись, правки, удаление и программа."""
    allowed, _ = await ai_quota(user)
    if not allowed:
        await message.answer(limit_text(user), reply_markup=premium_kb())
        return

    await bot.send_chat_action(message.chat.id, "typing")
    uid = user["id"]
    fresh_user = await db.get_user(uid) or user
    memories, today, workouts, prs, workout_plan = await _full_context(fresh_user)
    history = await db.recent_chat_messages(uid, limit=14)

    try:
        result = await ai.coach_agent_turn(
            user_text, _profile(fresh_user), memories, today, workouts, prs, history,
            workout_plan=workout_plan,
        )
    except ai.AIError:
        await message.answer("😔 ИИ временно недоступен, попробуй чуть позже.")
        return

    await db.ai_inc(uid)
    reply_raw = result.get("reply") or "Готово! Чем ещё помочь?"
    actions = result.get("actions") or {}

    applied = await _apply_actions(fresh_user, actions)
    notes = applied["notes"]

    await db.add_chat_message(uid, "user", user_text)
    await db.add_chat_message(uid, "assistant", reply_raw)
    await state.set_state(CoachStates.chat)

    if applied["wk"] or applied["plan"]:
        await react(message, "🔥")
    elif applied["food"] or notes:
        await react(message, "👍")

    out_parts = []
    if notes:
        out_parts.append("✅ <b>Автозапись в твой дневник:</b>\n<blockquote>" + "\n".join(notes) + "</blockquote>")
    out_parts.append(ai.md_to_html(reply_raw))

    kb = InlineKeyboardBuilder()
    btns = 0
    if applied["plan"]:
        kb.button(text="📋 Моя программа", callback_data="coach:myplan")
        btns += 1
    if applied["wk"]:
        kb.button(text="📓 Блокнот", callback_data="wk:open")
        btns += 1
    if applied["food"]:
        kb.button(text="📊 Карточка дня", callback_data="today:open")
        btns += 1
    kb.adjust(2)
    markup = kb.as_markup() if btns else None

    await send_long(message, "\n\n".join(out_parts), reply_markup=markup)


async def ask_coach(message: Message, state: FSMContext, user: dict, bot: Bot, question: str) -> None:
    """Текстовый запрос к ИИ-тренеру (для быстрых кнопок анализа)."""
    allowed, _ = await ai_quota(user)
    if not allowed:
        await message.answer(limit_text(user), reply_markup=premium_kb())
        return

    await bot.send_chat_action(message.chat.id, "typing")
    uid = user["id"]
    fresh_user = await db.get_user(uid) or user
    memories, today, workouts, prs, _ = await _full_context(fresh_user)
    history = await db.recent_chat_messages(uid, limit=10)
    try:
        answer = await ai.coach_reply(
            question, _profile(fresh_user), today, workouts, history, memories=memories, prs=prs
        )
    except ai.AIError:
        await message.answer("😔 ИИ временно недоступен, попробуй чуть позже.")
        return

    await db.ai_inc(uid)
    await db.add_chat_message(uid, "user", question)
    await db.add_chat_message(uid, "assistant", answer)
    await state.set_state(CoachStates.chat)

    html_ans = ai.md_to_html(answer)
    if len(html_ans) > 700:
        first_line, _, rest = html_ans.partition("\n")
        if rest.strip():
            html_ans = f"{first_line}\n<blockquote expandable>{rest.strip()}</blockquote>"
    await send_long(message, html_ans)


async def _show_memory(target: Message, uid: int):
    mems = await db.get_user_memories(uid, 25)
    if not mems:
        await target.answer(
            "🧠 <b>Память ИИ о тебе пока пустая</b>\n\n"
            "<blockquote>Просто напиши или надиктуй тренеру о себе:\n"
            "• <i>«Хожу в зал 3 раза в неделю (Пн, Ср, Пт)»</i>\n"
            "• <i>«Болит левое колено, не ставь выпады»</i>\n"
            "• <i>«Не ем молочку, люблю курицу и рис»</i>\n"
            "• <i>«Цель — пожать 100 кг к лету»</i></blockquote>\n\n"
            "ИИ сам сохранит это и сможет редактировать по твоей просьбе!"
        )
        return

    lines = ["🧠 <b>Что ИИ-тренер помнит о тебе:</b>\n"]
    kb = InlineKeyboardBuilder()
    block_lines = []
    for i, m in enumerate(mems, 1):
        icon = MEM_ICONS.get(m["category"], "📝")
        block_lines.append(f"{i}. {icon} {html.escape(m['fact'])}")
        if i <= 10:
            kb.button(text=f"🗑 {i}", callback_data=f"mem:del:{m['id']}")
    lines.append("<blockquote expandable>" + "\n".join(block_lines) + "</blockquote>")
    kb.adjust(5)
    await target.answer("\n".join(lines), reply_markup=kb.as_markup())


async def _show_my_plan(target: Message, uid: int):
    plan = await db.get_workout_plan(uid)
    if not plan:
        kb = InlineKeyboardBuilder()
        kb.button(text="🗓 Составить программу с ИИ", callback_data="ask:plan")
        await target.answer(
            "📋 <b>Личная программа тренировок пока не составлена</b>\n\n"
            "<blockquote>Нажми кнопку ниже или просто напиши тренеру пожелания — например:\n"
            "<i>«Составь программу на 3 дня в зале с упором на спину и грудь, без выпадов»</i>\n"
            "ИИ составит её и сохранит сюда, а потом ты сможешь редактировать её прямо в чате!</blockquote>",
            reply_markup=kb.as_markup(),
        )
        return

    text = (
        "📋 <b>Твоя личная программа тренировок</b>\n\n"
        f"<blockquote expandable>{ai.md_to_html(plan)}</blockquote>\n\n"
        "<i>Чтобы отредактировать — просто напиши или надиктуй тренеру, что поменять "
        "(например: «убери присед, добавь руки в пятницу»).</i>"
    )
    await send_long(target, text)


@router.message(F.text == BTN_COACH)
@router.message(Command("coach"))
async def coach_start(message: Message, state: FSMContext, user: dict):
    await state.clear()
    await state.set_state(CoachStates.chat)
    _, left = await ai_quota(user)
    mems = await db.get_user_memories(user["id"])
    hist = await db.recent_chat_messages(user["id"], limit=40)
    status = "💎 Премиум" if db.is_premium(user) else f"🆓 Осталось запросов сегодня: {left}"
    await message.answer(
        "🤖 <b>Твой персональный ИИ-тренер на связи!</b>\n\n"
        "<blockquote>"
        "Пиши или диктуй 🎙 сюда как живому тренеру — я <b>сам всё записываю, правлю и удаляю</b>:\n"
        "• 🍽 <i>«Запиши курицу 150г с рисом»</i> / <i>«Исправь в обеде на 120г»</i> / <i>«Удали завтрак»</i>\n"
        "• 🏋️ <i>«Жим 4×8 85кг»</i> / <i>«Поправь в прошлой тренировке на 82.5кг»</i>\n"
        "• 📋 <i>«Составь программу на 3 дня»</i> / <i>«Убери присед из программы, добавь спину»</i>\n"
        "• 🎯 <i>«Поставь цель набор массы и 2700 ккал»</i> / <i>«Колено прошло, убери из памяти»</i>"
        "</blockquote>\n\n"
        f"💬 Сообщений в памяти чата: <b>{len(hist)}</b> · 🧠 Личных заметок: <b>{len(mems)}</b>\n"
        f"{status}",
        reply_markup=coach_kb(),
    )


@router.message(Command("memory"))
async def cmd_memory(message: Message, user: dict):
    await _show_memory(message, user["id"])


@router.message(Command("plan"))
async def cmd_plan(message: Message, user: dict):
    await _show_my_plan(message, user["id"])


@router.callback_query(F.data == "coach:myplan")
async def coach_myplan_cb(call: CallbackQuery, user: dict):
    await call.answer()
    await _show_my_plan(call.message, user["id"])


@router.callback_query(F.data == "coach:memory")
async def coach_memory_cb(call: CallbackQuery, user: dict):
    await call.answer()
    await _show_memory(call.message, user["id"])


@router.callback_query(F.data.startswith("mem:del:"))
async def memory_delete_cb(call: CallbackQuery, user: dict):
    mem_id = int(call.data.split(":")[2])
    await db.delete_user_memory(user["id"], mem_id)
    await call.answer("Удалено из памяти 🗑")
    await call.message.delete()
    await _show_memory(call.message, user["id"])


@router.callback_query(F.data == "coach:clear")
async def coach_clear_cb(call: CallbackQuery, user: dict):
    await db.clear_chat_history(user["id"])
    await call.answer("История диалога очищена 🧹", show_alert=True)


PRO_ONLY_ASKS = {"progress", "week", "menu"}


@router.callback_query(F.data.startswith("ask:"))
async def coach_quick(call: CallbackQuery, state: FSMContext, user: dict, bot: Bot):
    key = call.data.split(":")[1]
    if key in PRO_ONLY_ASKS and not db.is_premium(user):
        await call.answer("Доступно в 💎 Премиум", show_alert=False)
        titles = {
            "progress": "📈 ИИ-прогрессия рабочих весов",
            "week": "🧠 Глубокий ИИ-анализ недели",
            "menu": "🥗 Персональное меню под твои КБЖУ",
        }
        await call.message.answer(
            f"💎 <b>{titles[key]} — функция Премиума</b>\n\n"
            "<blockquote>В Премиуме ИИ анализирует твои рекорды PR, дневник питания и память, "
            "рассчитывает точные веса на следующие тренировки, собирает меню и работает без дневных лимитов.</blockquote>",
            reply_markup=premium_kb(),
        )
        return
    question = await _week_question(user) if key == "week" else QUICK_QUESTIONS.get(key)
    await call.answer()
    if not question:
        return
    await call.message.answer(f"❓ <i>{html.escape(question.splitlines()[0])}</i>")
    if key == "plan":
        # Составление плана идёт через агента, чтобы он сразу сохранил его в «Мою программу»
        await run_coach_agent(call.message, state, user, bot, question)
    else:
        await ask_coach(call.message, state, user, bot, question)


async def transcribe_message_voice(message: Message, user: dict, bot: Bot) -> str | None:
    """Скачивает и расшифровывает голосовое сообщение, показывая пользователю текст."""
    allowed, _ = await ai_quota(user)
    if not allowed:
        await message.answer(limit_text(user), reply_markup=premium_kb())
        return None

    media = message.voice or message.audio
    if not media:
        return None
    if getattr(media, "duration", 0) and media.duration > 180:
        await message.answer("🎙 Голосовое слишком длинное (максимум 3 минуты). Разбей на пару коротких.")
        return None
    if getattr(media, "file_size", 0) and media.file_size > 10 * 1024 * 1024:
        await message.answer("🎙 Аудиофайл слишком большой (максимум 10 МБ).")
        return None

    await react(message, "👀")
    await bot.send_chat_action(message.chat.id, "typing")
    wait = await message.answer("🎙 Слушаю и расшифровываю...")
    try:
        file = await bot.download(media)
        mime = getattr(media, "mime_type", None) or "audio/ogg"
        text = await ai.transcribe_voice(file.read(), mime_type=mime)
    except ai.AIError:
        await wait.edit_text("😔 Не удалось расшифровать голосовое — попробуй ещё раз или напиши текстом.")
        return None

    if not text:
        await wait.edit_text("🤔 Не расслышал речь в голосовом. Попробуй записать чуть громче.")
        return None

    await wait.edit_text(f"🎙 <i>«{html.escape(text)}»</i>")
    return text


@router.message(CoachStates.chat, F.text, ~F.text.in_(MENU_BUTTONS))
async def coach_message(message: Message, state: FSMContext, user: dict, bot: Bot):
    await run_coach_agent(message, state, user, bot, message.text)


@router.message(CoachStates.chat, F.voice | F.audio)
async def coach_voice(message: Message, state: FSMContext, user: dict, bot: Bot):
    text = await transcribe_message_voice(message, user, bot)
    if text:
        await run_coach_agent(message, state, user, bot, text)
