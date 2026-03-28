from __future__ import annotations

from scheduler.constraints.base import ConstraintContext, HardConstraint, SearchState
from scheduler.models import Appointment, Doctor, Patient


def _overlap(a_start: int, a_end: int, b_start: int, b_end: int) -> bool:
    return max(a_start, b_start) < min(a_end, b_end)


def _min_gap_between_patient_appointments(
    prev_doctor: Doctor,
    next_doctor: Doctor,
    patient: Patient,
) -> int:
    """
    Минимальный зазор (минуты) между концом приёма у prev_doctor и началом приёма у next_doctor.
    """
    after_prev = prev_doctor.settings.rest_after_visit
    before_next = next_doctor.settings.rest_before_visit
    after_need = after_prev if after_prev is not None else 0
    before_need = before_next if before_next is not None else patient.patient_break
    return max(after_need, before_need)


class BusySlotsConstraint(HardConstraint):
    def check(self, candidate: Appointment, state: SearchState, context: ConstraintContext) -> bool:
        doctor = context.doctors_by_id[candidate.position_id]
        # Group doctors can accept additional patients in already occupied slots.
        if doctor.settings.is_group:
            return True
        # Один `person_id` может иметь несколько `position_id`. Внешние `busy_slots` привязаны к
        # position_id, но физически врач не может быть занят на другой должности в то же время:
        # учитываем занятость по всем должностям с тем же person_id.
        for other_position_id, other_doctor in context.doctors_by_id.items():
            if other_doctor.person_id != doctor.person_id:
                continue
            needed_break = max(doctor.settings.doctor_break, other_doctor.settings.doctor_break)
            for start, end in context.busy_slots_minutes.get(other_position_id, []):
                if _overlap(candidate.start_min, candidate.end_min, start, end):
                    return False
                if candidate.end_min <= start:
                    if start - candidate.end_min < needed_break:
                        return False
                if end <= candidate.start_min:
                    if candidate.start_min - end < needed_break:
                        return False
        return True


class WorkHoursConstraint(HardConstraint):
    def check(self, candidate: Appointment, state: SearchState, context: ConstraintContext) -> bool:
        doctor = context.doctors_by_id[candidate.position_id]
        for window in doctor.settings.work_hours:
            if window.start_min <= candidate.start_min and candidate.end_min <= window.end_min:
                return True
        return False


class DoctorOverlapConstraint(HardConstraint):
    def check(self, candidate: Appointment, state: SearchState, context: ConstraintContext) -> bool:
        doctor = context.doctors_by_id[candidate.position_id]
        existing = state.appointments_by_doctor.get(candidate.position_id, [])
        for appt in existing:
            if _overlap(candidate.start_min, candidate.end_min, appt.start_min, appt.end_min):
                return False
            # Enforce minimum rest between consecutive sessions.
            if candidate.end_min <= appt.start_min:
                if appt.start_min - candidate.end_min < doctor.settings.doctor_break:
                    return False
            if appt.end_min <= candidate.start_min:
                if candidate.start_min - appt.end_min < doctor.settings.doctor_break:
                    return False
        return True


class SamePersonNoOverlapConstraint(HardConstraint):
    """
    Один врач (одинаковый `person_id`) не может вести приёмы на двух должностях одновременно.

    Проверяются все уже назначенные приёмы по любой `position_id` с тем же `person_id`.
    Между любыми двумя такими приёмами соблюдается перерыв не меньше
    max(`doctor_break` по соответствующим должностям).
    """

    def check(self, candidate: Appointment, state: SearchState, context: ConstraintContext) -> bool:
        candidate_doctor = context.doctors_by_id[candidate.position_id]
        for appt in state.appointments:
            existing_doctor = context.doctors_by_id[appt.position_id]
            if candidate_doctor.person_id != existing_doctor.person_id:
                continue
            if _overlap(candidate.start_min, candidate.end_min, appt.start_min, appt.end_min):
                return False
            needed_break = max(
                candidate_doctor.settings.doctor_break,
                existing_doctor.settings.doctor_break,
            )
            if candidate.end_min <= appt.start_min:
                if appt.start_min - candidate.end_min < needed_break:
                    return False
            if appt.end_min <= candidate.start_min:
                if candidate.start_min - appt.end_min < needed_break:
                    return False
        return True


class GroupSizeConstraint(HardConstraint):
    def check(self, candidate: Appointment, state: SearchState, context: ConstraintContext) -> bool:
        doctor = context.doctors_by_id[candidate.position_id]
        if not doctor.settings.is_group:
            return len(candidate.patient_ids) == 1
        cap = context.max_group_patients
        return 1 <= len(candidate.patient_ids) <= cap


class PatientOverlapConstraint(HardConstraint):
    def check(self, candidate: Appointment, state: SearchState, context: ConstraintContext) -> bool:
        for patient_id in candidate.patient_ids:
            patient = context.patients_by_id[patient_id]
            existing = state.appointments_by_patient.get(patient_id, [])
            for appt in existing:
                if _overlap(candidate.start_min, candidate.end_min, appt.start_min, appt.end_min):
                    return False
                if candidate.end_min <= appt.start_min:
                    need = _min_gap_between_patient_appointments(
                        context.doctors_by_id[candidate.position_id],
                        context.doctors_by_id[appt.position_id],
                        patient,
                    )
                    if appt.start_min - candidate.end_min < need:
                        return False
                if appt.end_min <= candidate.start_min:
                    need = _min_gap_between_patient_appointments(
                        context.doctors_by_id[appt.position_id],
                        context.doctors_by_id[candidate.position_id],
                        patient,
                    )
                    if candidate.start_min - appt.end_min < need:
                        return False
        return True
