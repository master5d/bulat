import io
import json
from contextlib import contextmanager
from datetime import date
from decimal import Decimal as D
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading
from uuid import uuid4

from bulat import cli as bulat_cli
from bulat.dispatcher import cli, summary
from bulat.domain import MoneyDirection, OrderStatus
from bulat.llm import ModelUnavailable
from bulat.mcp.client import ApiUnreachable
from bulat.services.accounts import OperationInput, import_statement
from bulat.services.invoices import create_invoice, issue_invoice
from bulat.services.orders import create_order, set_order_status
from agent_helpers import ApiTransport, FakeModel
from factories import SYS, make_bank_account, make_coefficients, make_counterparty, make_legal_entity, make_shop

DAY = date(2026, 11, 23)
CONFIDENT = {"choice": "I1", "category": "client_receipt", "confidence": 0.93, "reason": "номер счёта в назначении"}

REPORT = {
    "on": "2026-11-23",
    "profit": {"method": "cash", "period": {"start": "2026-11-01", "end": "2026-11-23"},
               "operating_profit": "1250000.50", "base_per_month": "980000.00", "base_status": "partial"},
    "tiles": {"in_work": 4, "going_negative": 1, "pending_decisions": 0, "owed": "1482000.00",
              "owed_overdue": "342000.00"},
    "unallocated": {"count": 12, "in": "640000.00", "out": "85500.25"},
    "pending": [],
    "overdue": [{"invoice_id": "00000000-0000-0000-0000-000000000015", "number": "15", "order_number": "Д-006",
                 "outstanding": "342000.00", "days_overdue": 8}],
    "load": [{"section": "Сварка", "load_percent": 112, "overloaded": True},
             {"section": "Покраска", "load_percent": 64, "overloaded": False}],
}


def _op(direction="in", amount="120000.00", purpose=None):
    return OperationInput(date(2026, 11, 12), MoneyDirection(direction), D(amount),
                          external_id=f"op-{uuid4().hex[:8]}", purpose=purpose)


def _world(session, operations):
    # Цех, ООО с расчётным счётом, активный заказ с выставленным счётом и неразнесённый остаток выписки.
    make_shop(session)
    make_coefficients(session)
    entity, counterparty = make_legal_entity(session), make_counterparty(session)
    account = make_bank_account(session, entity)
    order = create_order(session, SYS, number="Д-005", legal_entity_id=entity.id, counterparty_id=counterparty.id,
                         title="Навес над складом", price_net=D("100000.00"), vat_rate=D("0.20"),
                         estimate_date=date(2026, 11, 15))
    set_order_status(session, SYS, order.id, OrderStatus.ACTIVE)
    invoice = create_invoice(session, SYS, order.id, amount=D("120000.00"), issued_on=date(2026, 11, 3))
    issue_invoice(session, SYS, invoice.id)
    import_statement(session, SYS, account.id, period_start=date(2026, 11, 1), period_end=date(2026, 11, 30),
                     operations=list(operations))
    session.commit()


def _token_file(tmp_path, token="t-dispatcher-0001"):
    path = tmp_path / "agent.token"
    path.write_bytes(token.encode("ascii"))
    return path


def _token(agent):
    return agent.headers["Authorization"].split(" ", 1)[1]


def _run(argv, *, transport=None, model=None, vision=None, env=None):
    stdout, stderr = io.StringIO(), io.StringIO()
    code = cli.main(argv, transport=transport, model=model, vision=vision, env={} if env is None else env,
                    stdout=stdout, stderr=stderr)
    return code, stdout.getvalue(), stderr.getvalue()


@contextmanager
def _gateway_stub():
    # Заглушка шлюза: только считает запросы и отвечает 500.
    seen: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _handle(self):
            seen.append(self.path)
            try:
                self.send_response(500)
                self.send_header("Content-Length", "0")
                self.end_headers()
            except OSError:
                pass

        do_GET = _handle
        do_POST = _handle

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/v1", seen
    finally:
        server.shutdown()
        server.server_close()


class _DroppingTransport(ApiTransport):
    # Обрыв API посреди прогона: чтения проходят, любой POST рвётся.
    def request(self, method, path, *, params=None, body=None):
        if method == "POST":
            raise ApiUnreachable("ConnectionResetError")
        return super().request(method, path, params=params, body=body)


def test_summary_render():
    text = summary.render(REPORT)
    lines = text.split("\n")
    assert lines[0] == "Утренняя сводка на 23.11.2026"
    assert lines[1] == ("Прибыль за 01.11–23.11: 1 250 000,50 руб.; база в месяц: 980 000,00 руб. (база неполная)")
    assert lines[2] == "В работе: 4 · идут в минус: 1 · ждут решения: 0"
    assert lines[3] == "Должны нам: 1 482 000,00 руб., из них просрочено 342 000,00 руб."
    assert lines[4] == "Не разнесено: 12 операций — приход 640 000,00 руб., расход 85 500,25 руб."
    assert lines[5:7] == ["Ждут решения:", "нет"]
    assert "— № 15 по заказу Д-006: 342 000,00 руб., 8 дн." in lines
    assert "— Сварка: 112% (перегруз)" in lines
    assert "— Покраска: 64%" in lines
    assert "\r" not in text


def test_summary_out_file(session, agent_client, tmp_path):
    _world(session, [])
    out = tmp_path / "summary.txt"
    code, stdout, stderr = _run(["--token-file", str(_token_file(tmp_path)), "--steps", "summary",
                                 "--today", DAY.isoformat(), "--summary-out", str(out)],
                                transport=ApiTransport(agent_client("dispatcher")))
    assert code == 0, stderr
    raw = out.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf")
    assert b"\r" not in raw
    assert raw.decode("utf-8").startswith("Утренняя сводка на 23.11.2026")
    assert "summary_text" not in stdout
    assert json.loads(stdout)["steps"]["summary"]["outcomes"] == {"written": 1}


def test_summary_text_in_stdout(session, agent_client, tmp_path):
    _world(session, [])
    agent = agent_client("dispatcher")
    code, stdout, stderr = _run(["--token-file", str(_token_file(tmp_path)), "--steps", "summary"],
                                transport=ApiTransport(agent))
    assert code == 0, stderr
    result = json.loads(stdout)
    assert result["steps"]["summary"]["summary_text"].startswith("Утренняя сводка")
    # Без --today день — "on" сводки без параметра, т. е. сегодня в поясе цеха.
    assert result["today"] == agent.get("/api/v1/reports/morning").json()["on"]


def test_cli_token_file_required(monkeypatch, capsys):
    monkeypatch.delenv("BULAT_AGENT_TOKEN_FILE", raising=False)
    code = bulat_cli.main(["dispatcher", "run"])
    captured = capsys.readouterr()
    assert code == 2
    assert captured.err.splitlines() == ["dispatcher: config: token_file_required"]
    assert captured.out == ""


def test_cli_bad_api_url(session, agent_client, tmp_path):
    code, stdout, stderr = _run(["--token-file", str(_token_file(tmp_path)), "--api-url", "http://user@127.0.0.1:8000"],
                                transport=ApiTransport(agent_client("dispatcher")))
    assert (code, stdout) == (2, "")
    assert stderr.splitlines() == ["dispatcher: config: api_url_invalid"]


def test_cli_bad_llm_url(session, agent_client, tmp_path):
    code, stdout, stderr = _run(["--token-file", str(_token_file(tmp_path))],
                                transport=ApiTransport(agent_client("dispatcher")),
                                env={"BULAT_LLM_URL": "ftp://127.0.0.1", "BULAT_LLM_POOL": "p"})
    assert (code, stdout) == (2, "")
    assert stderr.splitlines() == ["dispatcher: config: llm_url_invalid"]


def test_cli_bad_llm_max_tokens(session, agent_client, tmp_path):
    code, stdout, stderr = _run(["--token-file", str(_token_file(tmp_path))],
                                transport=ApiTransport(agent_client("dispatcher")),
                                env={"BULAT_LLM_POOL": "p", "BULAT_LLM_MAX_TOKENS": "abc"})
    assert (code, stdout) == (2, "")
    assert stderr.splitlines() == ["dispatcher: config: llm_max_tokens_invalid"]


def test_cli_api_unreachable(tmp_path):
    code, stdout, stderr = _run(["--token-file", str(_token_file(tmp_path)), "--api-url", "http://127.0.0.1:9"])
    assert (code, stdout) == (2, "")
    assert stderr.splitlines() == ["dispatcher: config: api_unreachable"]


def test_cli_unknown_steps():
    code, stdout, stderr = _run(["--steps", "allocate,pay"])
    assert (code, stdout) == (2, "")
    assert stderr.splitlines() == ["dispatcher: config: steps_invalid"]


def test_cli_exit0_no_model(session, agent_client, tmp_path):
    _world(session, [_op(), _op("out", "500.00")])
    code, stdout, stderr = _run(["--token-file", str(_token_file(tmp_path)), "--today", DAY.isoformat()],
                                transport=ApiTransport(agent_client("dispatcher")))
    assert code == 0, stderr
    result = json.loads(stdout)
    assert stdout.count("\n") == 1
    assert result["model"] == "none"
    assert result["today"] == "2026-11-23"
    assert result["errors"] == 0
    assert result["steps"]["allocate"]["outcomes"]["no_model"] > 0
    assert list(result["steps"]) == ["allocate", "invoices", "reminders", "cutting", "intake", "summary"]
    assert result["vision"] == "none"


def test_cli_intake_step_accepted_and_vision_injected(session, agent_client, tmp_path):
    _world(session, [])
    code, stdout, stderr = _run(["--token-file", str(_token_file(tmp_path)), "--steps", "intake",
                                 "--today", DAY.isoformat()],
                                transport=ApiTransport(agent_client("dispatcher")), vision=FakeModel([]))
    assert code == 0, stderr
    result = json.loads(stdout)
    assert list(result["steps"]) == ["intake"] and result["steps"]["intake"]["outcomes"] == {}
    assert result["vision"] == "gateway" and result["model"] == "none"


def test_cli_bad_vision_timeout(session, agent_client, tmp_path):
    code, stdout, stderr = _run(["--token-file", str(_token_file(tmp_path))],
                                transport=ApiTransport(agent_client("dispatcher")),
                                env={"BULAT_VISION_POOL": "v", "BULAT_VISION_TIMEOUT": "x"})
    assert (code, stdout) == (2, "")
    assert stderr.splitlines() == ["dispatcher: config: vision_timeout_invalid"]


def test_cli_bad_vision_max_tokens(session, agent_client, tmp_path):
    code, stdout, stderr = _run(["--token-file", str(_token_file(tmp_path))],
                                transport=ApiTransport(agent_client("dispatcher")),
                                env={"BULAT_VISION_POOL": "v", "BULAT_VISION_MAX_TOKENS": "0"})
    assert (code, stdout) == (2, "")
    assert stderr.splitlines() == ["dispatcher: config: vision_max_tokens_invalid"]


def test_cli_exit1_item_error(session, agent_client, tmp_path):
    _world(session, [_op()])
    code, stdout, stderr = _run(["--token-file", str(_token_file(tmp_path)), "--today", DAY.isoformat()],
                                transport=ApiTransport(agent_client("dispatcher")),
                                model=FakeModel([ModelUnavailable("timeout")]))
    assert code == 1
    assert "dispatcher: allocate: model_unavailable" in stderr.splitlines()
    result = json.loads(stdout)
    assert result["model"] == "gateway"
    assert result["errors"] == 1
    assert {"invoices", "reminders", "summary"} <= set(result["steps"])
    assert result["steps"]["summary"]["outcomes"] == {"written": 1}


def test_cli_stdout_has_no_secrets(session, agent_client, tmp_path):
    _world(session, [_op(purpose="тестовое назначение 77")])
    agent = agent_client("dispatcher")
    token = _token(agent)
    code, stdout, stderr = _run(["--token-file", str(_token_file(tmp_path, token)), "--today", DAY.isoformat()],
                                transport=ApiTransport(agent),
                                model=FakeModel([{"choice": None, "category": "other_operating", "confidence": 0.1,
                                                  "reason": "нет"}]),
                                env={"BULAT_LLM_KEY": "k-test-123"})
    assert code in (0, 1)
    for secret in (token, "k-test-123", "тестовое назначение 77"):
        assert secret not in stdout
        assert secret not in stderr


def test_cli_no_gateway_request_without_pool(session, agent_client, tmp_path):
    _world(session, [_op()])
    with _gateway_stub() as (url, seen):
        code, stdout, stderr = _run(["--token-file", str(_token_file(tmp_path)), "--today", DAY.isoformat()],
                                    transport=ApiTransport(agent_client("dispatcher")),
                                    env={"BULAT_LLM_URL": url})
    assert code == 0, stderr
    assert seen == []
    assert json.loads(stdout)["model"] == "none"


def test_api_drop_mid_run_is_error(session, agent_client, tmp_path):
    _world(session, [_op()])
    code, stdout, stderr = _run(["--token-file", str(_token_file(tmp_path)), "--today", DAY.isoformat(),
                                 "--steps", "summary,reminders,invoices,allocate"],
                                transport=_DroppingTransport(agent_client("dispatcher")),
                                model=FakeModel([CONFIDENT]))
    assert code == 1
    assert "dispatcher: allocate: api_unreachable" in stderr.splitlines()
    result = json.loads(stdout)
    assert result["steps"]["allocate"]["outcomes"] == {"api_unreachable": 1}
    assert list(result["steps"]) == ["allocate", "invoices", "reminders", "summary"]
    assert result["steps"]["summary"]["outcomes"] == {"written": 1}


class _StubbedTransport(ApiTransport):
    # Один маршрут отвечает заданным ответом, остальное — настоящий API.
    def __init__(self, client, method, path, answer):
        super().__init__(client)
        self.route, self.answer = (method, path), answer

    def request(self, method, path, *, params=None, body=None):
        if (method, path) == self.route:
            return self.answer
        return super().request(method, path, params=params, body=body)


def test_cli_today_from_failed_summary_reports_api_code(session, agent_client, tmp_path):
    transport = _StubbedTransport(agent_client("dispatcher"), "GET", "/reports/morning",
                                  (422, {"error": "no_effective_rate"}))
    code, stdout, stderr = _run(["--token-file", str(_token_file(tmp_path))], transport=transport)
    assert (code, stdout) == (2, "")
    assert "dispatcher: config: no_effective_rate" in stderr.splitlines()
    assert "api_unreachable" not in stderr


def test_cli_auth_me_server_error_is_not_unreachable(session, agent_client, tmp_path):
    transport = _StubbedTransport(agent_client("dispatcher"), "GET", "/auth/me", (500, None))
    code, stdout, stderr = _run(["--token-file", str(_token_file(tmp_path))], transport=transport)
    assert code == 2
    assert "dispatcher: config: unexpected_status" in stderr.splitlines()
