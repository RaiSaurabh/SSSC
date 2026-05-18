from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from sqlalchemy import func, select, update

from app.config import PROJECT_ROOT
from app.database import async_session_factory
from app.models import Candidate


TARGET_CANDIDATE_COUNT = 500

FIRST_NAMES = [
    "Aarav",
    "Aditi",
    "Akash",
    "Anjali",
    "Ankit",
    "Ayushi",
    "Deepak",
    "Harsh",
    "Kavya",
    "Mohit",
    "Neha",
    "Nitin",
    "Pooja",
    "Priya",
    "Rahul",
    "Ravi",
    "Riya",
    "Rohit",
    "Sakshi",
    "Sandeep",
    "Shivam",
    "Shreya",
    "Sneha",
    "Sonu",
    "Vikas",
]

LAST_NAMES = [
    "Gupta",
    "Kumar",
    "Mishra",
    "Pandey",
    "Patel",
    "Singh",
    "Sharma",
    "Srivastava",
    "Tiwari",
    "Verma",
    "Yadav",
]

DISTRICT_ROWS = [
    ("05020", "Amethi", "Ranvir Ranjay P.G. College", "Amethi Pratapgarh Road, Amethi"),
    ("09114", "Lucknow", "Navyug Kanya Inter College", "Hazratganj Main Road, Lucknow"),
    ("12007", "Kanpur Nagar", "Govt. Inter College", "Civil Lines, Kanpur Nagar"),
    ("33018", "Prayagraj", "C.M.P. Degree College", "M.G. Marg, Prayagraj"),
    ("44031", "Varanasi", "Central Hindu Boys School", "Kamachha, Varanasi"),
    ("26045", "Gorakhpur", "Maharana Pratap Inter College", "Gorakhpur Main Road"),
]

CATEGORIES = ["General", "OBC", "SC", "ST", "EWS"]
DEFAULT_PHOTO_PATH = "image.jpeg"


def get_default_photo_path() -> str | None:
    photo_path = PROJECT_ROOT / DEFAULT_PHOTO_PATH
    if photo_path.exists():
        return DEFAULT_PHOTO_PATH
    return None


def build_sample_candidates() -> list[Candidate]:
    default_photo_path = get_default_photo_path()
    candidates = [
        Candidate(
            roll_number="00801910",
            registration_number="30100000159",
            name="Sonu Kumar",
            date_of_birth=date(2000, 2, 16),
            gender="Male",
            father_name="Rajendra Kumar",
            photo_path=default_photo_path,
            native_of_up="Yes",
            category="SC",
            center_code="05020",
            district_name="Amethi",
            centre_name="Ranvir Ranjay P.G. College",
            centre_address="Amethi Pratapgarh Road, Amethi",
            exam_date=date(2025, 6, 18),
            exam_time="10:00 AM - 12:00 PM",
            reporting_time="08:30 AM",
            entry_closing_time="09:30 AM",
        ),
        Candidate(
            roll_number="00801911",
            registration_number="30100000160",
            name="Neha Srivastava",
            date_of_birth=date(1999, 11, 3),
            gender="Female",
            father_name="Mahesh Prasad",
            photo_path=default_photo_path,
            native_of_up="No",
            category="General",
            center_code="09114",
            district_name="Lucknow",
            centre_name="Navyug Kanya Inter College",
            centre_address="Hazratganj Main Road, Lucknow",
            exam_date=date(2025, 6, 18),
            exam_time="03:00 PM - 05:00 PM",
            reporting_time="01:30 PM",
            entry_closing_time="02:30 PM",
        ),
    ]

    base_roll_number = 801912
    base_registration = 30100000161
    base_dob = date(1998, 1, 1)

    for index in range(TARGET_CANDIDATE_COUNT - len(candidates)):
        district_row = DISTRICT_ROWS[index % len(DISTRICT_ROWS)]
        gender = "Male" if index % 2 == 0 else "Female"
        first_name = FIRST_NAMES[index % len(FIRST_NAMES)]
        last_name = LAST_NAMES[index % len(LAST_NAMES)]
        full_name = f"{first_name} {last_name}"
        father_name = f"Rajesh {last_name}" if gender == "Male" else f"Suresh {last_name}"
        exam_time = "10:00 AM - 12:00 PM" if index % 2 == 0 else "03:00 PM - 05:00 PM"
        reporting_time = "08:30 AM" if index % 2 == 0 else "01:30 PM"
        entry_closing_time = "09:30 AM" if index % 2 == 0 else "02:30 PM"

        candidates.append(
            Candidate(
                roll_number=f"{base_roll_number + index:08d}",
                registration_number=str(base_registration + index),
                name=full_name,
                date_of_birth=base_dob + timedelta(days=(index * 37) % 2800),
                gender=gender,
                father_name=father_name,
                photo_path=default_photo_path,
                native_of_up="Yes" if index % 3 != 0 else "No",
                category=CATEGORIES[index % len(CATEGORIES)],
                center_code=district_row[0],
                district_name=district_row[1],
                centre_name=district_row[2],
                centre_address=district_row[3],
                exam_date=date(2025, 6, 18),
                exam_time=exam_time,
                reporting_time=reporting_time,
                entry_closing_time=entry_closing_time,
            )
        )

    return candidates


async def seed_candidates() -> None:
    default_photo_path = get_default_photo_path()
    sample_candidates = build_sample_candidates()

    async with async_session_factory() as session:
        existing_roll_number_result = await session.execute(select(Candidate.roll_number))
        existing_roll_numbers = set(existing_roll_number_result.scalars())

        if existing_roll_numbers:
            missing_candidates = [
                candidate
                for candidate in sample_candidates
                if candidate.roll_number not in existing_roll_numbers
            ]
            if missing_candidates:
                session.add_all(missing_candidates)
            await session.execute(
                update(Candidate)
                .where(Candidate.roll_number == "00801910")
                .values(native_of_up="Yes")
            )
            await session.execute(
                update(Candidate)
                .where(Candidate.roll_number == "00801911")
                .values(native_of_up="No")
            )
            await session.execute(
                update(Candidate)
                .where(Candidate.native_of_up.is_(None))
                .values(native_of_up="Yes")
            )
            if default_photo_path:
                await session.execute(
                    update(Candidate)
                    .where(Candidate.photo_path.is_(None))
                    .values(photo_path=default_photo_path)
                )
            await session.commit()
            return

        session.add_all(sample_candidates)
        await session.commit()
