from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from itertools import combinations
from math import ceil

from scheduler.config import SchedulingConfig
from scheduler.constraints.base import ConstraintContext, HardConstraint, SearchState, SoftConstraint
from scheduler.defaults import default_hard_constraints, default_soft_constraints
from scheduler.models import Appointment, Doctor, InputData, SchedulerResult


@dataclass(slots=True)
class Requirement:
    doctor_id: int
    repetition_index: int
    remaining_patients: set[str]


class Scheduler:
    def __init__(
        self,
        hard_constraints: list[HardConstraint] | None = None,
        soft_constraints: list[SoftConstraint] | None = None,
        *,
        config: SchedulingConfig | None = None,
        max_search_nodes: int | None = None,
    ) -> None:
        cfg = config or SchedulingConfig()
        if max_search_nodes is not None:
            cfg = SchedulingConfig(
                max_search_nodes=max_search_nodes,
                max_group_patients=cfg.max_group_patients,
            )
        self._config = cfg
        self.hard_constraints = list(hard_constraints) if hard_constraints is not None else default_hard_constraints()
        self.soft_constraints = list(soft_constraints) if soft_constraints is not None else default_soft_constraints()
        self._best_result: SchedulerResult | None = None
        self._max_search_nodes = max(1, cfg.max_search_nodes)
        self._search_nodes = 0
        self._search_aborted = False
        self._effective_max_group_patients: int = 1
        # Длительность одного гибкого приема (isFix_time=False) зависит от врача и пациента.
        # Ключ верхнего уровня: doctor_id (используем position_id), внутри: patient_id -> минutes.
        self._flexible_duration_by_doctor_patient: dict[int, dict[str, int]] = {}

    def schedule(self, data: InputData) -> SchedulerResult:
        self._effective_max_group_patients = min(self._config.max_group_patients, len(data.patients))
        try:
            context = self._build_context(data, self._effective_max_group_patients)
        except ValueError as e:
            return SchedulerResult(success=False, message=str(e))
        round_step = max(1, data.slot_step_minutes)
        feasible, reason = self._prepare_patient_duration_plan(data, round_step)
        if not feasible:
            return SchedulerResult(success=False, message=reason)

        state = SearchState(
            appointments=[],
            appointments_by_doctor=defaultdict(list),
            appointments_by_patient=defaultdict(list),
            patient_total_time={p.id: 0 for p in data.patients},
        )
        requirements = self._build_requirements(data)
        self._best_result = None
        self._search_nodes = 0
        self._search_aborted = False

        self._search(data, context, state, requirements)

        if self._search_aborted:
            return SchedulerResult(
                success=False,
                message=(
                    f"Search aborted: exceeded node limit ({self._max_search_nodes}). "
                    "The state space grows very quickly with more patients; try fewer patients, "
                    "narrower work windows, or increase Scheduler(max_search_nodes=...)."
                ),
            )
        if self._best_result is None:
            return SchedulerResult(
                success=False,
                message="Unable to build a valid schedule with current constraints.",
            )
        return self._best_result

    def _prepare_patient_duration_plan(self, data: InputData, round_step: int) -> tuple[bool, str]:
        """
        For flexible doctors, split required patient time across all flexible visits
        in the whole day (instead of per doctor).
        """
        # position_id -> patient_id -> minutes (для гибких приемов)
        plan: dict[int, dict[str, int]] = {}

        fixed_minutes_per_patient = 0
        flexible_reps_total = 0
        # (doctor_id(position_id), repetitions, min_work_time)
        flexible_doctors: list[tuple[int, int, int]] = []
        for doctor in data.doctors:
            repetitions = doctor.settings.repetitions
            if doctor.settings.isFix_time:
                fixed_duration = doctor.settings.fixed_duration
                if fixed_duration is None:
                    return False, f"Doctor {doctor.person_id} has fixed type without fixed_duration."
                fixed_minutes_per_patient += self._round_up_to_step(fixed_duration, round_step) * repetitions
            else:
                flexible_reps_total += repetitions
                plan.setdefault(doctor.position_id, {})  # на будущее
                flexible_doctors.append(
                    (doctor.position_id, repetitions, doctor.settings.min_work_time or 0)
                )

        for patient in data.patients:
            remaining = max(0, patient.required_total_time - fixed_minutes_per_patient)
            if remaining > 0 and flexible_reps_total == 0:
                return (
                    False,
                    (
                        f"Unable to satisfy required_total_time for patient {patient.id}: "
                        "fixed visits are not enough and no flexible visits exist."
                    ),
                )
            if flexible_reps_total == 0:
                continue

            # Раньше мы делили оставшееся время равномерно по всем гибким "repetitions".
            default_per_rep_minutes = max(1, ceil(remaining / flexible_reps_total))
            default_per_rep_minutes = self._round_up_to_step(default_per_rep_minutes, round_step)

            for doctor_id, reps, min_work_time in flexible_doctors:
                # `min_work_time` задано суммарно на все repetitions этого врача,
                # поэтому длительность одного приема = min_work_time / repetitions.
                min_per_rep_minutes = 0
                if reps > 0:
                    min_per_rep_minutes = ceil(min_work_time / reps)
                    min_per_rep_minutes = self._round_up_to_step(min_per_rep_minutes, round_step)

                per_rep_minutes = max(default_per_rep_minutes, min_per_rep_minutes)
                plan.setdefault(doctor_id, {})[patient.id] = per_rep_minutes

        self._flexible_duration_by_doctor_patient = plan
        return True, ""

    def _build_context(self, data: InputData, max_group_patients: int) -> ConstraintContext:
        patients_by_id = {patient.id: patient for patient in data.patients}
        # Планировщик использует `position_id` как идентификатор ресурса врача.
        # Это означает, что в списке `doctors` `position_id` должен быть уникальным.
        positions = [doctor.position_id for doctor in data.doctors]
        if len(set(positions)) != len(positions):
            raise ValueError(
                "All `Doctor.position_id` must be unique when using `position_id` as scheduler doctor identifier."
            )

        doctors_by_id = {doctor.position_id: doctor for doctor in data.doctors}
        busy_slots_minutes: dict[int, list[tuple[int, int]]] = {}
        for doctor_id, slots in data.busy_slots.items():
            busy_slots_minutes[doctor_id] = [(slot.start_min, slot.end_min) for slot in slots]
        return ConstraintContext(
            patients_by_id=patients_by_id,
            doctors_by_id=doctors_by_id,
            busy_slots_minutes=busy_slots_minutes,
            max_group_patients=max_group_patients,
        )

    def _build_requirements(self, data: InputData) -> list[Requirement]:
        patient_ids = [p.id for p in data.patients]
        requirements: list[Requirement] = []
        for doctor in data.doctors:
            for rep_idx in range(doctor.settings.repetitions):
                requirements.append(
                    Requirement(
                        doctor_id=doctor.position_id,
                        repetition_index=rep_idx,
                        remaining_patients=set(patient_ids),
                    )
                )
        return requirements

    def _search(
        self,
        data: InputData,
        context: ConstraintContext,
        state: SearchState,
        requirements: list[Requirement],
    ) -> None:
        self._search_nodes += 1
        if self._search_nodes > self._max_search_nodes:
            self._search_aborted = True
            return
        if self._best_result is not None and self._partial_penalty(state, context) >= self._best_result.penalty:
            return

        if all(not req.remaining_patients for req in requirements):
            if not self._validate_patient_daily_minimums(context, state):
                return
            penalty = self._score(state, context)
            if self._best_result is None or penalty < self._best_result.penalty:
                self._best_result = SchedulerResult(
                    success=True,
                    appointments=sorted(
                        state.appointments,
                        key=lambda x: (x.start_min, x.position_id, x.repetition_index),
                    ),
                    penalty=penalty,
                    message="Schedule successfully built.",
                )
            return

        req = self._pick_next_requirement(requirements)
        if req is None:
            return

        doctor = context.doctors_by_id[req.doctor_id]
        candidates = self._generate_candidate_groups(
            doctor,
            sorted(req.remaining_patients),
            self._effective_max_group_patients,
        )
        for group in candidates:
            duration = self._group_duration(doctor, group, context)
            if duration <= 0:
                continue
            for start in self._possible_starts(doctor, duration, data.slot_step_minutes):
                candidate = Appointment(
                    doctor_id=doctor.person_id,
                    position_id=doctor.position_id,
                    patient_ids=list(group),
                    start_min=start,
                    end_min=start + duration,
                    repetition_index=req.repetition_index,
                )
                if not self._is_valid(candidate, state, context):
                    continue
                self._apply_candidate(candidate, req, state)
                self._search(data, context, state, requirements)
                self._rollback_candidate(candidate, req, state)

    def _pick_next_requirement(self, requirements: list[Requirement]) -> Requirement | None:
        remaining = [req for req in requirements if req.remaining_patients]
        if not remaining:
            return None
        return max(remaining, key=lambda req: len(req.remaining_patients))

    def _generate_candidate_groups(
        self,
        doctor: Doctor,
        patient_ids: list[str],
        max_group_patients: int,
    ) -> list[tuple[str, ...]]:
        if not patient_ids:
            return []
        if not doctor.settings.is_group:
            return [(patient_id,) for patient_id in patient_ids]

        max_group = min(max_group_patients, len(patient_ids))
        # Сначала крупные группы: один совместный приём снимает сразу несколько пациентов
        # с этого требования и резко уменьшает глубину перебора (иначе сначала идут все
        # одиночные приёмы и дерево раздувается).
        result: list[tuple[str, ...]] = []
        for size in range(max_group, 1, -1):
            result.extend(combinations(patient_ids, size))
        result.extend((patient_id,) for patient_id in patient_ids)
        return result

    def _group_duration(self, doctor: Doctor, patient_group: tuple[str, ...], context: ConstraintContext) -> int:
        if doctor.settings.isFix_time:
            fixed_duration = doctor.settings.fixed_duration
            return fixed_duration if fixed_duration is not None else 0

        durations = [
            self._flexible_duration_by_doctor_patient.get(doctor.position_id, {}).get(patient_id, 0)
            for patient_id in patient_group
        ]
        return max(durations) if durations else 0

    def _possible_starts(self, doctor: Doctor, duration: int, step: int) -> list[int]:
        starts: list[int] = []
        for window in doctor.settings.work_hours:
            end_limit = window.end_min - duration
            if end_limit < window.start_min:
                continue
            cursor = window.start_min
            while cursor <= end_limit:
                starts.append(cursor)
                cursor += step
        return starts

    def _is_valid(self, candidate: Appointment, state: SearchState, context: ConstraintContext) -> bool:
        return all(constraint.check(candidate, state, context) for constraint in self.hard_constraints)

    def _apply_candidate(self, candidate: Appointment, requirement: Requirement, state: SearchState) -> None:
        state.appointments.append(candidate)
        state.appointments_by_doctor[candidate.position_id].append(candidate)
        for patient_id in candidate.patient_ids:
            state.appointments_by_patient[patient_id].append(candidate)
            state.patient_total_time[patient_id] += candidate.duration
            requirement.remaining_patients.remove(patient_id)

    def _rollback_candidate(self, candidate: Appointment, requirement: Requirement, state: SearchState) -> None:
        state.appointments.pop()
        state.appointments_by_doctor[candidate.position_id].pop()
        for patient_id in candidate.patient_ids:
            state.appointments_by_patient[patient_id].pop()
            state.patient_total_time[patient_id] -= candidate.duration
            requirement.remaining_patients.add(patient_id)

    @staticmethod
    def _round_up_to_step(value: int, step: int) -> int:
        if step <= 0:
            return value
        if value <= 0:
            return 0
        return ((value + step - 1) // step) * step

    def _validate_patient_daily_minimums(self, context: ConstraintContext, state: SearchState) -> bool:
        for patient_id, patient in context.patients_by_id.items():
            if state.patient_total_time.get(patient_id, 0) < patient.required_total_time:
                return False
        return True

    def _score(self, state: SearchState, context: ConstraintContext) -> int:
        return sum(constraint.evaluate(state, context) for constraint in self.soft_constraints)

    def _partial_penalty(self, state: SearchState, context: ConstraintContext) -> int:
        # Lower-bound approximation for branch-and-bound.
        return self._score(state, context)
