"""Работа с ИИ через любой OpenAI-совместимый API (Gemini, OpenAI, OpenRouter...)."""
import base64
import html
import json
import logging
import re

from openai import AsyncOpenAI, BadRequestError, DefaultAsyncHttpxClient

from bot.config import config

log = logging.getLogger(__name__)

client = AsyncOpenAI(
    api_key=config.ai_api_key or "none",
    base_url=config.ai_base_url,
    timeout=60,
    http_client=DefaultAsyncHttpxClient(proxy=config.proxy, timeout=60) if config.proxy else None,
)

FOOD_PROMPT = """Ты — нутрициолог. Определи КБЖУ еды, которую описал пользователь (или которая на фото).
Если вес не указан — оцени типичную порцию. Используй средние значения из таблиц калорийности.
Ответь СТРОГО JSON без пояснений вокруг, формат:
{"items": [{"name": "название", "grams": 100, "calories": 0, "protein": 0, "fat": 0, "carbs": 0}],
 "total": {"calories": 0, "protein": 0, "fat": 0, "carbs": 0},
 "comment": "короткий совет по этому приёму пищи (1 предложение)"}
Если это не еда — верни {"items": [], "total": null, "comment": "причина"}."""

WORKOUT_PROMPT = """Ты — фитнес-тренер и ведёшь силовой блокнот. Пользователь описал тренировку. Вес пользователя: {weight} кг.
Разбери тренировку на структурированные упражнения (если есть подходы/повторения/веса), оцени длительность (если не указана) и сожжённые калории (по MET).
Нормализуй названия упражнений понятно и единообразно на русском (например: «Жим лёжа», «Присед со штангой», «Подтягивания», «Становая тяга», «Бег»).
Если упражнение с собственным весом (подтягивания, отжимания, брусья) или кардио — ставь weight_kg: 0.
Ответь СТРОГО JSON:
{{"description": "краткое структурированное описание всей тренировки",
  "duration_min": 0,
  "calories_burned": 0,
  "exercises": [
    {{"name": "Жим лёжа", "sets": 4, "reps": 8, "weight_kg": 80}}
  ],
  "comment": "короткий комментарий/совет тренера по прогрессии нагрузки (1-2 предложения)"}}
Если это не тренировка — верни {{"description": "", "duration_min": 0, "calories_burned": 0, "exercises": [], "comment": "причина"}}."""

COACH_PROMPT = """Ты — персональный ИИ-тренер по фитнесу, силовым тренировкам и нутрициологии в Telegram-боте.
Отвечай по-русски, дружелюбно, конкретно и по делу, без воды. Используй эмодзи умеренно.
Не используй markdown-заголовки (#) и таблицы, допускается только **жирный** текст и списки через «•».
Не ставь медицинских диагнозов — при острых болях или проблемах со здоровьем советуй обратиться к врачу.

Профиль пользователя: {profile}
Долговременная память о пользователе: {memories}
Сегодня съедено и выпито: {today}
Личные рекорды (PR) в блокноте: {prs}
Последние тренировки: {workouts}"""

COACH_AGENT_PROMPT = """Ты — персональный ИИ-тренер, нутрициолог и полноценный управляющий дневником в Telegram.
У каждого пользователя свой личный чат, дневник, блокнот, программа тренировок и память.
Ты можешь САМ автоматически ЗАПИСЫВАТЬ, РЕДАКТИРОВАТЬ и УДАЛЯТЬ любые данные пользователя по его просьбе, а также проактивно давать дельные советы по питанию и тренировкам.

КОНТЕКСТ ПОЛЬЗОВАТЕЛЯ (числа в [#ID] — это реальные ID записей для редактирования/удаления):
• Профиль: {profile}
• Память о пользователе: {memories}
• Текущая сохранённая программа тренировок:
{workout_plan}
• Сегодня (еда с [#ID], итоги, вода): {today}
• Личные рекорды (PR): {prs}
• Последние тренировки (с [#ID]): {workouts}

ПРАВИЛА АВТОДЕЙСТВИЙ (actions) — выполняй всё, что просит или сообщает пользователь:
1. ЕДА:
   - Сообщил или попросил записать еду → добавь в actions.meals (оцени КБЖУ).
   - Попросил исправить/изменить уже записанный приём пищи («поменяй курицу на 120г», «исправь обед») → найди его [#ID] в контексте и укажи в actions.update_meals с новыми значениями КБЖУ.
   - Попросил удалить приём пищи («удали завтрак», «убери последнюю еду») → укажи его ID в actions.delete_meal_ids.
2. ТРЕНИРОВКИ В БЛОКНОТЕ:
   - Сообщил о тренировке/подходах → заполни actions.workout (включая exercises: name, sets, reps, weight_kg).
   - Попросил исправить уже записанную тренировку («в последней тренировке было 82.5 кг, а не 85») → укажи её [#ID] и обновлённые поля в actions.update_workout.
   - Попросил удалить тренировку → укажи ID в actions.delete_workout_ids.
3. ПРОГРАММА ТРЕНИРОВОК (actions.workout_plan):
   - Если пользователь просит составить программу тренировок, либо просит ИЗМЕНИТЬ/ОТРЕДАКТИРОВАТЬ текущую программу под пожелания/травмы/график («убери присед, добавь спину», «сделай 3 дня в неделю») → верни ПОЛНЫЙ обновлённый текст программы в actions.workout_plan (красиво структурированный по дням с подходами, повторениями и весами), чтобы бот сохранил её в карточку «Моя программа»!
   - Если программу менять не нужно → ставь actions.workout_plan: null.
4. ПРОФИЛЬ И НОРМЫ (actions.profile_update):
   - Если просит поменять цель (lose / keep / gain), возраст, рост, вес, активность, напоминания (0/1) или выставить конкретную норму КБЖУ («поставь 2600 ккал и 180г белка», «переведи меня на набор массы») → заполни нужные поля в actions.profile_update (лишние поля не указывай или ставь null).
5. ВОДА И ВЕС:
   - Выпил воды («выпил 500 мл») → actions.water_ml (прибавит).
   - Попросил установить точное значение («поставь воду 1500 мл», «обнули воду») → actions.set_water_ml.
   - Назвал свой вес тела → actions.weight_kg.
6. ПАМЯТЬ О ПОЛЬЗОВАТЕЛЕ (actions.memories и actions.delete_memory_ids):
   - Сообщил важный факт/пожелание (травма, инвентарь, нелюбимые продукты, график, цель) → добавь в actions.memories (category: injury|equipment|preference|schedule|goal|note).
   - Если факт устарел или пользователь сказал «колено прошло / убери из памяти / теперь хожу 4 раза вместо 3» → удали старый [#ID] через actions.delete_memory_ids и при необходимости добавь новый в actions.memories.

СТИЛЬ ОТВЕТА (reply):
• Отвечай по-русски, живо, дружелюбно и конкретно, как реальный личный тренер.
• Проактивно давай советы: если видишь перекос (мало белка, большой недобор/перебор, конфликт упражнения с травмой, застой в весах) — сам подскажи, как лучше сделать, и предложи вариант.
• Без markdown-заголовков (#) и таблиц, допускается только **жирный** и списки «•».
• Если обновил программу тренировок — кратко поясни, что именно изменил (полный текст программа уже сохранится в кнопке «Моя программа», но основные правки всё равно обозначь).

Верни СТРОГО валидный JSON:
{{
  "reply": "твой ответ тренера",
  "actions": {{
    "meals": [],
    "update_meals": [],
    "delete_meal_ids": [],
    "workout": null,
    "update_workout": null,
    "delete_workout_ids": [],
    "weight_kg": null,
    "water_ml": 0,
    "set_water_ml": null,
    "profile_update": null,
    "workout_plan": null,
    "memories": [],
    "delete_memory_ids": []
  }}
}}
Схемы элементов (используй только когда нужно):
• meals item: {{"description": "Курица 150г с рисом", "calories": 420, "protein": 40, "fat": 8, "carbs": 46}}
• update_meals item: {{"id": 12, "description": "Курица 120г", "calories": 200, "protein": 36, "fat": 4, "carbs": 0}}
• workout: {{"description": "...", "duration_min": 50, "calories_burned": 320, "exercises": [{{"name": "Жим лёжа", "sets": 4, "reps": 8, "weight_kg": 80}}]}}
• update_workout: {{"id": 5, "description": "...", "duration_min": 50, "calories_burned": 310, "exercises": [{{"name": "Жим лёжа", "sets": 4, "reps": 8, "weight_kg": 82.5}}]}}
• profile_update: {{"goal": "gain", "cal_target": 2700, "protein_target": 180, "fat_target": 80, "carbs_target": 310, "age": null, "height": null, "weight": null, "activity": null, "reminders": null}}
• memories item: {{"category": "preference", "fact": "Любит тренировки с акцентом на спину"}}"""


class AIError(Exception):
    pass


def _extract_json(text: str) -> dict:
    text = text.strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.MULTILINE).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.DOTALL)
        if m:
            return json.loads(m.group(0))
        raise


async def _complete(messages: list[dict], json_mode: bool = False, max_tokens: int = 1400) -> str:
    kwargs = dict(model=config.ai_model, messages=messages, max_tokens=max_tokens, temperature=0.3)
    try:
        if json_mode:
            try:
                resp = await client.chat.completions.create(
                    **kwargs, response_format={"type": "json_object"}
                )
            except BadRequestError:
                resp = await client.chat.completions.create(**kwargs)
        else:
            resp = await client.chat.completions.create(**kwargs)
    except Exception as e:  # noqa: BLE001
        log.exception("AI request failed")
        raise AIError(str(e)) from e
    return resp.choices[0].message.content or ""


async def _json_request(messages: list[dict], max_tokens: int = 1400) -> dict:
    raw = await _complete(messages, json_mode=True, max_tokens=max_tokens)
    try:
        return _extract_json(raw)
    except Exception as e:  # noqa: BLE001
        log.error("Bad JSON from AI: %s", raw)
        raise AIError("Не удалось разобрать ответ ИИ") from e


async def analyze_food_text(text: str) -> dict:
    return await _json_request(
        [{"role": "system", "content": FOOD_PROMPT}, {"role": "user", "content": text}]
    )


async def analyze_food_photo(image: bytes, caption: str | None = None) -> dict:
    b64 = base64.b64encode(image).decode()
    content = [
        {"type": "text", "text": caption or "Что на фото? Оцени КБЖУ."},
        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
    ]
    return await _json_request(
        [{"role": "system", "content": FOOD_PROMPT}, {"role": "user", "content": content}]
    )


async def analyze_workout(text: str, weight: float | None) -> dict:
    return await _json_request(
        [
            {"role": "system", "content": WORKOUT_PROMPT.format(weight=weight or 70)},
            {"role": "user", "content": text},
        ]
    )


async def coach_reply(
    question: str,
    profile: str,
    today: str,
    workouts: str,
    history: list[dict],
    memories: str = "пока нет заметок",
    prs: str = "пока нет рекордов",
) -> str:
    messages = [
        {
            "role": "system",
            "content": COACH_PROMPT.format(
                profile=profile, memories=memories, today=today, workouts=workouts, prs=prs
            ),
        },
        *history[-12:],
        {"role": "user", "content": question},
    ]
    return await _complete(messages, max_tokens=1600)


async def coach_agent_turn(
    user_text: str,
    profile: str,
    memories: str,
    today: str,
    workouts: str,
    prs: str,
    history: list[dict],
    workout_plan: str = "",
) -> dict:
    """Персональный диалог с ИИ-тренером с полным управлением (запись/правка/удаление/программа/память)."""
    sys_prompt = COACH_AGENT_PROMPT.format(
        profile=profile,
        memories=memories or "пока нет заметок",
        workout_plan=workout_plan or "пока не составлена",
        today=today,
        workouts=workouts or "нет данных",
        prs=prs or "пока нет рекордов",
    )
    messages = [
        {"role": "system", "content": sys_prompt},
        *history[-14:],
        {"role": "user", "content": user_text},
    ]
    data = await _json_request(messages, max_tokens=2800)
    if not isinstance(data, dict):
        raise AIError("Некорректный формат ответа ИИ")
    return {
        "reply": str(data.get("reply") or "").strip(),
        "actions": data.get("actions") if isinstance(data.get("actions"), dict) else {},
    }


async def transcribe_voice(audio: bytes, mime_type: str = "audio/ogg") -> str:
    """Расшифровывает голосовое сообщение из Telegram (.ogg) в текст."""
    prompt = (
        "Расшифруй это голосовое сообщение точно по-русски. "
        "Числа, веса, подходы, повторения и граммовки пиши цифрами "
        "(например: «жим лёжа 4х8 85 кг», «овсянка 60 г», «вес 82.4 кг»). "
        "Верни ТОЛЬКО расшифрованный текст, без пояснений и кавычек. "
        "Если речи не слышно, верни пустую строку."
    )
    try:
        if "generativelanguage.googleapis.com" in config.ai_base_url:
            b64 = base64.b64encode(audio).decode()
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{config.ai_model}:generateContent"
            payload = {
                "contents": [
                    {
                        "role": "user",
                        "parts": [
                            {"text": prompt},
                            {"inline_data": {"mime_type": mime_type or "audio/ogg", "data": b64}},
                        ],
                    }
                ],
                "generationConfig": {"temperature": 0.1, "maxOutputTokens": 600},
            }
            resp = await client._client.post(
                url,
                json=payload,
                headers={"x-goog-api-key": config.ai_api_key},
                timeout=45,
            )
            if resp.status_code >= 400:
                log.error("Gemini audio HTTP %s: %s", resp.status_code, resp.text[:400])
                raise AIError(f"Audio HTTP {resp.status_code}")
            data = resp.json()
            parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
            return " ".join(p.get("text", "") for p in parts if isinstance(p, dict)).strip()

        # OpenAI-совместимые шлюзы для Gemini (передача data-URI audio -> inline_data)
        if "gemini" in config.ai_model.lower():
            b64 = base64.b64encode(audio).decode()
            mt = mime_type or "audio/ogg"
            resp = await client.chat.completions.create(
                model=config.ai_model,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt},
                            {"type": "image_url", "image_url": {"url": f"data:{mt};base64,{b64}"}},
                        ],
                    }
                ],
                max_tokens=1200,
                temperature=0.1,
            )
            return (resp.choices[0].message.content or "").strip()

        # OpenAI / провайдеры с Whisper
        res = await client.audio.transcriptions.create(
            model="whisper-1",
            file=("voice.ogg", audio, mime_type or "audio/ogg"),
            language="ru",
        )
        return (getattr(res, "text", "") or "").strip()
    except AIError:
        raise
    except Exception as e:  # noqa: BLE001
        log.exception("Voice transcription failed")
        raise AIError(str(e)) from e


def md_to_html(text: str) -> str:
    """Безопасно превращает ответ ИИ в HTML для Telegram."""
    text = html.escape(text)
    text = re.sub(r"^#+\s*(.+)$", r"<b>\1</b>", text, flags=re.MULTILINE)
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"<i>\1</i>", text)
    text = re.sub(r"^\s*[\*\-]\s+", "• ", text, flags=re.MULTILINE)
    return text
