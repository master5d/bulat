"""Шаг разноски (D4): остаток выписки → кандидаты → маскировка → модель → проверка ответа → путь агента.

Ответ модели — данные. Он выбирает только метку из выданных и категорию из допустимых; всё остальное —
`model_invalid`. Единственный изменяющий вызов — `operation.allocate` по той же операции.
"""

import json
from dataclasses import dataclass, replace
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from bulat.dispatcher.outcomes import StepResult
from bulat.dispatcher.prompts import CATEGORY_TITLES, SYSTEM_PROMPT, allowed_categories
from bulat.dispatcher.runner import DispatcherContext, act, error_code, read, report_error
from bulat.llm import ModelAnswerInvalid, ModelUnavailable
from bulat.privacy import MaskContext, MaskingRefused, assert_masked, mask, mask_counterparty

STEP = "allocate"
MAX_CANDIDATES = 25
REASON_LIMIT = 500
_CENT = Decimal("0.01")
_KINDS: tuple[Literal["invoice", "order", "none"], ...] = ("invoice", "order", "none")


def _q2(value: Decimal) -> Decimal:
    return value.quantize(_CENT, rounding=ROUND_HALF_UP)


def _date(value: Any) -> date:
    return date.fromisoformat(value) if value else date.min


@dataclass(frozen=True)
class Operation:
    id: str
    account_id: str
    statement_id: str | None
    day: date
    direction: str
    amount: Decimal
    counterparty_name: str | None
    counterparty_tax_id: str | None
    purpose: str | None

    @classmethod
    def from_api(cls, item: dict) -> "Operation":
        # counterparty_account сюда не берётся: модели он не нужен ни в каком виде.
        return cls(id=str(item["id"]), account_id=str(item["account_id"]),
                   statement_id=item.get("statement_id"), day=_date(item["day"]), direction=item["direction"],
                   amount=_q2(Decimal(item["amount"])), counterparty_name=item.get("counterparty_name"),
                   counterparty_tax_id=item.get("counterparty_tax_id"), purpose=item.get("purpose"))


@dataclass(frozen=True)
class Candidate:
    label: str
    kind: Literal["invoice", "order"]
    id: str
    number: str
    order_id: str
    date: date
    outstanding: Decimal | None = None   # счёт
    order_number: str | None = None      # счёт
    price: Decimal | None = None         # заказ, брутто
    title: str | None = None             # заказ

    @property
    def amount(self) -> Decimal:
        return self.outstanding if self.kind == "invoice" else self.price


@dataclass(frozen=True)
class Allocation:
    choice: Candidate | None
    category: str
    confidence: float
    reason: str


class DispatcherAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    choice: str | None
    category: str
    confidence: float = Field(ge=0, le=1)
    reason: str

    @field_validator("choice", mode="before")
    @classmethod
    def _null_choice(cls, value: Any) -> Any:
        if isinstance(value, str) and value.strip().casefold() in {"null", "none", ""}:
            return None
        return value

    @field_validator("reason", mode="before")
    @classmethod
    def _short_reason(cls, value: Any) -> Any:
        # Длинное пояснение обрезается, а не отвергается: годный выбор не становится model_invalid.
        if isinstance(value, str):
            return value[:200]
        return value


def _number_key(number: str) -> tuple:
    return (0, int(number), "") if number.isascii() and number.isdigit() else (1, 0, number)


def _nearest(candidates: list[Candidate], amount: Decimal, prefix: str) -> list[Candidate]:
    # Ближайшие по сумме; при равной близости — новее по дате, затем по номеру; id — для детерминизма.
    ordered = sorted(candidates, key=lambda item: (_number_key(item.number), item.id), reverse=True)
    ordered.sort(key=lambda item: (abs(item.amount - amount), -item.date.toordinal()))
    return [replace(item, label=f"{prefix}{index}") for index, item in enumerate(ordered[:MAX_CANDIDATES], 1)]


def _gross(order: dict) -> Decimal:
    # Как stage_amounts: брутто = price_net × (1 + vat_rate), до копеек.
    return _q2(Decimal(order["price_net"]) * (Decimal(1) + Decimal(order.get("vat_rate") or 0)))


def build_candidates(op: Operation, invoices: list[dict], orders: list[dict],
                     accounts: list[dict]) -> tuple[list[Candidate], list[Candidate]]:
    account = next((item for item in accounts if str(item["id"]) == op.account_id), None)
    if account is None:
        return [], []
    entity = account.get("legal_entity_id")

    def same_entity(item: dict) -> bool:
        # Счёт без юрлица (касса): кандидаты всех юрлиц — как allocate_operation без сверки юрлица.
        return entity is None or item.get("legal_entity_id") == entity

    order_numbers = {str(item["id"]): item["number"] for item in orders}
    found_invoices = []
    if op.direction == "in":
        for item in invoices:
            if item.get("status") != "issued" or not same_entity(item):
                continue
            outstanding = _q2(Decimal(item["outstanding"]))
            if outstanding <= 0:
                continue
            found_invoices.append(Candidate(
                label="", kind="invoice", id=str(item["id"]), number=str(item["number"]),
                order_id=str(item["order_id"]), date=_date(item.get("issued_on")), outstanding=outstanding,
                order_number=order_numbers.get(str(item["order_id"]))))
    found_orders = [
        Candidate(label="", kind="order", id=str(item["id"]), number=str(item["number"]), order_id=str(item["id"]),
                  date=_date(item.get("estimate_date")), price=_gross(item), title=item.get("title"))
        for item in orders if item.get("status") == "active" and same_entity(item)
    ]
    return _nearest(found_invoices, op.amount, "I"), _nearest(found_orders, op.amount, "O")


def _candidate_payload(candidate: Candidate, context: MaskContext) -> dict:
    if candidate.kind == "invoice":
        return {"label": candidate.label, "kind": "invoice", "number": candidate.number,
                "order": candidate.order_number, "outstanding": str(candidate.outstanding),
                "date": candidate.date.isoformat()}
    return {"label": candidate.label, "kind": "order", "number": candidate.number,
            "title": mask(candidate.title or "", context), "price": str(candidate.price),
            "date": candidate.date.isoformat()}


def user_message(op: Operation, candidates: list[Candidate], context: MaskContext) -> str:
    # Ни id, ни ИНН, ни счёт контрагента в сообщение не входят: id заменены метками I1…, O1….
    message = {
        "operation": {
            "direction": op.direction, "amount": str(op.amount), "day": op.day.isoformat(),
            "counterparty": mask_counterparty(op.counterparty_name, op.counterparty_tax_id, context),
            "purpose": mask(op.purpose or "", context),
        },
        "candidates": [_candidate_payload(candidate, context) for candidate in candidates],
        "categories": {kind: [{"value": value, "title": CATEGORY_TITLES[value]}
                              for value in allowed_categories(op.direction, kind)] for kind in _KINDS},
    }
    return json.dumps(message, ensure_ascii=False)


def decide(answer: dict, op: Operation, candidates: list[Candidate]) -> Allocation | str:
    try:
        parsed = DispatcherAnswer.model_validate(answer)
    except ValidationError:
        return "model_invalid"
    if parsed.choice is None:
        choice, kind = None, "none"
    else:
        choice = next((item for item in candidates if item.label == parsed.choice), None)
        if choice is None:
            return "model_invalid"
        kind = choice.kind
    if parsed.category not in allowed_categories(op.direction, kind):
        return "model_invalid"
    return Allocation(choice=choice, category=parsed.category, confidence=parsed.confidence, reason=parsed.reason)


def needs_review(choice: Candidate | None, op_amount: Decimal, confidence: float, min_confidence: Decimal) -> bool:
    # Частичная оплата счёта — всегда человеку: модель не делит операцию на строки.
    if choice is not None and choice.kind == "invoice" and choice.outstanding < op_amount:
        return True
    return Decimal(str(confidence)) < min_confidence


def allocation_line(op: Operation, choice: Candidate | None, category: str) -> dict:
    # Одна строка на всю сумму; выбор счёта ставит и заказ счёта (CHECK invoice_requires_receipt).
    return {"amount": str(op.amount), "category": category,
            "order_id": choice.order_id if choice else None,
            "invoice_id": choice.id if choice and choice.kind == "invoice" else None}


def _busy(pending: list[dict]) -> set[str]:
    return {str(item["payload"].get("operation_id")) for item in pending
            if item.get("action") == "operation.allocate" and isinstance(item.get("payload"), dict)}


_ACTED = {"done": "allocated", "proposed": "proposed", "disabled": "disabled"}


def _model_invalid(result: StepResult, reason: str) -> None:
    # Класс отказа — только код (not_json, no_content, truncated, answer_rejected), без текста операции.
    result.add("model_invalid")
    reasons = result.extra.setdefault("model_invalid", {})
    reasons[reason] = reasons.get(reason, 0) + 1


def _allocate_one(ctx: DispatcherContext, op: Operation, invoices: list[dict], orders: list[dict],
                  accounts: list[dict], result: StepResult) -> tuple[bool, Candidate | None]:
    """Одна позиция; (тронута, выбор): тронута — разнесена или предложена, выбор — кандидат этого исхода."""
    if ctx.model is None:
        result.add("no_model")
        return False, None
    found_invoices, found_orders = build_candidates(op, invoices, orders, accounts)
    candidates = found_invoices + found_orders
    try:
        text = user_message(op, candidates, MaskContext())
        assert_masked(text)
    except MaskingRefused:
        result.add("masking_refused")
        return False, None
    messages = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": text}]
    try:
        answer = ctx.model.complete_json(messages)
    except ModelUnavailable:
        report_error(ctx, result, STEP, "model_unavailable")
        return False, None
    except ModelAnswerInvalid as error:
        _model_invalid(result, str(error))
        return False, None
    decision = decide(answer, op, candidates)
    if isinstance(decision, str):
        _model_invalid(result, "answer_rejected")
        return False, None
    label = decision.choice.label if decision.choice else "нет"
    reason = f"агент: {label} · уверенность {decision.confidence:.2f} · {decision.reason}"[:REASON_LIMIT]
    outcome, _ = act(ctx, "operation.allocate",
                     {"operation_id": op.id, "lines": [allocation_line(op, decision.choice, decision.category)]},
                     reason=reason, source_doc=f"operation:{op.id}",
                     propose=needs_review(decision.choice, op.amount, decision.confidence, ctx.min_confidence))
    if outcome in _ACTED:
        result.add(_ACTED[outcome])
        if outcome == "disabled":
            return False, None
        return True, decision.choice
    report_error(ctx, result, STEP, outcome)
    return False, None


def _spend(invoices: list[dict], choice: Candidate, amount: Decimal) -> None:
    # Остаток выбранного счёта в списке шага уменьшается на сумму операции: следующая оплата в этом прогоне
    # видит уже уменьшенный остаток (на proposed — консервативно, решение человека ещё не принято).
    for item in invoices:
        if str(item["id"]) == choice.id:
            item["outstanding"] = str(_q2(Decimal(item["outstanding"]) - amount))
            return


def run(ctx: DispatcherContext) -> StepResult:
    result = StepResult(extra={"statements": []})
    # Все неразнесённые операции, а не только последней выписки; по дню, затем по id.
    operations = sorted((Operation.from_api(item) for item in read(ctx, "/operations", {"status": "unallocated"})),
                        key=lambda item: (item.day, item.id))
    # Свои pending — один раз за шаг, до цикла по операциям.
    busy = _busy(read(ctx, "/decisions", {"status": "pending"}))
    accounts = read(ctx, "/accounts")
    # Счета — один раз до цикла; копии строк, потому что остаток выбранного счёта шаг уменьшает сам.
    invoices = [dict(item) for item in read(ctx, "/invoices")]
    orders = read(ctx, "/orders")
    touched: list[str] = []
    for op in operations:
        if op.id in busy:
            result.add("already_proposed")
            continue
        acted, choice = _allocate_one(ctx, op, invoices, orders, accounts, result)
        if acted and choice is not None and choice.kind == "invoice":
            _spend(invoices, choice, op.amount)
        if acted and op.statement_id:
            if op.statement_id not in touched:
                touched.append(op.statement_id)
    for statement_id in touched:
        status, body = ctx.call("GET", f"/statements/{statement_id}/report")
        if status == 200:
            result.extra["statements"].append(body)
        else:
            report_error(ctx, result, STEP, error_code(status, body))
    return result


__all__ = [
    "Allocation", "Candidate", "DispatcherAnswer", "Operation", "allocation_line", "build_candidates", "decide",
    "needs_review", "run", "user_message",
]
