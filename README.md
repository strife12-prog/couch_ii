# 💪 FitCoach Bot — ИИ-тренер в Telegram

Бот для контроля питания (КБЖУ), дневника тренировок и веса с ИИ-тренером и платной подпиской через **Telegram Stars**.

## Возможности

| Функция | Бесплатно | Премиум |
|---|---|---|
| Расчёт нормы КБЖУ (Миффлин — Сан Жеор) | ✅ | ✅ |
| Ручной ввод КБЖУ `450 30 15 40` | ✅ | ✅ |
| Дневник: итог дня, неделя, вес | ✅ | ✅ |
| Запись тренировок | ✅ | ✅ + расход калорий от ИИ |
| ИИ: КБЖУ по фото / тексту, тренер, планы, меню, анализ недели | 3 запроса/день | без ограничений* |
| Напоминание в 20:00, если день пустой | ✅ | ✅ |

\* мягкий лимит `PREMIUM_AI_PER_DAY` (по умолчанию 200) — защита от злоупотреблений.

Новые пользователи получают пробный Премиум (`TRIAL_DAYS`, по умолчанию 3 дня).

## Запуск

1. Создай бота у [@BotFather](https://t.me/BotFather) → `/newbot`, получи токен.
2. Получи ключ ИИ: [OpenAI](https://platform.openai.com/api-keys) или бесплатный [Gemini](https://aistudio.google.com/apikey).
3. Настрой окружение:

```powershell
cd fitcoach_bot
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
copy .env.example .env   # и заполни BOT_TOKEN, AI_API_KEY, ADMIN_IDS
.\.venv\Scripts\python -m bot
```

### Пример `.env` для Gemini
```
AI_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
AI_MODEL=gemini-3.5-flash-lite
```

## Оплата

Используется валюта **XTR (Telegram Stars)** — для цифровых услуг в Telegram это обязательный способ оплаты, провайдер и ЮKassa не нужны. Звёзды выводятся через [Fragment](https://fragment.com) (раздел *Monetization* бота в @BotFather).

Тарифы и цены — в `.env` (`PRICE_1M`, `PRICE_3M`, `PRICE_12M`).

## Админ-команды (для `ADMIN_IDS`)

- `/stats` — пользователи, премиумы, выручка
- `/give <user_id> <дней>` — выдать премиум вручную
- `/refund <charge_id>` — вернуть Stars (charge_id приходит админу при каждой оплате)

## Структура

```
bot/
├── __main__.py        # запуск, команды, напоминания
├── config.py          # настройки из .env
├── db.py              # SQLite (aiosqlite)
├── ai.py              # OpenAI-совместимый клиент: еда, тренировки, тренер
├── nutrition.py       # расчёт норм и отчёты
├── access.py          # лимиты бесплатного тарифа
├── keyboards.py, states.py, middlewares.py
└── handlers/
    ├── start.py       # онбординг, профиль
    ├── food.py        # запись еды (текст / фото / вручную)
    ├── workouts.py    # тренировки
    ├── stats.py       # сегодня, неделя, вес
    ├── coach.py       # ИИ-тренер
    ├── payments.py    # подписка Stars + админка
    └── fallback.py    # свободный текст → «еда / тренировка / вопрос?»
```

## Для продакшена

- Заменить `MemoryStorage` на `RedisStorage` (состояния не терялись при перезапуске).
- Запускать как службу (systemd / Docker) на VPS.
- Делать бэкап `fitcoach.db`.
