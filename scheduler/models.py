from __future__ import annotations

from math import ceil
from typing import Literal

from pydantic import AliasChoices, BaseModel, Field, field_validator, model_validator

from scheduler.config import MAX_PATIENTS_PER_DAY


def parse_time_to_minutes(value: str) -> int:
    parts = value.split(":")
    if len(parts) != 2:
        raise ValueError("Time must be in HH:MM format.")
    hours, minutes = parts
    if not (hours.isdigit() and minutes.isdigit()):
        raise ValueError("Time must contain numeric HH and MM.")
    h = int(hours)
    m = int(minutes)
    if h < 0 or h > 23 or m < 0 or m > 59:
        raise ValueError("Time out of valid HH:MM range.")
    return h * 60 + m


class TimeSlot(BaseModel):
    start: str
    end: str

    @field_validator("start", "end")
    @classmethod
    def validate_time(cls, value: str) -> str:
        parse_time_to_minutes(value)
        return value

    @property
    def start_min(self) -> int:
        return parse_time_to_minutes(self.start)

    @property
    def end_min(self) -> int:
        return parse_time_to_minutes(self.end)

    @model_validator(mode="after")
    def validate_order(self) -> "TimeSlot":
        if self.end_min <= self.start_min:
            raise ValueError("TimeSlot.end must be greater than start.")
        return self


class Patient(BaseModel):
    id: str
    name: str
    required_total_time: int = Field(ge=1, description="Required total minutes of care for the day.")
    patient_break: int = Field(
        default=20,
        ge=0,
        description="Default minimum minutes between this patient's consecutive appointments.",
    )


class DoctorSettings(BaseModel):
    work_hours: list[TimeSlot]
    doctor_break: int = Field(
        ge=0,
        validation_alias=AliasChoices("doctor_break", "min_break"),
        description="Rest in minutes between doctor's appointments.",
    )
    isFix_time: bool = False
    repetitions: int = Field(ge=1)
    # Минимальное суммарное время работы с одним пациентом для гибких (isFix_time=False) приемов.
    # В планировщике это делится на `repetitions`, чтобы получить длительность одного приема.
    min_work_time: int | None = Field(
        default=None,
        ge=0,
        description="Required when isFix_time is False; total minimum minutes per patient across all repetitions.",
    )
    is_group: bool = False
    fixed_duration: int | None = Field(
        default=None,
        ge=1,
        description="Required when isFix_time is True.",
    )
    rest_after_visit: int | None = Field(
        default=None,
        ge=0,
        description="Minutes the patient must rest after this visit before any next appointment.",
    )
    rest_before_visit: int | None = Field(
        default=None,
        ge=0,
        description=(
            "Minimum minutes between previous appointment end and this visit. "
            "If set, overrides patient.patient_break for this transition (e.g. priority / shorter gap)."
        ),
    )

    @model_validator(mode="after")
    def validate_fixed_duration(self) -> "DoctorSettings":
        if self.isFix_time and self.fixed_duration is None:
            raise ValueError("fixed_duration is required when isFix_time is True.")
        return self

    @model_validator(mode="after")
    def validate_min_work_time(self) -> "DoctorSettings":
        if (not self.isFix_time) and self.min_work_time is None:
            raise ValueError("min_work_time is required when isFix_time is False.")
        return self


class Doctor(BaseModel):
    person_id: str
    position_id: int
    settings: DoctorSettings


class InputData(BaseModel):
    patients: list[Patient]
    doctors: list[Doctor]
    busy_slots: dict[int, list[TimeSlot]] = Field(default_factory=dict)
    slot_step_minutes: int = Field(
        default=5,
        ge=1,
        description="Search granularity for slot starts.",
    )

    @model_validator(mode="after")
    def validate_patient_count(self) -> "InputData":
        if len(self.patients) > MAX_PATIENTS_PER_DAY:
            raise ValueError(
                f"Maximum supported patients count is {MAX_PATIENTS_PER_DAY}.",
            )
        return self


class Appointment(BaseModel):
    # Внешний идентификатор врача (как `Patient.id`): то, что вы хотите видеть/использовать снаружи.
    doctor_id: str
    # Внутренний идентификатор ресурса планировщика (у вас всегда уникален): `Doctor.position_id`.
    position_id: int
    # В проекте `Patient.id` имеет тип `str`, поэтому и в Appointment храним `patient_ids` строками.
    patient_ids: list[str] = Field(min_length=1, max_length=MAX_PATIENTS_PER_DAY)
    start_min: int = Field(ge=0, le=1439)
    end_min: int = Field(ge=1, le=1440)
    repetition_index: int = Field(ge=0)

    @model_validator(mode="after")
    def validate_duration(self) -> "Appointment":
        if self.end_min <= self.start_min:
            raise ValueError("Appointment end_min must be greater than start_min.")
        return self

    @property
    def duration(self) -> int:
        return self.end_min - self.start_min


class SchedulerResult(BaseModel):
    success: bool
    appointments: list[Appointment] = Field(default_factory=list)
    penalty: int = 0
    message: str = ""


def get_session_duration(patient: Patient, doctor: Doctor) -> int:
    settings = doctor.settings
    if settings.isFix_time:
        if settings.fixed_duration is None:
            raise ValueError("Doctor with fixed time type must have fixed_duration.")
        return settings.fixed_duration
    return max(1, ceil(patient.required_total_time / settings.repetitions))
