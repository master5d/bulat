"""Картинка страницы-скана PDF, построенная в отдельном процессе с жёстким сроком."""

import logging
import warnings
from io import BytesIO
from math import isfinite
from multiprocessing import get_context
from multiprocessing.connection import Connection
from os import getenv
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

from bulat.errors import ProjectFileInvalid
from bulat.intake.guarded import MAX_STATUS_BYTES, _limit_memory, _remaining


DEFAULT_MAX_SIDE = 2000
MIN_MAX_SIDE = 500
MAX_MAX_SIDE = 4000
MAX_IMAGE_BYTES = 6 * 1024 * 1024
DEFAULT_RENDER_SECONDS = 8.0
TARGET_DPI = 150


def _max_side() -> int:
    raw = getenv("BULAT_VISION_MAX_SIDE", str(DEFAULT_MAX_SIDE))
    try:
        value = int(raw)
    except ValueError:
        raise ValueError("BULAT_VISION_MAX_SIDE must be an integer") from None
    if not MIN_MAX_SIDE <= value <= MAX_MAX_SIDE:
        raise ValueError(f"BULAT_VISION_MAX_SIDE must be between {MIN_MAX_SIDE} and {MAX_MAX_SIDE}")
    return value


def _render_in_child(
    writer: Connection, pdf_path: str, result_path: str, page: int, max_side: int, max_bytes: int, deadline: float,
) -> None:
    logging.disable(logging.CRITICAL)
    warnings.simplefilter("ignore")
    with writer:
        try:
            _limit_memory()
            import pypdfium2

            data = Path(pdf_path).read_bytes()
            document = pypdfium2.PdfDocument(data)
            try:
                if not 1 <= page <= len(document):
                    raise ProjectFileInvalid("damaged")
                sheet = document[page - 1]
                try:
                    width, height = sheet.get_size()
                    longest = max(width, height)
                    if not isfinite(longest) or longest <= 0:
                        raise ProjectFileInvalid("damaged")
                    scale = min(TARGET_DPI / 72, max_side / longest)
                    _remaining(deadline)
                    bitmap = sheet.render(scale=scale)
                    image = bitmap.to_pil()
                finally:
                    sheet.close()
            finally:
                document.close()
            _remaining(deadline)
            image = image.convert("L")
            if max(image.size) > max_side:
                # Округление страницы до пикселя может дать лишнюю единицу.
                image.thumbnail((max_side, max_side))
            buffer = BytesIO()
            image.save(buffer, format="PNG")
            encoded = buffer.getvalue()
            if len(encoded) > max_bytes:
                raise ProjectFileInvalid("too_large")
            Path(result_path).write_bytes(encoded)
        except ProjectFileInvalid as error:
            status = error.detail["reason"]
        except MemoryError:
            status = "too_large"
        except Exception:
            # Исключения библиотек (в том числе шифрование) могут содержать текст PDF.
            status = "damaged"
        else:
            status = "ok"
        writer.send_bytes(status.encode("ascii"))


def _run_renderer(
    pdf_path: Path, result_path: Path, page: int, max_side: int, max_bytes: int, deadline: float,
) -> None:
    context = get_context("spawn")
    reader, writer = context.Pipe(duplex=False)
    with reader, writer:
        child = context.Process(
            target=_render_in_child,
            args=(writer, str(pdf_path), str(result_path), page, max_side, max_bytes, deadline),
            daemon=True,
        )
        try:
            _remaining(deadline)
            child.start()
            writer.close()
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


def render_page_guarded(data: bytes, page: int, *, seconds: float) -> bytes:
    """Возвращает PNG страницы `page` (с единицы) в оттенках серого; PDF читает дочерний процесс."""
    if not isfinite(seconds) or seconds <= 0:
        raise ValueError("PDF render timeout must be finite and positive")
    max_side = _max_side()
    max_bytes = MAX_IMAGE_BYTES

    deadline = monotonic() + seconds
    _remaining(deadline)
    with TemporaryDirectory(prefix="bulat-render-") as directory:
        pdf_path = Path(directory) / "project.pdf"
        result_path = Path(directory) / "page.png"
        pdf_path.write_bytes(data)
        _run_renderer(pdf_path, result_path, page, max_side, max_bytes, deadline)
        with result_path.open("rb") as result:
            raw = result.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise ProjectFileInvalid("too_large")
    _remaining(deadline)
    return raw
