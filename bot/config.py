import os
from dataclasses import dataclass, field
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

load_dotenv()


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except ValueError:
        return default


def _detect_proxy() -> str:
    explicit = os.getenv("PROXY", "").strip()
    if explicit:
        return explicit
    try:
        from urllib.request import getproxies_registry

        proxies = getproxies_registry()
        return proxies.get("https") or proxies.get("http") or ""
    except Exception:  # noqa: BLE001
        return ""


@dataclass(frozen=True)
class Config:
    bot_token: str = os.getenv("BOT_TOKEN", "")
    admin_ids: set[int] = field(
        default_factory=lambda: {
            int(x) for x in os.getenv("ADMIN_IDS", "").replace(" ", "").split(",") if x.isdigit()
        }
    )

    ai_api_key: str = os.getenv("AI_API_KEY", "")
    ai_base_url: str = os.getenv("AI_BASE_URL", "https://api.openai.com/v1")
    ai_model: str = os.getenv("AI_MODEL", "gpt-4o-mini")

    free_ai_per_day: int = _int("FREE_AI_PER_DAY", 3)
    premium_ai_per_day: int = _int("PREMIUM_AI_PER_DAY", 200)
    trial_days: int = _int("TRIAL_DAYS", 3)

    # plan_id -> (days, stars, title)
    plans: dict = field(
        default_factory=lambda: {
            "1m": (30, _int("PRICE_1M", 150), "1 месяц"),
            "3m": (90, _int("PRICE_3M", 390), "3 месяца"),
            "12m": (365, _int("PRICE_12M", 1290), "12 месяцев"),
        }
    )

    tz: ZoneInfo = field(default_factory=lambda: ZoneInfo(os.getenv("TZ", "Europe/Moscow")))
    db_path: str = os.getenv("DB_PATH", "fitcoach.db")
    # Прокси для Telegram и ИИ, например http://user:pass@host:port (или автоподхват системного прокси Windows)
    proxy: str = field(default_factory=_detect_proxy)


config = Config()
