from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class Candidate(Base):
    __tablename__ = "candidates"

    roll_number: Mapped[str] = mapped_column(String(20), primary_key=True, index=True)
    registration_number: Mapped[str] = mapped_column(String(20), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    date_of_birth: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    gender: Mapped[str] = mapped_column(String(20), nullable=False)
    father_name: Mapped[str] = mapped_column(String(120), nullable=False)
    photo_path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    native_of_up: Mapped[str] = mapped_column(String(3), nullable=False, default="Yes")
    category: Mapped[str] = mapped_column(String(50), nullable=False)
    center_code: Mapped[str] = mapped_column(String(20), nullable=False)
    district_name: Mapped[str] = mapped_column(String(100), nullable=False)
    centre_name: Mapped[str] = mapped_column(String(150), nullable=False)
    centre_address: Mapped[str] = mapped_column(String(255), nullable=False)
    exam_date: Mapped[date] = mapped_column(Date, nullable=False)
    exam_time: Mapped[str] = mapped_column(String(50), nullable=False)
    reporting_time: Mapped[str] = mapped_column(String(50), nullable=False)
    entry_closing_time: Mapped[str] = mapped_column(String(50), nullable=False)


class AdmitCardGenerationJob(Base):
    __tablename__ = "admit_card_generation_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="queued", index=True)
    total_candidates: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    items: Mapped[list["AdmitCardGenerationItem"]] = relationship(
        back_populates="job",
        cascade="all, delete-orphan",
    )


class AdmitCardGenerationItem(Base):
    __tablename__ = "admit_card_generation_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("admit_card_generation_jobs.id", ondelete="CASCADE"), index=True)
    roll_number: Mapped[str] = mapped_column(String(20), ForeignKey("candidates.roll_number"), index=True)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="pending", index=True)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    pdf_path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    job: Mapped[AdmitCardGenerationJob] = relationship(back_populates="items")
    candidate: Mapped[Candidate] = relationship()
