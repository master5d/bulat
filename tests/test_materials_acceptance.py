import io
from datetime import date
from decimal import Decimal as D

from openpyxl import Workbook
from sqlalchemy import select

from bulat.cutting.model import PartLine, rules_to_json
from bulat.db.models import Decision, JournalEntry, Order, OrderCostLine
from bulat.demo import seed_demo
from bulat.demo.kmd_package import FILES, ORDER, build_package, demo_rules
from bulat.demo.materials import seed_materials
from bulat.dispatcher import cutting
from bulat.dispatcher.runner import DispatcherContext
from bulat.domain import CostKind, CostSource
from bulat.services.materials import replace_order_parts
from agent_helpers import ApiTransport, RecordingTransport
from factories import SYS

TODAY = date(2026, 11, 20)
MANUAL_MATERIALS_WARNING = "в смете есть материалы, внесённые вручную, — проверьте, не посчитан ли металл дважды"

ESTIMATE_CSV = (
    "тип;участок;нормо-часы;ставка;объём;ед;сумма;примечание\n"
    "участок;Заготовка;100;400;;;;\n"
    "участок;Сборка;200;;10;т;;\n"
    "материалы;;;;;;180000;лист\n"
    "субподряд;;;;;;60000;покраска\n"
)


def _parts_xlsx(rows: list[list[object]]) -> bytes:
    book = Workbook()
    sheet = book.active
    sheet.append([
        "Позиция",
        "Профиль",
        "ГОСТ профиля",
        "Марка стали",
        "Длина, мм",
        "Кол-во",
        "Масса детали, кг",
        "Масса всех, кг",
        "Отправочные марки",
    ])
    for row in rows:
        sheet.append(row)
    buf = io.BytesIO()
    book.save(buf)
    book.close()
    return buf.getvalue()


def _ctx(agent):
    return DispatcherContext(
        api=RecordingTransport(ApiTransport(agent)),
        model=None,
        today=TODAY,
        stderr=io.StringIO(),
    )


def test_materials_plan11_acceptance_flow_on_demo_order(session, client, agent_client, monkeypatch):
    monkeypatch.setenv("BULAT_CUTTING_BUDGET_SECONDS", "1")
    seed_demo(session, today=TODAY)
    seeded = seed_materials(session, budget_seconds=1)
    order_id = seeded["order_id"]
    assert seeded["order"] == ORDER
    assert seeded["parts"] == 17

    agent = agent_client("dispatcher")

    # (1) Ведомость с ошибкой в строке: ответ 422 с кодом и номером строки, детали и план в базе не тронуты.
    before_parts = client.get(f"/api/v1/orders/{order_id}/parts").json()
    before_state = client.get(f"/api/v1/orders/{order_id}/cutting-plan").json()
    fp1 = before_state["fingerprint"]
    assert len(before_parts) == 17
    assert before_state["plan"]["stale"] is False

    bad_xlsx = _parts_xlsx([
        [1, "Швеллер 20П", "ГОСТ 8240-97", "С255", 5000, 2, 92.0, 184.0, "П1 (2)"],
        [2, "I30Б1", "ГОСТ Р 57837-2017", "С355", -500, 1, 50.0, 50.0, "К1 (1)"],
    ])
    bad_import = client.post(
        f"/api/v1/orders/{order_id}/parts-import",
        files={"file": ("bad_parts.xlsx", bad_xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert bad_import.status_code == 422
    assert bad_import.json() == {
        "error": "parts_import_error",
        "detail": {"rows": [{"row": 3, "code": "bad_length"}]},
    }
    assert client.get(f"/api/v1/orders/{order_id}/parts").json() == before_parts
    assert client.get(f"/api/v1/orders/{order_id}/cutting-plan").json() == before_state

    # (6a) Отказ человека: после отказа по отпечатку fp1 повторный шаг агента не предлагает тот же план.
    first_step = cutting.run(_ctx(agent))
    assert first_step.errors == 0
    assert first_step.outcomes["proposed"] == 1
    pending = client.get("/api/v1/decisions", params={"status": "pending"}).json()
    assert len(pending) == 1
    dec_reject = pending[0]
    assert dec_reject["action"] == "order.cutting.apply"
    assert dec_reject["source_doc"] == f"cutting_plan:{order_id}:{fp1}"
    assert client.get(f"/api/v1/orders/{order_id}/cost-lines").json() == []

    rejected = client.post(f"/api/v1/decisions/{dec_reject['id']}/reject", json={"note": "отклонено владельцем"})
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "rejected"

    second_step = cutting.run(_ctx(agent))
    assert second_step.errors == 0
    assert second_step.outcomes["already_proposed"] == 1
    assert "proposed" not in second_step.outcomes

    # Ручная строка материалов в смете + смена правила (новый отпечаток fp2) для проверки ступени 1 и двойного счёта.
    put_manual = client.put(
        f"/api/v1/orders/{order_id}/cost-lines",
        json=[{"kind": "materials", "amount": "50000.00"}, {"kind": "logistics", "amount": "15000.00"}],
    )
    assert put_manual.status_code == 200

    rules_v2 = rules_to_json(demo_rules())
    rules_v2["default"]["kerf_mm"] = 4
    assert client.put("/api/v1/settings/material-rules", json=rules_v2).status_code == 200

    # (3) Ступень 1: агент только предлагает (смета не меняется), после одобрения человеком в смете появляется строка раскроя.
    third_step = cutting.run(_ctx(agent))
    assert third_step.errors == 0
    assert third_step.outcomes["proposed"] == 1

    pending_v2 = client.get("/api/v1/decisions", params={"status": "pending"}).json()
    assert len(pending_v2) == 1
    dec_approve = pending_v2[0]
    fp2 = dec_approve["payload"]["fingerprint"]
    assert fp2 != fp1
    assert dec_approve["source_doc"] == f"cutting_plan:{order_id}:{fp2}"
    assert MANUAL_MATERIALS_WARNING in dec_approve["reason"]
    max_cost = D(dec_approve["payload"]["max_cost"])

    # До одобрения строки cutting в смете нет.
    lines_before_approve = client.get(f"/api/v1/orders/{order_id}/cost-lines").json()
    assert all(line["source"] == "manual" for line in lines_before_approve)

    approved = client.post(f"/api/v1/decisions/{dec_approve['id']}/approve", json={"note": "принять раскрой"})
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"
    approved_amount = D(approved.json()["result"]["amount"])
    assert approved_amount == max_cost

    lines_after_approve = client.get(f"/api/v1/orders/{order_id}/cost-lines").json()
    cutting_after_approve = [line for line in lines_after_approve if line["source"] == "cutting"]
    assert len(cutting_after_approve) == 1
    assert D(cutting_after_approve[0]["amount"]) == approved_amount

    # (2) Применение при ручной строке материалов, затем PUT сметы и импорт сметы: строка раскроя цела.
    applied_manual = client.post(
        f"/api/v1/orders/{order_id}/cutting-plan/apply",
        json={"variant": "no_splice", "fingerprint": fp2},
    )
    assert applied_manual.status_code == 200
    applied_body = applied_manual.json()
    assert applied_body["variant"] == "no_splice"
    assert applied_body["fingerprint"] == fp2
    assert applied_body["manual_materials"] is True

    lines_after_human_apply = client.get(f"/api/v1/orders/{order_id}/cost-lines").json()
    cutting_lines = [line for line in lines_after_human_apply if line["source"] == "cutting"]
    manual_lines = [line for line in lines_after_human_apply if line["source"] == "manual"]
    assert len(cutting_lines) == 1
    assert cutting_lines[0]["note"] == "Раскрой: без стыков"
    assert D(cutting_lines[0]["amount"]) == D(applied_body["amount"])
    assert sorted((line["kind"], D(line["amount"])) for line in manual_lines) == [
        ("logistics", D("15000.00")),
        ("materials", D("50000.00")),
    ]

    put_after_apply = client.put(
        f"/api/v1/orders/{order_id}/cost-lines",
        json=[{"kind": "purchased", "amount": "20000.00"}],
    )
    assert put_after_apply.status_code == 200
    lines_after_put = client.get(f"/api/v1/orders/{order_id}/cost-lines").json()
    assert [line["id"] for line in lines_after_put if line["source"] == "cutting"] == [cutting_lines[0]["id"]]
    assert [(line["kind"], D(line["amount"])) for line in lines_after_put if line["source"] == "manual"] == [
        ("purchased", D("20000.00"))
    ]

    imported_estimate = client.post(
        f"/api/v1/orders/{order_id}/estimate-import",
        files={"file": ("smeta.csv", ESTIMATE_CSV.encode("utf-8"), "text/csv")},
    )
    assert imported_estimate.status_code == 200
    assert imported_estimate.json() == {"sections": 2, "cost_lines": 2}
    lines_after_import = client.get(f"/api/v1/orders/{order_id}/cost-lines").json()
    assert [line["id"] for line in lines_after_import if line["source"] == "cutting"] == [cutting_lines[0]["id"]]
    assert sorted((line["kind"], D(line["amount"])) for line in lines_after_import if line["source"] == "manual") == [
        ("materials", D("180000.00")),
        ("subcontract", D("60000.00")),
    ]

    # (4) Устаревший план (после правки правила и детали) и «не раскраивается»: применить нельзя.
    rules_v3 = {**rules_v2, "default": {**rules_v2["default"], "kerf_mm": 5}}
    assert client.put("/api/v1/settings/material-rules", json=rules_v3).status_code == 200
    stale_after_rule = client.get(f"/api/v1/orders/{order_id}/cutting-plan").json()
    assert stale_after_rule["plan"]["stale"] is True
    assert client.post(
        f"/api/v1/orders/{order_id}/cutting-plan/apply",
        json={"variant": "no_splice", "fingerprint": fp2},
    ).json() == {"error": "cutting_plan_stale"}

    recomputed_rule = client.post(f"/api/v1/orders/{order_id}/cutting-plan").json()
    assert recomputed_rule["plan"]["stale"] is False
    fp3 = recomputed_rule["fingerprint"]

    # Правка детали тоже делает план устаревшим.
    demo_xlsx = build_package()[FILES["parts"]]
    updated_parts_xlsx = _parts_xlsx([
        [1, "I30Б1", "ГОСТ Р 57837-2017", "С355", 8500, 14, 276.36, 3869.04, "К1 (14)"],
        [2, "Труба 140x140x5", "ГОСТ 30245-2003", "С355", 12300, 7, 254.49, 1781.43, "ФС1 (7)"],
    ])
    assert client.post(
        f"/api/v1/orders/{order_id}/parts-import",
        files={"file": ("parts.xlsx", updated_parts_xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    ).status_code == 200
    stale_after_parts = client.get(f"/api/v1/orders/{order_id}/cutting-plan").json()
    assert stale_after_parts["plan"]["stale"] is True
    assert client.post(
        f"/api/v1/orders/{order_id}/cutting-plan/apply",
        json={"variant": "no_splice", "fingerprint": fp3},
    ).json() == {"error": "cutting_plan_stale"}

    # Запрещаем стыки при детали 12300 мм (> 12000 мм): вариант с «не раскраивается» применить нельзя.
    no_splice_rules = {
        "default": {
            "stock_lengths_mm": [12000],
            "kerf_mm": 3,
            "end_trim_mm": 0,
            "max_splices": 0,
            "min_piece_mm": 500,
            "price_per_tonne": "90000",
            "flat_allowance": "0.03",
            "splice_price": "1500",
        },
        "rules": [],
    }
    assert client.put("/api/v1/settings/material-rules", json=no_splice_rules).status_code == 200
    uncut_state = client.post(f"/api/v1/orders/{order_id}/cutting-plan").json()
    assert uncut_state["plan"]["stale"] is False
    assert uncut_state["plan"]["data"]["recommended"] is None
    assert all(variant["uncuttable"] for variant in uncut_state["plan"]["data"]["variants"])
    apply_uncut = client.post(
        f"/api/v1/orders/{order_id}/cutting-plan/apply",
        json={"variant": "no_splice", "fingerprint": uncut_state["fingerprint"]},
    )
    assert apply_uncut.status_code == 409
    assert apply_uncut.json() == {"error": "cutting_variant_uncuttable"}

    # Возвращаем целые демо-правила и ведомость перед проверкой заказа в работе.
    assert client.put("/api/v1/settings/material-rules", json=rules_to_json(demo_rules())).status_code == 200
    assert client.post(
        f"/api/v1/orders/{order_id}/parts-import",
        files={"file": (FILES["parts"], demo_xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    ).status_code == 200

    # (6б) Заказ в работе агент не трогает (ни переведённый ДЕМО-001-КМД, ни активный Д-003 с деталями без плана).
    assert client.post(f"/api/v1/orders/{order_id}/status", json={"status": "active"}).status_code == 200
    active_demo = session.scalars(select(Order).where(Order.number == "Д-003")).one()
    replace_order_parts(
        session,
        SYS,
        active_demo.id,
        [PartLine(1, "Швеллер 20П", "ГОСТ 8240-97", "С255", 5000, 2, D("92.00"))],
    )
    session.commit()

    decisions_before_active = session.query(Decision).count()
    active_step = cutting.run(_ctx(agent))
    assert active_step.errors == 0
    assert "proposed" not in active_step.outcomes
    assert "applied" not in active_step.outcomes
    assert active_step.outcomes["not_draft"] >= 2
    assert session.query(Decision).count() == decisions_before_active

    # (5) Журнал содержит все требуемые действия плана 11.
    actions = set(session.scalars(select(JournalEntry.action)).all())
    assert {
        "order.parts.replace",
        "shop.material_rules",
        "order.cutting.compute",
        "order.cutting.apply",
        "decision.propose",
    } <= actions

    # Итоговые строки сметы ДЕМО-001-КМД содержат и строку раскроя, и ручные строки.
    final_sources = {
        row.source
        for row in session.scalars(select(OrderCostLine).where(OrderCostLine.order_id == order_id)).all()
    }
    assert final_sources == {CostSource.CUTTING, CostSource.MANUAL}
