import html

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import BufferedInputFile, CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from bot import ai, db, visuals
from bot.access import ai_quota
from bot.handlers.coach import transcribe_message_voice
from bot.keyboards import BTN_WORKOUT, MENU_BUTTONS, confirm_kb, notebook_kb, react
from bot.nutrition import fmt_tonnage
from bot.states import WorkoutStates

router = Router(name="workouts")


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
            "\n<blockquote>Блокнот пока пуст. Запиши первую тренировку — например:\n"
            "<i>«Жим лёжа 4×8 80кг, подтягивания 4×10, присед 3×10 90кг»</i>\n"
            "Я сам разложу её по подходам, посчитаю тоннаж и буду отслеживать рекорды PR!</blockquote>"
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
            "💎 С Премиумом ИИ разложит её по подходам, посчитает тоннаж, рекорды PR и расход калорий."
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


@router.callback_query(F.data == "wk:add")
async def workout_add_cb(call: CallbackQuery, state: FSMContext):
    await state.set_state(WorkoutStates.waiting)
    await call.message.answer(
        "🏋️ <b>Записать тренировку в блокнот</b>\n\n"
        "<blockquote>"
        "Опиши тренировку текстом или 🎙 <b>голосом</b> — я сам выделю упражнения, подходы, тоннаж и проверю рекорды (PR):\n"
        "• <i>«Жим лёжа 4×8 80кг, тяга верхнего блока 3×12 60кг, брусья 3×12»</i>\n"
        "• <i>«Присед 5×5 100кг, румынская тяга 4×8 80кг»</i>\n"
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
    kb.button(text="📈 Рассчитать прогрессию (ИИ)", callback_data="ask:progress")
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
