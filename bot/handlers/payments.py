"""Платная подписка через Telegram Stars (XTR) + админ-команды."""
import logging

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, LabeledPrice, Message, PreCheckoutQuery
from aiogram.utils.keyboard import InlineKeyboardBuilder

from bot import db
from bot.config import config
from bot.keyboards import BTN_PREMIUM

router = Router(name="payments")
log = logging.getLogger(__name__)

PREMIUM_TEXT = (
    "💎 <b>FitCoach AI — Бесплатно vs Премиум</b>\n\n"
    "<b>🆓 Бесплатно навсегда:</b>\n"
    "<blockquote>"
    "• 🏋️ Кнопочный блокнот тренировок, тоннаж и рекорды PR\n"
    "• 🔁 Повтор прошлой тренировки и ⏱ таймер отдыха в чат\n"
    "• 📚 5 готовых программ тренировок и 📐 калькулятор 1ПМ\n"
    "• 🥗 Локальная база продуктов (<code>курица 150</code>) и ⭐ частые блюда\n"
    "• 📊 Красивые графики дня/недели/веса, вода, стрики и ранги\n"
    f"• ✨ {config.free_ai_per_day} ИИ-запроса в день (попробовать фото/голос/тренера)"
    "</blockquote>\n\n"
    "<b>💎 В Премиуме открывается:</b>\n"
    "<blockquote>"
    "• 🤖 Безлимитный ИИ-тренер 24/7 с долговременной памятью\n"
    "• 🎙 Голосовой ввод в зале и 📷 фото еды без ограничений\n"
    "• ✏️ Автозапись и редактирование дневника и программы прямо из чата\n"
    "• 📈 ИИ-прогрессия рабочих весов по твоим рекордам PR\n"
    "• 🥗 Персональное меню под КБЖУ и 🧠 ИИ-анализ недели"
    "</blockquote>"
)


def plans_kb():
    kb = InlineKeyboardBuilder()
    base_per_month = config.plans["1m"][1]
    for plan_id, (days, stars, title) in config.plans.items():
        months = max(1, round(days / 30))
        badge = ""
        if months >= 3 and base_per_month > 0:
            full = base_per_month * months
            if stars < full:
                pct = round((1 - stars / full) * 100)
                badge = f" · 🔥 -{pct}%" if months >= 12 else f" · -{pct}%"
        kb.button(text=f"{title} — {stars} ⭐{badge}", callback_data=f"buy:{plan_id}")
    kb.adjust(1)
    return kb.as_markup()


@router.message(F.text == BTN_PREMIUM)
@router.message(Command("premium"))
async def cmd_premium(message: Message, state: FSMContext, user: dict):
    await state.clear()
    text = PREMIUM_TEXT
    if db.is_premium(user):
        until = db.premium_until(user).astimezone(config.tz)
        text += f"\n\n✅ <b>У тебя активен Премиум до {until:%d.%m.%Y %H:%M}</b>. Можно продлить:"
    else:
        text += "\n\nВыбери тариф:"
    await message.answer(text, reply_markup=plans_kb())


@router.callback_query(F.data == "premium")
async def premium_cb(call: CallbackQuery, state: FSMContext, user: dict):
    await call.answer()
    await cmd_premium(call.message, state, user)


@router.callback_query(F.data.startswith("buy:"))
async def buy(call: CallbackQuery, bot: Bot):
    plan_id = call.data.split(":")[1]
    plan = config.plans.get(plan_id)
    if not plan:
        return await call.answer("Тариф не найден", show_alert=True)
    days, stars, title = plan
    await bot.send_invoice(
        chat_id=call.message.chat.id,
        title=f"Премиум — {title}",
        description=f"Безлимитный ИИ-тренер, умный блокнот и распознавание КБЖУ на {days} дней",
        payload=f"premium:{plan_id}",
        currency="XTR",  # Telegram Stars — provider_token не нужен
        prices=[LabeledPrice(label=f"Премиум {title}", amount=stars)],
    )
    await call.answer()


@router.pre_checkout_query()
async def pre_checkout(query: PreCheckoutQuery):
    plan_id = query.invoice_payload.removeprefix("premium:")
    plan = config.plans.get(plan_id)
    if not plan or query.currency != "XTR" or query.total_amount != plan[1]:
        await query.answer(ok=False, error_message="Тариф устарел, открой /premium ещё раз.")
        return
    await query.answer(ok=True)


@router.message(F.successful_payment)
async def successful_payment(message: Message, user: dict):
    sp = message.successful_payment
    plan_id = sp.invoice_payload.removeprefix("premium:")
    days = config.plans.get(plan_id, (30,))[0]
    if await db.get_payment(sp.telegram_payment_charge_id):
        return  # повторное уведомление
    await db.add_payment(user["id"], sp.telegram_payment_charge_id, plan_id, sp.total_amount)
    until = await db.extend_premium(user["id"], days)
    log.info("Payment: user=%s plan=%s stars=%s", user["id"], plan_id, sp.total_amount)
    await message.answer(
        f"🎉 <b>Спасибо за покупку!</b>\n\nПремиум активен до "
        f"<b>{until.astimezone(config.tz):%d.%m.%Y}</b>. Вперёд к новым рекордам! 💪"
    )
    for admin in config.admin_ids:
        try:
            await message.bot.send_message(
                admin,
                f"💰 Новая оплата: {sp.total_amount} ⭐ ({plan_id}) от "
                f"{user['id']} @{user.get('username') or '-'}\n<code>{sp.telegram_payment_charge_id}</code>",
            )
        except Exception:  # noqa: BLE001
            pass


@router.message(Command("paysupport"))
async def paysupport(message: Message):
    await message.answer(
        "💬 <b>Поддержка по оплатам</b>\n\n"
        "Если возникла проблема с оплатой или нужен возврат — напиши сюда описание проблемы, "
        "и мы ответим в ближайшее время. Возврат Stars возможен в течение 7 дней после покупки, "
        "если Премиум почти не использовался."
    )


# ---------------- админ ----------------

def is_admin(message: Message) -> bool:
    return message.from_user.id in config.admin_ids


@router.message(Command("stats"), F.func(is_admin))
async def admin_stats(message: Message):
    s = await db.admin_stats()
    await message.answer(
        "📊 <b>Статистика</b>\n\n"
        "<blockquote>"
        f"👥 Пользователей: <b>{s['users']}</b>\n"
        f"💎 С Премиумом: <b>{s['premium']}</b>\n"
        f"📝 Активны сегодня: <b>{s['active_today']}</b>\n"
        f"💰 Оплат: <b>{s['payments']}</b> на <b>{s['stars']} ⭐</b>"
        "</blockquote>"
    )


@router.message(Command("give"), F.func(is_admin))
async def admin_give(message: Message, command: CommandObject):
    """/give <user_id> <days> — выдать премиум вручную."""
    try:
        uid, days = map(int, (command.args or "").split())
    except ValueError:
        return await message.answer("Формат: /give user_id days")
    if not await db.get_user(uid):
        return await message.answer("Пользователь не найден")
    until = await db.extend_premium(uid, days)
    await message.answer(f"✅ Премиум для {uid} до {until.astimezone(config.tz):%d.%m.%Y}")


@router.message(Command("refund"), F.func(is_admin))
async def admin_refund(message: Message, command: CommandObject, bot: Bot):
    """/refund <charge_id> — вернуть Stars и снять дни премиума."""
    charge_id = (command.args or "").strip()
    pay = await db.get_payment(charge_id) if charge_id else None
    if not pay:
        return await message.answer("Формат: /refund charge_id (платёж не найден)")
    if pay["refunded"]:
        return await message.answer("Уже возвращён")
    try:
        await bot.refund_star_payment(user_id=pay["user_id"], telegram_payment_charge_id=charge_id)
    except Exception as e:  # noqa: BLE001
        return await message.answer(f"Ошибка возврата: {e}")
    await db.mark_refunded(charge_id)
    await db.revoke_premium_days(pay["user_id"], config.plans.get(pay["plan"], (30,))[0])
    await message.answer("✅ Возврат выполнен")
