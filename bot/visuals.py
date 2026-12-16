"""Генерация чистых минималистичных PNG-карточек (мобильный стиль Apple Health / Strava)."""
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

# Чистая светлая палитра — отлично читается на телефоне в любой теме Telegram
BG = (244, 246, 250, 255)
CARD = (255, 255, 255, 255)
BORDER = (226, 232, 240, 255)
TRACK = (232, 238, 245, 255)

TEXT = (15, 23, 42, 255)
SUB = (100, 116, 139, 255)
MUTED = (148, 163, 184, 255)

GREEN = (16, 185, 129, 255)
GREEN_SOFT = (209, 250, 229, 255)
BLUE = (59, 130, 246, 255)
SKY = (14, 165, 233, 255)
AMBER = (245, 158, 11, 255)
VIOLET = (139, 92, 246, 255)
RED = (239, 68, 68, 255)
RED_SOFT = (254, 226, 226, 255)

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


def _draw_pill(draw, rx: float, y: float, text: str, font, bg, fg, s: int):
    tw, th = _text_size(draw, text, font)
    px, py = 14 * s, 7 * s
    box = [rx - tw - px * 2, y, rx, y + th + py * 2]
    draw.rounded_rectangle(box, radius=(th + py * 2) // 2, fill=bg)
    draw.text((rx - tw - px, y + py - 1 * s), text, font=font, fill=fg)


def _draw_bar(draw, x, y, w, h, ratio: float, color):
    r = h // 2
    draw.rounded_rectangle([x, y, x + w, y + h], radius=r, fill=TRACK)
    clamped = max(0.0, min(ratio, 1.0))
    fill_w = int(w * clamped)
    if fill_w > 0:
        fill_w = max(fill_w, h)
        draw.rounded_rectangle([x, y, x + min(fill_w, w), y + h], radius=r, fill=color)


def _draw_ring(draw, cx, cy, radius, thickness, ratio: float, color):
    bbox = [cx - radius, cy - radius, cx + radius, cy + radius]
    draw.arc(bbox, start=0, end=360, fill=TRACK, width=thickness)
    clamped = max(0.0, min(ratio, 1.0))
    if clamped > 0.005:
        sweep = 360 * clamped
        start_deg = -90
        end_deg = start_deg + sweep
        draw.arc(bbox, start=start_deg, end=end_deg, fill=color, width=thickness)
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
# 1. КАРТОЧКА «СЕГОДНЯ» — максимально просто и крупно
# =====================================================================

def render_today_card(
    user: dict,
    totals: dict,
    water_ml: int,
    water_goal: int,
    day_label: str,
    meals_count: int = 0,
    streak: int = 0,
) -> bytes | None:
    if not HAS_PIL:
        return None
    W, H = 720, 520
    img, draw, s = _new_canvas(W, H, scale=2)

    # Шапка
    draw.text((28 * s, 26 * s), day_label, font=_font(28 * s, True), fill=TEXT)
    if streak > 0:
        _draw_pill(draw, (W - 28) * s, 24 * s, f"Серия: {streak} дн.", _font(15 * s, True), GREEN_SOFT, GREEN, s)
    elif int(totals.get("workouts") or 0) > 0:
        _draw_pill(draw, (W - 28) * s, 24 * s, f"Тренировок: {int(totals['workouts'])}", _font(15 * s, True), GREEN_SOFT, GREEN, s)

    # Главная карточка калорий
    _draw_card(draw, [28 * s, 80 * s, (W - 28) * s, 266 * s], radius=24 * s)

    cal = float(totals.get("calories") or 0)
    burned = float(totals.get("burned") or 0)
    target = float(user.get("cal_target") or 2000)
    eff_target = target + burned
    ratio = cal / eff_target if eff_target else 0
    over = ratio > 1.05
    ring_col = RED if over else GREEN

    cx, cy = 148 * s, 173 * s
    _draw_ring(draw, cx, cy, radius=68 * s, thickness=15 * s, ratio=ratio, color=ring_col)
    _draw_center(draw, cx, cy - 10 * s, _fmt_num(cal), _font(28 * s, True), TEXT)
    _draw_center(draw, cx, cy + 20 * s, "ккал", _font(15 * s, False), SUB)

    left = eff_target - cal
    rx = 256 * s
    if left >= 0:
        draw.text((rx, 108 * s), "Осталось", font=_font(16 * s, False), fill=SUB)
        draw.text((rx, 130 * s), f"{_fmt_num(left)} ккал", font=_font(34 * s, True), fill=GREEN)
    else:
        draw.text((rx, 108 * s), "Перебор", font=_font(16 * s, False), fill=SUB)
        draw.text((rx, 130 * s), f"+{_fmt_num(-left)} ккал", font=_font(34 * s, True), fill=RED)

    meta = f"Норма: {_fmt_num(target)} ккал"
    if burned > 0:
        meta += f"   +   спорт {_fmt_num(burned)}"
    draw.text((rx, 186 * s), meta, font=_font(16 * s, False), fill=SUB)
    pct = int(round(ratio * 100)) if eff_target else 0
    draw.text((rx, 214 * s), f"Выполнено: {pct}%  ·  Приёмов пищи: {meals_count}", font=_font(15 * s, True), fill=TEXT)

    # Сетка 2×2: Белки, Жиры, Углеводы, Вода
    items = [
        ("Белки", float(totals.get("protein") or 0), float(user.get("protein_target") or 120), "г", BLUE),
        ("Жиры", float(totals.get("fat") or 0), float(user.get("fat_target") or 70), "г", AMBER),
        ("Углеводы", float(totals.get("carbs") or 0), float(user.get("carbs_target") or 220), "г", VIOLET),
        ("Вода", water_ml / 1000.0, (water_goal or 2200) / 1000.0, "л", SKY),
    ]
    cw = (W - 28 * 2 - 14) // 2
    ch = 100
    for idx, (name, val, goal, unit, col) in enumerate(items):
        row_i, col_i = divmod(idx, 2)
        x1 = (28 + col_i * (cw + 14)) * s
        y1 = (282 + row_i * (ch + 14)) * s
        x2 = x1 + cw * s
        y2 = y1 + ch * s
        _draw_card(draw, [x1, y1, x2, y2], radius=20 * s)

        r = val / goal if goal else 0
        bar_col = RED if (name != "Вода" and r > 1.15) else col
        draw.text((x1 + 20 * s, y1 + 16 * s), name, font=_font(17 * s, True), fill=TEXT)
        val_txt = f"{val:.2f} / {goal:.1f} л" if unit == "л" else f"{_fmt_num(val)} / {_fmt_num(goal)} г"
        _draw_right(draw, x2 - 20 * s, y1 + 18 * s, val_txt, _font(16 * s, True), SUB)
        _draw_bar(draw, x1 + 20 * s, y1 + 58 * s, (cw - 40) * s, 14 * s, r, bar_col)

    return _finish(img, W, H)


# =====================================================================
# 2. КАРТОЧКА «НЕДЕЛЯ» — простой понятный график калорий
# =====================================================================

def render_week_card(
    user: dict,
    days_data: list[dict],
    workouts_count: int,
    burned_total: float,
    tonnage_total: float,
) -> bytes | None:
    if not HAS_PIL:
        return None
    W, H = 720, 480
    img, draw, s = _new_canvas(W, H, scale=2)

    target = float(user.get("cal_target") or 2000)
    logged = [d["calories"] for d in days_data if d["calories"] > 0]
    avg_cal = sum(logged) / len(logged) if logged else 0

    draw.text((28 * s, 26 * s), "Неделя · Калории", font=_font(28 * s, True), fill=TEXT)
    avg_txt = f"Среднее: {_fmt_num(avg_cal)} ккал" if avg_cal else "Нет записей"
    _draw_pill(draw, (W - 28) * s, 24 * s, avg_txt, _font(15 * s, True), GREEN_SOFT, GREEN, s)

    _draw_card(draw, [28 * s, 82 * s, (W - 28) * s, 386 * s], radius=24 * s)

    cl, cr = 56 * s, (W - 56) * s
    ct, cb = 128 * s, 326 * s
    ch = cb - ct
    max_val = max([target * 1.2] + [float(d["calories"]) * 1.15 for d in days_data] + [500])

    # Пунктирная линия нормы + подпись сверху справа (ничего не перекрывает)
    ty = cb - int((target / max_val) * ch)
    dx = cl
    while dx < cr:
        draw.line([(dx, ty), (min(dx + 10 * s, cr), ty)], fill=BLUE, width=2 * s)
        dx += 18 * s
    _draw_right(draw, cr, 96 * s, f"--- Норма: {_fmt_num(target)} ккал", _font(14 * s, True), BLUE)

    n = max(len(days_data), 1)
    slot = (cr - cl) / n
    bw = int(slot * 0.50)

    for i, item in enumerate(days_data):
        kcal = float(item["calories"])
        d_obj = date.fromisoformat(item["day"])
        cx = int(cl + slot * i + slot / 2)
        bx1, bx2 = cx - bw // 2, cx + bw // 2

        draw.rounded_rectangle([bx1, ct, bx2, cb], radius=12 * s, fill=TRACK)
        if kcal > 0:
            bh = max(16 * s, int((kcal / max_val) * ch))
            col = GREEN if kcal <= target * 1.07 else RED
            draw.rounded_rectangle([bx1, cb - bh, bx2, cb], radius=12 * s, fill=col)
            _draw_center(draw, cx, cb - bh - 16 * s, _fmt_num(kcal), _font(14 * s, True), TEXT)
        else:
            _draw_center(draw, cx, cb - 18 * s, "—", _font(16 * s, False), MUTED)

        if item.get("has_workout"):
            dr = 5 * s
            draw.ellipse([cx - dr, cb + 9 * s, cx + dr, cb + 9 * s + 2 * dr], fill=AMBER)

        lbl = WEEKDAYS_RU[d_obj.weekday()]
        _draw_center(draw, cx, 358 * s, lbl, _font(16 * s, i == n - 1), TEXT if i == n - 1 else SUB)

    # Нижняя чистая строка итогов
    _draw_card(draw, [28 * s, 402 * s, (W - 28) * s, 456 * s], radius=18 * s)
    ton_txt = f"{tonnage_total / 1000:.1f} т" if tonnage_total >= 1000 else f"{tonnage_total:.0f} кг"
    summary = f"Тренировок: {workouts_count}   ·   Тоннаж: {ton_txt}   ·   Сожжено: {_fmt_num(burned_total)} ккал"
    _draw_center(draw, W * s / 2, 429 * s, summary, _font(16 * s, True), TEXT)

    return _finish(img, W, H)


# =====================================================================
# 3. КАРТОЧКА «ВЕС» — крупная цифра и чистая линия
# =====================================================================

def render_weight_card(user: dict, weights: list[dict]) -> bytes | None:
    if not HAS_PIL or not weights:
        return None
    W, H = 720, 460
    img, draw, s = _new_canvas(W, H, scale=2)

    cur = float(weights[-1]["weight"])
    first = float(weights[0]["weight"])
    delta = cur - first
    mn = min(float(w["weight"]) for w in weights)
    mx = max(float(w["weight"]) for w in weights)

    draw.text((28 * s, 24 * s), f"Вес · {cur:.1f} кг", font=_font(28 * s, True), fill=TEXT)
    if len(weights) >= 2:
        d_txt = f"{'+' if delta > 0 else ''}{delta:.1f} кг"
        pill_bg = GREEN_SOFT if delta <= 0 else RED_SOFT
        pill_fg = GREEN if delta <= 0 else RED
        _draw_pill(draw, (W - 28) * s, 24 * s, d_txt, _font(16 * s, True), pill_bg, pill_fg, s)

    _draw_card(draw, [28 * s, 82 * s, (W - 28) * s, 372 * s], radius=24 * s)

    cl, cr = 86 * s, (W - 56) * s
    ct, cb = 122 * s, 314 * s
    span = max(mx - mn, 1.5)
    y_min = mn - span * 0.25
    y_max = mx + span * 0.25

    for k in range(3):
        frac = k / 2
        gy = int(ct + frac * (cb - ct))
        gval = y_max - frac * (y_max - y_min)
        draw.line([(cl, gy), (cr, gy)], fill=BORDER, width=2)
        _draw_right(draw, cl - 14 * s, gy - 9 * s, f"{gval:.1f}", _font(14 * s, False), MUTED)

    pts = []
    n = len(weights)
    for i, item in enumerate(weights):
        px = int((cl + cr) / 2) if n == 1 else int(cl + (cr - cl) * i / (n - 1))
        py = int(cb - ((float(item["weight"]) - y_min) / (y_max - y_min)) * (cb - ct))
        pts.append((px, py, item))

    if len(pts) >= 2:
        poly = [(pts[0][0], cb)] + [(p[0], p[1]) for p in pts] + [(pts[-1][0], cb)]
        draw.polygon(poly, fill=(59, 130, 246, 36))
        for i in range(len(pts) - 1):
            draw.line([(pts[i][0], pts[i][1]), (pts[i + 1][0], pts[i + 1][1])], fill=BLUE, width=4 * s)

    step_lbl = max(1, n // 5)
    for i, (px, py, item) in enumerate(pts):
        r = 7 * s if i == n - 1 else 5 * s
        col = GREEN if i == n - 1 else BLUE
        draw.ellipse([px - r - 3 * s, py - r - 3 * s, px + r + 3 * s, py + r + 3 * s], fill=CARD)
        draw.ellipse([px - r, py - r, px + r, py + r], fill=col)
        if i == 0 or i == n - 1 or i % step_lbl == 0:
            _draw_center(draw, px, py - 20 * s, f"{item['weight']:.1f}", _font(14 * s, True), TEXT)
            _draw_center(draw, px, 344 * s, f"{item['day'][8:10]}.{item['day'][5:7]}", _font(13 * s, False), SUB)

    _draw_card(draw, [28 * s, 388 * s, (W - 28) * s, 438 * s], radius=18 * s)
    _draw_center(
        draw, W * s / 2, 413 * s,
        f"Мин: {mn:.1f} кг   ·   Макс: {mx:.1f} кг   ·   Записей: {len(weights)}",
        _font(16 * s, True), SUB,
    )

    return _finish(img, W, H)


# =====================================================================
# 4. КАРТОЧКА «БЛОКНОТ ТРЕНИРОВОК» — 3 крупных показателя + Топ-4 PR
# =====================================================================

def render_notebook_card(
    user: dict,
    summary_30d: dict,
    prs: list[dict],
    recent_workouts: list[dict],
) -> bytes | None:
    if not HAS_PIL:
        return None
    W, H = 720, 500
    img, draw, s = _new_canvas(W, H, scale=2)

    draw.text((28 * s, 26 * s), "Блокнот тренировок", font=_font(28 * s, True), fill=TEXT)
    _draw_pill(draw, (W - 28) * s, 26 * s, "За 30 дней", _font(15 * s, True), TRACK, SUB, s)

    # 3 крупные карточки KPI
    ton = float(summary_30d.get("tonnage") or 0)
    ton_str = f"{ton / 1000:.1f} т" if ton >= 1000 else f"{ton:.0f} кг"
    kpis = [
        ("Тренировок", str(summary_30d.get("workouts") or 0), GREEN),
        ("Тоннаж", ton_str, BLUE),
        ("Рекордов PR", str(summary_30d.get("prs") or 0), AMBER),
    ]
    kw = (W - 28 * 2 - 28) // 3
    for i, (lbl, val, col) in enumerate(kpis):
        x1 = (28 + i * (kw + 14)) * s
        x2 = x1 + kw * s
        _draw_card(draw, [x1, 82 * s, x2, 174 * s], radius=20 * s)
        _draw_center(draw, (x1 + x2) / 2, 108 * s, lbl, _font(15 * s, False), SUB)
        _draw_center(draw, (x1 + x2) / 2, 144 * s, val, _font(28 * s, True), col)

    # Одна чистая широкая карточка — Личные рекорды
    _draw_card(draw, [28 * s, 192 * s, (W - 28) * s, 474 * s], radius=24 * s)
    draw.text((52 * s, 212 * s), "Личные рекорды (PR)", font=_font(19 * s, True), fill=TEXT)

    if prs:
        max_w = max([float(p["best_weight"] or 0) for p in prs[:4]] + [1])
        py = 258 * s
        for idx, p in enumerate(prs[:4]):
            ex = _truncate(str(p["exercise"]), 28)
            bw = float(p["best_weight"] or 0)
            br = int(p["best_reps"] or 0)
            val_txt = f"{bw:g} кг × {br}" if bw > 0 else f"{br} повт."
            ratio = (bw / max_w) if bw > 0 else min(br / 30.0, 1.0)
            col = GREEN if idx == 0 else BLUE
            draw.text((52 * s, py), ex, font=_font(18 * s, True), fill=TEXT)
            _draw_right(draw, (W - 52) * s, py, val_txt, _font(18 * s, True), col)
            _draw_bar(draw, 52 * s, py + 28 * s, (W - 104) * s, 12 * s, ratio, col)
            py += 54 * s
    else:
        _draw_center(draw, W * s / 2, 326 * s, "Пока нет записанных рекордов", _font(20 * s, True), SUB)
        _draw_center(draw, W * s / 2, 360 * s, "Нажми «Записать по кнопкам» или напиши тренеру", _font(16 * s, False), MUTED)

    return _finish(img, W, H)
