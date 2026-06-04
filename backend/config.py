"""Runtime configuration for the TruthLens Python backend."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _load_local_env() -> None:
    """Load backend/.env without adding a runtime dependency on python-dotenv."""
    env_path = Path(__file__).with_name(".env")
    if not env_path.exists():
        return

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_local_env()


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


@dataclass(frozen=True)
class AppConfig:
    host: str = os.getenv("TRUTHLENS_HOST", "127.0.0.1")
    port: int = _env_int("TRUTHLENS_PORT", 3001)
    request_timeout: int = _env_int("TRUTHLENS_REQUEST_TIMEOUT", 6)
    cache_ttl_seconds: int = _env_int("TRUTHLENS_CACHE_TTL", 900)
    max_workers: int = _env_int("TRUTHLENS_MAX_WORKERS", 4)
    news_api_key: str = os.getenv("NEWS_API_KEY", "")
    embedding_model: str = os.getenv(
        "TRUTHLENS_EMBEDDING_MODEL", "all-MiniLM-L6-v2"
    )
    spacy_model: str = os.getenv("TRUTHLENS_SPACY_MODEL", "en_core_web_sm")
    default_low_threshold: float = _env_float("TRUTHLENS_LOW_THRESHOLD", 0.45)
    default_high_threshold: float = _env_float("TRUTHLENS_HIGH_THRESHOLD", 0.72)


CONFIG = AppConfig()
