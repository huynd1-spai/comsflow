from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://comsflow:comsflow@localhost:5432/comsflow"
    test_database_url: str | None = None
    jwt_secret: str = "dev-only-change-me"
    jwt_expire_minutes: int = 12 * 60
    allow_register: bool = True
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    upload_dir: str = "uploads"
    frontend_dist: str = "../frontend/dist"  # if it exists, the API also serves the built UI (single-origin deploys / tunnels)
    max_upload_bytes: int = 40 * 1024 * 1024  # SRS NFR-04: 40 MiB
    # Reading photos of the receiving slip. A provider is offered only when set; model lists are comma separated
    # (empty = the default in services/production_slip_ocr.py). The OCR_ prefix keeps unrelated keys out.
    ocr_gemini_api_key: str = ""
    ocr_gemini_models: str = ""
    ocr_openrouter_api_key: str = ""
    ocr_openrouter_models: str = ""
    ocr_claude_api_key: str = ""
    ocr_claude_models: str = ""
    ocr_ollama_url: str = ""  # e.g. http://localhost:11434/v1
    ocr_ollama_models: str = ""
    ocr_custom_name: str = ""  # any other OpenAI-compatible service
    ocr_custom_url: str = ""
    ocr_custom_api_key: str = ""
    ocr_custom_models: str = ""
    # TikToday (third-party TikTok Shop API), read-only. See scripts/tiktoday_check.py.
    tiktoday_api_key: str = ""
    tiktoday_url: str = "https://openapi.tiktoday.vn"


@lru_cache
def get_settings() -> Settings:
    return Settings()
