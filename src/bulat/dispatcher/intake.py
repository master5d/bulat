"""Шаг приёма проекта из PDF: колонки неопознанных таблиц (текстовый пул) и строки сканов (пул зрения).

Сервер модель не зовёт: шаг берёт очередь `GET /intake-work`, спрашивает шлюз и возвращает ответ действием реестра
(`inquiry.intake.model_columns`, `inquiry.intake.model_page`). Текст PDF и ответ модели — данные: ответ с лишними
ключами отвергается целиком, цифры текстовой модели в ведомость не идут, в `reason` и `source_doc` — только коды.
"""

import base64
import binascii
import json
from typing import Any

from bulat.dispatcher.outcomes import StepResult
from bulat.dispatcher.prompts import INTAKE_COLUMNS_PROMPT, INTAKE_VISION_PROMPT
from bulat.dispatcher.runner import DispatcherContext, act_detail, error_code, read, report_error
from bulat.intake.headers import ELEMENT_FIELDS, FIELDS
from bulat.llm import ModelAnswerInvalid, ModelUnavailable, image_part
from bulat.privacy import MaskContext, MaskingRefused, assert_masked, mask

STEP = "intake"
COLUMNS_ACTION = "inquiry.intake.model_columns"
PAGE_ACTION = "inquiry.intake.model_page"
SKIP = "skip"

_COLUMN_CHOICES = {"spec": [*FIELDS, SKIP], "elements": [*ELEMENT_FIELDS, SKIP]}
# Отказы сервера: разбор изменили или закрыли — позицию отвечать уже незачем.
_STALE_CODES = frozenset({"intake_stale", "intake_not_open", "inquiry_not_draft", "inquiry_closed"})
# Причины отказа картинки, после которых страница не отрендерится никогда; срыв по времени («timeout») к ним не относится.
_UNREADABLE_REASONS = frozenset({"damaged", "too_large"})


def columns_message(header: list[str], rows: list[list[str]]) -> str:
    """Сообщение пользователя для колонок: каждая ячейка — через mask() одного MaskContext, затем assert_masked."""
    context = MaskContext()
    message = {
        "header": [mask(cell, context) for cell in header],
        "rows": [[mask(cell, context) for cell in row] for row in rows],
        "fields": _COLUMN_CHOICES,
    }
    text = json.dumps(message, ensure_ascii=False)
    assert_masked(text)
    return text


def decide_columns(answer: dict, width: int) -> tuple[str, str | None, dict[str, int] | None]:
    """Проверяет форму ответа и возвращает исход, вид таблицы и разметку."""
    if not isinstance(answer, dict) or not set(answer) <= {"kind", "columns"}:
        return "failed", None, None
    kind = answer.get("kind")
    if kind == "none" and isinstance(answer.get("columns", []), list):
        return "not_spec", None, None
    if not isinstance(kind, str) or kind not in _COLUMN_CHOICES:
        return "failed", None, None
    columns = answer.get("columns")
    if not isinstance(columns, list) or len(columns) != width:
        return "failed", None, None
    if not all(isinstance(item, str) and item in _COLUMN_CHOICES[kind] for item in columns):
        return "failed", None, None
    named = [item for item in columns if item != SKIP]
    if len(named) != len(set(named)):
        return "failed", None, None
    return "mapped", kind, {item: index for index, item in enumerate(columns) if item != SKIP}


def decide_page(answer: dict) -> tuple[str, list[dict]]:
    """Ответ {"tables": [...]}: (empty, []) | (rows, таблицы) | (failed, []). Пределы и имя марки проверяет сервер."""
    if not isinstance(answer, dict) or set(answer) != {"tables"} or not isinstance(answer["tables"], list):
        return "failed", []
    tables = []
    for table in answer["tables"]:
        checked = _checked_table(table)
        if checked is None:
            return "failed", []
        tables.append(checked)
    return ("rows", tables) if tables else ("empty", [])


def _checked_table(table: Any) -> dict | None:
    if not isinstance(table, dict) or not set(table) <= {"mark", "units_ok", "rows"}:
        return None
    mark, units_ok, rows = table.get("mark"), table.get("units_ok"), table.get("rows")
    if not (mark is None or isinstance(mark, str)) or not isinstance(units_ok, bool):
        return None
    # Пустой список строк сервер отвергает по схеме (не bad_rows) — такой ответ шаг не отправляет.
    if not isinstance(rows, list) or not rows:
        return None
    for row in rows:
        if not isinstance(row, dict) or not set(row) <= set(FIELDS):
            return None
        if not all(isinstance(value, str) for value in row.values()):
            return None
    return {"mark": mark, "units_ok": units_ok, "rows": rows}


def _busy(pending: list[dict]) -> set[tuple[str, str, str]]:
    """Свои ожидающие решения: (действие, заявка, таблица или страница)."""
    found: set[tuple[str, str, str]] = set()
    for item in pending:
        payload = item.get("payload")
        if not isinstance(payload, dict):
            continue
        if item.get("action") == COLUMNS_ACTION:
            found.add((COLUMNS_ACTION, str(payload.get("inquiry_id")), str(payload.get("table"))))
        elif item.get("action") == PAGE_ACTION:
            found.add((PAGE_ACTION, str(payload.get("inquiry_id")), str(payload.get("page"))))
    return found


def _revision(body: Any) -> int | None:
    result = body.get("result") if isinstance(body, dict) else None
    revision = result.get("revision") if isinstance(result, dict) else None
    return revision if type(revision) is int else None


class _Pass:
    """Один прогон шага: ревизии разборов, закрытые заявки, выключенные действия и недоступные пулы."""

    def __init__(self, ctx: DispatcherContext) -> None:
        self.ctx = ctx
        self.result = StepResult(extra={})
        self.revisions: dict[str, int] = {}
        self.stale: set[str] = set()
        self.disabled: set[str] = set()
        self.down: set[str] = set()
        # Ступень 1: действие, которому нужно одобрение человека, и разборы, у которых решение уже ждёт его.
        self.approval: set[str] = set()
        self.waiting: set[str] = set()

    def held(self, name: str, inquiry: str, key: tuple[str, str, str], busy: set) -> bool:
        """Позиция уже предложена; на ступени 1 — ещё и разбор ждёт решения по любой позиции."""
        if key in busy:
            return True
        # Ревизия разбора на proposed не меняется: второе решение по тому же разбору после одобрения первого
        # упало бы с intake_stale, поэтому на ступени 1 разбор получает не больше одной позиции за раз.
        return name in self.approval and inquiry in self.waiting

    def model_invalid(self, reason: str) -> None:
        # Класс отказа — только код (not_json, no_content, truncated, answer_rejected), без текста PDF и ответа.
        reasons = self.result.extra.setdefault("model_invalid", {})
        reasons[reason] = reasons.get(reason, 0) + 1

    def unavailable(self, pool: str) -> None:
        # Первая недоступность пула — одна ошибка на пул; остальные позиции пула в этом прогоне не спрашиваются.
        self.down.add(pool)
        report_error(self.ctx, self.result, STEP, "model_unavailable")

    def send(self, name: str, inquiry: str, payload: dict, *, reason: str, source_doc: str, label: str) -> str:
        """Ответ серверу; возвращает done | proposed | disabled | stale | rejected | error."""
        revision = self.revisions[inquiry]
        outcome, body = act_detail(self.ctx, name, {"inquiry_id": inquiry, "revision": revision, **payload},
                                   reason=reason, source_doc=source_doc, propose=False)
        if outcome == "done":
            self.result.add(label)
            new = _revision(body)
            if new is None:
                self.stale.add(inquiry)
            else:
                self.revisions[inquiry] = new
            return "done"
        if outcome == "proposed":
            self.result.add("proposed")
            self.waiting.add(inquiry)
            return "proposed"
        if outcome == "disabled":
            self.result.add("disabled")
            self.disabled.add(name)
            return "disabled"
        if outcome in _STALE_CODES:
            self.result.add("stale")
            self.stale.add(inquiry)
            return "stale"
        detail = body.get("detail") if isinstance(body, dict) else None
        why = detail.get("reason") if isinstance(detail, dict) else None
        if outcome == "inquiry_invalid" and why == "not_pending":
            # Кто-то уже ответил по этой позиции; ревизия разбора не менялась.
            self.result.add("stale")
            return "stale"
        report_error(self.ctx, self.result, STEP, outcome)
        # Схема payload (invalid_request) и ядро (bad_mapping, bad_rows) отвергают ответ по существу: источник
        # правды — сервер; шаг шлёт вердикт failed, чтобы позиция не запрашивалась каждый прогон.
        if outcome == "invalid_request" or (outcome == "inquiry_invalid" and why in ("bad_mapping", "bad_rows")):
            return "rejected"
        return "error"

    def columns(self, item: dict, busy: set) -> None:
        inquiry, table = str(item["inquiry_id"]), str(item["table"])
        self.revisions.setdefault(inquiry, item["revision"])
        if inquiry in self.stale:
            return
        if COLUMNS_ACTION in self.disabled:
            self.result.add("disabled")
            return
        if self.held(COLUMNS_ACTION, inquiry, (COLUMNS_ACTION, inquiry, table), busy):
            self.result.add("already_proposed")
            return
        if self.ctx.model is None:
            self.result.add("no_model")
            return
        if "text" in self.down:
            return
        try:
            text = columns_message(item["header"], item["rows"])
        except MaskingRefused:
            self.result.add("masking_refused")
            return
        messages = [{"role": "system", "content": INTAKE_COLUMNS_PROMPT}, {"role": "user", "content": text}]
        outcome, kind, mapping = "failed", None, None
        try:
            answer = self.ctx.model.complete_json(messages)
        except ModelUnavailable:
            self.unavailable("text")
            return
        except ModelAnswerInvalid as error:
            self.model_invalid(str(error))
        else:
            outcome, kind, mapping = decide_columns(answer, len(item["header"]))
            if outcome == "failed":
                self.model_invalid("answer_rejected")
        payload = {"table": table, "outcome": outcome}
        if outcome == "mapped":
            payload.update(kind=kind, mapping=mapping)
        source = f"intake:{inquiry}:{table}"
        status = self.send(COLUMNS_ACTION, inquiry, payload, reason=f"модель: колонки {table} → {outcome}",
                           source_doc=source, label=outcome)
        if status == "rejected":
            # Сервер отказал по существу ответа: вердикт failed, чтобы таблица не запрашивалась каждый прогон.
            self.send(COLUMNS_ACTION, inquiry, {"table": table, "outcome": "failed"},
                      reason=f"модель: колонки {table} → failed", source_doc=source, label="failed")

    def image(self, inquiry: str, page: int) -> bytes | None:
        status, body = self.ctx.call("GET", f"/inquiries/{inquiry}/intake/pages/{page}/image")
        if status == 404:
            # Страницу уже ответили или разбор закрыт: очередь устарела.
            self.result.add("stale")
            return None
        if status != 200:
            code = error_code(status, body)
            report_error(self.ctx, self.result, STEP, code)
            detail = body.get("detail") if isinstance(body, dict) else None
            why = detail.get("reason") if isinstance(detail, dict) else None
            if code == "project_file_invalid" and why in _UNREADABLE_REASONS:
                # Страница повреждена или слишком велика и не отрендерится: вердикт failed, чтобы её не запрашивали
                # каждый прогон. Срыв по времени и любая другая причина — только ошибка, следующий прогон попробует снова.
                self.send(PAGE_ACTION, inquiry, {"page": page, "outcome": "failed"},
                          reason=f"зрение: страница {page} → failed", source_doc=f"intake:{inquiry}:p{page}",
                          label="failed")
            return None
        try:
            return base64.b64decode(body["data"], validate=True)
        except (KeyError, TypeError, ValueError, binascii.Error):
            report_error(self.ctx, self.result, STEP, "image_invalid")
            return None

    def page(self, item: dict, busy: set) -> None:
        inquiry, page = str(item["inquiry_id"]), item["page"]
        self.revisions.setdefault(inquiry, item["revision"])
        if inquiry in self.stale:
            return
        if PAGE_ACTION in self.disabled:
            self.result.add("disabled")
            return
        if self.held(PAGE_ACTION, inquiry, (PAGE_ACTION, inquiry, str(page)), busy):
            self.result.add("already_proposed")
            return
        if self.ctx.vision is None:
            self.result.add("no_vision")
            return
        if "vision" in self.down:
            return
        png = self.image(inquiry, page)
        if png is None:
            return
        # Страница, номер заявки и ревизия модели не нужны: в тексте — только список полей.
        content = [{"type": "text", "text": json.dumps({"fields": list(FIELDS)}, ensure_ascii=False)},
                   image_part(png)]
        messages = [{"role": "system", "content": INTAKE_VISION_PROMPT}, {"role": "user", "content": content}]
        outcome, tables = "failed", []
        try:
            answer = self.ctx.vision.complete_json(messages)
        except ModelUnavailable:
            self.unavailable("vision")
            return
        except ModelAnswerInvalid as error:
            self.model_invalid(str(error))
        else:
            outcome, tables = decide_page(answer)
            if outcome == "failed":
                self.model_invalid("answer_rejected")
        payload: dict = {"page": page, "outcome": outcome}
        if outcome == "rows":
            payload["tables"] = tables
        source = f"intake:{inquiry}:p{page}"
        status = self.send(PAGE_ACTION, inquiry, payload, reason=f"зрение: страница {page} → {outcome}",
                           source_doc=source, label=outcome)
        if status == "rejected":
            self.send(PAGE_ACTION, inquiry, {"page": page, "outcome": "failed"},
                      reason=f"зрение: страница {page} → failed", source_doc=source, label="failed")


def run(ctx: DispatcherContext) -> StepResult:
    work = read(ctx, "/intake-work")
    busy = _busy(read(ctx, "/decisions", {"status": "pending"}))
    state = _Pass(ctx)
    # Ступень 0 известна до работы: модель, картинка и сервер для такой позиции не зовутся.
    for item in read(ctx, "/actions"):
        if item.get("name") in (COLUMNS_ACTION, PAGE_ACTION):
            if item.get("stage") == 0:
                state.disabled.add(item["name"])
            elif item.get("stage") == 1:
                state.approval.add(item["name"])
    # Разборы, у которых уже есть ожидающее решение по любому из двух действий.
    state.waiting.update(inquiry for _action, inquiry, _target in busy)
    # Сначала все таблицы, потом все страницы; внутри — как отдал сервер.
    for item in work.get("columns", []):
        state.columns(item, busy)
    for item in work.get("pages", []):
        state.page(item, busy)
    return state.result


__all__ = ["STEP", "columns_message", "decide_columns", "decide_page", "run"]
