from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_session
from app.schemas import GenerationStatusResponse
from app.services.generation_service import (
    get_generation_status,
    resume_generation_job,
    start_generation_job,
)


router = APIRouter(prefix="/admin/generation", tags=["generation"])


@router.post("/start", response_model=GenerationStatusResponse)
async def start_generation(session: AsyncSession = Depends(get_session)) -> GenerationStatusResponse:
    await start_generation_job(session)
    return await get_generation_status(session)


@router.post("/resume", response_model=GenerationStatusResponse)
async def resume_generation(session: AsyncSession = Depends(get_session)) -> GenerationStatusResponse:
    job = await resume_generation_job(session)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No generation job found to resume.")
    return await get_generation_status(session)


@router.get("/status", response_model=GenerationStatusResponse)
async def generation_status(session: AsyncSession = Depends(get_session)) -> GenerationStatusResponse:
    return await get_generation_status(session)
