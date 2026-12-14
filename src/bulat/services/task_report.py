from collections import defaultdict
from datetime import date, datetime, time
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from bulat.api.serialize import fixed, json_value, money
from bulat.costing import cost_entries
from bulat.db.models import (
    BlockReason,
    CostCoefficients as DBCostCoefficients,
    Holiday,
    PayRate as DBPayRate,
    Section,
    TimeEntry,
    Worker,
    WorkTask,
)
from bulat.domain import Coefficients, Entry, EntryStatus, PayRate, TaskStatus
from bulat.errors import BulatError, InvalidInterval
from bulat.services.settings import get_shop
from bulat.workcal import WorkCalendar, is_working_day, mask_to_workdays, month_norm_hours
from bulat.workwindow import work_window, working_hours_between


MAX_PERIOD_DAYS = 366


class ReportPeriodTooLong(BulatError):
    code = "report_period_too_long"
    http_status = 422


def _no_order_wages(
    s: Session,
    rows: list[TimeEntry],
    sections: dict[UUID, Section],
    holidays: frozenset[date],
) -> Decimal:
    if not rows:
        return Decimal(0)
    entries = [
        Entry(row.id, row.worker_id, row.order_id, row.section_id, row.work_date, row.hours, row.quantity)
        for row in rows
    ]
    worker_ids = {entry.worker_id for entry in entries}
    months = {(entry.work_date.year, entry.work_date.month) for entry in entries}
    min_y, min_m = min(months)
    max_y, max_m = max(months)
    start_bound = date(min_y, min_m, 1)
    end_bound = date(max_y + 1, 1, 1) if max_m == 12 else date(max_y, max_m + 1, 1)

    all_approved = s.scalars(
        select(TimeEntry).where(
            TimeEntry.worker_id.in_(worker_ids),
            TimeEntry.status == EntryStatus.APPROVED,
            TimeEntry.work_date >= start_bound,
            TimeEntry.work_date < end_bound,
        )
    ).all()
    marked: dict[tuple[UUID, int, int], Decimal] = defaultdict(Decimal)
    for row in all_approved:
        marked[(row.worker_id, row.work_date.year, row.work_date.month)] += row.hours

    workers = {w.id: w for w in s.scalars(select(Worker).where(Worker.id.in_(worker_ids))).all()}
    norm: dict[tuple[UUID, int, int], Decimal] = {}
    for entry in entries:
        key = (entry.worker_id, entry.work_date.year, entry.work_date.month)
        if key not in norm:
            sec = sections[workers[entry.worker_id].section_id]
            cal = WorkCalendar(workdays=mask_to_workdays(sec.workdays_mask), holidays=holidays)
            norm[key] = month_norm_hours(cal, entry.work_date.year, entry.work_date.month, sec.shift_hours)

    pay_rates: dict[UUID, list[PayRate]] = {}
    for row in s.scalars(select(DBPayRate).where(DBPayRate.worker_id.in_(worker_ids))).all():
        pay_rates.setdefault(row.worker_id, []).append(PayRate(row.valid_from, row.scheme, row.amount))

    coefficients = [
        Coefficients(row.valid_from, row.payroll_charges, row.overhead)
        for row in s.scalars(select(DBCostCoefficients)).all()
    ]
    # У сдельщика за отметку без заказа начисление 0, piece_rates не используются.
    costs = cost_entries(entries, pay_rates, {}, coefficients, norm, marked)
    return sum((item.wages + item.charges for item in costs), Decimal(0))


def task_report(
    s: Session,
    *,
    date_from: date,
    date_to: date,
    worker_id: UUID | None = None,
    section_id: UUID | None = None,
    include_pay: bool = False,
) -> dict:
    if date_from > date_to:
        raise InvalidInterval()
    if (date_to - date_from).days + 1 > MAX_PERIOD_DAYS:
        raise ReportPeriodTooLong()

    shop = get_shop(s)
    tz = ZoneInfo(shop.timezone)
    breaks = tuple(
        (time.fromisoformat(start), time.fromisoformat(end))
        for start, end in (shop.unpaid_breaks or [])
    )

    task_stmt = select(WorkTask).where(
        WorkTask.task_date >= date_from,
        WorkTask.task_date <= date_to,
    )
    if worker_id is not None:
        task_stmt = task_stmt.where(WorkTask.worker_id == worker_id)
    if section_id is not None:
        task_stmt = task_stmt.where(WorkTask.section_id == section_id)
    tasks = list(s.scalars(task_stmt).all())

    counts = {
        "issued": sum(1 for task in tasks if task.issued_at is not None),
        "accepted": sum(1 for task in tasks if task.status == TaskStatus.ACCEPTED),
        "cancelled": sum(1 for task in tasks if task.status == TaskStatus.CANCELLED),
        "blocked": sum(1 for task in tasks if task.blocked_at is not None),
    }

    period_entry_stmt = select(TimeEntry).where(
        TimeEntry.work_date >= date_from,
        TimeEntry.work_date <= date_to,
    )
    if worker_id is not None:
        period_entry_stmt = period_entry_stmt.where(TimeEntry.worker_id == worker_id)
    if section_id is not None:
        period_entry_stmt = period_entry_stmt.where(TimeEntry.section_id == section_id)
    day_entries = list(s.scalars(period_entry_stmt).all())  # с отклонёнными: они задают день, но часов не дают
    period_entries = [entry for entry in day_entries if entry.status != EntryStatus.REJECTED]

    task_hours: dict[tuple[UUID, UUID], Decimal] = defaultdict(Decimal)  # (задание, рабочий отметки)
    # Часы берутся по рабочему отметки: при фильтре по рабочему в них входят и переназначенные от него задания.
    period_task_ids = select(WorkTask.id).where(WorkTask.task_date >= date_from, WorkTask.task_date <= date_to)
    if section_id is not None:
        period_task_ids = period_task_ids.where(WorkTask.section_id == section_id)
    hours_stmt = select(TimeEntry).where(
        TimeEntry.task_id.in_(period_task_ids),
        TimeEntry.status != EntryStatus.REJECTED,
    )
    if worker_id is not None:
        hours_stmt = hours_stmt.where(TimeEntry.worker_id == worker_id)
    for row in s.scalars(hours_stmt).all():
        task_hours[(row.task_id, row.worker_id)] += row.hours

    active_days: dict[UUID, set[date]] = defaultdict(set)
    tasks_by_worker: dict[UUID, list[WorkTask]] = defaultdict(list)
    for task in tasks:
        tasks_by_worker[task.worker_id].append(task)
        active_days[task.worker_id].add(task.task_date)
    for entry in day_entries:
        active_days[entry.worker_id].add(entry.work_date)

    involved_worker_ids = set(active_days)
    sections = {sec.id: sec for sec in s.scalars(select(Section)).all()}
    holidays = frozenset(s.scalars(select(Holiday.day)).all())

    day_hours: dict[tuple[UUID, date], Decimal] = defaultdict(Decimal)
    if involved_worker_ids:
        if section_id is None:
            idle_entries = day_entries
        else:
            idle_entries = s.scalars(
                select(TimeEntry).where(
                    TimeEntry.worker_id.in_(involved_worker_ids),
                    TimeEntry.work_date >= date_from,
                    TimeEntry.work_date <= date_to,
                )
            ).all()
        for entry in idle_entries:
            if entry.status == EntryStatus.REJECTED:
                continue
            day_hours[(entry.worker_id, entry.work_date)] += entry.hours

    windows_cache: dict[UUID, object] = {}

    def _windows_for(sec_id: UUID):
        if sec_id not in windows_cache:
            sec = sections[sec_id]
            cal = WorkCalendar(workdays=mask_to_workdays(sec.workdays_mask), holidays=holidays)

            def windows(day: date) -> tuple[datetime, datetime] | None:
                if not is_working_day(cal, day):
                    return None
                return work_window(day, shop.shift_start, sec.shift_hours, breaks, tz)

            windows_cache[sec_id] = windows
        return windows_cache[sec_id]

    workers_map = (
        {w.id: w for w in s.scalars(select(Worker).where(Worker.id.in_(involved_worker_ids))).all()}
        if involved_worker_ids
        else {}
    )
    worker_rows = []
    for w in sorted(workers_map.values(), key=lambda item: (item.full_name, str(item.id))):
        worker_section = sections[w.section_id]
        idle = Decimal(0)
        for day in active_days[w.id]:
            idle += max(Decimal(0), worker_section.shift_hours - day_hours[(w.id, day)])

        w_tasks = tasks_by_worker.get(w.id, [])
        worked = sum((hours for (_, hw), hours in task_hours.items() if hw == w.id), Decimal(0))

        norm_total = Decimal(0)
        fact_total = Decimal(0)
        awaiting_total = Decimal(0)
        for task in w_tasks:
            if task.status != TaskStatus.ACCEPTED:
                continue
            if task.norm_hours is not None:
                norm_total += task.norm_hours
                fact_total += task_hours[(task.id, w.id)]
            if shop.shift_start is not None and task.submitted_at is not None and task.accepted_at is not None:
                awaiting_total += working_hours_between(
                    task.submitted_at, task.accepted_at, windows=_windows_for(task.section_id), tz=tz,
                )

        worker_rows.append(
            {
                "worker_id": str(w.id),
                "worker_name": w.full_name,
                "idle_hours": fixed(idle, 2),
                "worked_hours": fixed(worked, 2),
                "awaiting_hours": None if shop.shift_start is None else fixed(awaiting_total, 2),
                "norm_hours": fixed(norm_total, 2),
                "fact_hours": fixed(fact_total, 2),
            }
        )

    reason_counts: dict[UUID, int] = defaultdict(int)
    for task in tasks:
        if task.blocked_at is not None and task.blocked_reason_id is not None:
            reason_counts[task.blocked_reason_id] += 1

    reason_rows = []
    if reason_counts and counts["blocked"] > 0:
        reasons_map = {
            r.id: r
            for r in s.scalars(select(BlockReason).where(BlockReason.id.in_(reason_counts))).all()
        }
        total_blocked = Decimal(counts["blocked"])
        ordered = sorted(
            reason_counts.items(),
            key=lambda pair: (-pair[1], reasons_map[pair[0]].position, reasons_map[pair[0]].name, str(pair[0])),
        )
        unit = Decimal("0.0001")
        raw = [Decimal(cnt) / total_blocked for _, cnt in ordered]
        shares = [(value / unit).to_integral_value(rounding="ROUND_FLOOR") for value in raw]
        leftover = int(Decimal(1) / unit - sum(shares))
        for index in sorted(range(len(raw)), key=lambda i: (-(raw[i] / unit - shares[i]), i))[:leftover]:
            shares[index] += 1
        for (r_id, cnt), share in zip(ordered, shares):
            reason = reasons_map[r_id]
            reason_rows.append(
                {
                    "reason_id": str(reason.id),
                    "name": reason.name,
                    "count": cnt,
                    "share": fixed(share * unit, 4),
                }
            )

    no_order_entries = [entry for entry in period_entries if entry.order_id is None]
    no_order_hours = sum((entry.hours for entry in no_order_entries), Decimal(0))
    if include_pay:
        approved_no_order = [entry for entry in no_order_entries if entry.status == EntryStatus.APPROVED]
        no_order_wages = money(_no_order_wages(s, approved_no_order, sections, holidays))
    else:
        no_order_wages = None

    return {
        "from": json_value(date_from),
        "to": json_value(date_to),
        "counts": counts,
        "workers": worker_rows,
        "reasons": reason_rows,
        "no_order": {
            "hours": fixed(no_order_hours, 2),
            "wages": no_order_wages,
        },
    }
