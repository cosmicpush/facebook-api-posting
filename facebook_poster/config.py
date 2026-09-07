import os
from dataclasses import dataclass
from typing import Optional

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - optional dependency
    load_dotenv = None


@dataclass(frozen=True)
class Settings:
    facebook_page_access_token: str
    facebook_page_id: str
    graph_api_version: str
    bucket: str
    object_prefix: Optional[str]
    b2_key_id: str
    b2_application_key: str
    quotes_json_path: str
    presign_expiration_seconds: int
    quotes_low_watermark: int
    telegram_bot_token: Optional[str]
    telegram_chat_id: Optional[str]


def _get_env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


def load_settings() -> Settings:
    if load_dotenv:
        load_dotenv()

    presign_expiration_seconds = int(
        os.environ.get("FACEBOOK_PRESIGN_EXPIRATION_SECONDS", "900")
    )
    # This store is consume-once, so it needs topping up. Warn before it runs dry.
    quotes_low_watermark = int(os.environ.get("QUOTES_LOW_WATERMARK", "50"))

    return Settings(
        facebook_page_access_token=_get_env("FACEBOOK_PAGE_ACCESS_TOKEN"),
        facebook_page_id=_get_env("FACEBOOK_PAGE_ID"),
        graph_api_version=os.environ.get("FACEBOOK_GRAPH_API_VERSION", "v25.0"),
        bucket=_get_env("B2_BUCKET"),
        object_prefix=os.environ.get("B2_PREFIX") or None,
        b2_key_id=_get_env("B2_KEY_ID"),
        b2_application_key=_get_env("B2_APPLICATION_KEY"),
        quotes_json_path=_get_env("QUOTES_JSON_PATH"),
        presign_expiration_seconds=presign_expiration_seconds,
        quotes_low_watermark=quotes_low_watermark,
        telegram_bot_token=os.environ.get("TELEGRAM_BOT_TOKEN") or None,
        telegram_chat_id=os.environ.get("TELEGRAM_CHAT_ID") or None,
    )
