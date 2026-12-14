"""Каркас диспетчера (D1): контекст, прогон шагов и единственный изменяющий вызов — путь агента."""

import importlib
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, Protocol, TextIO

from bulat.dispatcher.outcomes import StepResult
from bulat.mcp.client import ApiUnreachable, Transport

# Порядок шагов фиксирован и не зависит от порядка в --steps.
STEP_ORDER = ("allocate", "invoices", "reminders", "cutting", "dayplan", "intake", "summary")

# Код ошибки API идёт в stderr: берётся только машинный код, иначе — unexpected_status.
_ERROR_CODE = re.compile(r"[a-z][a-z0-9_]{0,63}")


class Model(Protocol):
    def complete_json(self, messages: list[dict]) -> dict: ...


@dataclass
class DispatcherContext:
    api: Transport
    model: Model | None
    today: date
    stderr: TextIO
    min_confidence: Decimal = Decimal("0.8")
    # Куда шаг summary пишет текст сводки; None — текст идёт в stdout полем summary_text.
    summary_out: Path | None = None
    # Модель зрения (пул BULAT_VISION_POOL): только шаг intake читает ею страницы-сканы.
    vision: Model | None = None
    # Целевая дата плана дня (--date); None — дату выбирает сервер (следующий рабочий день цеха).
    plan_date: date | None = None

    def call(self, method: str, path: str, *, params: dict | None = None,
             body: dict | None = None) -> tuple[int, Any]:
        # HTTP — только транспорт контекста: своих соединений шаги не открывают.
        return self.api.request(method, path, params=params, body=body)

    def report(self, step: str, code: str) -> None:
        # stderr — только «dispatcher: <шаг>: <код>», без текстов операций, имён и реквизитов.
        print(f"dispatcher: {step}: {code}", file=self.stderr)


def error_code(status: int, body: Any) -> str:
    code = body.get("error") if isinstance(body, dict) else None
    if status >= 400 and isinstance(code, str) and _ERROR_CODE.fullmatch(code):
        return code
    return "unexpected_status"


def read(ctx: DispatcherContext, path: str, params: dict | None = None) -> Any:
    status, body = ctx.call("GET", path, params=params)
    if status != 200:
        # Без входных данных шаг не работает: исключение runner запишет как unexpected_error.
        raise RuntimeError(error_code(status, body))
    return body


def report_error(ctx: DispatcherContext, result: StepResult, step: str, code: str) -> None:
    # Ошибка позиции: считается и в outcomes под своим кодом, и в errors; в stderr — только шаг и код.
    result.add(code, error=True)
    ctx.report(step, code)


def act_detail(ctx: DispatcherContext, name: str, payload: dict, *, reason: str, source_doc: str,
               propose: bool) -> tuple[str, Any]:
    """Как act, но тело ответа сервера отдаётся и при отказе: шагу нужен detail.reason."""
    status, body = ctx.call("POST", f"/agent/actions/{name}",
                            body={"payload": payload, "reason": reason, "source_doc": source_doc, "propose": propose})
    if status == 200:
        return "done", body
    if status == 201:
        return "proposed", body
    if status == 403 and isinstance(body, dict) and body.get("error") == "action_disabled":
        return "disabled", body
    return error_code(status, body), body


def act(ctx: DispatcherContext, name: str, payload: dict, *, reason: str, source_doc: str,
        propose: bool) -> tuple[str, dict | None]:
    outcome, body = act_detail(ctx, name, payload, reason=reason, source_doc=source_doc, propose=propose)
    if outcome in ("done", "proposed"):
        return outcome, body
    return outcome, None


def _step(name: str):
    # Модуль шага — bulat.dispatcher.<шаг> с функцией run(ctx) -> StepResult.
    return importlib.import_module(f"bulat.dispatcher.{name}").run


def run_steps(ctx: DispatcherContext, steps: list[str]) -> dict:
    unknown = [name for name in steps if name not in STEP_ORDER]
    if unknown:
        raise ValueError("unknown_step")
    results: dict[str, StepResult] = {}
    for name in STEP_ORDER:
        if name not in steps:
            continue
        try:
            results[name] = _step(name)(ctx)
        except Exception as error:
            # Исключение шага — ошибка позиции; текст исключения наружу не идёт, следующий шаг работает.
            # Обрыв API посреди шага — свой код: его чинят сетью, а не кодом шага.
            code = "api_unreachable" if isinstance(error, ApiUnreachable) else "unexpected_error"
            failed = StepResult()
            failed.add(code, error=True)
            ctx.report(name, code)
            results[name] = failed
    return {
        "today": ctx.today.isoformat(),
        "model": "gateway" if ctx.model is not None else "none",
        "vision": "gateway" if ctx.vision is not None else "none",
        "steps": {name: {"outcomes": dict(result.outcomes), **result.extra} for name, result in results.items()},
        "errors": sum(result.errors for result in results.values()),
    }


__all__ = ["STEP_ORDER", "DispatcherContext", "Model", "act", "act_detail", "error_code", "read", "report_error",
           "run_steps"]
