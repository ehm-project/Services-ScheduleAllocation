from __future__ import annotations

from dataclasses import dataclass

# Единая точка для лимитов, которые должны согласовываться с `InputData` и `Appointment`.
MAX_PATIENTS_PER_DAY: int = 8
DEFAULT_MAX_GROUP_PATIENTS: int = MAX_PATIENTS_PER_DAY


@dataclass(frozen=True, slots=True)
class SchedulingConfig:
    """
    Параметры ядра планировщика, не зависящие от конкретного запроса.
    Ограничения по числу пациентов во входе по-прежнему задаёт валидатор `InputData`.
    """

    max_search_nodes: int = 2_000_000
    max_group_patients: int = DEFAULT_MAX_GROUP_PATIENTS
