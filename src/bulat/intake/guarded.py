"""Чтение PDF и STEP и построение разбора в отдельном процессе с жёстким сроком."""

import json
import logging
import sys
import warnings
from collections.abc import Callable, Mapping
from math import isfinite
from multiprocessing import get_context
from multiprocessing.connection import Connection
from os import getenv, name as os_name
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

from bulat.errors import ProjectFileInvalid
from bulat.intake.pdf_tables import PdfRead, read_pdf
from bulat.intake.recognize import build_intake
from bulat.intake.step_build import build_step_intake
from bulat.intake.step_read import StepRead, read_step


DEFAULT_RESULT_MAX_BYTES = 16 * 1024 * 1024
DEFAULT_PARSE_MEMORY_MB = 1024
DEFAULT_STEP_PARSE_MEMORY_MB = 2048
MAX_STATUS_BYTES = 32


def _remaining(deadline: float) -> float:
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise ProjectFileInvalid("timeout")
    return remaining


def _limit_memory(
    env_var: str = "BULAT_PROJECT_PARSE_MEMORY_MB", default_mb: int = DEFAULT_PARSE_MEMORY_MB,
) -> None:
    if os_name != "posix":
        return
    import resource

    limit = int(getenv(env_var, str(default_mb))) * 1024**2
    if limit <= 0:
        raise ValueError(f"{env_var} must be positive")
    soft, hard = resource.getrlimit(resource.RLIMIT_AS)
    limit = min([limit, *(value for value in (soft, hard) if value != resource.RLIM_INFINITY)])
    try:
        resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
    except (OSError, ValueError):
        if sys.platform != "darwin":
            raise


def _write_result(intake: dict, result_path: str, deadline: float, max_result_bytes: int) -> None:
    with Path(result_path).open("wb") as output:
        remaining_bytes = max_result_bytes
        for chunk in json.JSONEncoder(allow_nan=False).iterencode(intake):
            _remaining(deadline)
            encoded = chunk.encode("utf-8")
            remaining_bytes -= len(encoded)
            if remaining_bytes < 0:
                raise ProjectFileInvalid("too_large")
            output.write(encoded)


def _child_guard(
    writer: Connection,
    memory_env: str,
    default_memory_mb: int,
    result_path: str,
    deadline: float,
    max_result_bytes: int,
    work: Callable[[], dict],
) -> None:
    logging.disable(logging.CRITICAL)
    warnings.simplefilter("ignore")
    with writer:
        try:
            _limit_memory(memory_env, default_memory_mb)
            intake = work()
            _write_result(intake, result_path, deadline, max_result_bytes)
        except ProjectFileInvalid as error:
            reason = error.detail["reason"]
            status = "timeout" if reason == "read_timeout" else reason
        except MemoryError:
            status = "too_large"
        except Exception:
            # Диагностика библиотеки и исключения могут содержать текст файла проекта.
            status = "damaged"
        else:
            status = "ok"
        writer.send_bytes(status.encode("ascii"))


def _parse_in_child(
    writer: Connection, parse: Callable[..., PdfRead], build: Callable[[PdfRead, Mapping[str, str]], dict],
    pdf_path: str, headers_path: str, result_path: str,
    deadline: float, max_result_bytes: int,
) -> None:
    def _work() -> dict:
        headers = json.loads(Path(headers_path).read_bytes())
        data = Path(pdf_path).read_bytes()
        parsed = parse(data, budget_s=_remaining(deadline))
        return build(parsed, headers)

    _child_guard(
        writer, "BULAT_PROJECT_PARSE_MEMORY_MB", DEFAULT_PARSE_MEMORY_MB,
        result_path, deadline, max_result_bytes, _work,
    )


def _parse_step_in_child(
    writer: Connection, parse: Callable[..., StepRead], build: Callable[[StepRead], dict],
    step_path: str, result_path: str,
    deadline: float, max_result_bytes: int,
) -> None:
    def _work() -> dict:
        data = Path(step_path).read_bytes()
        parsed = parse(data, budget_s=_remaining(deadline), source_path=step_path)
        return build(parsed)

    _child_guard(
        writer, "BULAT_STEP_PARSE_MEMORY_MB", DEFAULT_STEP_PARSE_MEMORY_MB,
        result_path, deadline, max_result_bytes, _work,
    )


def _run_child(target: Callable[..., None], args: tuple, deadline: float) -> None:
    context = get_context("spawn")
    reader, writer = context.Pipe(duplex=False)
    with reader, writer:
        child = context.Process(
            target=target,
            args=(writer, *args),
            daemon=True,
        )
        try:
            _remaining(deadline)
            child.start()
            writer.close()
            # Одно короткое сообщение помещается в Pipe, пока родитель ждёт выхода.
            child.join(_remaining(deadline))
            _remaining(deadline)
            exitcode = child.exitcode
            if exitcode is None:
                raise ProjectFileInvalid("timeout")
            if exitcode != 0:
                raise ProjectFileInvalid("damaged")
            try:
                status = reader.recv_bytes(MAX_STATUS_BYTES).decode("ascii")
            except (EOFError, OSError, UnicodeError):
                raise ProjectFileInvalid("damaged") from None
            if status != "ok":
                raise ProjectFileInvalid(status)
        finally:
            if child.pid is not None:
                if child.is_alive():
                    child.terminate()
                    child.join(0.25)
                    if child.is_alive():
                        child.kill()
                child.join()
            child.close()


def _read_guarded(
    data: bytes,
    *,
    filename: str,
    seconds: float,
    started_at: float | None,
    run_in_dir: Callable[[Path, Path, float, int], None],
) -> dict:
    if not isfinite(seconds) or seconds <= 0:
        raise ValueError("Project parse timeout must be finite and positive")

    deadline = (monotonic() if started_at is None else started_at) + seconds
    _remaining(deadline)
    max_result_bytes = int(getenv("BULAT_PROJECT_RESULT_MAX_BYTES", str(DEFAULT_RESULT_MAX_BYTES)))
    if max_result_bytes < 0:
        raise ValueError("Project result byte limit must be nonnegative")

    with TemporaryDirectory(prefix="bulat-intake-") as directory:
        dir_path = Path(directory)
        input_path = dir_path / filename
        result_path = dir_path / "result.json"
        input_path.write_bytes(data)
        run_in_dir(input_path, result_path, deadline, max_result_bytes)
        with result_path.open("rb") as result:
            raw = result.read(max_result_bytes + 1)
        if len(raw) > max_result_bytes:
            raise ProjectFileInvalid("too_large")
        _remaining(deadline)
        payload = json.loads(raw)
        _remaining(deadline)
    _remaining(deadline)
    return payload


def _run_parser(
    pdf_path: Path, headers_path: Path, result_path: Path, deadline: float, max_result_bytes: int,
) -> None:
    _run_child(
        _parse_in_child,
        (read_pdf, build_intake, str(pdf_path), str(headers_path), str(result_path), deadline, max_result_bytes),
        deadline,
    )


def read_pdf_guarded(
    data: bytes, *, seconds: float, shop_headers: dict[str, str] | None = None, started_at: float | None = None,
) -> dict:
    """Возвращает данные разбора PDF, построенные с учётом словаря цеха."""
    def _run(pdf_path: Path, result_path: Path, deadline: float, max_result_bytes: int) -> None:
        headers_path = pdf_path.parent / "headers.json"
        with headers_path.open("w", encoding="utf-8") as output:
            json.dump(shop_headers or {}, output, ensure_ascii=False)
        _run_parser(pdf_path, headers_path, result_path, deadline, max_result_bytes)

    return _read_guarded(
        data, filename="project.pdf", seconds=seconds, started_at=started_at, run_in_dir=_run,
    )


def read_step_guarded(
    data: bytes, *, seconds: float, started_at: float | None = None,
) -> dict:
    """Возвращает данные разбора STEP из отдельного процесса с жёстким сроком и памятью."""
    def _run(step_path: Path, result_path: Path, deadline: float, max_result_bytes: int) -> None:
        _run_child(
            _parse_step_in_child,
            (read_step, build_step_intake, str(step_path), str(result_path), deadline, max_result_bytes),
            deadline,
        )

    return _read_guarded(
        data, filename="project.step", seconds=seconds, started_at=started_at, run_in_dir=_run,
    )
