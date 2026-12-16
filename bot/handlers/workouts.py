import asyncio
import html
import re

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import BufferedInputFile, CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from bot import ai, catalog, db, visuals
from bot.access import ai_quota
from bot.handlers.coach import transcribe_message_voice
from bot.keyboards import BTN_WORKOUT, MENU_BUTTONS, confirm_kb, notebook_kb, react, timer_kb
from bot.nutrition import fmt_tonnage
from bot.states import WorkoutStates

router = Router(name="workouts")

_ACTIVE_TIMERS: dict[int, asyncio.Task] = {}

SET_RE = re.compile(
    r"^\s*(\d+)\s*[xх×\* ]\s*(\d+)(?:\s+(\d+(?:[.,]\d+)?)\s*(?:кг|kg)?)?\s*$",
    re.IGNORECASE,
)


def _fmt_exercises(exercises: list[dict]) -> str:
    lines = []
    for ex in exercises or []:
        name = html.escape(str(ex.get("name") or "?"))
        sets = int(float(ex.get("sets") or 1))
        reps = int(float(ex.get("reps") or 0))
        w = float(ex.get("weight_kg") or 0)
        if w > 0 and reps > 0:
            ton = sets * reps * w
            lines.append(f"• <b>{name}</b>: {sets}×{reps} · <b>{w:g} кг</b> <i>({fmt_tonnage(ton)})</i>")
        elif reps > 0:
            lines.append(f"• <b>{name}</b>: {sets}×{reps}")
        else:
            lines.append(f"• <b>{name}</b>")
    return "\n".join(lines)


def render_workout(w: dict, new_prs: list[dict] | None = None) -> str:
    lines = ["🏋️ <b>Тренировка</b>\n"]
    if w.get("exercises"):
        lines.append("<blockquote>" + _fmt_exercises(w["exercises"]) + "</blockquote>")
    else:
        lines.append(f"<blockquote>{html.escape(w['description'])}</blockquote>")

    meta = []
    if w.get("duration_min"):
        meta.append(f"⏱ ~{w['duration_min']} мин")
    if w.get("calories_burned"):
        meta.append(f"🔥 ~{w['calories_burned']:.0f} ккал")
    ton = sum(
        max(1, int(float(e.get("sets") or 1)))
        * max(0, int(float(e.get("reps") or 0)))
        * max(0.0, float(e.get("weight_kg") or 0))
        for e in (w.get("exercises") or [])
    )
    if ton > 0:
        meta.append(f"🏋️ Тоннаж: <b>{fmt_tonnage(ton)}</b>")
    if meta:
        lines.append("\n" + " · ".join(meta))

    if new_prs:
        pr_lines = []
        for p in new_prs:
            if p["weight_kg"] > 0:
                pr_lines.append(f"🏆 <b>{html.escape(p['name'])}</b>: {p['weight_kg']:g} кг (было {p['prev_w']:g} кг)")
            else:
                pr_lines.append(f"🏆 <b>{html.escape(p['name'])}</b>: {p['reps']} повт. (было {p['prev_r']})")
        lines.append("\n🎉 <b>НОВЫЙ РЕКОРД (PR)!</b>\n" + "\n".join(pr_lines))

    if w.get("comment"):
        lines.append(f"\n💬 <i>{html.escape(w['comment'])}</i>")
    return "\n".join(lines)


async def send_notebook(target_msg: Message, user: dict) -> None:
    summary = await db.notebook_summary(user["id"], 30)
    prs = await db.exercise_prs(user["id"], 12)
    recent = await db.recent_workouts(user["id"], 6)

    caption_lines = ["📓 <b>Блокнот тренировок</b>"]
    if recent:
        last = recent[0]
        last_d = f"{last['day'][8:10]}.{last['day'][5:7]}"
        ton = f" · {fmt_tonnage(last['tonnage'])}" if last.get("tonnage") else ""
        caption_lines.append(
            f"\n<b>Последняя ({last_d}):</b>\n"
            f"<blockquote>{html.escape(last['description'][:220])}{ton}</blockquote>"
        )
    else:
        caption_lines.append(
            "\n<blockquote>Выбери упражнение <b>по кнопкам (бесплатно)</b>, возьми готовую программу "
            "или просто напиши / надиктуй 🎙 тренировку тренеру!</blockquote>"
        )
    caption = "\n".join(caption_lines)

    png = visuals.render_notebook_card(user, summary, prs, recent)
    if png:
        await target_msg.answer_photo(
            BufferedInputFile(png, filename="notebook.png"),
            caption=caption[:1020],
            reply_markup=notebook_kb(),
        )
    else:
        await target_msg.answer(caption, reply_markup=notebook_kb())


async def process_workout(message: Message, state: FSMContext, user: dict, bot: Bot, text: str):
    allowed, _ = await ai_quota(user)
    if not allowed:
        await db.add_workout(user["id"], text[:500], 0, 0)
        await state.clear()
        await react(message, "🔥")
        await message.answer(
            "✅ Тренировка записана в блокнот.\n\n"
            "💡 Для структурированной записи с весами, тоннажем и PR <b>бесплатно</b> используй "
            "кнопку <b>«➕ По кнопкам»</b> в Блокноте, а с <b>💎 Премиумом</b> ИИ разберёт любой текст и голос сам."
        )
        return

    await react(message, "👀")
    wait = await message.answer("⏳ Разбираю упражнения, веса и тоннаж...")
    await bot.send_chat_action(message.chat.id, "typing")
    try:
        res = await ai.analyze_workout(text, user.get("weight"))
    except ai.AIError:
        await db.add_workout(user["id"], text[:500], 0, 0)
        await state.clear()
        await wait.edit_text("✅ Тренировка записана (ИИ временно недоступен, разбор не выполнен).")
        return

    if not res.get("description"):
        await wait.edit_text(f"🤔 Не похоже на тренировку. {html.escape(res.get('comment') or '')}")
        return

    await db.ai_inc(user["id"])
    try:
        exercises = res.get("exercises") if isinstance(res.get("exercises"), list) else []
        pending = {
            "description": str(res["description"])[:500],
            "duration_min": int(float(res.get("duration_min") or 0)),
            "calories_burned": float(res.get("calories_burned") or 0),
            "exercises": exercises,
            "comment": res.get("comment"),
        }
    except (TypeError, ValueError):
        pending = {
            "description": text[:500],
            "duration_min": 0,
            "calories_burned": 0,
            "exercises": [],
            "comment": None,
        }
    await state.set_state(WorkoutStates.confirm)
    await state.update_data(workout=pending)
    await wait.edit_text(render_workout(pending), reply_markup=confirm_kb("wk"))


# ---------------- Открытие блокнота ----------------

@router.message(F.text.in_({BTN_WORKOUT, "🏋️ Тренировка"}))
@router.message(Command("workout", "notebook"))
async def workout_start(message: Message, state: FSMContext, user: dict):
    await state.clear()
    await send_notebook(message, user)


@router.callback_query(F.data == "wk:open")
async def workout_open_cb(call: CallbackQuery, state: FSMContext, user: dict):
    await state.clear()
    await call.answer()
    await send_notebook(call.message, user)


# ---------------- Бесплатный кнопочный конструктор тренировок ----------------

def _groups_kb():
    kb = InlineKeyboardBuilder()
    for key, (title, _) in catalog.EXERCISE_GROUPS.items():
        kb.button(text=title, callback_data=f"wk:grp:{key}")
    kb.adjust(2)
    return kb.as_markup()


@router.callback_query(F.data == "wk:builder")
async def workout_builder_groups(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await call.message.answer(
        "🏋️ <b>Запись упражнения по кнопкам (бесплатно)</b>\n\nВыбери группу мышц:",
        reply_markup=_groups_kb(),
    )
    await call.answer()


@router.callback_query(F.data.startswith("wk:grp:"))
async def workout_builder_exercises(call: CallbackQuery):
    grp = call.data.split(":")[2]
    info = catalog.EXERCISE_GROUPS.get(grp)
    if not info:
        return await call.answer("Группа не найдена")
    title, exercises = info
    kb = InlineKeyboardBuilder()
    for idx, name in enumerate(exercises):
        kb.button(text=name, callback_data=f"wk:ex:{grp}:{idx}")
    kb.button(text="◀️ Все группы", callback_data="wk:builder")
    kb.adjust(1)
    await call.message.edit_text(f"<b>{title}</b>\n\nВыбери упражнение:", reply_markup=kb.as_markup())
    await call.answer()


@router.callback_query(F.data.startswith("wk:ex:"))
async def workout_builder_pick(call: CallbackQuery, state: FSMContext, user: dict):
    _, _, grp, idx_s = call.data.split(":")
    info = catalog.EXERCISE_GROUPS.get(grp)
    if not info or not idx_s.isdigit() or int(idx_s) >= len(info[1]):
        return await call.answer("Упражнение не найдено")
    ex_name = info[1][int(idx_s)]

    # Показываем прошлый рекорд по этому упражнению
    prs = await db.exercise_prs(user["id"], 50)
    key = db._norm_exercise(ex_name)
    prev = next((p for p in prs if p["exercise_key"] == key), None)
    prev_hint = ""
    if prev:
        val = f"{prev['best_weight']:g} кг × {prev['best_reps']}" if prev["best_weight"] > 0 else f"{prev['best_reps']} повт."
        prev_hint = f"\n🏆 Твой текущий рекорд: <b>{val}</b>\n"

    await state.set_state(WorkoutStates.builder_input)
    await state.update_data(builder_ex=ex_name)
    await call.message.edit_text(
        f"🏋️ <b>{html.escape(ex_name)}</b>{prev_hint}\n"
        "Введи <b>подходы × повторения и вес (кг)</b>:\n"
        "<blockquote>• С весом: <code>4х8 80</code> или <code>4 8 82.5</code>\n"
        "• Свой вес: <code>4х12</code></blockquote>"
    )
    await call.answer()


@router.message(WorkoutStates.builder_input, F.text, ~F.text.in_(MENU_BUTTONS))
async def workout_builder_save(message: Message, state: FSMContext, user: dict):
    m = SET_RE.match(message.text.strip())
    if not m:
        return await message.answer(
            "Формат: <code>4х8 80</code> (подходы×повторения вес) или <code>4х12</code> (свой вес)."
        )
    sets = max(1, int(m.group(1)))
    reps = max(1, int(m.group(2)))
    weight = float(m.group(3).replace(",", ".")) if m.group(3) else 0.0

    data = await state.get_data()
    ex_name = data.get("builder_ex") or "Упражнение"
    await state.clear()

    desc = f"{ex_name} {sets}×{reps}" + (f" {weight:g} кг" if weight > 0 else "")
    burned = round(sets * 18)
    wid = await db.add_workout(user["id"], desc, max(5, sets * 3), burned)
    new_prs = await db.add_workout_sets(
        user["id"], wid, [{"name": ex_name, "sets": sets, "reps": reps, "weight_kg": weight}]
    )
    await react(message, "🔥")

    ton = sets * reps * weight
    lines = [f"✅ <b>Записано в блокнот:</b> {html.escape(desc)}"]
    if ton > 0:
        lines.append(f"🏋️ Тоннаж: <b>{fmt_tonnage(ton)}</b>")
    if new_prs:
        p = new_prs[0]
        val = f"{p['weight_kg']:g} кг" if p["weight_kg"] > 0 else f"{p['reps']} повт."
        lines.append(f"\n🏆 <b>НОВЫЙ РЕКОРД (PR):</b> {html.escape(p['name'])} — {val}!")
    lines.append("\n⏱ Запустить таймер отдыха?")

    kb = InlineKeyboardBuilder()
    for sec, lbl in [(60, "⏱ 60с"), (90, "⏱ 90с"), (120, "⏱ 2 мин")]:
        kb.button(text=lbl, callback_data=f"timer:{sec}")
    kb.button(text="➕ Ещё упражнение", callback_data="wk:builder")
    kb.button(text="📓 Блокнот", callback_data="wk:open")
    kb.adjust(3, 2)
    await message.answer("\n".join(lines), reply_markup=kb.as_markup())


# ---------------- Повторить прошлую тренировку (Бесплатно) ----------------

@router.callback_query(F.data == "wk:repeat")
async def workout_repeat_cb(call: CallbackQuery, user: dict):
    copied, _ = await db.repeat_last_workout(user["id"])
    if not copied:
        return await call.answer("Пока нечего повторять — запиши первую тренировку!", show_alert=True)
    ton = f" · тоннаж {fmt_tonnage(copied['tonnage'])}" if copied.get("tonnage") else ""
    await call.message.answer(
        f"🔁 <b>Повторил прошлую тренировку на сегодня!</b>\n\n"
        f"<blockquote>{html.escape(copied['description'][:250])}{ton}</blockquote>\n\n"
        "<i>Нужно поправить вес в каком-то упражнении? Просто напиши тренеру!</i>",
        reply_markup=timer_kb(),
    )
    await call.answer("Скопировано 🔁")


# ---------------- Таймер отдыха в чат Telegram (Бесплатно) ----------------

@router.callback_query(F.data == "wk:timer")
async def workout_timer_menu(call: CallbackQuery):
    await call.message.answer(
        "⏱ <b>Таймер отдыха между подходами</b>\n\nВыбери время — я пришлю уведомление в чат, когда пора на подход:",
        reply_markup=timer_kb(),
    )
    await call.answer()


@router.callback_query(F.data.startswith("timer:"))
async def workout_timer_start(call: CallbackQuery, bot: Bot, user: dict):
    sec = max(10, min(600, int(call.data.split(":")[1])))
    uid = user["id"]
    chat_id = call.message.chat.id

    old = _ACTIVE_TIMERS.get(uid)
    if old and not old.done():
        old.cancel()

    async def _run():
        try:
            await asyncio.sleep(sec)
            await bot.send_message(chat_id, f"⏰ <b>Отдых ({sec} сек) окончен!</b>\nПора на следующий подход 💪")
        except asyncio.CancelledError:
            pass
        except Exception:  # noqa: BLE001
            pass

    _ACTIVE_TIMERS[uid] = asyncio.create_task(_run())
    await call.answer(f"⏱ Таймер на {sec} сек запущен!", show_alert=False)
    await call.message.answer(f"⏱ Отсчёт пошёл: <b>{sec} сек</b>. Напишу, как только отдых закончится!")


# ---------------- Готовые бесплатные программы ----------------

@router.callback_query(F.data == "wk:free_plans")
async def workout_free_plans(call: CallbackQuery):
    kb = InlineKeyboardBuilder()
    for key, (title, _) in catalog.FREE_PROGRAMS.items():
        kb.button(text=title, callback_data=f"wk:pick_plan:{key}")
    kb.adjust(1)
    await call.message.answer(
        "📚 <b>Готовые программы тренировок (бесплатно)</b>\n\n"
        "Выбери подходящую — она сохранится в <b>«📋 Моя программа»</b> "
        "(а с 💎 Премиумом ИИ сможет адаптировать её под твои травмы и веса):",
        reply_markup=kb.as_markup(),
    )
    await call.answer()


@router.callback_query(F.data.startswith("wk:pick_plan:"))
async def workout_pick_plan(call: CallbackQuery, user: dict):
    key = call.data.split(":")[2]
    item = catalog.FREE_PROGRAMS.get(key)
    if not item:
        return await call.answer("Программа не найдена")
    title, plan_text = item
    await db.set_workout_plan(user["id"], plan_text)
    await call.message.edit_text(
        f"✅ <b>Программа сохранена: {title}</b>\n\n"
        f"<blockquote expandable>{ai.md_to_html(plan_text)}</blockquote>\n\n"
        "Всегда доступна по кнопке <b>«📋 Моя программа»</b> или команде /plan."
    )
    await call.answer("Сохранено 📋")


# ---------------- Калькулятор 1ПМ (Бесплатно) ----------------

@router.callback_query(F.data == "wk:1rm")
async def workout_1rm_start(call: CallbackQuery, state: FSMContext):
    await state.set_state(WorkoutStates.calc_1rm)
    await call.message.answer(
        "📐 <b>Калькулятор 1ПМ (разового максимума)</b>\n\n"
        "Введи рабочий вес и число повторений, например:\n"
        "<code>80 8</code> или <code>80х8</code>"
    )
    await call.answer()


@router.message(WorkoutStates.calc_1rm, F.text, ~F.text.in_(MENU_BUTTONS))
async def workout_1rm_calc(message: Message, state: FSMContext):
    m = re.match(r"^\s*(\d+(?:[.,]\d+)?)\s*[xх×\* ]\s*(\d+)\s*$", message.text.strip())
    if not m:
        return await message.answer("Введи вес и повторения, например <code>80 8</code>")
    w = float(m.group(1).replace(",", "."))
    reps = int(m.group(2))
    if not (5 <= w <= 500 and 1 <= reps <= 30):
        return await message.answer("Проверь числа (вес 5–500 кг, повторения 1–30).")
    await state.clear()

    res = catalog.calc_1rm(w, reps)
    rows = "\n".join(f"• <b>{pct}%</b> — <b>{kg:g} кг</b> · {desc}" for pct, desc, kg in res["table"])
    await message.answer(
        f"📐 <b>Твой расчётный 1ПМ: {res['rm1']:g} кг</b> <i>(от {w:g} кг × {reps})</i>\n\n"
        f"<blockquote>{rows}</blockquote>"
    )


# ---------------- Запись текстом / голосом (ИИ) ----------------

@router.callback_query(F.data == "wk:add")
async def workout_add_cb(call: CallbackQuery, state: FSMContext):
    await state.set_state(WorkoutStates.waiting)
    await call.message.answer(
        "🏋️ <b>Записать тренировку текстом или голосом</b>\n\n"
        "<blockquote>"
        "Опиши тренировку текстом или 🎙 <b>голосом</b> — я сам выделю упражнения, подходы, тоннаж и проверю рекорды (PR):\n"
        "• <i>«Жим лёжа 4×8 80кг, тяга верхнего блока 3×12 60кг, брусья 3×12»</i>\n"
        "• <i>«Бег 5 км за 28 минут»</i>"
        "</blockquote>"
    )
    await call.answer()


@router.message(WorkoutStates.waiting, F.voice | F.audio)
async def workout_voice(message: Message, state: FSMContext, user: dict, bot: Bot):
    text = await transcribe_message_voice(message, user, bot)
    if text:
        await process_workout(message, state, user, bot, text)


@router.message(WorkoutStates.waiting, F.text, ~F.text.in_(MENU_BUTTONS))
async def workout_text(message: Message, state: FSMContext, user: dict, bot: Bot):
    await process_workout(message, state, user, bot, message.text)


@router.callback_query(WorkoutStates.confirm, F.data.in_({"wk:save", "wk:cancel"}))
async def workout_confirm(call: CallbackQuery, state: FSMContext, user: dict):
    data = await state.get_data()
    pending = data.get("workout")
    await state.clear()
    if call.data == "wk:cancel" or not pending:
        await call.message.edit_text("❌ Отменено")
        return await call.answer()

    wid = await db.add_workout(
        user["id"], pending["description"], pending["duration_min"], pending["calories_burned"]
    )
    new_prs = await db.add_workout_sets(user["id"], wid, pending.get("exercises") or [])

    kb = InlineKeyboardBuilder()
    kb.button(text="📓 Открыть блокнот", callback_data="wk:open")
    kb.button(text="⏱ Таймер 90с", callback_data="timer:90")
    kb.adjust(2)
    await call.message.edit_text(
        render_workout(pending, new_prs) + "\n\n✅ <b>Сохранено в блокнот! Так держать 💪</b>",
        reply_markup=kb.as_markup(),
    )
    await call.answer("🏆 Новый рекорд!" if new_prs else "Записано 💪")


@router.callback_query(F.data == "wk:prs")
async def workout_prs(call: CallbackQuery, user: dict):
    prs = await db.exercise_prs(user["id"], 20)
    if not prs:
        return await call.answer("Пока нет записанных упражнений с весами", show_alert=True)

    rows = []
    for i, p in enumerate(prs, 1):
        medal = "🥇" if i == 1 else ("🥈" if i == 2 else ("🥉" if i == 3 else f"{i}."))
        val = f"<b>{p['best_weight']:g} кг</b> × {p['best_reps']}" if p["best_weight"] > 0 else f"<b>{p['best_reps']} повт.</b>"
        d = f"{p['last_day'][8:10]}.{p['last_day'][5:7]}"
        rows.append(f"{medal} {html.escape(p['exercise'])} — {val} <i>({p['sessions']} тр., посл. {d})</i>")

    text = (
        "🏆 <b>Личные рекорды (PR)</b>\n\n"
        "<blockquote expandable>" + "\n".join(rows) + "</blockquote>\n\n"
        "<i>Рекорды обновляются автоматически, когда ты поднимаешь больше веса или повторений.</i>"
    )
    kb = InlineKeyboardBuilder()
    kb.button(text="💎 Рассчитать прогрессию (ИИ)", callback_data="ask:progress")
    await call.message.answer(text, reply_markup=kb.as_markup())
    await call.answer()


@router.callback_query(F.data == "wk:history")
async def workout_history(call: CallbackQuery, user: dict):
    items = await db.recent_workouts(user["id"], 8)
    if not items:
        return await call.answer("Пока нет тренировок", show_alert=True)

    blocks = []
    for w in items:
        d = f"{w['day'][8:10]}.{w['day'][5:7]}"
        extra = []
        if w.get("tonnage"):
            extra.append(fmt_tonnage(w["tonnage"]))
        if w.get("calories_burned"):
            extra.append(f"~{w['calories_burned']:.0f} ккал")
        suffix = f" <i>({' · '.join(extra)})</i>" if extra else ""
        if w.get("sets"):
            ex_str = ", ".join(
                f"{s['exercise']} {s['sets']}×{s['reps']}" + (f" {s['weight_kg']:g}кг" if s["weight_kg"] else "")
                + (" 🏆" if s["is_pr"] else "")
                for s in w["sets"]
            )
            blocks.append(f"<b>{d}</b>{suffix}\n{html.escape(ex_str)}")
        else:
            blocks.append(f"<b>{d}</b>{suffix}\n{html.escape(w['description'][:140])}")

    text = "📋 <b>История тренировок</b>\n\n<blockquote expandable>" + "\n\n".join(blocks) + "</blockquote>"
    kb = InlineKeyboardBuilder()
    kb.button(text="🗑 Удалить последнюю", callback_data=f"wk:del:{items[0]['id']}")
    await call.message.answer(text, reply_markup=kb.as_markup())
    await call.answer()


@router.callback_query(F.data.startswith("wk:del:"))
async def workout_delete(call: CallbackQuery, user: dict):
    await db.delete_workout(user["id"], int(call.data.split(":")[2]))
    await call.message.edit_text("🗑 Тренировка удалена из блокнота")
    await call.answer()


@router.callback_query(F.data.in_({"wk:save", "wk:cancel"}))
async def workout_stale(call: CallbackQuery):
    await call.answer("Эта запись уже обработана")
