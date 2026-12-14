"""`bulat dispatcher run` (D11): шаги диспетчера против API Булата под токеном агента.

stdout — один JSON-объект; stderr — строки `dispatcher: <шаг>: <код>`. Код выхода: 2 — ошибка настройки (stdout
пуст), 1 — ошибка позиции, 0 — у каждой позиции известный исход. Токен, ключ шлюза и тексты операций не печатаются.
"""

import argparse
import json
import os
import sys
from collections.abc import Mapping
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import TextIO

from bulat.dispatcher.runner import STEP_ORDER, DispatcherContext, Model, error_code, run_steps
from bulat.llm import gateway_from_env, vision_from_env
from bulat.mcp.client import ApiClient, ApiUnreachable, Transport, _valid_base_url


class ConfigError(Exception):
    """Ошибка настройки: в тексте — только машинный код."""


class _Parser(argparse.ArgumentParser):
    # argparse печатает usage и выходит сам; здесь любая ошибка разбора — код настройки и exit 2.
    def error(self, message):
        raise ConfigError("arguments_invalid")


def _steps(value: str) -> list[str]:
    names = [name.strip() for name in value.split(",")]
    if not names or any(name not in STEP_ORDER for name in names):
        raise ConfigError("steps_invalid")
    return names


def _min_confidence(value: str) -> Decimal:
    try:
        number = Decimal(value)
    except InvalidOperation:
        raise ConfigError("min_confidence_invalid") from None
    if not number.is_finite() or not Decimal(0) <= number <= Decimal(1):
        raise ConfigError("min_confidence_invalid")
    return number


def _today(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ConfigError("today_invalid") from None


def _plan_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ConfigError("date_invalid") from None


def _parse(argv: list[str]) -> argparse.Namespace:
    parser = _Parser(prog="bulat dispatcher run")
    parser.add_argument("--api-url", default="http://127.0.0.1:8000")
    parser.add_argument("--token-file")
    # dayplan — вечернее задание: в утренний прогон по умолчанию не входит, его просят явно (--steps dayplan).
    parser.add_argument("--steps", default=",".join(name for name in STEP_ORDER if name != "dayplan"))
    parser.add_argument("--today")
    parser.add_argument("--date")
    parser.add_argument("--min-confidence", default="0.8")
    parser.add_argument("--summary-out", type=Path)
    args = parser.parse_args(argv)
    args.steps = _steps(args.steps)
    args.min_confidence = _min_confidence(args.min_confidence)
    args.date = None if args.date is None else _plan_date(args.date)
    args.today = None if args.today is None else _today(args.today)
    return args


def _read_token(token_file: str | None) -> str:
    # Как у bulat mcp: пустой или нечитаемый файл — то же, что его отсутствие.
    if not token_file:
        return ""
    try:
        return Path(token_file).read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return ""


def _check_me(api: Transport) -> None:
    try:
        status, body = api.request("GET", "/auth/me")
    except ApiUnreachable:
        raise ConfigError("api_unreachable") from None
    if status == 401:
        code = error_code(status, body)
        raise ConfigError("invalid_credentials" if code == "unexpected_status" else code)
    if status != 200:
        # api_unreachable — только сеть; ответ сервера называет свой код.
        raise ConfigError(error_code(status, body))


def _shop_today(api: Transport) -> date:
    # Без --today день — "on" утренней сводки без параметра: сегодня в часовом поясе цеха.
    try:
        status, body = api.request("GET", "/reports/morning")
    except ApiUnreachable:
        raise ConfigError("api_unreachable") from None
    if status != 200:
        # Например, no_effective_rate: сводка не строится — тогда день задают --today.
        raise ConfigError(error_code(status, body))
    try:
        return date.fromisoformat(body["on"])
    except (ValueError, TypeError, KeyError):
        raise ConfigError("unexpected_status") from None


def _configure(argv: list[str], transport: Transport | None, model: Model | None, vision: Model | None,
               env: Mapping[str, str]) -> tuple[argparse.Namespace, Transport, Model | None, Model | None, date]:
    # Порядок проверок задан: аргументы → токен → адрес API → адрес шлюза → GET /auth/me.
    args = _parse(argv)
    token = _read_token(args.token_file or env.get("BULAT_AGENT_TOKEN_FILE"))
    if not token:
        raise ConfigError("token_file_required")
    # Адрес проверяется и при внедрённом транспорте: ошибка в --api-url не должна всплыть только в бою.
    if not _valid_base_url(args.api_url):
        raise ConfigError("api_url_invalid")
    api = transport if transport is not None else ApiClient(args.api_url, token)
    if model is None:
        try:
            model = gateway_from_env(env)
        except ValueError as error:
            # Код причины — из gateway_from_env: llm_url_invalid или llm_max_tokens_invalid.
            raise ConfigError(str(error)) from None
    if vision is None:
        try:
            vision = vision_from_env(env)
        except ValueError as error:
            # Код причины — из vision_from_env: vision_max_tokens_invalid или vision_timeout_invalid.
            raise ConfigError(str(error)) from None
    _check_me(api)
    # Шаг dayplan дату от цеха не читает (её выбирает сервер): вечерний прогон не тянет утреннюю сводку впустую.
    only_dayplan = args.steps == ["dayplan"]
    today = args.today if args.today is not None else (date.today() if only_dayplan else _shop_today(api))
    return args, api, model, vision, today


def main(argv: list[str], *, transport: Transport | None = None, model: Model | None = None,
         vision: Model | None = None, env: Mapping[str, str] = os.environ, stdout: TextIO | None = None,
         stderr: TextIO | None = None) -> int:
    # Потоки берутся в момент вызова: значение по умолчанию в сигнатуре связалось бы при импорте.
    stdout = sys.stdout if stdout is None else stdout
    stderr = sys.stderr if stderr is None else stderr
    try:
        args, api, model, vision, today = _configure(argv, transport, model, vision, env)
    except ConfigError as error:
        print(f"dispatcher: config: {error}", file=stderr)
        return 2
    ctx = DispatcherContext(api=api, model=model, today=today, stderr=stderr, min_confidence=args.min_confidence,
                            summary_out=args.summary_out, vision=vision, plan_date=args.date)
    result = run_steps(ctx, args.steps)
    print(json.dumps(result, ensure_ascii=False), file=stdout)
    return 1 if result["errors"] > 0 else 0


__all__ = ["main"]
