from __future__ import annotations

import asyncio
import logging
import mimetypes
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.templating import Jinja2Templates

from app.config import settings
from app.schemas import AdmitCardRequest, AdmitCardViewResponse
from app.services.admit_card_store import build_pregenerated_json_path, load_admit_card_json
from app.services.pdf_generator import build_qr_svg, get_static_appendix_page_count, get_static_appendix_page_image


router = APIRouter(tags=["admit-card"])
logger = logging.getLogger("admit_card_app")
templates = Jinja2Templates(directory=str(Path(__file__).resolve().parent.parent / "templates"))
PHOTO_ASSET_DIR = Path(settings.pregenerated_pdf_dir) / "photo_assets"

def _load_admit_card_view_response(payload: AdmitCardRequest) -> AdmitCardViewResponse:
    json_path = build_pregenerated_json_path(payload.roll_number, payload.date_of_birth.isoformat())
    if not json_path.exists():
        logger.warning(
            "No pre-generated admit card JSON matched roll_number=%s date_of_birth=%s",
            payload.roll_number,
            payload.date_of_birth.isoformat(),
        )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No admit card found for the supplied roll number and date of birth.",
        )
    return load_admit_card_json(json_path)


def _build_view_payload(view_response: AdmitCardViewResponse) -> dict[str, object]:
    view_data = view_response.model_dump()
    view_data["prepared_at"] = datetime.now(ZoneInfo(settings.time_zone)).strftime("%d/%m/%Y %I:%M:%S %p")
    view_data["logo_url"] = "/branding/upsssc-logo"
    view_data["qr_url"] = f"/candidate-qr/{view_response.roll_number}"
    view_data["static_appendix_page_urls"] = [
        f"/static-appendix-page/{page_number}"
        for page_number in range(1, get_static_appendix_page_count() + 1)
    ]
    return view_data


@router.post(
    "/admit-card-data",
    response_model=AdmitCardViewResponse,
    summary="Fetch admit-card data for HTML preview and client-side print",
)
async def admit_card_data(
    payload: AdmitCardRequest,
    request: Request,
) -> AdmitCardViewResponse:
    logger.info(
        "HTML admit card JSON lookup requested for roll_number=%s date_of_birth=%s client=%s",
        payload.roll_number,
        payload.date_of_birth.isoformat(),
        request.client.host if request.client else "unknown",
    )
    return _load_admit_card_view_response(payload)


@router.get(
    "/admit-card/view",
    response_class=HTMLResponse,
    summary="Render the admit card as a print-ready HTML page",
)
async def admit_card_view(
    request: Request,
    roll_number: str,
    date_of_birth: str,
) -> HTMLResponse:
    try:
        payload = AdmitCardRequest(roll_number=roll_number, date_of_birth=date_of_birth)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    view_response = _load_admit_card_view_response(payload)
    context = {
        "request": request,
        "admit_card": _build_view_payload(view_response),
    }
    return templates.TemplateResponse(request=request, name="admit_card.html", context=context)


@router.get(
    "/candidate-photo-asset/{filename}",
    summary="Serve a pre-generated candidate photo asset without DB lookup",
)
async def candidate_photo_asset(filename: str) -> FileResponse:
    safe_name = Path(filename).name
    asset_path = PHOTO_ASSET_DIR / safe_name
    if not asset_path.exists() or not asset_path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Candidate photo asset not found.")

    media_type = mimetypes.guess_type(asset_path.name)[0] or "image/jpeg"
    return FileResponse(
        asset_path,
        media_type=media_type,
        headers={"Cache-Control": "public, max-age=86400, immutable"},
    )


@router.get(
    "/candidate-qr/{roll_number}",
    summary="Generate the candidate QR at HTML render time",
)
async def candidate_qr(roll_number: str) -> Response:
    return Response(
        content=build_qr_svg(roll_number),
        media_type="image/svg+xml",
        headers={"Cache-Control": "public, max-age=86400, immutable"},
    )


@router.get(
    "/static-appendix-page/{page_number}",
    summary="Serve a static appendix page as an image for the HTML admit-card view",
)
async def static_appendix_page(page_number: int) -> Response:
    try:
        image_bytes = await asyncio.to_thread(get_static_appendix_page_image, page_number)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except IndexError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return Response(
        content=image_bytes,
        media_type="image/png",
        headers={"Cache-Control": "public, max-age=86400, immutable"},
    )
