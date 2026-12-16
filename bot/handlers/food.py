import html
import re

from aiogram import Bot, F, Router
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from bot import ai, db
from bot.access import ai_quota, limit_text, premium_kb
from bot.handlers.coach import transcribe_message_voice
from bot.keyboards import BTN_FOOD, MENU_BUTTONS, confirm_kb, react
from bot.nutrition import bar, fmt_kbju
from bot.states import CoachStates, FoodStates

router = Router(name="food")

NUM = r"(\d+(?:[.,]\d+)?)"
MANUAL_RE = re.compile(rf"^\s*{NUM}\s+{NUM}\s+{NUM}\s+{NUM}\s*(.*)$", re.DOTALL)


def _f(x: str) -> float:
    return float(x.replace(",", "."))


async def short_progress(user: dict) -> str:
    t = await db.day_totals(user["id"], db.today())
    target = user.get("cal_target") or 0
    if not target:
        return f"За сегодня: {fmt_kbju(t['calories'], t['protein'], t['fat'], t['carbs'])}"
    eff = target + t["burned"]
    left = eff - t["calories"]
    return (
        "<blockquote>"
        f"🔥 Сегодня: <b>{t['calories']:.0f}</b> / {eff:.0f} ккал\n"
        f"{bar(t['calories'], eff)}\n"
        f"Б {t['protein']:.0f}/{user['protein_target']} · Ж {t['fat']:.0f}/{user['fat_target']} · "
        f"У {t['carbs']:.0f}/{user['carbs_target']}\n"
        + (f"✅ Осталось: <b>{left:.0f} ккал</b>" if left >= 0 else f"⚠️ Перебор: <b>{-left:.0f} ккал</b>")
        + "</blockquote>"
    )


def render_food(pending: dict) -> str:
    k = pending.get("factor", 1.0)
    items_lines = []
    for it in pending["items"]:
        try:
            grams = float(it.get("grams") or 0)
            kcal = float(it.get("calories") or 0)
        except (TypeError, ValueError):
            grams, kcal = 0, 0
        grams_txt = f" ({grams * k:.0f} г)" if grams else ""
        items_lines.append(f"• {html.escape(str(it.get('name', '?')))}{grams_txt} — <b>{kcal * k:.0f} ккал</b>")
    t = pending["total"]
    lines = [
        "🍽 <b>Распознано блюдо</b>\n",
        "<blockquote>" + "\n".join(items_lines) + "</blockquote>",
        f"\n<b>Итого:</b> {fmt_kbju(t['calories'] * k, t['protein'] * k, t['fat'] * k, t['carbs'] * k)}",
    ]
    if pending.get("comment"):
        lines.append(f"\n💡 <i>{html.escape(pending['comment'])}</i>")
    if k != 1.0:
        lines.append(f"\n<i>(порция ×{k:g})</i>")
    return "\n".join(lines)


async def process_food(
    message: Message,
    state: FSMContext,
    user: dict,
    bot: Bot,
    text: str | None = None,
    photo: bytes | None = None,
) -> None:
    allowed, _ = await ai_quota(user)
    if not allowed:
        await message.answer(limit_text(user), reply_markup=premium_kb())
        return

    await react(message, "👀")
    wait = await message.answer("⏳ Распознаю состав и КБЖУ...")
    await bot.send_chat_action(message.chat.id, "typing")
    try:
        result = await (ai.analyze_food_photo(photo, text) if photo else ai.analyze_food_text(text))
    except ai.AIError:
        await wait.edit_text(
            "😔 ИИ временно недоступен. Попробуй позже или введи вручную: "
            "<code>ккал белки жиры углеводы</code>"
        )
        return

    total = result.get("total")
    if not result.get("items") or not total:
        await wait.edit_text(f"🤔 Не похоже на еду. {html.escape(result.get('comment') or '')}")
        return

    await db.ai_inc(user["id"])
    total = {k: float(total.get(k) or 0) for k in ("calories", "protein", "fat", "carbs")}
    pending = {
        "items": result["items"],
        "total": total,
        "comment": result.get("comment"),
        "factor": 1.0,
        "description": ", ".join(str(i.get("name", "")) for i in result["items"])[:200]
        or (text or "Фото еды"),
    }
    await state.set_state(FoodStates.confirm)
    await state.update_data(food=pending)
    await wait.edit_text(render_food(pending), reply_markup=confirm_kb("food"))


@router.message(F.text.in_({BTN_FOOD, "🍽 Записать еду"}))
async def food_start(message: Message, state: FSMContext):
    await state.set_state(FoodStates.waiting)
    await message.answer(
        "🍽 <b>Записать приём пищи</b>\n\n"
        "<blockquote>"
        "• Напиши текстом или 🎙 <b>надиктуй голосом</b>: <i>«гречка 150г, куриная грудка 120г, огурец»</i>\n"
        "• Или пришли 📷 <b>фото</b> блюда\n"
        "• Или вручную (бесплатно): <code>450 30 15 40 обед</code>"
        "</blockquote>"
    )


@router.callback_query(F.data == "food:prompt")
async def food_prompt_cb(call: CallbackQuery, state: FSMContext):
    await state.set_state(FoodStates.waiting)
    await call.message.answer(
        "🍽 Пришли <b>фото блюда</b>, напиши текстом что съел или введи вручную <code>450 30 15 40 обед</code>:"
    )
    await call.answer()


@router.message(F.photo, StateFilter(None, FoodStates.waiting, FoodStates.confirm, CoachStates.chat))
async def food_photo(message: Message, state: FSMContext, user: dict, bot: Bot):
    file = await bot.download(message.photo[-1])
    await process_food(message, state, user, bot, text=message.caption, photo=file.read())


@router.message(StateFilter(FoodStates.waiting, FoodStates.confirm), F.voice | F.audio)
async def food_voice(message: Message, state: FSMContext, user: dict, bot: Bot):
    text = await transcribe_message_voice(message, user, bot)
    if text:
        await process_food(message, state, user, bot, text=text)


@router.message(StateFilter(FoodStates.waiting, FoodStates.confirm), F.text, ~F.text.in_(MENU_BUTTONS))
async def food_text(message: Message, state: FSMContext, user: dict, bot: Bot):
    m = MANUAL_RE.match(message.text)
    if m:
        kcal, p, f, c = (_f(m.group(i)) for i in range(1, 5))
        name = m.group(5).strip() or "Ручной ввод"
        await db.add_meal(user["id"], name, kcal, p, f, c)
        await state.clear()
        await react(message, "👍")
        await message.answer(
            f"✅ Записал: <b>{html.escape(name)}</b> — {fmt_kbju(kcal, p, f, c)}\n\n{await short_progress(user)}"
        )
        return
    await process_food(message, state, user, bot, text=message.text)


@router.callback_query(FoodStates.confirm, F.data.startswith("food:"))
async def food_confirm(call: CallbackQuery, state: FSMContext, user: dict):
    action = call.data.split(":")[1]
    data = await state.get_data()
    pending = data.get("food")
    if not pending:
        await state.clear()
        return await call.answer("Запись устарела", show_alert=True)

    if action in ("half", "more"):
        pending["factor"] = round(pending["factor"] * (0.5 if action == "half" else 1.5), 3)
        await state.update_data(food=pending)
        await call.message.edit_text(render_food(pending), reply_markup=confirm_kb("food"))
        return await call.answer()

    if action == "cancel":
        await state.clear()
        await call.message.edit_text("❌ Отменено")
        return await call.answer()

    k, t = pending["factor"], pending["total"]
    await db.add_meal(
        user["id"], pending["description"],
        t["calories"] * k, t["protein"] * k, t["fat"] * k, t["carbs"] * k,
    )
    await state.clear()
    kb = InlineKeyboardBuilder()
    kb.button(text="📊 Открыть карточку дня", callback_data="today:open")
    await call.message.edit_text(render_food(pending) + "\n\n✅ <b>Записано в дневник!</b>")
    await call.message.answer(await short_progress(user), reply_markup=kb.as_markup())
    await call.answer("Записано ✅")


@router.callback_query(F.data.startswith("food:"))
async def food_stale(call: CallbackQuery):
    await call.answer("Эта запись уже обработана", show_alert=False)
