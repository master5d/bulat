"""Приоритет по остатку маршрута. Для сортировки берём долю до округления."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal


def format_number(value: Decimal) -> str:
    text = format(value.quantize(Decimal("0.01")), "f").rstrip("0").rstrip(".")
    return text.replace(".", ",")


@dataclass(frozen=True)
class Priority:
    rank: tuple[int | Decimal, ...]
    zone: str
    reason: str

    @property
    def rationale(self) -> str:
        label = {"red": "Красная зона", "yellow": "Жёлтая зона", "green": "Зелёная зона",
                 "none": "Без оценки"}[self.zone]
        return f"{label}. {self.reason}"


def priority(remaining: Decimal | None, available: Decimal | None, ready_by: date | None,
             target: date) -> Priority:
    if remaining is None:
        return Priority((4,), "none", "Норма по маршруту не задана")
    if remaining <= 0:
        return Priority((3,), "green", "Остаток по маршруту 0 ч")
    work = f"по маршруту осталось {format_number(remaining)} ч"
    if ready_by is None:
        return Priority((2,), "none", f"Срок не задан, {work}")
    if ready_by < target:
        return Priority((0, -remaining), "red", f"Срок {ready_by} просрочен, {work}")
    if available is None:
        # Старый сервер отдаёт только сроки и остатки по участку.
        return Priority((1, ready_by.toordinal(), -remaining), "none", f"Срок {ready_by}, нет календаря, {work}")
    if available <= 0:
        return Priority((0, -remaining), "red", f"До {ready_by} нет рабочих часов, {work}")
    share = remaining / available
    zone = "red" if share >= 1 else "yellow" if share >= Decimal("0.5") else "green"
    reason = f"До {ready_by} по календарю {format_number(available)} ч, {work} ({format_number(share * 100)} %)"
    return Priority((1, -share), zone, reason)
