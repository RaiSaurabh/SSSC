from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent.parent


@dataclass(slots=True)
class Settings:
    app_name: str = os.getenv("APP_NAME", "PET Admit Card Portal")
    debug: bool = os.getenv("DEBUG", "false").lower() == "true"
    database_url: str = os.getenv(
        "DATABASE_URL",
        f"sqlite+aiosqlite:///{(PROJECT_ROOT / 'admit_card.db').as_posix()}",
    )
    allowed_origins: str = os.getenv(
        "ALLOWED_ORIGINS",
        "http://localhost:8000,http://127.0.0.1:8000",
    )
    website_url: str = os.getenv("WEBSITE_URL", "https://pet.upsssc.gov.in")
    advertisement_number: str = os.getenv("ADVERTISEMENT_NUMBER", "01-EXAM/2025")
    exam_name: str = os.getenv("EXAM_NAME", "PRELIMINARY ELIGIBILITY TEST (PET) - 2025")
    time_zone: str = os.getenv("TIME_ZONE", "Asia/Kolkata")
    db_startup_max_attempts: int = int(os.getenv("DB_STARTUP_MAX_ATTEMPTS", "20"))
    db_startup_retry_delay_seconds: float = float(os.getenv("DB_STARTUP_RETRY_DELAY_SECONDS", "3"))
    db_pool_size: int = int(os.getenv("DB_POOL_SIZE", "2"))
    db_max_overflow: int = int(os.getenv("DB_MAX_OVERFLOW", "1"))
    db_pool_recycle_seconds: int = int(os.getenv("DB_POOL_RECYCLE_SECONDS", "1800"))
    pregenerated_pdf_dir: str = os.getenv(
        "PREGENERATED_PDF_DIR",
        str(PROJECT_ROOT / "pre_generated_admit_cards"),
    )
    admit_card_filename_secret: str = os.getenv(
        "ADMIT_CARD_FILENAME_SECRET",
        "demo-admit-card-secret-change-in-production",
    )
    generation_batch_size: int = int(os.getenv("GENERATION_BATCH_SIZE", "25"))
    generation_parallelism: int = int(os.getenv("GENERATION_PARALLELISM", "4"))
    generation_max_attempts: int = int(os.getenv("GENERATION_MAX_ATTEMPTS", "3"))
    generation_poll_seconds: float = float(os.getenv("GENERATION_POLL_SECONDS", "5"))
    generation_stale_after_seconds: int = int(os.getenv("GENERATION_STALE_AFTER_SECONDS", "300"))
    load_test_internal_base_url: str = os.getenv("LOAD_TEST_INTERNAL_BASE_URL", "http://127.0.0.1:8000")

    @property
    def allowed_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.allowed_origins.split(",") if origin.strip()]


settings = Settings()
