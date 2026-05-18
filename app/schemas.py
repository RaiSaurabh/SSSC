from __future__ import annotations

import re
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


ROLL_NUMBER_PATTERN = re.compile(r"^[A-Z0-9-]{6,20}$")


class AdmitCardRequest(BaseModel):
    roll_number: str = Field(..., min_length=6, max_length=20)
    date_of_birth: date

    @field_validator("roll_number")
    @classmethod
    def validate_roll_number(cls, value: str) -> str:
        normalized = value.strip().upper().replace(" ", "")

        if not ROLL_NUMBER_PATTERN.fullmatch(normalized):
            raise ValueError("Roll number must be 6-20 characters and contain only letters, numbers, or hyphens.")

        return normalized


class CandidatePayload(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    roll_number: str
    registration_number: str
    name: str
    date_of_birth: date
    gender: str
    father_name: str
    photo_path: str | None = None
    native_of_up: str
    category: str
    center_code: str
    district_name: str
    centre_name: str
    centre_address: str
    exam_date: date
    exam_time: str
    reporting_time: str
    entry_closing_time: str


class AdmitCardViewResponse(BaseModel):
    roll_number: str
    registration_number: str
    name: str
    date_of_birth: str
    gender: str
    father_name: str
    native_of_up: str
    category: str
    center_code: str
    district_name: str
    centre_name: str
    centre_address: str
    exam_date: str
    exam_time: str
    reporting_time: str
    entry_closing_time: str
    exam_name: str
    advertisement_number: str
    website_url: str
    photo_data_url: str | None = None
    print_filename: str


class GenerationJobResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    status: str
    total_candidates: int
    completed_count: int
    failed_count: int
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    runtime_seconds: float | None = None
    runtime_human: str | None = None


class GenerationStatusResponse(BaseModel):
    job: GenerationJobResponse | None
    pending_count: int = 0
    processing_count: int = 0
    failed_roll_numbers: list[str] = Field(default_factory=list)


class LoadTestStageSummary(BaseModel):
    requests: int
    concurrency: int
    success_count: int = 0
    failure_count: int = 0
    success_rate: float = 0.0
    elapsed_seconds: float = 0.0
    requests_per_second: float = 0.0
    mean_latency_ms: float = 0.0
    p95_latency_ms: float = 0.0
    status: str = "pending"


class LoadTestStartRequest(BaseModel):
    stages: list[str] = Field(default_factory=lambda: ["500x25", "1000x50", "1500x100", "2000x150", "3000x200"])
    min_success_rate: float = 99.0
    timeout_seconds: float = 60.0
    candidate_limit: int = 500


class LoadTestStatusResponse(BaseModel):
    status: str
    internal_base_url: str
    candidate_count: int = 0
    min_success_rate: float = 99.0
    started_at: datetime | None = None
    finished_at: datetime | None = None
    current_stage: str | None = None
    best_stable_stage: str | None = None
    best_stable_tps: float | None = None
    last_error: str | None = None
    stages: list[LoadTestStageSummary] = Field(default_factory=list)
