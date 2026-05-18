from __future__ import annotations

import json
import mimetypes
from pathlib import Path

from PIL import Image, ImageOps

from app.config import settings
from app.schemas import AdmitCardViewResponse, CandidatePayload
from app.services.pdf_generator import build_secure_dob_token, resolve_candidate_photo_path


def build_secure_admit_card_json_filename(roll_number: str, date_of_birth: str) -> str:
    token = build_secure_dob_token(roll_number, date_of_birth)
    return f"admit_card_{roll_number}_{token}.json"


def build_pregenerated_json_path(roll_number: str, date_of_birth: str) -> Path:
    return Path(settings.pregenerated_pdf_dir) / build_secure_admit_card_json_filename(roll_number, date_of_birth)


def _build_photo_asset_path(source_path: Path) -> Path:
    return Path(settings.pregenerated_pdf_dir) / "photo_assets" / f"{source_path.stem}.jpg"


def _ensure_optimized_photo_asset(source_path: Path) -> Path:
    optimized_path = _build_photo_asset_path(source_path)
    if optimized_path.exists():
        return optimized_path

    optimized_path.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(source_path) as source_image:
        image = ImageOps.exif_transpose(source_image).convert("RGB")
        image.thumbnail((240, 320), Image.Resampling.LANCZOS)
        image.save(optimized_path, format="JPEG", quality=62, optimize=True, progressive=True)
    return optimized_path


def _build_photo_asset_url(photo_path: str | None) -> str | None:
    resolved = resolve_candidate_photo_path(photo_path)
    if resolved is None:
        return None

    optimized_path = _ensure_optimized_photo_asset(resolved)
    media_type, _ = mimetypes.guess_type(optimized_path.name)
    return f"/candidate-photo-asset/{optimized_path.name}?type={media_type or 'image/jpeg'}"


def build_admit_card_view_response(
    candidate: CandidatePayload,
) -> AdmitCardViewResponse:
    return AdmitCardViewResponse(
        roll_number=candidate.roll_number,
        registration_number=candidate.registration_number,
        name=candidate.name,
        date_of_birth=candidate.date_of_birth.strftime("%d/%m/%Y"),
        gender=candidate.gender,
        father_name=candidate.father_name,
        native_of_up=candidate.native_of_up,
        category=candidate.category,
        center_code=candidate.center_code,
        district_name=candidate.district_name,
        centre_name=candidate.centre_name,
        centre_address=candidate.centre_address,
        exam_date=candidate.exam_date.strftime("%d %B %Y"),
        exam_time=candidate.exam_time,
        reporting_time=candidate.reporting_time,
        entry_closing_time=candidate.entry_closing_time,
        exam_name=settings.exam_name,
        advertisement_number=settings.advertisement_number,
        website_url=settings.website_url,
        photo_data_url=_build_photo_asset_url(candidate.photo_path),
        print_filename=f"admit_card_{candidate.roll_number}.pdf",
    )


def write_admit_card_json(path: Path, data: AdmitCardViewResponse) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data.model_dump_json(indent=2), encoding="utf-8")


def load_admit_card_json(path: Path) -> AdmitCardViewResponse:
    payload = json.loads(path.read_text(encoding="utf-8"))
    return AdmitCardViewResponse.model_validate(payload)
