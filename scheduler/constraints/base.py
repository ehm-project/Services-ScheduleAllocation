from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from scheduler.models import Appointment, Doctor, Patient


@dataclass(slots=True)
class ConstraintContext:
    patients_by_id: dict[str, Patient]
    doctors_by_id: dict[int, Doctor]
    busy_slots_minutes: dict[int, list[tuple[int, int]]]
    # Верхняя граница размера группы в одном слоте (согласована с перебором в `Scheduler`).
    max_group_patients: int


@dataclass(slots=True)
class SearchState:
    appointments: list[Appointment]
    appointments_by_doctor: dict[int, list[Appointment]]
    appointments_by_patient: dict[str, list[Appointment]]
    patient_total_time: dict[str, int]


class HardConstraint(ABC):
    @abstractmethod
    def check(self, candidate: Appointment, state: SearchState, context: ConstraintContext) -> bool:
        raise NotImplementedError


class SoftConstraint(ABC):
    @abstractmethod
    def evaluate(self, state: SearchState, context: ConstraintContext) -> int:
        raise NotImplementedError
