"""
Application configuration — reads from .env file (if present), falls back to defaults.
Uses pydantic-settings v2 syntax.
"""
from __future__ import annotations

import os
import warnings
from typing import List

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Database
    DATABASE_URL: str = "sqlite:///./vaidh.db"

    # JWT
    SECRET_KEY: str = "dev-secret-key-change-in-production"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    # Encryption — Fernet key (base64-url encoded 32-byte key).
    # If empty at startup we auto-generate one (dev only — not stable across restarts).
    ENCRYPTION_KEY: str = ""

    # Storage
    STORAGE_DIR: str = "./storage"

    # CORS
    CORS_ORIGINS: List[str] = ["http://localhost:3000"]

    @model_validator(mode="after")
    def _ensure_encryption_key(self) -> "Settings":
        if not self.ENCRYPTION_KEY:
            from cryptography.fernet import Fernet
            key = Fernet.generate_key().decode()
            warnings.warn(
                "ENCRYPTION_KEY not set — auto-generated a temporary key. "
                "Files encrypted this session cannot be decrypted after restart. "
                "Set ENCRYPTION_KEY in .env for persistent storage.",
                stacklevel=2,
            )
            object.__setattr__(self, "ENCRYPTION_KEY", key)
        return self


# Singleton — import `settings` everywhere.
settings = Settings()
