import io
from datetime import date, datetime, time, timedelta
from decimal import Decimal as D
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, update

from bulat.cutting.model import PartLine, rules_to_json
from bulat.db.models import Decision, Invoice, Outbox
from bulat.demo.kmd_package import demo_rules
from bulat.dispatcher import invoices, reminders
from bulat.dispatcher.runner import STEP_ORDER, DispatcherContext, run_steps
from bulat.dispatcher.templates import reminder_body
from bulat.services.invoices import cancel_invoice, create_invoice, create_stage_invoice, issue_invoice
from bulat.services.materials import replace_order_parts, set_material_rules
from bulat.services.orders import PaymentStageInput, replace_payment_stages
from agent_helpers import ApiTransport, RecordingTransport
from factories import SYS, make_coefficients, make_order, make_shop

TODAY = date(2026, 11, 23)
# Пояс цеха в тестах — Europe/Moscow (factories.make_shop).
SHOP_TZ = ZoneInfo("Europe/Moscow")


def _order(session, stages, *, active=True):
    # Заказ с графиком оплаты: stages — (название, доля, срок).
    make_shop(session)
    order = make_order(session, number="Д-001", active=active)
    rows = replace_payment_stages(session, SYS, order.id, [
        PaymentStageInput(name, D(share), due) for name, share, due in stages
    ])
    session.commit()
    return order, rows


def _invoice_15(session, order, amount="1140000"):
    # Выставленный счёт № 15 от 03.11.2026 со сроком 15.11.2026, без оплат.
    invoice = create_invoice(session, SYS, order.id, amount=D(amount), issued_on=date(2026, 11, 3),
                             due_date=date(2026, 11, 15), number="15")
    issue_invoice(session, SYS, invoice.id)
    session.commit()
    return invoice


def _ctx(agent):
    return DispatcherContext(api=RecordingTransport(ApiTransport(agent)), model=None, today=TODAY,
                             stderr=io.StringIO())


def _set_stage(client, action, stage):
    assert client.put(f"/api/v1/actions/{action}/stage", json={"stage": stage}).status_code == 200


def _pending(client):
    response = client.get("/api/v1/decisions", params={"status": "pending"})
    assert response.status_code == 200
    return response.json()


def _decisions(session):
    return session.scalar(select(func.count()).select_from(Decision))


def _outbox(session):
    return session.scalar(select(func.count()).select_from(Outbox))


def _shift_reminders(session, invoice, day):
    # created_at строки outbox — на полдень дня day в поясе цеха: тест не зависит от календаря.
    noon = datetime.combine(day, time(12), tzinfo=SHOP_TZ)
    session.execute(update(Outbox).where(Outbox.invoice_id == invoice.id).values(created_at=noon))
    session.commit()


def test_invoice_due_within_lead_proposed(session, client, agent_client):
    order, (advance, final) = _order(session, [("Аванс", "0.3000", None), ("Расчёт", "0.7000", date(2026, 11, 28))])
    result = invoices.run(_ctx(agent_client("dispatcher")))
    assert result.outcomes["proposed"] == 1
    assert result.errors == 0
    (decision,) = _pending(client)
    assert decision["action"] == "invoice.create"
    payload = {key: value for key, value in decision["payload"].items() if value is not None}
    assert payload == {"order_id": str(order.id), "payment_stage_id": str(final.id)}
    assert decision["reason"] == "этап «Расчёт» (70%) по сроку 28.11.2026"
    assert decision["source_doc"] == f"payment_stage:{final.id}"


def test_invoice_due_beyond_lead_not_due(session, client, agent_client):
    _order(session, [("Расчёт", "1", date(2026, 11, 29))])
    result = invoices.run(_ctx(agent_client("dispatcher")))
    assert result.outcomes == {"not_due": 1}
    assert _pending(client) == []


def test_invoice_stage_without_due_date_skipped(session, client, agent_client):
    _order(session, [("Расчёт", "1", None)])
    result = invoices.run(_ctx(agent_client("dispatcher")))
    assert result.outcomes == {"no_due_date": 1}
    assert _pending(client) == []


def test_invoice_stage_already_invoiced(session, client, agent_client):
    _, (stage,) = _order(session, [("Расчёт", "1", date(2026, 11, 28))])
    draft = create_stage_invoice(session, SYS, stage.id, issued_on=date(2026, 11, 20))
    session.commit()
    agent = agent_client("dispatcher")
    assert invoices.run(_ctx(agent)).outcomes == {"invoiced": 1}
    # Отменённый счёт этапа не держит этап: этап снова получает предложение.
    cancel_invoice(session, SYS, draft.id)
    session.commit()
    assert invoices.run(_ctx(agent)).outcomes == {"proposed": 1}


def test_invoice_draft_order_skipped(session, agent_client):
    order, _ = _order(session, [("Расчёт", "1", date(2026, 11, 28))], active=False)
    ctx = _ctx(agent_client("dispatcher"))
    result = invoices.run(ctx)
    assert result.outcomes == {}
    assert [call for call in ctx.api.calls if call[1] == f"/orders/{order.id}/payment-stages"] == []


def test_reminder_overdue_proposed(session, client, agent_client):
    order, _ = _order(session, [("Расчёт", "1", None)])
    invoice = _invoice_15(session, order)
    result = reminders.run(_ctx(agent_client("dispatcher")))
    assert result.outcomes == {"proposed": 1}
    (decision,) = _pending(client)
    assert decision["action"] == "reminder.send"
    assert decision["payload"]["invoice_id"] == str(invoice.id)
    assert decision["payload"]["subject"] == "Напоминание об оплате счёта № 15 от 03.11.2026"
    assert decision["reason"] == "просрочка 8 дн."
    assert decision["source_doc"] == f"invoice:{invoice.id}"


def test_reminder_not_overdue_skipped(session, client, agent_client):
    order, _ = _order(session, [("Расчёт", "1", None)])
    invoice = create_invoice(session, SYS, order.id, amount=D("1140000"), issued_on=date(2026, 11, 3),
                             due_date=TODAY, number="15")
    issue_invoice(session, SYS, invoice.id)
    session.commit()
    result = reminders.run(_ctx(agent_client("dispatcher")))
    assert result.outcomes == {}
    assert _pending(client) == []


def test_reminder_cooldown(session, client, agent_client):
    order, _ = _order(session, [("Расчёт", "1", None)])
    invoice = _invoice_15(session, order)
    response = client.post(f"/api/v1/invoices/{invoice.id}/reminders",
                           json={"subject": "Напоминание", "body": "Просим оплатить счёт."})
    assert response.status_code == 201
    agent = agent_client("dispatcher")
    _shift_reminders(session, invoice, TODAY - timedelta(days=3))
    assert reminders.run(_ctx(agent)).outcomes == {"cooldown": 1}
    _shift_reminders(session, invoice, TODAY - timedelta(days=8))
    assert reminders.run(_ctx(agent)).outcomes == {"proposed": 1}


def test_invoice_stage2_drafted(session, client, agent_client):
    _, (stage,) = _order(session, [("Расчёт", "1", date(2026, 11, 28))])
    _set_stage(client, "invoice.create", 2)
    agent = agent_client("dispatcher")
    result = invoices.run(_ctx(agent))
    assert result.outcomes == {"drafted": 1}
    (invoice,) = session.scalars(select(Invoice).where(Invoice.payment_stage_id == stage.id)).all()
    assert invoice.status.value == "draft"
    assert _decisions(session) == 0
    assert invoices.run(_ctx(agent)).outcomes == {"invoiced": 1}


def test_reminder_stage2_queued_then_cooldown(session, client, agent_client):
    order, _ = _order(session, [("Расчёт", "1", None)])
    invoice = _invoice_15(session, order)
    _set_stage(client, "reminder.send", 2)
    agent = agent_client("dispatcher")
    assert reminders.run(_ctx(agent)).outcomes == {"queued": 1}
    assert _outbox(session) == 1
    assert _decisions(session) == 0
    # Строка outbox получила created_at по часам базы; «тот же день» — полдень today в поясе цеха.
    _shift_reminders(session, invoice, TODAY)
    assert reminders.run(_ctx(agent)).outcomes == {"cooldown": 1}
    assert _outbox(session) == 1


def test_reminder_template_text():
    text = reminder_body("15", date(2026, 11, 3), D("1140000"), date(2026, 11, 15), 8, D("1140000"))
    assert text.split("\n") == [
        "Здравствуйте!",
        "Напоминаем об оплате счёта № 15 от 03.11.2026 на сумму 1 140 000,00 руб.",
        "Срок оплаты — 15.11.2026, просрочка — 8 дн. Остаток к оплате — 1 140 000,00 руб.",
        "Если оплата уже отправлена, пришлите, пожалуйста, копию платёжного поручения — сверим и снимем напоминание.",
    ]


def test_steps_second_run_creates_nothing(session, agent_client):
    order, _ = _order(session, [("Аванс", "0.3000", date(2026, 11, 25)), ("Расчёт", "0.7000", date(2026, 11, 28))])
    _invoice_15(session, order)
    agent = agent_client("dispatcher")
    first = run_steps(_ctx(agent), ["invoices", "reminders"])
    assert first["steps"]["invoices"]["outcomes"] == {"proposed": 2}
    assert first["steps"]["reminders"]["outcomes"] == {"proposed": 1}
    decisions, outbox = _decisions(session), _outbox(session)
    second = run_steps(_ctx(agent), ["invoices", "reminders"])
    assert second["steps"]["invoices"]["outcomes"] == {"already_proposed": 2}
    assert second["steps"]["reminders"]["outcomes"] == {"already_proposed": 1}
    assert second["errors"] == 0
    assert (_decisions(session), _outbox(session)) == (decisions, outbox)


def test_steps_disabled(session, client, agent_client):
    order, _ = _order(session, [("Расчёт", "1", date(2026, 11, 28))])
    _invoice_15(session, order)
    _set_stage(client, "invoice.create", 0)
    _set_stage(client, "reminder.send", 0)
    report = run_steps(_ctx(agent_client("dispatcher")), ["invoices", "reminders"])
    assert report["steps"]["invoices"]["outcomes"] == {"disabled": 1}
    assert report["steps"]["reminders"]["outcomes"] == {"disabled": 1}
    assert report["errors"] == 0


class _InvoiceActionTransport(ApiTransport):
    # POST invoice.create отвечает заданным ответом, остальное — настоящий API.
    def __init__(self, client, answer):
        super().__init__(client)
        self.answer = answer

    def request(self, method, path, *, params=None, body=None):
        if (method, path) == ("POST", "/agent/actions/invoice.create"):
            return self.answer
        return super().request(method, path, params=params, body=body)


def _stubbed_ctx(agent, answer):
    return DispatcherContext(api=_InvoiceActionTransport(agent, answer), model=None, today=TODAY,
                             stderr=io.StringIO())


def test_invoice_race_409_counts_invoiced(session, agent_client):
    _order(session, [("Расчёт", "1", date(2026, 11, 28))])
    ctx = _stubbed_ctx(agent_client("dispatcher"), (409, {"error": "stage_already_invoiced"}))
    result = invoices.run(ctx)
    assert result.outcomes == {"invoiced": 1}
    assert result.errors == 0
    assert ctx.stderr.getvalue() == ""


def test_invoice_action_error_counted(session, agent_client):
    _order(session, [("Расчёт", "1", date(2026, 11, 28))])
    ctx = _stubbed_ctx(agent_client("dispatcher"), (409, {"error": "order_not_active"}))
    result = invoices.run(ctx)
    assert result.outcomes == {"order_not_active": 1}
    assert result.errors == 1
    assert "dispatcher: invoices: order_not_active" in ctx.stderr.getvalue().splitlines()


def test_cutting_step_order_and_second_run_invariant(session, agent_client):
    assert STEP_ORDER.index("cutting") < STEP_ORDER.index("summary")
    make_shop(session)
    make_coefficients(session)
    set_material_rules(session, SYS, rules_to_json(demo_rules()))
    order = make_order(session, number="Д-РАСКР")
    replace_order_parts(
        session,
        SYS,
        order.id,
        [PartLine(1, "Швеллер 20П", "ГОСТ 8240-97", "С255", 5000, 2, D("92.00"))],
    )
    session.commit()

    agent = agent_client("dispatcher")
    first = run_steps(_ctx(agent), ["summary", "cutting"])
    assert list(first["steps"]) == ["cutting", "summary"]
    assert first["steps"]["cutting"]["outcomes"] == {"proposed": 1}
    assert first["steps"]["summary"]["outcomes"] == {"written": 1}
    assert first["errors"] == 0
    decisions = _decisions(session)
    assert decisions == 1

    second = run_steps(_ctx(agent), ["cutting"])
    assert second["steps"]["cutting"]["outcomes"] == {"already_proposed": 1}
    assert second["errors"] == 0
    assert _decisions(session) == decisions


def test_intake_step_sits_between_cutting_and_summary():
    assert STEP_ORDER == ("allocate", "invoices", "reminders", "cutting", "dayplan", "intake", "summary")


def test_cutting_step_disabled_invariant(session, client, agent_client):
    make_shop(session)
    set_material_rules(session, SYS, rules_to_json(demo_rules()))
    order = make_order(session, number="Д-ВЫКЛ")
    replace_order_parts(
        session,
        SYS,
        order.id,
        [PartLine(1, "Швеллер 20П", "ГОСТ 8240-97", "С255", 5000, 2, D("92.00"))],
    )
    session.commit()
    _set_stage(client, "order.cutting.apply", 0)
    report = run_steps(_ctx(agent_client("dispatcher")), ["cutting"])
    assert report["steps"]["cutting"]["outcomes"] == {"disabled": 1}
    assert report["errors"] == 0
    assert _decisions(session) == 0
