from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import func, select

from bulat.db.models import ApiToken, JournalEntry, Worker
from bulat.domain import PayScheme, TokenKind
from bulat.journal import acting
from bulat.quoting.model import OperationMode
from bulat.security import new_token, token_hash
from bulat.services.materials import set_material_rules
from bulat.services.quote_refs import add_operation_rate, add_tariff, create_operation
from bulat.services.settings import add_coefficients, set_legal_requisites
from bulat.services.setup import setup_steps
from factories import SYS, make_section, make_shop, make_tablet_token, make_user, make_worker, make_worker_token
from test_readiness import FULL_REQUISITES, add_entity, configure_calculation

PATH = "/api/v1/setup"
KEYS = ["shop", "requisites", "sections", "workers", "pricing", "coefficients", "access"]


def now_utc():
    return datetime.now(timezone.utc)


def shop_today():
    return now_utc().astimezone(ZoneInfo("Europe/Moscow")).date()


def steps(session):
    reply = setup_steps(session, now_utc())
    return reply, {step["key"]: step for step in reply["steps"]}


def add_coeff(session, valid_from):
    add_coefficients(session, SYS, valid_from=valid_from, payroll_charges=Decimal("0.30"), overhead=Decimal("0.50"))


def add_tablet(session, *, name, expires_at, revoked_at=None):
    section = make_section(session, name=name)
    with acting(session, SYS, action="test"):
        session.add(ApiToken(
            token_hash=token_hash(new_token(TokenKind.TABLET)), kind=TokenKind.TABLET, section_id=section.id,
            label="Планшет", expires_at=expires_at, revoked_at=revoked_at,
        ))
        session.flush()


def test_empty_database_is_200_and_zero_of_seven(client, session):
    response = client.get(PATH)
    assert response.status_code == 200, response.text
    body = response.json()
    assert [step["key"] for step in body["steps"]] == KEYS
    assert (body["done"], body["total"], body["complete"]) == (0, 7, False)
    for step in body["steps"]:
        assert set(step) == {"key", "done", "count", "missing"}
        assert step["done"] is False and step["missing"]
    by_key = {step["key"]: step for step in body["steps"]}
    assert by_key["sections"]["count"] == 0 and by_key["workers"]["count"] == 0
    assert all(by_key[key]["count"] is None for key in ("shop", "requisites", "pricing", "coefficients", "access"))


def test_shop_step(session):
    assert steps(session)[1]["shop"]["done"] is False
    make_shop(session)
    shop = steps(session)[1]["shop"]
    assert shop["done"] is True and shop["missing"] == []


def test_requisites_need_active_entity_with_required_fields(session):
    make_shop(session)
    assert steps(session)[1]["requisites"]["done"] is False
    entity = add_entity(session)
    assert steps(session)[1]["requisites"]["done"] is False  # реквизиты пусты
    set_legal_requisites(session, SYS, entity.id, FULL_REQUISITES)
    assert steps(session)[1]["requisites"] == {"key": "requisites", "done": True, "count": None, "missing": []}
    with acting(session, SYS, action="test"):
        entity.tax_id = None  # ИНН — только предупреждение
        session.flush()
    assert steps(session)[1]["requisites"]["done"] is True
    with acting(session, SYS, action="test"):
        entity.archived_at = now_utc()
        session.flush()
    assert steps(session)[1]["requisites"]["done"] is False


def test_sections_and_workers_count(session):
    section = make_section(session, name="Сборка")
    make_section(session, name="Сварка", position=2)
    first = make_worker(session, section, PayScheme.HOURLY, Decimal("400"))
    make_worker(session, section, PayScheme.HOURLY, Decimal("400"))
    by_key = steps(session)[1]
    assert (by_key["sections"]["count"], by_key["sections"]["done"]) == (2, True)
    assert (by_key["workers"]["count"], by_key["workers"]["done"]) == (2, True)
    with acting(session, SYS, action="test"):
        first.archived_at = now_utc()
        session.flush()
    assert steps(session)[1]["workers"]["count"] == 1
    rest = session.scalars(select(Worker).where(Worker.archived_at.is_(None))).one()
    with acting(session, SYS, action="test"):
        rest.archived_at = now_utc()
        session.flush()
    workers = steps(session)[1]["workers"]
    assert (workers["done"], workers["count"]) == (False, 0)


def test_pricing_follows_offer_readiness(session):
    make_shop(session)
    pricing = steps(session)[1]["pricing"]
    assert pricing["done"] is False
    assert pricing["missing"] == ["tariffs_empty", "operations_empty", "material_rules_empty"]
    add_tariff(session, SYS, product_type="Демо-балка", class_name="Демо-класс", description=None,
               valid_from=date(2026, 1, 1), price_per_t=Decimal("0"))
    assert steps(session)[1]["pricing"]["missing"] == ["operations_empty", "material_rules_empty"]
    operation = create_operation(session, SYS, name="Демо-обработка", mode=OperationMode.PER_PIECE)
    add_operation_rate(session, SYS, operation_id=operation.id, valid_from=date(2026, 1, 1),
                       hour_price=Decimal("0"), default_minutes=Decimal("0"))
    assert steps(session)[1]["pricing"]["missing"] == ["material_rules_empty"]
    set_material_rules(session, SYS, {"default": {"kerf_mm": 3}})
    assert steps(session)[1]["pricing"] == {"key": "pricing", "done": True, "count": None, "missing": []}


def test_coefficients_need_effective_row(session):
    assert steps(session)[1]["coefficients"]["done"] is False
    today = shop_today()
    add_coeff(session, today + timedelta(days=1))
    assert steps(session)[1]["coefficients"]["done"] is False  # без цеха
    make_shop(session)
    assert steps(session)[1]["coefficients"]["done"] is False  # строка в будущем
    add_coeff(session, today)
    assert steps(session)[1]["coefficients"]["done"] is True


def test_access_counts_active_non_owner_or_live_tablet(session):
    make_user(session, "owner-a", "owner")
    assert steps(session)[1]["access"]["done"] is False
    staff = make_user(session, "staff-a", "staff")
    assert steps(session)[1]["access"]["done"] is True
    with acting(session, SYS, action="test"):
        staff.active = False
        session.flush()
    assert steps(session)[1]["access"]["done"] is False
    add_tablet(session, name="Уч-1", expires_at=now_utc() - timedelta(days=1))
    add_tablet(session, name="Уч-2", expires_at=now_utc() + timedelta(days=30), revoked_at=now_utc())
    assert steps(session)[1]["access"]["done"] is False  # просрочен и отозван
    add_tablet(session, name="Уч-3", expires_at=now_utc() + timedelta(days=30))
    assert steps(session)[1]["access"]["done"] is True


def test_all_done_is_complete(session):
    make_shop(session)
    entity = add_entity(session)
    set_legal_requisites(session, SYS, entity.id, FULL_REQUISITES)
    section = make_section(session)
    make_worker(session, section, PayScheme.HOURLY, Decimal("400"))
    configure_calculation(session)
    add_coeff(session, date(2026, 1, 1))
    make_user(session, "staff-b", "staff")
    reply, _ = steps(session)
    assert [step["done"] for step in reply["steps"]] == [True] * 7
    assert (reply["done"], reply["total"], reply["complete"]) == (7, 7, True)


def test_setup_writes_no_journal_row(client, session):
    make_shop(session)
    session.commit()
    before = session.scalar(select(func.count()).select_from(JournalEntry))
    assert client.get(PATH).status_code == 200
    assert client.get(PATH).status_code == 200
    assert session.scalar(select(func.count()).select_from(JournalEntry)) == before


def test_non_owner_forbidden(client, client_as, agent_client, session, _clients, anon_client):
    assert client.get(PATH).status_code == 200
    for role in ("staff", "technologist"):
        response = client_as(role, login=f"r-{role}").get(PATH)
        assert (response.status_code, response.json()) == (403, {"error": "role_forbidden"}), role
    section = make_section(session)
    response = client_as("master", login="r-master", section=section).get(PATH)
    assert (response.status_code, response.json()) == (403, {"error": "role_forbidden"})
    response = agent_client("setup-reader").get(PATH)
    assert (response.status_code, response.json()) == (403, {"error": "humans_only"})
    worker = make_worker(session, section, PayScheme.HOURLY, Decimal("400"))
    assert _clients(make_worker_token(session, worker)).get(PATH).status_code == 403
    assert _clients(make_tablet_token(session, section)).get(PATH).status_code == 403
    assert anon_client.get(PATH).status_code == 401
