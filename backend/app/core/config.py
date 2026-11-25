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


@lru_cache
def get_settings() -> Settings:
    return Settings()
