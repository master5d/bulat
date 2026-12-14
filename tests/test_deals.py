from datetime import date, datetime, timezone
from decimal import Decimal as D
from uuid import uuid4

import pytest
from sqlalchemy import event

from bulat.db.models import Inquiry, LegalEntity, Offer, Order, TimeEntry
from bulat.domain import (
    EntrySource,
    EntryStatus,
    InquiryOutcome,
    InquiryStatus,
    MoneyCategory,
    MoneyDirection,
    OfferStatus,
    OrderStatus,
    PayScheme,
    UserRole,
)
from bulat.journal import acting
from bulat.services.accounts import AllocationInput, OperationInput, allocate_operation, import_statement
from bulat.services.deals import STAGES, deal_stage, list_deals
from bulat.services.inquiries import create_inquiry
from bulat.services.order_types import add_order_type
from bulat.services.orders import (
    OrderSectionInput,
    complete_order_section,
    replace_order_sections,
    set_order_meta,
    set_order_status,
)
from bulat.services.settings import create_counterparty
from bulat.services.time_entries import TimeEntryInput, reject_entry, submit_time_entry
from factories import (
    SYS,
    make_bank_account,
    make_coefficients,
    make_counterparty,
    make_legal_entity,
    make_order,
    make_section,
    make_shop,
    make_tablet_token,
    make_user,
    make_worker,
    make_worker_token,
)

PATH = "/api/v1/deals"


def _make_inquiry(
    session,
    *,
    number: str,
    title: str = "Тестовая заявка",
    client_name: str = "Клиент заявки",
    counterparty_id=None,
    legal_entity_id=None,
    status: InquiryStatus = InquiryStatus.DRAFT,
    outcome: InquiryOutcome | None = None,
    order_id=None,
) -> Inquiry:
    inquiry = create_inquiry(
        session,
        SYS,
        number=number,
        inquiry_date=date(2026, 11, 1),
        client_name=client_name,
        title=title,
        counterparty_id=counterparty_id,
        legal_entity_id=legal_entity_id,
    )
    now = datetime(2026, 11, 2, 10, 0, tzinfo=timezone.utc)
    if status is not InquiryStatus.DRAFT or outcome is not None or order_id is not None:
        with acting(session, SYS, action="inquiry.test_setup"):
            inquiry.status = status
            if status is InquiryStatus.CONFIRMED:
                inquiry.confirmed_by = "test"
                inquiry.confirmed_at = now
                inquiry.confirmed_fingerprint = "0" * 64
                inquiry.snapshot = {"inquiry": {"number": number}, "quote": {"total_min": "100.00", "total_max": "200.00"}}
            if outcome is not None:
                inquiry.outcome = outcome
                inquiry.outcome_at = now
                if inquiry.snapshot is None:
                    inquiry.snapshot = {"inquiry": {"number": number}}
            if order_id is not None:
                inquiry.order_id = order_id
            session.flush()
    return inquiry


def _make_offer(
    session,
    *,
    inquiry: Inquiry,
    legal_entity_id,
    version: int,
    status: OfferStatus,
    price_net: D | None,
    vat_rate: D | None = D("0.20"),
) -> Offer:
    now = datetime(2026, 11, 2, 12, 0, tzinfo=timezone.utc)
    offer = Offer(
        inquiry_id=inquiry.id,
        legal_entity_id=legal_entity_id,
        counterparty_id=inquiry.counterparty_id,
        number=f"КП-{inquiry.number}",
        version=version,
        status=status,
        snapshot={"inquiry": {"number": inquiry.number}},
        fingerprint="1" * 64,
        price_net=price_net,
        vat_rate=vat_rate if status is not OfferStatus.DRAFT else None,
        created_by="test",
        issued_by="test" if status is not OfferStatus.DRAFT else None,
        issued_at=now if status is not OfferStatus.DRAFT else None,
        sent_by="test" if status is OfferStatus.SENT else None,
        sent_at=now if status is OfferStatus.SENT else None,
        declined_by="test" if status is OfferStatus.DECLINED else None,
        declined_at=now if status is OfferStatus.DECLINED else None,
        decline_reason="Отказ" if status is OfferStatus.DECLINED else None,
    )
    with acting(session, SYS, action="offer.test_setup"):
        session.add(offer)
        session.flush()
    return offer


@pytest.mark.parametrize(
    "kwargs,expected",
    [
        # Заказ: приоритет closed > done > work > prep
        (
            dict(
                inquiry_status=None, inquiry_outcome=None, offer_open=False,
                order_status=OrderStatus.CLOSED, sections_total=0, sections_completed=0, entries=0,
            ),
            "closed",
        ),
        (
            dict(
                inquiry_status=None, inquiry_outcome=None, offer_open=False,
                order_status=OrderStatus.CLOSED, sections_total=2, sections_completed=2, entries=5,
            ),
            "closed",
        ),
        (
            dict(
                inquiry_status=None, inquiry_outcome=None, offer_open=False,
                order_status=OrderStatus.ACTIVE, sections_total=2, sections_completed=2, entries=3,
            ),
            "done",
        ),
        (
            dict(
                inquiry_status=None, inquiry_outcome=None, offer_open=False,
                order_status=OrderStatus.ACTIVE, sections_total=1, sections_completed=1, entries=0,
            ),
            "done",
        ),
        (
            dict(
                inquiry_status=None, inquiry_outcome=None, offer_open=False,
                order_status=OrderStatus.ACTIVE, sections_total=2, sections_completed=1, entries=1,
            ),
            "work",
        ),
        (
            dict(
                inquiry_status=None, inquiry_outcome=None, offer_open=False,
                order_status=OrderStatus.ACTIVE, sections_total=0, sections_completed=0, entries=2,
            ),
            "work",
        ),
        (
            dict(
                inquiry_status=None, inquiry_outcome=None, offer_open=False,
                order_status=OrderStatus.DRAFT, sections_total=0, sections_completed=0, entries=0,
            ),
            "prep",
        ),
        (
            dict(
                inquiry_status=None, inquiry_outcome=None, offer_open=False,
                order_status=OrderStatus.ACTIVE, sections_total=2, sections_completed=1, entries=0,
            ),
            "prep",
        ),
        # Заказ важнее исходной заявки (если переданы оба)
        (
            dict(
                inquiry_status=InquiryStatus.CONFIRMED, inquiry_outcome=InquiryOutcome.ORDER, offer_open=True,
                order_status=OrderStatus.DRAFT, sections_total=0, sections_completed=0, entries=0,
            ),
            "prep",
        ),
        # Заявка без заказа: declined > draft/review/confirmed
        (
            dict(
                inquiry_status=InquiryStatus.DRAFT, inquiry_outcome=InquiryOutcome.CLIENT_DECLINED, offer_open=False,
                order_status=None, sections_total=0, sections_completed=0, entries=0,
            ),
            "declined",
        ),
        (
            dict(
                inquiry_status=InquiryStatus.CONFIRMED, inquiry_outcome=InquiryOutcome.SHOP_DECLINED, offer_open=True,
                order_status=None, sections_total=0, sections_completed=0, entries=0,
            ),
            "declined",
        ),
        (
            dict(
                inquiry_status=InquiryStatus.DRAFT, inquiry_outcome=None, offer_open=False,
                order_status=None, sections_total=0, sections_completed=0, entries=0,
            ),
            "new",
        ),
        (
            dict(
                inquiry_status=InquiryStatus.REVIEW, inquiry_outcome=None, offer_open=False,
                order_status=None, sections_total=0, sections_completed=0, entries=0,
            ),
            "calc",
        ),
        (
            dict(
                inquiry_status=InquiryStatus.CONFIRMED, inquiry_outcome=None, offer_open=False,
                order_status=None, sections_total=0, sections_completed=0, entries=0,
            ),
            "calc",
        ),
        (
            dict(
                inquiry_status=InquiryStatus.CONFIRMED, inquiry_outcome=None, offer_open=True,
                order_status=None, sections_total=0, sections_completed=0, entries=0,
            ),
            "approval",
        ),
    ],
)
def test_deal_stage_truth_table(kwargs, expected):
    assert deal_stage(**kwargs) == expected


@pytest.mark.parametrize(
    "kwargs",
    [
        dict(
            inquiry_status=None, inquiry_outcome=None, offer_open=False,
            order_status=None, sections_total=0, sections_completed=0, entries=0,
        ),
        dict(
            inquiry_status=InquiryStatus.CONFIRMED, inquiry_outcome=InquiryOutcome.ORDER, offer_open=False,
            order_status=None, sections_total=0, sections_completed=0, entries=0,
        ),
    ],
)
def test_deal_stage_rejects_inconsistent(kwargs):
    with pytest.raises(ValueError):
        deal_stage(**kwargs)


def test_deals_empty_database(client):
    response = client.get(PATH)
    assert response.status_code == 200, response.text
    assert response.json() == {"stages": list(STAGES), "deals": []}
    assert STAGES == ("new", "calc", "approval", "prep", "work", "done", "closed", "declined")


def test_deals_one_card_per_deal(session, client):
    make_shop(session)
    order_from_inquiry = make_order(session, "ORD-10")
    _make_inquiry(
        session,
        number="INQ-10",
        status=InquiryStatus.CONFIRMED,
        outcome=InquiryOutcome.ORDER,
        order_id=order_from_inquiry.id,
    )
    standalone_order = make_order(session, "ORD-20")
    open_inquiry = _make_inquiry(session, number="INQ-20", status=InquiryStatus.DRAFT)
    session.commit()

    response = client.get(PATH)
    assert response.status_code == 200, response.text
    deals = response.json()["deals"]
    assert [(d["kind"], d["id"], d["number"]) for d in deals] == [
        ("inquiry", str(open_inquiry.id), "INQ-20"),
        ("order", str(standalone_order.id), "ORD-20"),
        ("order", str(order_from_inquiry.id), "ORD-10"),
    ]


def test_deals_inquiry_card_amount_from_latest_issued_offer(session, client):
    make_shop(session)
    entity = make_legal_entity(session)
    cp = create_counterparty(session, SYS, name="ООО Контрагент Заявки", tax_id="0011223344")

    # Заявка без контрагента и с единственным черновиком КП -> client_name, amount null, стадия calc
    inq_draft_offer = _make_inquiry(
        session,
        number="INQ-1",
        client_name="Клиент Без Контрагента",
        legal_entity_id=entity.id,
        status=InquiryStatus.CONFIRMED,
    )
    _make_offer(session, inquiry=inq_draft_offer, legal_entity_id=entity.id, version=1, status=OfferStatus.DRAFT, price_net=D("50000"))

    # Заявка с контрагентом, v1 replaced, v2 sent, v3 draft -> amount из v2, стадия approval
    inq_sent_offer = _make_inquiry(
        session,
        number="INQ-2",
        client_name="Имя из заявки",
        counterparty_id=cp.id,
        legal_entity_id=entity.id,
        status=InquiryStatus.CONFIRMED,
    )
    _make_offer(session, inquiry=inq_sent_offer, legal_entity_id=entity.id, version=1, status=OfferStatus.REPLACED, price_net=D("111000"))
    _make_offer(session, inquiry=inq_sent_offer, legal_entity_id=entity.id, version=2, status=OfferStatus.SENT, price_net=D("222500.50"))
    _make_offer(session, inquiry=inq_sent_offer, legal_entity_id=entity.id, version=3, status=OfferStatus.DRAFT, price_net=D("999999"))

    session.commit()

    response = client.get(PATH)
    assert response.status_code == 200, response.text
    by_number = {row["number"]: row for row in response.json()["deals"]}

    first = by_number["INQ-1"]
    assert first["kind"] == "inquiry"
    assert first["stage"] == "calc"
    assert first["counterparty_name"] == "Клиент Без Контрагента"
    assert first["amount"] is None
    assert first["ready_by"] is None
    assert first["responsible_name"] is None
    assert first["responsible_user_id"] is None
    assert first["order_type_name"] is None
    assert first["order_type_id"] is None
    assert first["paid_share"] is None

    second = by_number["INQ-2"]
    assert second["kind"] == "inquiry"
    assert second["stage"] == "approval"
    assert second["counterparty_name"] == "ООО Контрагент Заявки"
    assert second["amount"] == "222500.50"
    assert second["paid_share"] is None


def test_deals_order_card_fields(session, client):
    make_shop(session)
    order = make_order(session, "ORD-49", price_net=D("750000"), active=True)
    person = make_user(session, "disp-49", UserRole.STAFF)
    kind = add_order_type(session, SYS, name="Фермы пролётные")
    set_order_meta(
        session,
        SYS,
        order.id,
        ready_by=date(2026, 12, 10),
        responsible_user_id=person.id,
        order_type_id=kind.id,
    )
    session.commit()

    response = client.get(PATH)
    assert response.status_code == 200, response.text
    deals = response.json()["deals"]
    assert len(deals) == 1
    card = deals[0]
    assert card == {
        "kind": "order",
        "id": str(order.id),
        "number": "ORD-49",
        "title": "Тестовый заказ",
        "counterparty_name": "Клиент Демо",
        "amount": "750000.00",
        "stage": "prep",
        "ready_by": "2026-12-10",
        "responsible_name": "disp-49",
        "responsible_user_id": str(person.id),
        "order_type_name": "Фермы пролётные",
        "order_type_id": str(kind.id),
        "paid_share": "0.0000",
    }


def test_deals_paid_share(session, client):
    make_shop(session)
    # Заказ 1: цена 1 000 000 + НДС 20% = 1 200 000; приход 600 000, возврат 120 000, материалы 300 000 -> 480 000 / 1 200 000 = 0.4000
    ord_normal = make_order(session, "PAY-1", price_net=D("1000000"))
    # Заказ 2: цена 0 -> paid_share is None
    ord_zero = make_order(session, "PAY-2", price_net=D("0"))
    # Заказ 3: переплата 1 500 000 / 1 200 000 = 1.2500
    ord_over = make_order(session, "PAY-3", price_net=D("1000000"))

    account = make_bank_account(session, session.get(LegalEntity, ord_normal.legal_entity_id))
    stmt = import_statement(
        session,
        SYS,
        account.id,
        period_start=date(2026, 11, 1),
        period_end=date(2026, 11, 30),
        operations=[
            OperationInput(date(2026, 11, 2), MoneyDirection.IN, D("600000.00"), external_id="00-p1"),
            OperationInput(date(2026, 11, 3), MoneyDirection.OUT, D("120000.00"), external_id="00-p2"),
            OperationInput(date(2026, 11, 4), MoneyDirection.OUT, D("300000.00"), external_id="00-p3"),
            OperationInput(date(2026, 11, 5), MoneyDirection.IN, D("1500000.00"), external_id="00-p4"),
        ],
    )
    allocate_operation(session, SYS, stmt.created[0].id, [AllocationInput(D("600000.00"), MoneyCategory.CLIENT_RECEIPT, ord_normal.id)])
    allocate_operation(session, SYS, stmt.created[1].id, [AllocationInput(D("120000.00"), MoneyCategory.CLIENT_RECEIPT, ord_normal.id)])
    allocate_operation(session, SYS, stmt.created[2].id, [AllocationInput(D("300000.00"), MoneyCategory.MATERIALS, ord_normal.id)])
    allocate_operation(session, SYS, stmt.created[3].id, [AllocationInput(D("1500000.00"), MoneyCategory.CLIENT_RECEIPT, ord_over.id)])
    session.commit()

    response = client.get(PATH)
    assert response.status_code == 200, response.text
    by_number = {row["number"]: row for row in response.json()["deals"]}
    assert by_number["PAY-1"]["paid_share"] == "0.4000"
    assert by_number["PAY-2"]["paid_share"] is None
    assert by_number["PAY-3"]["paid_share"] == "1.2500"


def test_deals_rejected_entry_stays_prep(session, client):
    make_shop(session)
    make_coefficients(session)
    sec = make_section(session, "Сварка")
    worker = make_worker(session, sec, PayScheme.HOURLY, D("450"))
    order = make_order(session, "WORK-1", active=True)
    replace_order_sections(
        session,
        SYS,
        order.id,
        [OrderSectionInput(sec.id, 1, D("10"), D("450"), None, None, None, None)],
    )
    entry_id = uuid4()
    submit_time_entry(
        session,
        SYS,
        TimeEntryInput(entry_id, worker.id, order.id, sec.id, EntrySource.PHONE, work_date=date(2026, 11, 5), hours=D("4")),
    )
    reject_entry(session, SYS, scope=None, entry_id=entry_id, reason="тестовый отказ")
    session.commit()

    assert client.get(PATH).json()["deals"][0]["stage"] == "prep"

    # Добавляем не отклонённую отметку -> work
    submit_time_entry(
        session,
        SYS,
        TimeEntryInput(uuid4(), worker.id, order.id, sec.id, EntrySource.PHONE, work_date=date(2026, 11, 6), hours=D("2")),
    )
    session.commit()
    assert client.get(PATH).json()["deals"][0]["stage"] == "work"

    # Завершаем все участки -> done
    complete_order_section(session, SYS, order.id, sec.id, completed_at=datetime(2026, 11, 7, 12, 0, tzinfo=timezone.utc))
    session.commit()
    assert client.get(PATH).json()["deals"][0]["stage"] == "done"

    # Закрываем заказ -> closed
    set_order_status(session, SYS, order.id, OrderStatus.CLOSED)
    session.commit()
    assert client.get(PATH).json()["deals"][0]["stage"] == "closed"


def test_deals_filters(session, client):
    make_shop(session)
    cp_alpha = create_counterparty(session, SYS, name="ООО Альфа-Сталь", tax_id="0011223344")
    person_a = make_user(session, "resp-a", UserRole.STAFF)
    person_b = make_user(session, "resp-b", UserRole.STAFF)
    kind_a = add_order_type(session, SYS, name="Балки")
    kind_b = add_order_type(session, SYS, name="Колонны")

    inq_new = _make_inquiry(session, number="INQ-100", title="Навес Альфа", counterparty_id=cp_alpha.id, status=InquiryStatus.DRAFT)
    ord_1 = make_order(session, "ORD-1", active=True)
    ord_2 = make_order(session, "ORD-2", active=True)
    set_order_status(session, SYS, ord_2.id, OrderStatus.CLOSED)
    set_order_meta(session, SYS, ord_1.id, responsible_user_id=person_a.id, order_type_id=kind_a.id)
    set_order_meta(session, SYS, ord_2.id, responsible_user_id=person_b.id, order_type_id=kind_b.id)
    session.commit()

    # Неизвестная стадия -> 422
    bad = client.get(PATH, params={"stage": "unknown"})
    assert bad.status_code == 422

    # Фильтр по stage
    resp_stage = client.get(PATH, params={"stage": "closed"})
    assert resp_stage.status_code == 200
    assert [d["number"] for d in resp_stage.json()["deals"]] == ["ORD-2"]

    # Фильтр по type оставляет только заказы этого типа
    resp_type = client.get(PATH, params={"type": str(kind_a.id)})
    assert resp_type.status_code == 200
    assert [d["number"] for d in resp_type.json()["deals"]] == ["ORD-1"]

    # Фильтр по responsible оставляет только заказы этого ответственного
    resp_user = client.get(PATH, params={"responsible": str(person_b.id)})
    assert resp_user.status_code == 200
    assert [d["number"] for d in resp_user.json()["deals"]] == ["ORD-2"]

    # Фильтр q без учёта регистра (title, number, counterparty_name)
    assert [d["id"] for d in client.get(PATH, params={"q": "альфа-сталь"}).json()["deals"]] == [str(inq_new.id)]
    assert [d["number"] for d in client.get(PATH, params={"q": "ord-1"}).json()["deals"]] == ["ORD-1"]
    assert [d["id"] for d in client.get(PATH, params={"q": "навес"}).json()["deals"]] == [str(inq_new.id)]

    # Пустая строка — без фильтра; краевые пробелы и только пробелы не обрезаются
    assert len(client.get(PATH, params={"q": ""}).json()["deals"]) == 3
    assert client.get(PATH, params={"q": " ord-1 "}).json()["deals"] == []
    assert client.get(PATH, params={"q": "   "}).json()["deals"] == []
    assert len(client.get(PATH, params={"q": " "}).json()["deals"]) == 3

    # Сделка без пробелов в номере, названии и контрагенте не попадает под q=" "
    inq_nospace = _make_inquiry(
        session,
        number="NOSPACE-1",
        title="Монолит",
        client_name="Клиент",
        status=InquiryStatus.DRAFT,
    )
    session.commit()
    space_ids = {d["id"] for d in client.get(PATH, params={"q": " "}).json()["deals"]}
    assert str(inq_nospace.id) not in space_ids
    assert len(space_ids) == 3


def test_deals_roles(session, client, client_as, agent_client, anon_client, _clients):
    make_shop(session)
    sec = make_section(session)
    worker = make_worker(session, sec, PayScheme.HOURLY, D("400"))

    staff = client_as(UserRole.STAFF, login="deal-staff")
    tech = client_as(UserRole.TECHNOLOGIST, login="deal-tech")
    master = client_as(UserRole.MASTER, login="deal-master", section=sec)
    agent = agent_client("deal-agent")
    worker_cli = _clients(make_worker_token(session, worker))
    tablet_cli = _clients(make_tablet_token(session, sec))

    assert client.get(PATH).status_code == 200
    assert staff.get(PATH).status_code == 200
    assert tech.get(PATH).status_code == 200

    assert master.get(PATH).status_code == 403
    assert agent.get(PATH).status_code == 403
    assert worker_cli.get(PATH).status_code == 403
    assert tablet_cli.get(PATH).status_code == 403
    assert anon_client.get(PATH).status_code == 401


def test_deals_query_count_constant(session):
    make_shop(session)
    entity = make_legal_entity(session)
    cp = make_counterparty(session)
    person = make_user(session, "qc-user", UserRole.STAFF)
    kind = add_order_type(session, SYS, name="Тип QC")
    sec = make_section(session, "Участок QC")

    def _count_queries() -> int:
        count = 0

        def _before(conn, cursor, statement, parameters, context, executemany):
            nonlocal count
            count += 1

        event.listen(session.bind, "before_cursor_execute", _before)
        try:
            list_deals(session)
        finally:
            event.remove(session.bind, "before_cursor_execute", _before)
        return count

    # 1 сделка
    o1 = make_order(session, "QC-01", active=True)
    set_order_meta(session, SYS, o1.id, responsible_user_id=person.id, order_type_id=kind.id)
    session.flush()
    count_one = _count_queries()

    # Ещё 11 сделок (итого 12: заказы + заявки с КП)
    for i in range(2, 8):
        order = make_order(session, f"QC-{i:02d}", active=True)
        set_order_meta(session, SYS, order.id, responsible_user_id=person.id, order_type_id=kind.id)
        replace_order_sections(
            session,
            SYS,
            order.id,
            [OrderSectionInput(sec.id, 1, D("10"), D("450"), None, None, None, None)],
        )
    for i in range(8, 13):
        inq = _make_inquiry(
            session,
            number=f"QI-{i:02d}",
            counterparty_id=cp.id,
            legal_entity_id=entity.id,
            status=InquiryStatus.CONFIRMED,
        )
        _make_offer(session, inquiry=inq, legal_entity_id=entity.id, version=1, status=OfferStatus.ISSUED, price_net=D("100000"))
    session.flush()

    count_twelve = _count_queries()
    assert count_one == count_twelve


def test_deals_orders_and_inquiries_read_in_single_snapshot_query(session):
    make_shop(session)
    entity = make_legal_entity(session)
    make_order(session, "SNAP-1", active=True)
    inq = _make_inquiry(
        session,
        number="SNAP-INQ-1",
        legal_entity_id=entity.id,
        status=InquiryStatus.CONFIRMED,
    )
    _make_offer(session, inquiry=inq, legal_entity_id=entity.id, version=1, status=OfferStatus.ISSUED, price_net=D("150000"))
    session.flush()

    statements: list[str] = []

    def _before(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(session.bind, "before_cursor_execute", _before)
    try:
        result = list_deals(session)
    finally:
        event.remove(session.bind, "before_cursor_execute", _before)

    assert len(result["deals"]) == 2
    source_queries = [
        sql for sql in statements if "FROM orders" in sql or "FROM inquiries" in sql or "FROM offers" in sql
    ]
    assert len(source_queries) == 1
    assert "FROM orders" in source_queries[0]
    assert "FROM inquiries" in source_queries[0]
    assert "FROM offers" in source_queries[0]


def test_deals_snapshot_consistent_when_offer_issued_or_accepted_mid_read(pg_server, monkeypatch):
    from pathlib import Path

    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, literal, select

    from bulat.db.session import BulatSession
    from bulat.services import offers as offers_service
    from bulat.services.settings import set_counterparty_requisites, set_legal_requisites

    monkeypatch.setattr(offers_service, "shop_today", lambda s: date(2030, 12, 1))

    pg_server.psql("DROP DATABASE IF EXISTS bulat_deals_snapshot_race;")
    pg_server.psql("CREATE DATABASE bulat_deals_snapshot_race;")
    url = pg_server.get_uri("bulat_deals_snapshot_race").replace("postgresql://", "postgresql+psycopg://", 1)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    command.upgrade(config, "head")
    engine = create_engine(url, connect_args={"options": "-c lock_timeout=10000 -c statement_timeout=20000"})

    legal_requisites = {
        "address": "101000, г. Демо, ул. Сталеваров, д. 1",
        "bank_name": "Демо-Банк",
        "bank_account": "00702810000000000001",
        "bik": "004525001",
        "signer_name": "Иванов И. И.",
        "signer_title": "Генеральный директор",
    }

    try:
        with BulatSession(engine) as setup:
            make_shop(setup)
            entity = make_legal_entity(setup)
            set_legal_requisites(setup, SYS, entity.id, legal_requisites)
            cp = make_counterparty(setup)
            set_counterparty_requisites(setup, SYS, cp.id, {"address": "г. Демо, ул. Заводская, д. 5"})

            inq_accept = _make_inquiry(
                setup,
                number="RACE-INQ-ACCEPT",
                counterparty_id=cp.id,
                legal_entity_id=entity.id,
                status=InquiryStatus.CONFIRMED,
            )
            inq_issue = _make_inquiry(
                setup,
                number="RACE-INQ-ISSUE",
                counterparty_id=cp.id,
                legal_entity_id=entity.id,
                status=InquiryStatus.CONFIRMED,
            )
            with acting(setup, SYS, action="inquiry.test_setup"):
                for inq in (inq_accept, inq_issue):
                    inq.snapshot = {
                        "inquiry": {"number": inq.number},
                        "quote": {"total_min": "100.00", "total_max": "500000.00"},
                        "positions": [],
                        "other_lines": [],
                    }
                setup.flush()

            offer_accept = _make_offer(
                setup,
                inquiry=inq_accept,
                legal_entity_id=entity.id,
                version=1,
                status=OfferStatus.ISSUED,
                price_net=D("150000.00"),
            )
            offer_issue = _make_offer(
                setup,
                inquiry=inq_issue,
                legal_entity_id=entity.id,
                version=1,
                status=OfferStatus.DRAFT,
                price_net=D("250000.00"),
                vat_rate=D("0.20"),
            )
            with acting(setup, SYS, action="offer.test_setup"):
                for offer, inq in ((offer_accept, inq_accept), (offer_issue, inq_issue)):
                    offer.snapshot = inq.snapshot
                    offer.fingerprint = inq.confirmed_fingerprint
                    offer.valid_until = date(2030, 12, 31)
                    offer.payment_terms = [{"days": 5, "share": 100}]
                offer_issue.vat_rate = D("0.20")
                setup.flush()

            accept_offer_id = offer_accept.id
            issue_offer_id = offer_issue.id
            setup.commit()

        accepted_mid_read = False
        issued_mid_read = False

        with BulatSession(engine) as reader:
            # Транзакция начата до вызова сервиса (имитация обычного HTTP-чтения при READ COMMITTED).
            assert reader.scalar(select(literal(1))) == 1
            conn = reader.connection()

            def _after(c, cursor, statement, parameters, context, executemany):
                nonlocal accepted_mid_read, issued_mid_read
                if not accepted_mid_read and "FROM inquiries" in statement:
                    accepted_mid_read = True
                    with BulatSession(engine) as writer:
                        offers_service.accept_offer(writer, SYS, accept_offer_id, number="RACE-ORD-1")
                        writer.commit()
                if not issued_mid_read and "FROM offers" in statement:
                    issued_mid_read = True
                    with BulatSession(engine) as writer:
                        offers_service.issue_offer(writer, SYS, issue_offer_id)
                        writer.commit()

            event.listen(conn, "after_cursor_execute", _after)
            try:
                snapshot_reply = list_deals(reader)
            finally:
                event.remove(conn, "after_cursor_execute", _after)

        assert accepted_mid_read and issued_mid_read
        by_number = {row["number"]: row for row in snapshot_reply["deals"]}
        assert by_number["RACE-INQ-ACCEPT"]["stage"] == "approval"
        assert by_number["RACE-INQ-ACCEPT"]["amount"] == "150000.00"
        assert by_number["RACE-INQ-ISSUE"]["stage"] == "calc"
        assert by_number["RACE-INQ-ISSUE"]["amount"] is None

        with BulatSession(engine) as after:
            post_reply = list_deals(after)
        post_by_number = {row["number"]: row for row in post_reply["deals"]}
        assert "RACE-INQ-ACCEPT" not in post_by_number
        assert post_by_number["RACE-ORD-1"]["kind"] == "order"
        assert post_by_number["RACE-ORD-1"]["stage"] == "prep"
        assert post_by_number["RACE-ORD-1"]["amount"] == "150000.00"
        assert post_by_number["RACE-INQ-ISSUE"]["stage"] == "approval"
        assert post_by_number["RACE-INQ-ISSUE"]["amount"] == "250000.00"
    finally:
        engine.dispose()
