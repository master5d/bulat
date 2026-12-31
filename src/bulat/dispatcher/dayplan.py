"""Шаг плана дня (план D): правила раскладывают остаток нормы по работникам, модель пишет тексты, предложение — одно.

Расчёт часов детерминированный. Модель пишет только текст задания; любая её ошибка — шаблон, не ошибка шага.
Единственный изменяющий вызов — `task.plan_day` с `propose=True` по отпечатку входа.
"""

import json
from datetime import date
from decimal import ROUND_DOWN, Decimal

from bulat.dispatcher.outcomes import StepResult
from bulat.dispatcher.priority import format_number as _hours, priority
from bulat.dispatcher.prompts import DAYPLAN_TEXT_PROMPT
from bulat.dispatcher.runner import DispatcherContext, act, read, report_error
from bulat.llm import ModelAnswerInvalid, ModelUnavailable

STEP = "dayplan"
MAX_SLOTS = 4
TEXT_LIMIT = 300
RATIONALE_LIMIT = 300
MAX_ITEMS = 200
_QUARTER = Decimal("0.25")


def _floor_quarter(value: Decimal) -> Decimal:
    return (value / _QUARTER).to_integral_value(rounding=ROUND_DOWN) * _QUARTER


def allocate(section_input: dict, target: date = date.min) -> list[dict]:
    """Очередь по доле занятого времени маршрута, задания только на остаток своего участка."""
    workers = [{"id": str(w["worker_id"]), "hours": Decimal(str(w["free_hours"])),
                "slots": min(int(w["free_slots"]), MAX_SLOTS)} for w in section_input["workers"]]
    positions = []
    for pos in section_input["positions"]:
        remaining = Decimal(str(pos.get("remaining_hours") or 0))
        route = Decimal(str(pos.get("route_remaining_hours", remaining) or 0))
        if remaining < _QUARTER or route <= 0:
            continue
        available = pos.get("working_hours")
        due = date.fromisoformat(pos["ready_by"]) if pos.get("ready_by") else None
        urgency = priority(route, Decimal(str(available)) if available is not None else None, due, target)
        key = (urgency.rank, pos["position"], str(pos.get("order_id")))
        positions.append((key, pos, remaining, urgency.rationale))
    items: list[dict] = []
    for _, pos, remaining, rationale in sorted(positions, key=lambda row: row[0]):
        first = len(items)
        for worker in workers:
            if remaining < _QUARTER:
                break
            if worker["slots"] <= 0 or worker["hours"] < _QUARTER:
                continue
            norm = _floor_quarter(min(remaining, worker["hours"]))
            items.append({"worker_id": worker["id"], "section_id": str(section_input["section_id"]),
                          "order_id": pos.get("order_id"), "norm_hours": norm,
                          "rationale": rationale,
                          "order_title": pos.get("order_title"), "parts": pos.get("parts", [])})
            worker["hours"] -= norm
            worker["slots"] -= 1
            remaining -= norm
        if remaining >= _QUARTER:
            note = f"не хватило часов участка: {_hours(remaining)} ч"
            if len(items) > first:
                items[-1]["rationale"] += f"; {note}"
                items[-1]["shortage"] = remaining
            else:
                # Свободных часов нет совсем: позиция без задания, причина — у ближайшего соседа не записывается.
                items.append({"worker_id": None, "section_id": str(section_input["section_id"]),
                              "order_id": pos.get("order_id"), "norm_hours": Decimal("0"),
                              "rationale": f"{rationale}; {note}",
                              "shortage": remaining, "order_title": pos.get("order_title"), "parts": pos.get("parts", [])})
        for item in items[first:]:
            item["rationale"] = item["rationale"][:RATIONALE_LIMIT]
    return items


def _reason(date_text: str, planned: list[tuple[dict, str]], shortages: dict[str, Decimal]) -> str:
    """Итог для очереди решений: по участкам число заданий и часы, затем нехватка часов (спека, «Решение в очереди»)."""
    per: dict[str, list] = {}
    for item, name in planned:
        row = per.setdefault(name, [0, Decimal(0)])
        row[0] += 1
        row[1] += item["norm_hours"]
    parts = [f"{name}: {count} заданий, {_hours(hours)} ч" for name, (count, hours) in per.items()]
    lacks = [f"{name} {_hours(value)} ч" for name, value in shortages.items() if value > 0]
    text = "; ".join(parts)
    if lacks:
        text += "; не хватило часов: " + ", ".join(lacks)
    rule = "Сначала просроченные заказы, затем по убыванию доли занятых часов до срока. При равной доле решает позиция."
    return f"план дня {date_text}. {text}. {rule}"[:500]


def _template(position: dict, section_name: str) -> str:
    norm = _hours(Decimal(str(position["norm_hours"])))
    title = position.get("order_title")
    return f"{title}: {section_name}, норма {norm} ч" if title else f"{section_name}, норма {norm} ч"


PARTS_SHOWN = 5


def write_text(ctx: DispatcherContext, position: dict, section_name: str) -> tuple[str, str]:
    """Текст задания и его источник: `model` или `template`."""
    fallback = (_template(position, section_name), "template")
    # Без деталей модели писать не из чего: шаблон, вызова шлюза нет.
    if ctx.model is None or not position.get("parts"):
        return fallback
    data = {"section": section_name, "order": position.get("order_title"),
            "norm_hours": _hours(Decimal(str(position["norm_hours"]))), "parts_total": len(position["parts"]),
            "parts": [{k: v for k, v in part.items() if v not in (None, [], "")}
                      for part in position["parts"][:PARTS_SHOWN]]}
    messages = [{"role": "system", "content": DAYPLAN_TEXT_PROMPT},
                {"role": "user", "content": json.dumps(data, ensure_ascii=False)}]
    try:
        answer = ctx.model.complete_json(messages)
    except ModelUnavailable:
        # Шлюз лежит: остальные позиции прогона идут по шаблону без ожидания таймаута на каждой.
        ctx.model = None
        return fallback
    except ModelAnswerInvalid:
        return fallback
    text = answer.get("text") if isinstance(answer, dict) else None
    if (not isinstance(text, str) or not text.strip() or len(text.strip()) > TEXT_LIMIT
            or "\x00" in text):
        return fallback
    return text.strip(), "model"


def run(ctx: DispatcherContext) -> StepResult:
    result = StepResult()
    params = {"date": ctx.plan_date.isoformat()} if ctx.plan_date is not None else None
    data = read(ctx, "/day-plan/input", params)
    fingerprint = str(data["fingerprint"])
    if data.get("pending_fingerprint") == fingerprint:
        result.add("already_proposed")
        return result
    planned = []
    shortages: dict[str, Decimal] = {}
    target = date.fromisoformat(data["date"])
    for section in data["sections"]:
        for item in allocate(section, target):
            if item.get("shortage"):
                shortages[section["name"]] = shortages.get(section["name"], Decimal(0)) + item["shortage"]
            if item["worker_id"] is not None:
                planned.append((item, section["name"]))
    planned = planned[:MAX_ITEMS]
    if not planned:
        result.add("nothing_to_plan")
        return result
    items = []
    counts = {"text_model": 0, "text_template": 0}
    for item, name in planned:
        text, source = write_text(ctx, item, name)
        counts["text_model" if source == "model" else "text_template"] += 1
        items.append({"worker_id": item["worker_id"], "section_id": item["section_id"],
                      "order_id": item["order_id"], "text": text, "norm_hours": str(item["norm_hours"]),
                      "rationale": item["rationale"], "text_source": source})
    result.extra.update(counts)
    outcome, _ = act(ctx, "task.plan_day", {"date": data["date"], "items": items},
                     reason=_reason(data["date"], planned, shortages),
                     source_doc=f"day_plan:{data['date']}:{fingerprint}", propose=True)
    if outcome in ("proposed", "disabled"):
        result.add(outcome)
    else:
        report_error(ctx, result, STEP, outcome)
    return result


__all__ = ["allocate", "run", "write_text"]
