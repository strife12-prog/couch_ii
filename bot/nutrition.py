"""Расчёт норм КБЖУ и форматирование отчётов."""

ACTIVITY_LEVELS = {
    "1.2": "🛋 Минимальная (сидячая работа)",
    "1.375": "🚶 Лёгкая (1–3 тренировки/нед)",
    "1.55": "🏃 Средняя (3–5 тренировок/нед)",
    "1.725": "🏋️ Высокая (6–7 тренировок/нед)",
    "1.9": "🔥 Очень высокая (физ. работа + спорт)",
}

GOALS = {
    "lose": "📉 Похудеть",
    "keep": "⚖️ Поддерживать вес",
    "gain": "📈 Набрать массу",
}


def calc_targets(gender: str, age: int, height: float, weight: float, activity: float, goal: str) -> dict:
    """Формула Миффлина — Сан Жеора + распределение БЖУ под цель."""
    bmr = 10 * weight + 6.25 * height - 5 * age + (5 if gender == "m" else -161)
    tdee = bmr * activity

    if goal == "lose":
        calories, protein_per_kg = tdee * 0.85, 2.0
    elif goal == "gain":
        calories, protein_per_kg = tdee * 1.10, 1.8
    else:
        calories, protein_per_kg = tdee, 1.6

    protein = weight * protein_per_kg
    fat = weight * 0.9
    carbs = max((calories - protein * 4 - fat * 9) / 4, 50)

    return {
        "cal_target": round(calories),
        "protein_target": round(protein),
        "fat_target": round(fat),
        "carbs_target": round(carbs),
    }


def bar(value: float, target: float, width: int = 10) -> str:
    if not target:
        return ""
    ratio = value / target
    filled = min(int(round(ratio * width)), width)
    pct = int(round(ratio * 100))
    prefix = "🔴 " if ratio > 1.07 else ""
    return f"{prefix}{'▰' * filled}{'▱' * (width - filled)} {pct}%"


def step_bar(step: int, total: int = 6) -> str:
    return f"<code>Шаг {step}/{total}</code>  {'━' * step}{'╌' * (total - step)}"


def fmt_kbju(kcal: float, p: float, f: float, c: float) -> str:
    return f"{kcal:.0f} ккал · Б {p:.0f} · Ж {f:.0f} · У {c:.0f}"


def fmt_tonnage(tonnage: float) -> str:
    if tonnage >= 1000:
        return f"{tonnage / 1000:.2f} т"
    return f"{tonnage:.0f} кг"


def day_report(totals: dict, user: dict, water_ml: int = 0, water_goal: int = 0) -> str:
    t = totals
    lines = ["📊 <b>Итог дня</b>\n"]
    rows = [
        ("🔥 Калории", t["calories"], user.get("cal_target"), "ккал"),
        ("🥩 Белки", t["protein"], user.get("protein_target"), "г"),
        ("🧈 Жиры", t["fat"], user.get("fat_target"), "г"),
        ("🍞 Углеводы", t["carbs"], user.get("carbs_target"), "г"),
    ]
    for name, val, target, unit in rows:
        if target:
            lines.append(f"<b>{name}</b>: {val:.0f} / {target} {unit}\n{bar(val, target)}")
        else:
            lines.append(f"<b>{name}</b>: {val:.0f} {unit}")

    if water_goal:
        lines.append(f"<b>💧 Вода</b>: {water_ml} / {water_goal} мл\n{bar(water_ml, water_goal)}")

    if t.get("burned"):
        lines.append(f"\n🏋️ Сожжено на тренировках: <b>{t['burned']:.0f} ккал</b>")

    if user.get("cal_target"):
        left = user["cal_target"] + (t.get("burned") or 0) - t["calories"]
        if left >= 0:
            lines.append(f"\n✅ Осталось: <b>{left:.0f} ккал</b>")
        else:
            lines.append(f"\n⚠️ Перебор: <b>{-left:.0f} ккал</b>")
    return "\n".join(lines)
