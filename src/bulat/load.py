from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Iterable

from .workcal import WorkCalendar, capacity_hours, working_days


@dataclass(frozen=True)
class LoadPlan:
    norm_hours: Decimal
    planned_start: date
    planned_end: date
    completed_on: date | None


@dataclass(frozen=True)
class LoadDay:
    day: date
    planned_hours: Decimal
    capacity_hours: Decimal
    load: Decimal | None
    overloaded: bool


def section_load(
    plans: Iterable[LoadPlan],
    cal: WorkCalendar,
    people: int,
    shift_hours: Decimal,
    start: date,
    end: date,
) -> list[LoadDay]:
    planned: dict[date, Decimal] = {}
    for plan in plans:
        plan_working_days = working_days(cal, plan.planned_start, plan.planned_end)
        if plan_working_days:
            per_day = plan.norm_hours / Decimal(len(plan_working_days))
            assignments = ((day, per_day) for day in plan_working_days)
        else:
            assignments = ((plan.planned_start, plan.norm_hours),)

        for day, hours in assignments:
            if day < start or day > end:
                continue
            if plan.completed_on is not None and day > plan.completed_on:
                continue
            planned[day] = planned.get(day, Decimal(0)) + hours

    result: list[LoadDay] = []
    current = start
    while current <= end:
        planned_hours = planned.get(current, Decimal(0))
        capacity = capacity_hours(cal, current, people, shift_hours)
        load = planned_hours / capacity if capacity > 0 else None
        overloaded = (capacity == 0 and planned_hours > 0) or planned_hours > capacity
        result.append(LoadDay(current, planned_hours, capacity, load, overloaded))
        current += timedelta(days=1)
    return result
