from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_session
from app.schemas import LoadTestStartRequest, LoadTestStatusResponse
from app.services.load_test_service import get_load_test_status, start_load_test


router = APIRouter(prefix="/admin/load-test", tags=["load-test"])


@router.post("/start", response_model=LoadTestStatusResponse)
async def trigger_load_test(
    request: LoadTestStartRequest | None = None,
    session: AsyncSession = Depends(get_session),
) -> LoadTestStatusResponse:
    try:
        return await start_load_test(session, request or LoadTestStartRequest())
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/status", response_model=LoadTestStatusResponse)
async def load_test_status() -> LoadTestStatusResponse:
    return await get_load_test_status()
