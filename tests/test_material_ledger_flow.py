"""Сквозной HTTP-тест учёта материала по заказу от лица владельца (план 51, задача 3)."""

from sqlalchemy import select

from bulat.db.models import JournalEntry
from factories import make_counterparty, make_legal_entity, make_shop


def test_material_ledger_owner_http_flow(client, session):
    make_shop(session)
    entity = make_legal_entity(session)
    counterparty = make_counterparty(session)
    session.commit()

    # 1. Владелец создаёт заказ и переводит его в работу.
    created_order = client.post(
        "/api/v1/orders",
        json={
            "number": "ML-FLOW-1",
            "legal_entity_id": str(entity.id),
            "counterparty_id": str(counterparty.id),
            "title": "Каркас навеса (демо)",
            "price_net": "850000.00",
            "vat_rate": "0.20",
            "estimate_date": "2026-12-01",
            "mass_t": "4.200",
        },
    )
    assert created_order.status_code == 201, created_order.text
    order_id = created_order.json()["id"]

    activated = client.post(f"/api/v1/orders/{order_id}/status", json={"status": "active"})
    assert activated.status_code == 200, activated.text
    assert activated.json()["status"] == "active"

    # 2. Добавляем две строки: лист в кг (давальческий) и трубу в м (со склада).
    kg_resp = client.post(
        f"/api/v1/orders/{order_id}/material-lines",
        json={
            "material_name": "Лист 10 мм Ст3",
            "unit": "kg",
            "source": "client",
            "need": "100.000",
            "note": "Давальческий лист",
        },
    )
    assert kg_resp.status_code == 201, kg_resp.text
    kg_id = kg_resp.json()["id"]

    m_resp = client.post(
        f"/api/v1/orders/{order_id}/material-lines",
        json={
            "material_name": "Труба 80x40x3",
            "unit": "m",
            "source": "stock",
            "need": "50.000",
            "note": "Прогоны",
        },
    )
    assert m_resp.status_code == 201, m_resp.text
    m_id = m_resp.json()["id"]

    # 3. Записываем выдачу, расход и возврат по обеим строкам.
    assert (
        client.post(
            f"/api/v1/material-lines/{kg_id}/issue",
            json={"qty": "80.000", "moved_on": "2026-12-01", "note": "Приёмка от заказчика"},
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/api/v1/material-lines/{kg_id}/use",
            json={"qty": "30.250", "moved_on": "2026-12-02", "note": "Раскрой"},
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/api/v1/material-lines/{kg_id}/return",
            json={"qty": "10.750", "moved_on": "2026-12-03", "note": "Возврат остатка"},
        ).status_code
        == 201
    )

    assert (
        client.post(
            f"/api/v1/material-lines/{m_id}/issue",
            json={"qty": "40.000", "moved_on": "2026-12-01"},
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/api/v1/material-lines/{m_id}/use",
            json={"qty": "15.500", "moved_on": "2026-12-02"},
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/api/v1/material-lines/{m_id}/return",
            json={"qty": "4.500", "moved_on": "2026-12-03"},
        ).status_code
        == 201
    )

    # 4. GET /orders/{id}/material совпадает с ручным расчётом; общего итога по кг и м нет.
    card = client.get(f"/api/v1/orders/{order_id}/material")
    assert card.status_code == 200, card.text
    body = card.json()
    assert set(body) == {"order_id", "lines"}
    assert body["order_id"] == order_id
    assert len(body["lines"]) == 2

    kg_row, m_row = body["lines"]
    # кг: need=100, issued=80, used=30.250, returned=10.750
    # on_hand = 80 - 30.250 - 10.750 = 39.000; missing = max(0, 100 - 80 + 10.750) = 30.750
    assert (kg_row["unit"], kg_row["source"]) == ("kg", "client")
    assert (
        kg_row["issued"],
        kg_row["used"],
        kg_row["returned"],
        kg_row["on_hand"],
        kg_row["missing"],
    ) == ("80.000", "30.250", "10.750", "39.000", "30.750")
    assert [mov["kind"] for mov in kg_row["movements"]] == ["issue", "use", "return"]

    # м: need=50, issued=40, used=15.500, returned=4.500
    # on_hand = 40 - 15.500 - 4.500 = 20.000; missing = max(0, 50 - 40 + 4.500) = 14.500
    assert (m_row["unit"], m_row["source"]) == ("m", "stock")
    assert (
        m_row["issued"],
        m_row["used"],
        m_row["returned"],
        m_row["on_hand"],
        m_row["missing"],
    ) == ("40.000", "15.500", "4.500", "20.000", "14.500")
    assert [mov["kind"] for mov in m_row["movements"]] == ["issue", "use", "return"]

    # 5. Попытка перерасхода (на 0.001 больше on_hand) — 409.
    over_use = client.post(
        f"/api/v1/material-lines/{kg_id}/use",
        json={"qty": "39.001", "moved_on": "2026-12-04"},
    )
    assert (over_use.status_code, over_use.json()) == (
        409,
        {"error": "material_use_exceeds_on_hand", "detail": {"on_hand": "39.000", "requested": "39.001"}},
    )

    # 6. Исправление встречным движением (дополнительная выдача) добавляет новую запись без правки старых.
    counter_mov = client.post(
        f"/api/v1/material-lines/{kg_id}/issue",
        json={"qty": "10.000", "moved_on": "2026-12-04", "note": "Корректирующая выдача"},
    )
    assert counter_mov.status_code == 201, counter_mov.text

    after_counter = client.get(f"/api/v1/orders/{order_id}/material").json()["lines"][0]
    assert (
        after_counter["issued"],
        after_counter["used"],
        after_counter["returned"],
        after_counter["on_hand"],
        after_counter["missing"],
    ) == ("90.000", "30.250", "10.750", "49.000", "20.750")
    assert len(after_counter["movements"]) == 4
    assert after_counter["movements"][-1]["id"] == counter_mov.json()["id"]

    # Встречное движение видно в журнале действий отдельной записью.
    session.expire_all()
    issue_entries = session.scalars(
        select(JournalEntry)
        .where(JournalEntry.action == "material.issue", JournalEntry.entity_id == counter_mov.json()["id"])
    ).all()
    assert len(issue_entries) == 1

    # 7. Закрываем заказ по HTTP.
    closed = client.post(f"/api/v1/orders/{order_id}/status", json={"status": "closed"})
    assert closed.status_code == 200, closed.text
    assert closed.json()["status"] == "closed"

    # 8. По закрытому заказу use отказывает (order_closed), а return проходит.
    closed_use = client.post(
        f"/api/v1/material-lines/{kg_id}/use",
        json={"qty": "5.000", "moved_on": "2026-12-05"},
    )
    assert (closed_use.status_code, closed_use.json()) == (422, {"error": "order_closed"})

    closed_ret = client.post(
        f"/api/v1/material-lines/{kg_id}/return",
        json={"qty": "5.000", "moved_on": "2026-12-05", "note": "Возврат после закрытия"},
    )
    assert closed_ret.status_code == 201, closed_ret.text

    final_kg = client.get(f"/api/v1/orders/{order_id}/material").json()["lines"][0]
    assert (
        final_kg["issued"],
        final_kg["used"],
        final_kg["returned"],
        final_kg["on_hand"],
        final_kg["missing"],
    ) == ("90.000", "30.250", "15.750", "44.000", "25.750")
