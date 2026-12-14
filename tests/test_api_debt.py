from datetime import datetime, timezone

from sqlalchemy import select

from bulat.db.models import JournalEntry
from bulat.services import settings as settings_service
from bulat.services.summary import morning_summary
from factories import make_section, make_shop


NOW = datetime(2026, 11, 3, 21, 30, tzinfo=timezone.utc)
SHOP_FIELDS = {"name", "timezone", "country", "currency", "unpaid_breaks", "shift_start", "started_on", "decision_ttl_days"}


def _three_sections_reversed(session):
    # Вставка в обратном порядке: ответ обязан идти по position, а не по порядку вставки.
    make_shop(session)
    paint = make_section(session, "Покраска", position=3)
    assembly = make_section(session, "Сборка", position=2)
    cutting = make_section(session, "Резка", position=1)
    return cutting, assembly, paint


def test_get_sections_workdays_list(client, session):
    make_section(session, workdays={0, 1, 2, 3, 4, 5})
    body = client.get("/api/v1/sections").json()
    assert body[0]["workdays"] == [0, 1, 2, 3, 4, 5]


def test_get_sections_no_mask_field(client, session):
    make_section(session)
    body = client.get("/api/v1/sections").json()
    assert "workdays_mask" not in body[0]
    created = client.post("/api/v1/sections", json={"name": "Резка", "position": 2, "people": 3,
                                                    "shift_hours": "8", "planned_rate": "400"})
    assert created.status_code == 201
    assert "workdays_mask" not in created.json()
    assert created.json()["workdays"] == [0, 1, 2, 3, 4]


def test_sections_load_reverse_insertion_same(client, session):
    cutting, assembly, paint = _three_sections_reversed(session)
    body = client.get("/api/v1/sections/load", params={"from": "2026-11-02", "to": "2026-11-06"}).json()
    assert list(body) == [str(cutting.id), str(assembly.id), str(paint.id)]


def test_morning_load_reverse_insertion_same(session):
    _three_sections_reversed(session)
    morning = morning_summary(session, NOW.date())
    assert [row["section"] for row in morning["load"]] == ["Резка", "Сборка", "Покраска"]


def test_started_on_future_422(client, session, monkeypatch):
    make_shop(session)
    monkeypatch.setattr(settings_service, "_utcnow", lambda: NOW)
    response = client.put("/api/v1/shop/started-on", json={"started_on": "2026-11-05"})
    assert (response.status_code, response.json()) == (
        422, {"error": "started_on_in_future", "detail": {"today": "2026-11-04"}})
    assert session.scalar(select(JournalEntry.id).where(JournalEntry.action == "shop.started_on").limit(1)) is None


def test_started_on_today_ok(client, session, monkeypatch):
    make_shop(session)
    monkeypatch.setattr(settings_service, "_utcnow", lambda: NOW)
    response = client.put("/api/v1/shop/started-on", json={"started_on": "2026-11-04"})
    assert response.status_code == 200
    assert response.json()["started_on"] == "2026-11-04"
    entries = session.scalars(select(JournalEntry).where(JournalEntry.action == "shop.started_on")).all()
    assert len(entries) == 1 and entries[0].actor == "human:test"


def test_get_shop_fields(client, session):
    make_shop(session)
    body = client.get("/api/v1/shop").json()
    assert set(body) == SHOP_FIELDS
    assert body["decision_ttl_days"] == 30


def test_get_shop_agent_403(session, agent_client):
    make_shop(session)
    response = agent_client().get("/api/v1/shop")
    assert (response.status_code, response.json()) == (403, {"error": "humans_only"})
