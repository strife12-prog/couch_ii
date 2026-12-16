from datetime import date, datetime, timedelta, timezone

import aiosqlite

from bot.config import config

_db: aiosqlite.Connection | None = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id              INTEGER PRIMARY KEY,
    username        TEXT,
    name            TEXT,
    gender          TEXT,
    age             INTEGER,
    height          REAL,
    weight          REAL,
    activity        REAL,
    goal            TEXT,
    cal_target      INTEGER,
    protein_target  INTEGER,
    fat_target      INTEGER,
    carbs_target    INTEGER,
    premium_until   TEXT,
    trial_used      INTEGER DEFAULT 0,
    reminders       INTEGER DEFAULT 1,
    workout_plan    TEXT,
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS meals (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL,
    day         TEXT NOT NULL,
    description TEXT,
    calories    REAL DEFAULT 0,
    protein     REAL DEFAULT 0,
    fat         REAL DEFAULT 0,
    carbs       REAL DEFAULT 0,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_meals_user_day ON meals(user_id, day);
CREATE TABLE IF NOT EXISTS workouts (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL,
    day             TEXT NOT NULL,
    description     TEXT,
    duration_min    INTEGER DEFAULT 0,
    calories_burned REAL DEFAULT 0,
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_workouts_user_day ON workouts(user_id, day);
CREATE TABLE IF NOT EXISTS workout_sets (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL,
    workout_id  INTEGER NOT NULL,
    day         TEXT NOT NULL,
    exercise    TEXT NOT NULL,
    exercise_key TEXT NOT NULL,
    sets        INTEGER DEFAULT 1,
    reps        INTEGER DEFAULT 0,
    weight_kg   REAL DEFAULT 0,
    tonnage     REAL DEFAULT 0,
    is_pr       INTEGER DEFAULT 0,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_wsets_user_ex ON workout_sets(user_id, exercise_key);
CREATE INDEX IF NOT EXISTS idx_wsets_workout ON workout_sets(workout_id);
CREATE TABLE IF NOT EXISTS water_logs (
    user_id INTEGER NOT NULL,
    day     TEXT NOT NULL,
    ml      INTEGER DEFAULT 0,
    PRIMARY KEY (user_id, day)
);
CREATE TABLE IF NOT EXISTS weights (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    day     TEXT NOT NULL,
    weight  REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS chat_messages (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL,
    role        TEXT NOT NULL,
    content     TEXT NOT NULL,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_chat_user_id ON chat_messages(user_id, id);
CREATE TABLE IF NOT EXISTS user_memory (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL,
    category    TEXT NOT NULL DEFAULT 'note',
    fact        TEXT NOT NULL,
    updated_at  TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_memory_user ON user_memory(user_id);
CREATE TABLE IF NOT EXISTS favorite_meals (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL,
    description TEXT NOT NULL,
    calories    REAL DEFAULT 0,
    protein     REAL DEFAULT 0,
    fat         REAL DEFAULT 0,
    carbs       REAL DEFAULT 0,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_fav_meals_user ON favorite_meals(user_id);
CREATE TABLE IF NOT EXISTS ai_usage (
    user_id INTEGER NOT NULL,
    day     TEXT NOT NULL,
    count   INTEGER DEFAULT 0,
    PRIMARY KEY (user_id, day)
);
CREATE TABLE IF NOT EXISTS payments (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL,
    charge_id  TEXT UNIQUE,
    plan       TEXT,
    amount     INTEGER,
    refunded   INTEGER DEFAULT 0,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
"""


def today() -> str:
    return datetime.now(config.tz).date().isoformat()


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _norm_exercise(name: str) -> str:
    return " ".join(name.lower().replace("ё", "е").split())[:80]


async def init() -> None:
    global _db
    _db = await aiosqlite.connect(config.db_path)
    _db.row_factory = aiosqlite.Row
    await _db.executescript(SCHEMA)
    # Безопасная миграция для существующих БД
    cols = {r["name"] for r in await _fetchall("PRAGMA table_info(users)")}
    if "workout_plan" not in cols:
        await _db.execute("ALTER TABLE users ADD COLUMN workout_plan TEXT")
    await _db.commit()


async def close() -> None:
    if _db:
        await _db.close()


def db() -> aiosqlite.Connection:
    assert _db is not None, "DB is not initialized"
    return _db


async def _fetchone(sql: str, params: tuple = ()) -> dict | None:
    async with db().execute(sql, params) as cur:
        row = await cur.fetchone()
        return dict(row) if row else None


async def _fetchall(sql: str, params: tuple = ()) -> list[dict]:
    async with db().execute(sql, params) as cur:
        return [dict(r) for r in await cur.fetchall()]


async def _exec(sql: str, params: tuple = ()) -> int:
    cur = await db().execute(sql, params)
    await db().commit()
    return cur.lastrowid


# ---------------- users ----------------

async def get_user(uid: int) -> dict | None:
    return await _fetchone("SELECT * FROM users WHERE id = ?", (uid,))


async def ensure_user(uid: int, username: str | None, name: str | None) -> dict:
    user = await get_user(uid)
    if user is None:
        await _exec(
            "INSERT INTO users (id, username, name) VALUES (?, ?, ?)",
            (uid, username, name),
        )
        user = await get_user(uid)
    return user


async def update_user(uid: int, **fields) -> None:
    if not fields:
        return
    cols = ", ".join(f"{k} = ?" for k in fields)
    await _exec(f"UPDATE users SET {cols} WHERE id = ?", (*fields.values(), uid))


def premium_until(user: dict) -> datetime | None:
    if not user or not user.get("premium_until"):
        return None
    return datetime.fromisoformat(user["premium_until"])


def is_premium(user: dict) -> bool:
    until = premium_until(user)
    return until is not None and until > utcnow()


async def extend_premium(uid: int, days: int) -> datetime:
    user = await get_user(uid)
    start = max(premium_until(user) or utcnow(), utcnow())
    new_until = start + timedelta(days=days)
    await update_user(uid, premium_until=new_until.isoformat())
    return new_until


async def revoke_premium_days(uid: int, days: int) -> None:
    user = await get_user(uid)
    until = premium_until(user)
    if until:
        await update_user(uid, premium_until=(until - timedelta(days=days)).isoformat())


# ---------------- meals ----------------

async def add_meal(
    uid: int, description: str, kcal: float, p: float, f: float, c: float, day: str | None = None
) -> int:
    return await _exec(
        "INSERT INTO meals (user_id, day, description, calories, protein, fat, carbs) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (uid, day or today(), description, kcal, p, f, c),
    )


async def meals_for_day(uid: int, day: str) -> list[dict]:
    return await _fetchall(
        "SELECT * FROM meals WHERE user_id = ? AND day = ? ORDER BY id", (uid, day)
    )


async def delete_meal(uid: int, meal_id: int) -> bool:
    cur = await db().execute("DELETE FROM meals WHERE id = ? AND user_id = ?", (meal_id, uid))
    await db().commit()
    return cur.rowcount > 0


async def update_meal(
    uid: int, meal_id: int, description: str, kcal: float, p: float, f: float, c: float
) -> bool:
    cur = await db().execute(
        "UPDATE meals SET description = ?, calories = ?, protein = ?, fat = ?, carbs = ? "
        "WHERE id = ? AND user_id = ?",
        (description[:200], kcal, p, f, c, meal_id, uid),
    )
    await db().commit()
    return cur.rowcount > 0


async def day_totals(uid: int, day: str) -> dict:
    row = await _fetchone(
        "SELECT COALESCE(SUM(calories),0) AS calories, COALESCE(SUM(protein),0) AS protein, "
        "COALESCE(SUM(fat),0) AS fat, COALESCE(SUM(carbs),0) AS carbs "
        "FROM meals WHERE user_id = ? AND day = ?",
        (uid, day),
    )
    burned = await _fetchone(
        "SELECT COALESCE(SUM(calories_burned),0) AS burned, COUNT(*) AS workouts "
        "FROM workouts WHERE user_id = ? AND day = ?",
        (uid, day),
    )
    row["burned"] = burned["burned"]
    row["workouts"] = burned["workouts"]
    return row


async def totals_by_day(uid: int, days: int) -> list[dict]:
    start = (date.fromisoformat(today()) - timedelta(days=days - 1)).isoformat()
    return await _fetchall(
        "SELECT day, SUM(calories) AS calories, SUM(protein) AS protein, "
        "SUM(fat) AS fat, SUM(carbs) AS carbs "
        "FROM meals WHERE user_id = ? AND day >= ? GROUP BY day ORDER BY day",
        (uid, start),
    )


# ---------------- water ----------------

def water_target(user: dict) -> int:
    w = user.get("weight") or 70
    return max(1500, min(4000, int(round(w * 32 / 100.0) * 100)))


async def add_water(uid: int, ml: int, day: str | None = None) -> int:
    d = day or today()
    await _exec(
        "INSERT INTO water_logs (user_id, day, ml) VALUES (?, ?, ?) "
        "ON CONFLICT(user_id, day) DO UPDATE SET ml = MAX(0, ml + ?)",
        (uid, d, max(0, ml), ml),
    )
    return await get_water(uid, d)


async def set_water(uid: int, ml: int, day: str | None = None) -> int:
    d = day or today()
    val = max(0, min(10000, int(ml)))
    await _exec(
        "INSERT INTO water_logs (user_id, day, ml) VALUES (?, ?, ?) "
        "ON CONFLICT(user_id, day) DO UPDATE SET ml = ?",
        (uid, d, val, val),
    )
    return val


async def get_water(uid: int, day: str | None = None) -> int:
    row = await _fetchone(
        "SELECT ml FROM water_logs WHERE user_id = ? AND day = ?", (uid, day or today())
    )
    return int(row["ml"]) if row else 0


# ---------------- workouts & notebook ----------------

async def add_workout(
    uid: int, description: str, duration: int, burned: float, day: str | None = None
) -> int:
    return await _exec(
        "INSERT INTO workouts (user_id, day, description, duration_min, calories_burned) "
        "VALUES (?, ?, ?, ?, ?)",
        (uid, day or today(), description, duration, burned),
    )


async def add_workout_sets(
    uid: int, workout_id: int, exercises: list[dict], day: str | None = None
) -> list[dict]:
    """Сохраняет структурированные подходы в блокнот и возвращает новые рекорды (PR)."""
    d = day or today()
    new_prs: list[dict] = []
    for ex in exercises or []:
        name = str(ex.get("name") or "").strip()[:80]
        if not name:
            continue
        key = _norm_exercise(name)
        try:
            sets = max(1, int(float(ex.get("sets") or 1)))
            reps = max(0, int(float(ex.get("reps") or 0)))
            weight = max(0.0, float(ex.get("weight_kg") or 0))
        except (TypeError, ValueError):
            sets, reps, weight = 1, 0, 0.0

        tonnage = round(sets * reps * weight, 1) if weight > 0 and reps > 0 else 0.0

        prev = await _fetchone(
            "SELECT MAX(weight_kg) AS max_w, MAX(reps) AS max_r, COUNT(*) AS cnt "
            "FROM workout_sets WHERE user_id = ? AND exercise_key = ?",
            (uid, key),
        )
        is_pr = 0
        if prev and prev["cnt"] > 0:
            if weight > 0 and weight > (prev["max_w"] or 0):
                is_pr = 1
            elif weight == 0 and reps > 0 and reps > (prev["max_r"] or 0):
                is_pr = 1

        await _exec(
            "INSERT INTO workout_sets (user_id, workout_id, day, exercise, exercise_key, "
            "sets, reps, weight_kg, tonnage, is_pr) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (uid, workout_id, d, name, key, sets, reps, weight, tonnage, is_pr),
        )
        if is_pr:
            new_prs.append({
                "name": name,
                "sets": sets,
                "reps": reps,
                "weight_kg": weight,
                "prev_w": prev["max_w"] or 0,
                "prev_r": prev["max_r"] or 0,
            })
    return new_prs


async def workout_sets_for_workout(uid: int, workout_id: int) -> list[dict]:
    return await _fetchall(
        "SELECT * FROM workout_sets WHERE user_id = ? AND workout_id = ? ORDER BY id",
        (uid, workout_id),
    )


async def exercise_prs(uid: int, limit: int = 12) -> list[dict]:
    """Лучшие результаты (PR) по каждому упражнению пользователя."""
    return await _fetchall(
        """
        SELECT
            exercise_key,
            MAX(exercise) AS exercise,
            MAX(weight_kg) AS best_weight,
            MAX(reps) AS best_reps,
            MAX(tonnage) AS best_tonnage,
            COUNT(*) AS sessions,
            MAX(day) AS last_day
        FROM workout_sets
        WHERE user_id = ?
        GROUP BY exercise_key
        ORDER BY best_weight DESC, sessions DESC, last_day DESC
        LIMIT ?
        """,
        (uid, limit),
    )


async def recent_workouts(uid: int, limit: int = 10) -> list[dict]:
    rows = await _fetchall(
        "SELECT * FROM workouts WHERE user_id = ? ORDER BY id DESC LIMIT ?", (uid, limit)
    )
    for w in rows:
        w["sets"] = await workout_sets_for_workout(uid, w["id"])
        w["tonnage"] = round(sum(s["tonnage"] for s in w["sets"]), 1)
    return rows


async def workouts_for_day(uid: int, day: str) -> list[dict]:
    rows = await _fetchall(
        "SELECT * FROM workouts WHERE user_id = ? AND day = ? ORDER BY id", (uid, day)
    )
    for w in rows:
        w["sets"] = await workout_sets_for_workout(uid, w["id"])
        w["tonnage"] = round(sum(s["tonnage"] for s in w["sets"]), 1)
    return rows


async def notebook_summary(uid: int, days: int = 30) -> dict:
    start = (date.fromisoformat(today()) - timedelta(days=days - 1)).isoformat()
    wk = await _fetchone(
        "SELECT COUNT(*) AS count, COALESCE(SUM(calories_burned), 0) AS burned, "
        "COALESCE(SUM(duration_min), 0) AS minutes "
        "FROM workouts WHERE user_id = ? AND day >= ?",
        (uid, start),
    )
    st = await _fetchone(
        "SELECT COALESCE(SUM(tonnage), 0) AS tonnage, COALESCE(SUM(sets), 0) AS total_sets, "
        "COALESCE(SUM(is_pr), 0) AS prs "
        "FROM workout_sets WHERE user_id = ? AND day >= ?",
        (uid, start),
    )
    return {
        "workouts": wk["count"],
        "burned": wk["burned"],
        "minutes": wk["minutes"],
        "tonnage": round(st["tonnage"], 1),
        "total_sets": st["total_sets"],
        "prs": st["prs"],
    }


async def delete_workout(uid: int, workout_id: int) -> bool:
    await _exec("DELETE FROM workout_sets WHERE workout_id = ? AND user_id = ?", (workout_id, uid))
    cur = await db().execute("DELETE FROM workouts WHERE id = ? AND user_id = ?", (workout_id, uid))
    await db().commit()
    return cur.rowcount > 0


async def update_workout(
    uid: int,
    workout_id: int,
    description: str,
    duration: int | None = None,
    burned: float | None = None,
    exercises: list[dict] | None = None,
) -> tuple[bool, list[dict]]:
    existing = await _fetchone("SELECT * FROM workouts WHERE id = ? AND user_id = ?", (workout_id, uid))
    if not existing:
        return False, []
    new_desc = description[:500] if description else existing["description"]
    new_dur = existing["duration_min"] if duration is None else max(0, int(duration))
    new_burned = existing["calories_burned"] if burned is None else max(0.0, float(burned))
    await _exec(
        "UPDATE workouts SET description = ?, duration_min = ?, calories_burned = ? "
        "WHERE id = ? AND user_id = ?",
        (new_desc, new_dur, new_burned, workout_id, uid),
    )
    new_prs: list[dict] = []
    if exercises is not None:
        await _exec("DELETE FROM workout_sets WHERE workout_id = ? AND user_id = ?", (workout_id, uid))
        new_prs = await add_workout_sets(uid, workout_id, exercises, day=existing["day"])
    return True, new_prs


async def get_workout_plan(uid: int) -> str:
    row = await _fetchone("SELECT workout_plan FROM users WHERE id = ?", (uid,))
    return (row["workout_plan"] or "").strip() if row else ""


async def set_workout_plan(uid: int, plan_text: str) -> None:
    await update_user(uid, workout_plan=(plan_text or "").strip()[:3500])


async def repeat_last_workout(uid: int) -> tuple[dict | None, list[dict]]:
    """Копирует последнюю тренировку (включая подходы) на сегодня. Возвращает (workout, new_prs)."""
    recent = await recent_workouts(uid, 1)
    if not recent:
        return None, []
    last = recent[0]
    wid = await add_workout(uid, last["description"], last["duration_min"], last["calories_burned"])
    exercises = [
        {"name": s["exercise"], "sets": s["sets"], "reps": s["reps"], "weight_kg": s["weight_kg"]}
        for s in last.get("sets") or []
    ]
    new_prs = await add_workout_sets(uid, wid, exercises) if exercises else []
    copied = (await recent_workouts(uid, 1))[0]
    return copied, new_prs


# ---------------- favorite meals (free 1-tap) ----------------

async def add_favorite_meal(
    uid: int, description: str, kcal: float, p: float, f: float, c: float
) -> int:
    return await _exec(
        "INSERT INTO favorite_meals (user_id, description, calories, protein, fat, carbs) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (uid, description[:120], kcal, p, f, c),
    )


async def get_favorite_meals(uid: int, limit: int = 12) -> list[dict]:
    return await _fetchall(
        "SELECT * FROM favorite_meals WHERE user_id = ? ORDER BY id DESC LIMIT ?", (uid, limit)
    )


async def get_favorite_meal(uid: int, fav_id: int) -> dict | None:
    return await _fetchone(
        "SELECT * FROM favorite_meals WHERE id = ? AND user_id = ?", (fav_id, uid)
    )


async def delete_favorite_meal(uid: int, fav_id: int) -> None:
    await _exec("DELETE FROM favorite_meals WHERE id = ? AND user_id = ?", (fav_id, uid))


# ---------------- streaks & lifetime stats ----------------

async def user_streak(uid: int) -> int:
    """Количество дней подряд (включая сегодня или вчера), когда велась запись еды или тренировок."""
    rows = await _fetchall(
        "SELECT DISTINCT day FROM ("
        "SELECT day FROM meals WHERE user_id = ? "
        "UNION SELECT day FROM workouts WHERE user_id = ? "
        "UNION SELECT day FROM water_logs WHERE user_id = ? AND ml > 0"
        ") ORDER BY day DESC LIMIT 90",
        (uid, uid, uid),
    )
    days = {r["day"] for r in rows}
    if not days:
        return 0
    cur = date.fromisoformat(today())
    if cur.isoformat() not in days:
        cur -= timedelta(days=1)
        if cur.isoformat() not in days:
            return 0
    streak = 0
    while cur.isoformat() in days:
        streak += 1
        cur -= timedelta(days=1)
    return streak


async def lifetime_stats(uid: int) -> dict:
    wk = await _fetchone("SELECT COUNT(*) AS n FROM workouts WHERE user_id = ?", (uid,))
    st = await _fetchone(
        "SELECT COALESCE(SUM(tonnage), 0) AS ton, COALESCE(SUM(is_pr), 0) AS prs "
        "FROM workout_sets WHERE user_id = ?",
        (uid,),
    )
    return {
        "workouts": wk["n"],
        "tonnage": round(st["ton"], 1),
        "prs": st["prs"],
        "streak": await user_streak(uid),
    }


# ---------------- weight ----------------

async def add_weight(uid: int, weight: float, day: str | None = None) -> None:
    d = day or today()
    await _exec("DELETE FROM weights WHERE user_id = ? AND day = ?", (uid, d))
    await _exec("INSERT INTO weights (user_id, day, weight) VALUES (?, ?, ?)", (uid, d, weight))
    await update_user(uid, weight=weight)


async def weight_history(uid: int, limit: int = 14) -> list[dict]:
    rows = await _fetchall(
        "SELECT day, weight FROM weights WHERE user_id = ? ORDER BY day DESC LIMIT ?", (uid, limit)
    )
    return list(reversed(rows))


# ---------------- persistent per-user AI chat & memory ----------------

async def add_chat_message(uid: int, role: str, content: str) -> None:
    await _exec(
        "INSERT INTO chat_messages (user_id, role, content) VALUES (?, ?, ?)",
        (uid, role, content[:4000]),
    )
    # Храним последние 40 сообщений на пользователя, чтобы база не разрасталась
    await _exec(
        "DELETE FROM chat_messages WHERE user_id = ? AND id NOT IN ("
        "SELECT id FROM chat_messages WHERE user_id = ? ORDER BY id DESC LIMIT 40)",
        (uid, uid),
    )


async def recent_chat_messages(uid: int, limit: int = 14) -> list[dict]:
    rows = await _fetchall(
        "SELECT role, content FROM chat_messages WHERE user_id = ? ORDER BY id DESC LIMIT ?",
        (uid, limit),
    )
    return list(reversed(rows))


async def clear_chat_history(uid: int) -> None:
    await _exec("DELETE FROM chat_messages WHERE user_id = ?", (uid,))


async def get_user_memories(uid: int, limit: int = 25) -> list[dict]:
    return await _fetchall(
        "SELECT id, category, fact, updated_at FROM user_memory "
        "WHERE user_id = ? ORDER BY id DESC LIMIT ?",
        (uid, limit),
    )


async def upsert_user_memory(uid: int, category: str, fact: str) -> bool:
    """Добавляет факт о пользователе, если такого ещё нет. Возвращает True если добавлен."""
    clean = " ".join(fact.strip().split())[:220]
    cat = (category or "note").strip().lower()[:30]
    if not clean:
        return False
    existing = await get_user_memories(uid, limit=40)
    low = clean.lower()
    for m in existing:
        if m["fact"].lower() == low or low in m["fact"].lower():
            return False
    await _exec(
        "INSERT INTO user_memory (user_id, category, fact) VALUES (?, ?, ?)",
        (uid, cat, clean),
    )
    return True


async def delete_user_memory(uid: int, mem_id: int) -> None:
    await _exec("DELETE FROM user_memory WHERE id = ? AND user_id = ?", (mem_id, uid))


async def clear_user_memories(uid: int) -> None:
    await _exec("DELETE FROM user_memory WHERE user_id = ?", (uid,))


# ---------------- AI usage ----------------

async def ai_used(uid: int) -> int:
    row = await _fetchone("SELECT count FROM ai_usage WHERE user_id = ? AND day = ?", (uid, today()))
    return row["count"] if row else 0


async def ai_inc(uid: int) -> None:
    await _exec(
        "INSERT INTO ai_usage (user_id, day, count) VALUES (?, ?, 1) "
        "ON CONFLICT(user_id, day) DO UPDATE SET count = count + 1",
        (uid, today()),
    )


# ---------------- payments ----------------

async def add_payment(uid: int, charge_id: str, plan: str, amount: int) -> None:
    await _exec(
        "INSERT OR IGNORE INTO payments (user_id, charge_id, plan, amount) VALUES (?, ?, ?, ?)",
        (uid, charge_id, plan, amount),
    )


async def get_payment(charge_id: str) -> dict | None:
    return await _fetchone("SELECT * FROM payments WHERE charge_id = ?", (charge_id,))


async def mark_refunded(charge_id: str) -> None:
    await _exec("UPDATE payments SET refunded = 1 WHERE charge_id = ?", (charge_id,))


async def users_without_meals_today() -> list[int]:
    rows = await _fetchall(
        "SELECT id FROM users WHERE reminders = 1 AND cal_target IS NOT NULL "
        "AND id NOT IN (SELECT DISTINCT user_id FROM meals WHERE day = ?)",
        (today(),),
    )
    return [r["id"] for r in rows]


async def admin_stats() -> dict:
    now = utcnow().isoformat()
    users = await _fetchone("SELECT COUNT(*) AS n FROM users")
    premium = await _fetchone("SELECT COUNT(*) AS n FROM users WHERE premium_until > ?", (now,))
    pays = await _fetchone(
        "SELECT COUNT(*) AS n, COALESCE(SUM(amount),0) AS stars FROM payments WHERE refunded = 0"
    )
    active = await _fetchone(
        "SELECT COUNT(DISTINCT user_id) AS n FROM meals WHERE day = ?", (today(),)
    )
    return {
        "users": users["n"],
        "premium": premium["n"],
        "payments": pays["n"],
        "stars": pays["stars"],
        "active_today": active["n"],
    }
