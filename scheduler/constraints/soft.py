from __future__ import annotations

from collections import defaultdict

from scheduler.constraints.base import ConstraintContext, SearchState, SoftConstraint


class NeighborPriorityConstraint(SoftConstraint):
    """
    Штрафует простой пациента между приёмами у одного и того же врача (один `person_id`),
    но на разных должностях (`position_id`).

    Чем меньше разрыв между такими приёмами, тем меньше штраф; приёмы подряд дают штраф 0
    за эту пару — планировщик при этом всё равно выбирает решение с минимальной суммой штрафов.
    """

    def evaluate(self, state: SearchState, context: ConstraintContext) -> int:
        total_penalty = 0
        for patient_id, appts in state.appointments_by_patient.items():
            grouped: dict[str, list[tuple[int, int, int]]] = defaultdict(list)
            for appt in appts:
                doctor = context.doctors_by_id[appt.position_id]
                grouped[doctor.person_id].append((appt.start_min, appt.end_min, doctor.position_id))

            for entries in grouped.values():
                if len(entries) < 2:
                    continue
                entries.sort(key=lambda item: item[0])
                for idx in range(1, len(entries)):
                    prev = entries[idx - 1]
                    current = entries[idx]
                    if prev[2] == current[2]:
                        continue
                    gap = max(0, current[0] - prev[1])
                    total_penalty += gap
        return total_penalty
