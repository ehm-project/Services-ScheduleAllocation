from __future__ import annotations

from pydantic import AliasChoices, BaseModel, Field

from scheduler.models import Doctor, DoctorSettings, InputData, Patient, TimeSlot


class ApiTimeWindow(BaseModel):
    start: str
    end: str


class ApiDoctorSetting(BaseModel):
    work_time: list[ApiTimeWindow]
    doctor_break: int = Field(validation_alias=AliasChoices("doctor_break", "min_break"))
    isFix_time: bool
    repetitions: int = Field(ge=1)
    is_group: bool
    fixed_duration: int | None = None
    min_work_time: int | None = None
    rest_after_visit: int | None = None
    rest_before_visit: int | None = None


class ApiDoctor(BaseModel):
    id: str
    position_id: int
    setting: ApiDoctorSetting


class ApiPatient(BaseModel):
    id: str
    name: str
    required_total_time: int = Field(ge=1)
    patient_break: int = Field(default=20, ge=0)


class ApiBusySlot(BaseModel):
    id: int
    start: str
    end: str


class ScheduleGenerateBody(BaseModel):
    """Тело `POST /api/schedule/generate` — зеркало контракта из README."""

    patient: ApiPatient
    doctors: list[ApiDoctor]
    busy_slots: list[ApiBusySlot] | None = None
    slot_step_minutes: int | None = Field(default=None, ge=1)


def input_data_from_schedule_api(body: ScheduleGenerateBody) -> InputData:
    doctors: list[Doctor] = []
    for d in body.doctors:
        work_hours = [TimeSlot(start=w.start, end=w.end) for w in d.setting.work_time]
        kw: dict = {
            "work_hours": work_hours,
            "doctor_break": d.setting.doctor_break,
            "isFix_time": d.setting.isFix_time,
            "repetitions": d.setting.repetitions,
            "is_group": d.setting.is_group,
        }
        if d.setting.fixed_duration is not None:
            kw["fixed_duration"] = d.setting.fixed_duration
        if d.setting.min_work_time is not None:
            kw["min_work_time"] = d.setting.min_work_time
        if d.setting.rest_after_visit is not None:
            kw["rest_after_visit"] = d.setting.rest_after_visit
        if d.setting.rest_before_visit is not None:
            kw["rest_before_visit"] = d.setting.rest_before_visit
        doctors.append(
            Doctor(
                person_id=d.id,
                position_id=d.position_id,
                settings=DoctorSettings(**kw),
            )
        )

    busy_slots: dict[int, list[TimeSlot]] = {}
    if body.busy_slots:
        for slot in body.busy_slots:
            busy_slots.setdefault(slot.id, []).append(TimeSlot(start=slot.start, end=slot.end))

    patient = Patient(
        id=body.patient.id,
        name=body.patient.name,
        required_total_time=body.patient.required_total_time,
        patient_break=body.patient.patient_break,
    )

    kwargs: dict = {
        "patients": [patient],
        "doctors": doctors,
        "busy_slots": busy_slots,
    }
    if body.slot_step_minutes is not None:
        kwargs["slot_step_minutes"] = body.slot_step_minutes
    return InputData(**kwargs)
