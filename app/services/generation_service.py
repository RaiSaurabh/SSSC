from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import async_session_factory
from app.models import AdmitCardGenerationItem, AdmitCardGenerationJob, Candidate
from app.schemas import CandidatePayload, GenerationStatusResponse
from app.services.admit_card_store import (
    build_admit_card_view_response,
    build_pregenerated_json_path,
    write_admit_card_json,
)


logger = logging.getLogger("admit_card_app")


def _utcnow() -> datetime:
    return datetime.now(ZoneInfo("UTC"))


def _format_runtime(runtime_seconds: float) -> str:
    total_seconds = max(int(runtime_seconds), 0)
    hours, remainder = divmod(total_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    if hours:
        return f"{hours}h {minutes}m {seconds}s"
    if minutes:
        return f"{minutes}m {seconds}s"
    return f"{seconds}s"


def _write_json(path: Path, payload: CandidatePayload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    write_admit_card_json(path, build_admit_card_view_response(payload))


async def get_latest_job(session: AsyncSession) -> AdmitCardGenerationJob | None:
    result = await session.execute(
        select(AdmitCardGenerationJob).order_by(AdmitCardGenerationJob.id.desc()).limit(1)
    )
    return result.scalar_one_or_none()


async def start_generation_job(session: AsyncSession) -> AdmitCardGenerationJob:
    existing = await session.execute(
        select(AdmitCardGenerationJob)
        .where(AdmitCardGenerationJob.status.in_(["queued", "running"]))
        .order_by(AdmitCardGenerationJob.id.desc())
        .limit(1)
    )
    active_job = existing.scalar_one_or_none()
    if active_job is not None:
        return active_job

    result = await session.execute(select(Candidate.roll_number).order_by(Candidate.roll_number))
    roll_numbers = result.scalars().all()

    job = AdmitCardGenerationJob(
        status="queued",
        total_candidates=len(roll_numbers),
        completed_count=0,
        failed_count=0,
    )
    session.add(job)
    await session.flush()

    session.add_all(
        [
            AdmitCardGenerationItem(job_id=job.id, roll_number=roll_number, status="pending")
            for roll_number in roll_numbers
        ]
    )
    await session.commit()
    await session.refresh(job)
    logger.info("Created generation job id=%s with %s candidates", job.id, job.total_candidates)
    return job


async def resume_generation_job(session: AsyncSession) -> AdmitCardGenerationJob | None:
    job = await get_latest_job(session)
    if job is None:
        return None

    if job.status == "completed":
        return job

    stale_before = _utcnow() - timedelta(seconds=settings.generation_stale_after_seconds)
    result = await session.execute(
        select(AdmitCardGenerationItem).where(
            AdmitCardGenerationItem.job_id == job.id,
            or_(
                AdmitCardGenerationItem.status == "failed",
                (AdmitCardGenerationItem.status == "processing") & (AdmitCardGenerationItem.updated_at < stale_before),
            ),
            AdmitCardGenerationItem.attempt_count < settings.generation_max_attempts,
        )
    )
    for item in result.scalars():
        item.status = "pending"
        item.last_error = None

    if job.status != "running":
        job.status = "queued"
        job.finished_at = None

    await session.commit()
    await session.refresh(job)
    return job


async def get_generation_status(session: AsyncSession) -> GenerationStatusResponse:
    job = await get_latest_job(session)
    if job is None:
        return GenerationStatusResponse(job=None)

    pending_count = await session.scalar(
        select(func.count()).select_from(AdmitCardGenerationItem).where(
            AdmitCardGenerationItem.job_id == job.id,
            AdmitCardGenerationItem.status == "pending",
        )
    )
    processing_count = await session.scalar(
        select(func.count()).select_from(AdmitCardGenerationItem).where(
            AdmitCardGenerationItem.job_id == job.id,
            AdmitCardGenerationItem.status == "processing",
        )
    )
    failed_result = await session.execute(
        select(AdmitCardGenerationItem.roll_number)
        .where(
            AdmitCardGenerationItem.job_id == job.id,
            AdmitCardGenerationItem.status == "failed",
        )
        .order_by(AdmitCardGenerationItem.roll_number)
        .limit(25)
    )
    runtime_seconds: float | None = None
    runtime_human: str | None = None
    if job.started_at is not None:
        finished_at = job.finished_at or _utcnow()
        runtime_seconds = max((finished_at - job.started_at).total_seconds(), 0.0)
        runtime_human = _format_runtime(runtime_seconds)
    return GenerationStatusResponse(
        job={
            "id": job.id,
            "status": job.status,
            "total_candidates": job.total_candidates,
            "completed_count": job.completed_count,
            "failed_count": job.failed_count,
            "created_at": job.created_at,
            "started_at": job.started_at,
            "finished_at": job.finished_at,
            "runtime_seconds": runtime_seconds,
            "runtime_human": runtime_human,
        },
        pending_count=pending_count or 0,
        processing_count=processing_count or 0,
        failed_roll_numbers=list(failed_result.scalars()),
    )


async def _claim_batch(session: AsyncSession, job_id: int) -> list[AdmitCardGenerationItem]:
    stale_before = _utcnow() - timedelta(seconds=settings.generation_stale_after_seconds)
    result = await session.execute(
        select(AdmitCardGenerationItem)
        .where(
            AdmitCardGenerationItem.job_id == job_id,
            or_(
                AdmitCardGenerationItem.status == "pending",
                (AdmitCardGenerationItem.status == "processing") & (AdmitCardGenerationItem.updated_at < stale_before),
            ),
            AdmitCardGenerationItem.attempt_count < settings.generation_max_attempts,
        )
        .order_by(AdmitCardGenerationItem.id)
        .limit(settings.generation_batch_size)
        .with_for_update(skip_locked=True)
    )
    items = list(result.scalars())
    for item in items:
        item.status = "processing"
        item.attempt_count += 1
        item.last_error = None
    await session.commit()
    return items


async def _refresh_job_counts(session: AsyncSession, job: AdmitCardGenerationJob) -> None:
    completed_count = await session.scalar(
        select(func.count()).select_from(AdmitCardGenerationItem).where(
            AdmitCardGenerationItem.job_id == job.id,
            AdmitCardGenerationItem.status == "completed",
        )
    )
    failed_count = await session.scalar(
        select(func.count()).select_from(AdmitCardGenerationItem).where(
            AdmitCardGenerationItem.job_id == job.id,
            AdmitCardGenerationItem.status == "failed",
        )
    )
    pending_count = await session.scalar(
        select(func.count()).select_from(AdmitCardGenerationItem).where(
            AdmitCardGenerationItem.job_id == job.id,
            AdmitCardGenerationItem.status.in_(["pending", "processing"]),
        )
    )
    job.completed_count = completed_count or 0
    job.failed_count = failed_count or 0
    if pending_count == 0:
        job.status = "completed" if job.failed_count == 0 else "completed_with_errors"
        job.finished_at = _utcnow()
    else:
        job.status = "running"
        if job.started_at is None:
            job.started_at = _utcnow()
    await session.commit()


async def process_generation_once() -> bool:
    async with async_session_factory() as session:
        job = await get_latest_job(session)
        if job is None or job.status == "completed":
            return False

        if job.status == "queued":
            job.status = "running"
            job.started_at = _utcnow()
            await session.commit()
            await session.refresh(job)

        items = await _claim_batch(session, job.id)
        if not items:
            await _refresh_job_counts(session, job)
            return False

        roll_numbers = [item.roll_number for item in items]
        candidate_result = await session.execute(
            select(Candidate).where(Candidate.roll_number.in_(roll_numbers))
        )
        candidates_by_roll_number = {
            candidate.roll_number: candidate
            for candidate in candidate_result.scalars()
        }

        semaphore = asyncio.Semaphore(max(settings.generation_parallelism, 1))

        async def process_item(item: AdmitCardGenerationItem) -> tuple[str, str, str | None]:
            candidate = candidates_by_roll_number.get(item.roll_number)
            if candidate is None:
                raise ValueError(f"Candidate {item.roll_number} not found")

            payload = CandidatePayload.model_validate(candidate)
            output_path = build_pregenerated_json_path(
                candidate.roll_number,
                candidate.date_of_birth.isoformat(),
            )

            async with semaphore:
                await asyncio.to_thread(_write_json, output_path, payload)

            return item.roll_number, str(output_path), None

        generation_results = await asyncio.gather(
            *(process_item(item) for item in items),
            return_exceptions=True,
        )

        for item, result in zip(items, generation_results, strict=False):
            if isinstance(result, Exception):
                item.status = "failed"
                item.last_error = str(result)[:500]
                logger.exception("Failed to generate admit card for roll_number=%s", item.roll_number)
            else:
                _, pdf_path, _ = result
                item.status = "completed"
                item.pdf_path = pdf_path
                item.last_error = None

        await session.commit()

        await _refresh_job_counts(session, job)
        return True


async def generation_worker_loop() -> None:
    logger.info("Generation worker started")
    while True:
        processed = await process_generation_once()
        if not processed:
            await asyncio.sleep(settings.generation_poll_seconds)
