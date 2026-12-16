"""Генерация тёмных PNG-карточек (дашборды КБЖУ, недели, веса и блокнота тренировок)."""
from __future__ import annotations

import io
import math
import os
from datetime import date

try:
    from PIL import Image, ImageDraw, ImageFont

    HAS_PIL = True
except ImportError:
    HAS_PIL = False

# Палитра в стиле тёмного графита и изумрудно-бирюзового неона (под иконку гири)
BG = (13, 18, 23, 255)
CARD = (22, 30, 39, 255)
CARD_ALT = (28, 38, 49, 255)
BORDER = (38, 52, 66, 255)
TRACK = (34, 46, 58, 255)

TEXT = (241, 245, 249, 255)
SUB = (142, 160, 180, 255)
MUTED = (92, 108, 126, 255)

EMERALD = (16, 242, 160, 255)
CYAN = (0, 212, 255, 255)
AMBER = (255, 184, 77, 255)
VIOLET = (167, 139, 250, 255)
SKY = (56, 189, 248, 255)
CORAL = (255, 92, 114, 255)
GOLD = (250, 204, 21, 255)

WEEKDAYS_RU = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]

_FONT_CACHE: dict[tuple[bool, int], object] = {}


def _font(size: int, bold: bool = False):
    key = (bold, size)
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]
    fonts_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "fonts")
    candidates = (
        [
            os.path.join(fonts_dir, "bold.ttf"),
            r"C:\Windows\Fonts\segoeuib.ttf",
            r"C:\Windows\Fonts\arialbd.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
        ]
        if bold
        else [
            os.path.join(fonts_dir, "regular.ttf"),
            r"C:\Windows\Fonts\segoeui.ttf",
            r"C:\Windows\Fonts\arial.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
            "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
        ]
    )
    font = None
    for path in candidates:
        if os.path.exists(path):
            try:
                font = ImageFont.truetype(path, size)
                break
            except OSError:
                pass
    if font is None:
        font = ImageFont.load_default()
    _FONT_CACHE[key] = font
    return font


def _new_canvas(w: int, h: int, scale: int = 2):
    img = Image.new("RGBA", (w * scale, h * scale), BG)
    draw = ImageDraw.Draw(img, "RGBA")
    return img, draw, scale


def _finish(img: Image.Image, w: int, h: int) -> bytes:
    out = img.resize((w, h), Image.Resampling.LANCZOS).convert("RGB")
    buf = io.BytesIO()
    out.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def _text_size(draw, text: str, font) -> tuple[int, int]:
    bbox = draw.textbbox((0, 0), text, font=font)
    return bbox[2] - bbox[0], bbox[3] - bbox[1]


def _draw_center(draw, cx: float, cy: float, text: str, font, fill):
    tw, th = _text_size(draw, text, font)
    draw.text((cx - tw / 2, cy - th / 2 - th * 0.08), text, font=font, fill=fill)


def _draw_right(draw, rx: float, y: float, text: str, font, fill):
    tw, _ = _text_size(draw, text, font)
    draw.text((rx - tw, y), text, font=font, fill=fill)


def _draw_card(draw, box, radius: int, fill=CARD, outline=BORDER, width: int = 2):
    draw.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)


def _draw_progress_bar(draw, x, y, w, h, ratio: float, color, s: int):
    r = h // 2
    draw.rounded_rectangle([x, y, x + w, y + h], radius=r, fill=TRACK)
    clamped = max(0.0, min(ratio, 1.0))
    fill_w = int(w * clamped)
    if fill_w > 0:
        fill_w = max(fill_w, h)
        draw.rounded_rectangle([x, y, x + min(fill_w, w), y + h], radius=r, fill=color)


def _draw_ring(draw, cx, cy, radius, thickness, ratio: float, color, track=TRACK):
    bbox = [cx - radius, cy - radius, cx + radius, cy + radius]
    draw.arc(bbox, start=0, end=360, fill=track, width=thickness)
    clamped = max(0.0, min(ratio, 1.0))
    if clamped > 0.005:
        sweep = 360 * clamped
        start_deg = -90
        end_deg = start_deg + sweep
        draw.arc(bbox, start=start_deg, end=end_deg, fill=color, width=thickness)
        # Скруглённые концы дуги
        r_mid = radius - thickness / 2
        cap_r = thickness / 2 - 1
        for deg in (start_deg, end_deg):
            rad = math.radians(deg)
            px = cx + r_mid * math.cos(rad)
            py = cy + r_mid * math.sin(rad)
            draw.ellipse([px - cap_r, py - cap_r, px + cap_r, py + cap_r], fill=color)


def _fmt_num(n: float) -> str:
    return f"{int(round(n)):,}".replace(",", " ")


def _truncate(text: str, max_len: int) -> str:
    return text if len(text) <= max_len else text[: max_len - 1] + "…"


# =====================================================================
# 1. КАРТОЧКА «СЕГОДНЯ» (КБЖУ + ВОДА + ТРЕНИРОВКИ)
# =====================================================================

def render_today_card(
    user: dict,
    totals: dict,
    water_ml: int,
    water_goal: int,
    day_label: str,
    meals_count: int = 0,
) -> bytes | None:
    if not HAS_PIL:
        return None
    W, H = 820, 470
    img, draw, s = _new_canvas(W, H, scale=2)

    # Шапка
    draw.text((30 * s, 22 * s), "FITCOACH AI", font=_font(13 * s, True), fill=EMERALD)
    draw.text((30 * s, 40 * s), f"Дневник · {day_label}", font=_font(24 * s, True), fill=TEXT)
    burned = float(totals.get("burned") or 0)
    wk_cnt = int(totals.get("workouts") or 0)
    badge = f"Тренировок: {wk_cnt}" + (f"  ·  -{burned:.0f} ккал" if burned > 0 else "")
    _draw_right(draw, (W - 30) * s, 48 * s, badge, _font(15 * s, False), EMERALD if wk_cnt else SUB)

    # Левая карточка — кольцо калорий
    _draw_card(draw, [28 * s, 88 * s, 366 * s, 372 * s], radius=22 * s)
    cal = float(totals.get("calories") or 0)
    target = float(user.get("cal_target") or 2000)
    eff_target = target + burned
    ratio = cal / eff_target if eff_target else 0
    ring_color = EMERALD if ratio <= 1.05 else CORAL

    cx, cy = 197 * s, 212 * s
    _draw_ring(draw, cx, cy, radius=92 * s, thickness=18 * s, ratio=ratio, color=ring_color)
    _draw_center(draw, cx, cy - 18 * s, _fmt_num(cal), _font(36 * s, True), TEXT)
    _draw_center(draw, cx, cy + 16 * s, f"из {_fmt_num(eff_target)} ккал", _font(14 * s, False), SUB)
    pct = int(round(ratio * 100)) if eff_target else 0
    _draw_center(draw, cx, cy + 40 * s, f"{pct}%", _font(15 * s, True), ring_color)

    left = eff_target - cal
    status_txt = f"Осталось {_fmt_num(left)} ккал" if left >= 0 else f"Перебор +{_fmt_num(-left)} ккал"
    _draw_center(draw, cx, 338 * s, status_txt, _font(16 * s, True), EMERALD if left >= 0 else CORAL)

    # Правая карточка — БЖУ + Вода
    _draw_card(draw, [384 * s, 88 * s, (W - 28) * s, 372 * s], radius=22 * s)
    draw.text((408 * s, 106 * s), "МАКРОНУТРИЕНТЫ И ВОДА", font=_font(12 * s, True), fill=SUB)

    bars = [
        ("Белки", float(totals.get("protein") or 0), float(user.get("protein_target") or 120), "г", CYAN),
        ("Жиры", float(totals.get("fat") or 0), float(user.get("fat_target") or 70), "г", AMBER),
        ("Углеводы", float(totals.get("carbs") or 0), float(user.get("carbs_target") or 220), "г", VIOLET),
        ("Вода", float(water_ml), float(water_goal or 2200), "мл", SKY),
    ]
    by = 136 * s
    for name, val, goal, unit, color in bars:
        r = val / goal if goal else 0
        bar_col = CORAL if (name != "Вода" and r > 1.15) else color
        draw.text((408 * s, by), name, font=_font(16 * s, True), fill=TEXT)
        val_str = f"{_fmt_num(val)} / {_fmt_num(goal)} {unit}  ({int(round(r * 100))}%)"
        _draw_right(draw, (W - 52) * s, by + 2 * s, val_str, _font(14 * s, False), SUB)
        _draw_progress_bar(draw, 408 * s, by + 28 * s, (W - 460) * s, 13 * s, r, bar_col, s)
        by += 57 * s

    # Нижняя полоса итогов
    _draw_card(draw, [28 * s, 390 * s, (W - 28) * s, 444 * s], radius=16 * s, fill=CARD_ALT)
    pills = [
        ("Приёмов пищи", str(meals_count), TEXT),
        ("Базовая норма", f"{_fmt_num(target)} ккал", SUB),
        ("Сожжено", f"{_fmt_num(burned)} ккал", AMBER if burned else SUB),
        ("Вода", f"{water_ml / 1000:.2f} л", SKY),
    ]
    step = (W - 56) / len(pills)
    for i, (lbl, val, col) in enumerate(pills):
        px = (28 + step * i + step / 2) * s
        _draw_center(draw, px, 406 * s, lbl, _font(11 * s, False), MUTED)
        _draw_center(draw, px, 426 * s, val, _font(15 * s, True), col)

    return _finish(img, W, H)


# =====================================================================
# 2. КАРТОЧКА «НЕДЕЛЯ» (СТОЛБЧАТЫЙ ГРАФИК КАЛОРИЙ + ТРЕНИРОВКИ)
# =====================================================================

def render_week_card(
    user: dict,
    days_data: list[dict],
    workouts_count: int,
    burned_total: float,
    tonnage_total: float,
) -> bytes | None:
    """days_data: список из 7 словарей {day, calories, has_workout}."""
    if not HAS_PIL:
        return None
    W, H = 820, 470
    img, draw, s = _new_canvas(W, H, scale=2)

    target = float(user.get("cal_target") or 2000)
    draw.text((30 * s, 22 * s), "FITCOACH AI · СТАТИСТИКА", font=_font(13 * s, True), fill=EMERALD)
    draw.text((30 * s, 40 * s), "Последние 7 дней", font=_font(24 * s, True), fill=TEXT)
    _draw_right(draw, (W - 30) * s, 48 * s, f"Норма: {_fmt_num(target)} ккал", _font(15 * s, False), SUB)

    # Карточка графика
    _draw_card(draw, [28 * s, 88 * s, (W - 28) * s, 356 * s], radius=22 * s)

    chart_l, chart_r = 68 * s, (W - 56) * s
    chart_t, chart_b = 126 * s, 304 * s
    chart_h = chart_b - chart_t

    max_val = max([target * 1.2] + [float(d["calories"]) * 1.12 for d in days_data] + [500])

    # Пунктирная линия нормы
    target_y = chart_b - int((target / max_val) * chart_h)
    dash_x = chart_l
    while dash_x < chart_r:
        draw.line([(dash_x, target_y), (min(dash_x + 12 * s, chart_r), target_y)], fill=CYAN, width=2 * s)
        dash_x += 20 * s
    _draw_right(draw, chart_r, target_y - 18 * s, f"Цель {_fmt_num(target)}", _font(12 * s, True), CYAN)

    # Столбики
    n = max(len(days_data), 1)
    slot_w = (chart_r - chart_l) / n
    bar_w = int(slot_w * 0.48)

    for i, item in enumerate(days_data):
        kcal = float(item["calories"])
        d_obj = date.fromisoformat(item["day"])
        cx = int(chart_l + slot_w * i + slot_w / 2)
        bx1, bx2 = cx - bar_w // 2, cx + bar_w // 2

        # Фон-трек
        draw.rounded_rectangle([bx1, chart_t, bx2, chart_b], radius=10 * s, fill=(26, 36, 46, 255))

        if kcal > 0:
            bh = max(14 * s, int((kcal / max_val) * chart_h))
            col = EMERALD if kcal <= target * 1.07 else CORAL
            draw.rounded_rectangle([bx1, chart_b - bh, bx2, chart_b], radius=10 * s, fill=col)
            _draw_center(draw, cx, chart_b - bh - 14 * s, _fmt_num(kcal), _font(12 * s, True), TEXT)
        else:
            _draw_center(draw, cx, chart_b - 16 * s, "—", _font(14 * s, False), MUTED)

        # Точка-индикатор тренировки
        if item.get("has_workout"):
            dot_r = 5 * s
            draw.ellipse(
                [cx - dot_r, chart_b + 8 * s, cx + dot_r, chart_b + 8 * s + 2 * dot_r],
                fill=AMBER,
            )

        lbl = f"{WEEKDAYS_RU[d_obj.weekday()]} {d_obj:%d.%m}"
        _draw_center(draw, cx, 334 * s, lbl, _font(13 * s, True if i == n - 1 else False), TEXT if i == n - 1 else SUB)

    # Нижние 4 KPI
    logged = [d["calories"] for d in days_data if d["calories"] > 0]
    avg_cal = sum(logged) / len(logged) if logged else 0
    kpis = [
        ("Среднее / день", f"{_fmt_num(avg_cal)} ккал" if avg_cal else "—", EMERALD if avg_cal <= target * 1.05 else CORAL),
        ("Тренировок", str(workouts_count), AMBER if workouts_count else SUB),
        ("Сожжено", f"{_fmt_num(burned_total)} ккал", CYAN),
        ("Тоннаж", f"{tonnage_total / 1000:.1f} т" if tonnage_total >= 1000 else f"{tonnage_total:.0f} кг", VIOLET),
    ]
    kw = (W - 56 - 36) / 4
    for i, (lbl, val, col) in enumerate(kpis):
        x1 = int((28 + i * (kw + 12)) * s)
        x2 = int(x1 + kw * s)
        _draw_card(draw, [x1, 372 * s, x2, 444 * s], radius=16 * s, fill=CARD_ALT)
        _draw_center(draw, (x1 + x2) / 2, 394 * s, lbl, _font(12 * s, False), SUB)
        _draw_center(draw, (x1 + x2) / 2, 422 * s, val, _font(18 * s, True), col)

    return _finish(img, W, H)


# =====================================================================
# 3. КАРТОЧКА «ВЕС» (ГРАФИК ДИНАМИКИ ВЕСА)
# =====================================================================

def render_weight_card(user: dict, weights: list[dict]) -> bytes | None:
    if not HAS_PIL or not weights:
        return None
    W, H = 820, 450
    img, draw, s = _new_canvas(W, H, scale=2)

    cur = float(weights[-1]["weight"])
    first = float(weights[0]["weight"])
    delta = cur - first
    mn = min(float(w["weight"]) for w in weights)
    mx = max(float(w["weight"]) for w in weights)

    draw.text((30 * s, 22 * s), "FITCOACH AI · ПРОГРЕСС", font=_font(13 * s, True), fill=CYAN)
    draw.text((30 * s, 40 * s), "Динамика веса", font=_font(24 * s, True), fill=TEXT)
    d_str = f"{'+' if delta > 0 else ''}{delta:.1f} кг за период" if len(weights) >= 2 else "Первая запись"
    _draw_right(draw, (W - 30) * s, 48 * s, d_str, _font(15 * s, True), EMERALD if delta <= 0 else AMBER)

    _draw_card(draw, [28 * s, 88 * s, (W - 28) * s, 342 * s], radius=22 * s)

    chart_l, chart_r = 86 * s, (W - 58) * s
    chart_t, chart_b = 122 * s, 294 * s
    span = max(mx - mn, 1.5)
    y_min = mn - span * 0.25
    y_max = mx + span * 0.25

    # Горизонтальная сетка (3 линии)
    for k in range(3):
        frac = k / 2
        gy = int(chart_t + frac * (chart_b - chart_t))
        gval = y_max - frac * (y_max - y_min)
        draw.line([(chart_l, gy), (chart_r, gy)], fill=(30, 42, 54, 255), width=2)
        _draw_right(draw, chart_l - 12 * s, gy - 8 * s, f"{gval:.1f}", _font(12 * s, False), MUTED)

    pts = []
    n = len(weights)
    for i, item in enumerate(weights):
        px = int((chart_l + chart_r) / 2) if n == 1 else int(chart_l + (chart_r - chart_l) * i / (n - 1))
        py = int(chart_b - ((float(item["weight"]) - y_min) / (y_max - y_min)) * (chart_b - chart_t))
        pts.append((px, py, item))

    if len(pts) >= 2:
        poly = [(pts[0][0], chart_b)] + [(p[0], p[1]) for p in pts] + [(pts[-1][0], chart_b)]
        draw.polygon(poly, fill=(0, 212, 255, 34))
        for i in range(len(pts) - 1):
            draw.line([(pts[i][0], pts[i][1]), (pts[i + 1][0], pts[i + 1][1])], fill=CYAN, width=4 * s)

    # Точки и подписи
    step_lbl = max(1, n // 6)
    for i, (px, py, item) in enumerate(pts):
        r = 7 * s if i == n - 1 else 5 * s
        col = EMERALD if i == n - 1 else CYAN
        draw.ellipse([px - r - 2 * s, py - r - 2 * s, px + r + 2 * s, py + r + 2 * s], fill=CARD)
        draw.ellipse([px - r, py - r, px + r, py + r], fill=col)
        if i == 0 or i == n - 1 or i % step_lbl == 0:
            _draw_center(draw, px, py - 18 * s, f"{item['weight']:.1f}", _font(12 * s, True), TEXT)
            d_str_short = f"{item['day'][8:10]}.{item['day'][5:7]}"
            _draw_center(draw, px, 318 * s, d_str_short, _font(12 * s, False), SUB)

    kpis = [
        ("Текущий вес", f"{cur:.1f} кг", TEXT),
        ("Изменение", f"{'+' if delta > 0 else ''}{delta:.1f} кг", EMERALD if delta <= 0 else AMBER),
        ("Минимум", f"{mn:.1f} кг", CYAN),
        ("Максимум", f"{mx:.1f} кг", SUB),
    ]
    kw = (W - 56 - 36) / 4
    for i, (lbl, val, col) in enumerate(kpis):
        x1 = int((28 + i * (kw + 12)) * s)
        x2 = int(x1 + kw * s)
        _draw_card(draw, [x1, 358 * s, x2, 426 * s], radius=16 * s, fill=CARD_ALT)
        _draw_center(draw, (x1 + x2) / 2, 379 * s, lbl, _font(12 * s, False), SUB)
        _draw_center(draw, (x1 + x2) / 2, 405 * s, val, _font(18 * s, True), col)

    return _finish(img, W, H)


# =====================================================================
# 4. КАРТОЧКА «БЛОКНОТ ТРЕНИРОВОК И РЕКОРДЫ (PR)»
# =====================================================================

def render_notebook_card(
    user: dict,
    summary_30d: dict,
    prs: list[dict],
    recent_workouts: list[dict],
) -> bytes | None:
    if not HAS_PIL:
        return None
    W, H = 820, 490
    img, draw, s = _new_canvas(W, H, scale=2)

    draw.text((30 * s, 22 * s), "FITCOACH AI · БЛОКНОТ ТРЕНИРОВОК", font=_font(13 * s, True), fill=EMERALD)
    draw.text((30 * s, 40 * s), "Силовой прогресс и рекорды", font=_font(24 * s, True), fill=TEXT)
    _draw_right(draw, (W - 30) * s, 48 * s, "За последние 30 дней", _font(15 * s, False), SUB)

    # Верхние 4 KPI
    tonnage = float(summary_30d.get("tonnage") or 0)
    ton_str = f"{tonnage / 1000:.1f} т" if tonnage >= 1000 else f"{tonnage:.0f} кг"
    kpis = [
        ("Тренировок", str(summary_30d.get("workouts") or 0), EMERALD),
        ("Тоннаж", ton_str, CYAN),
        ("Рекордов PR", str(summary_30d.get("prs") or 0), GOLD),
        ("Сожжено", f"{_fmt_num(summary_30d.get('burned') or 0)} ккал", AMBER),
    ]
    kw = (W - 56 - 36) / 4
    for i, (lbl, val, col) in enumerate(kpis):
        x1 = int((28 + i * (kw + 12)) * s)
        x2 = int(x1 + kw * s)
        _draw_card(draw, [x1, 86 * s, x2, 156 * s], radius=16 * s, fill=CARD_ALT)
        _draw_center(draw, (x1 + x2) / 2, 108 * s, lbl, _font(12 * s, False), SUB)
        _draw_center(draw, (x1 + x2) / 2, 134 * s, val, _font(20 * s, True), col)

    # Левая панель — Личные рекорды (PR)
    _draw_card(draw, [28 * s, 174 * s, 456 * s, 464 * s], radius=22 * s)
    draw.text((48 * s, 192 * s), "ЛИЧНЫЕ РЕКОРДЫ (PR)", font=_font(12 * s, True), fill=GOLD)

    if prs:
        max_w = max([float(p["best_weight"] or 0) for p in prs[:5]] + [1])
        py = 224 * s
        for idx, p in enumerate(prs[:5]):
            ex_name = _truncate(str(p["exercise"]), 22)
            bw = float(p["best_weight"] or 0)
            br = int(p["best_reps"] or 0)
            val_txt = f"{bw:g} кг × {br}" if bw > 0 else f"{br} повт."
            ratio = (bw / max_w) if bw > 0 else min(br / 30.0, 1.0)
            draw.text((48 * s, py), ex_name, font=_font(15 * s, True), fill=TEXT)
            _draw_right(draw, 434 * s, py + 1 * s, val_txt, _font(14 * s, True), EMERALD if idx == 0 else CYAN)
            _draw_progress_bar(draw, 48 * s, py + 24 * s, 386 * s, 9 * s, ratio, EMERALD if idx == 0 else CYAN, s)
            py += 46 * s
    else:
        _draw_center(draw, 242 * s, 310 * s, "Пока нет записанных весов", _font(16 * s, True), SUB)
        _draw_center(draw, 242 * s, 338 * s, "Напиши: «Жим 4x8 80кг»", _font(14 * s, False), MUTED)

    # Правая панель — Объём последних тренировок
    _draw_card(draw, [474 * s, 174 * s, (W - 28) * s, 464 * s], radius=22 * s)
    draw.text((494 * s, 192 * s), "ПОСЛЕДНИЕ ТРЕНИРОВКИ", font=_font(12 * s, True), fill=CYAN)

    last6 = list(reversed(recent_workouts[:6]))
    if last6:
        cl, cr = 496 * s, (W - 48) * s
        ct, cb = 236 * s, 412 * s
        ch = cb - ct
        vals = [float(w.get("tonnage") or 0) or float(w.get("calories_burned") or 0) for w in last6]
        use_ton = any(float(w.get("tonnage") or 0) > 0 for w in last6)
        mv = max(vals + [100])
        slot = (cr - cl) / len(last6)
        bw = int(min(slot * 0.56, 36 * s))
        for i, w in enumerate(last6):
            v = float(w.get("tonnage") or 0) if use_ton else float(w.get("calories_burned") or 0)
            cx = int(cl + slot * i + slot / 2)
            bh = max(12 * s, int((v / mv) * ch)) if v > 0 else 10 * s
            col = EMERALD if i == len(last6) - 1 else VIOLET
            draw.rounded_rectangle([cx - bw // 2, cb - bh, cx + bw // 2, cb], radius=8 * s, fill=col)
            lbl_v = (f"{v / 1000:.1f}т" if v >= 1000 else f"{v:.0f}") if v > 0 else "—"
            _draw_center(draw, cx, cb - bh - 14 * s, lbl_v, _font(11 * s, True), TEXT)
            d_lbl = f"{w['day'][8:10]}.{w['day'][5:7]}"
            _draw_center(draw, cx, 434 * s, d_lbl, _font(11 * s, False), SUB)
        unit_hint = "Тоннаж (кг/т)" if use_ton else "Расход (ккал)"
        _draw_right(draw, cr, 192 * s, unit_hint, _font(11 * s, False), MUTED)
    else:
        _draw_center(draw, 633 * s, 310 * s, "Блокнот пуст", _font(16 * s, True), SUB)
        _draw_center(draw, 633 * s, 338 * s, "Запиши первую тренировку!", _font(14 * s, False), MUTED)

    return _finish(img, W, H)
