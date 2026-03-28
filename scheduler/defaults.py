from __future__ import annotations

from scheduler.constraints.base import HardConstraint, SoftConstraint
from scheduler.constraints.hard import (
    BusySlotsConstraint,
    DoctorOverlapConstraint,
    GroupSizeConstraint,
    PatientOverlapConstraint,
    SamePersonNoOverlapConstraint,
    WorkHoursConstraint,
)
from scheduler.constraints.soft import NeighborPriorityConstraint


def default_hard_constraints() -> list[HardConstraint]:
    """Стандартный набор жёстких ограничений; можно расширять или подменять при создании `Scheduler`."""
    return [
        BusySlotsConstraint(),
        WorkHoursConstraint(),
        DoctorOverlapConstraint(),
        SamePersonNoOverlapConstraint(),
        PatientOverlapConstraint(),
        GroupSizeConstraint(),
    ]


def default_soft_constraints() -> list[SoftConstraint]:
    """Стандартный набор мягких ограничений."""
    return [NeighborPriorityConstraint()]
