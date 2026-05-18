from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from sqlalchemy import select

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.config import settings
from app.database import async_session_factory, init_db
from app.models import Candidate
from app.schemas import CandidatePayload
from app.services.admit_card_store import build_admit_card_view_response, build_pregenerated_json_path, write_admit_card_json


async def main() -> None:
    await init_db()

    async with async_session_factory() as session:
        result = await session.execute(select(Candidate))
        candidates = result.scalars().all()

    output_dir = Path(settings.pregenerated_pdf_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    for candidate in candidates:
        payload = CandidatePayload.model_validate(candidate)
        view_response = build_admit_card_view_response(payload)
        output_path = build_pregenerated_json_path(
            candidate.roll_number,
            candidate.date_of_birth.isoformat(),
        )
        write_admit_card_json(output_path, view_response)
        print(f"Generated {output_path}")


if __name__ == "__main__":
    asyncio.run(main())
