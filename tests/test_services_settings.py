from datetime import date, time
from decimal import Decimal as D

import pytest
from sqlalchemy import select

from bulat.db.models import JournalEntry
from bulat.country.ru import complete_inn
from bulat.errors import InvalidSettings, InvalidTaxBranchCode, InvalidTaxId, InvalidVatMode
from bulat.journal import Actor
from bulat.services.settings import (
    create_legal_entity,
    create_section,
    upsert_shop,
)
from factories import make_shop


ACTOR = Actor("human", "test")


def test_legal_entity_inn_validated(session):
    make_shop(session)
    with pytest.raises(InvalidTaxId):
        create_legal_entity(session, ACTOR, name="bad", tax_id="0012345674", tax_branch_code="001601001", vat_mode="vat")
    with pytest.raises(InvalidTaxBranchCode):
        create_legal_entity(session, ACTOR, name="bad", tax_id="0012345673", tax_branch_code="00160100", vat_mode="vat")
    entity = create_legal_entity(session, ACTOR, name="good", tax_id="0012345673", tax_branch_code="001601001", vat_mode="vat")
    journal = session.scalars(select(JournalEntry).where(JournalEntry.entity_id == str(entity.id))).one()
    assert journal.action == "legal_entity.create"
    assert journal.actor == "human:test"


def test_sole_trader_has_no_kpp(session):
    make_shop(session)
    inn = complete_inn("0012345678")
    entity = create_legal_entity(session, ACTOR, name="ИП", tax_id=inn, vat_mode="usn")
    assert entity.tax_branch_code is None
    with pytest.raises(InvalidTaxBranchCode):
        create_legal_entity(session, ACTOR, name="ИП", tax_id=inn, tax_branch_code="001601001", vat_mode="usn")
    with pytest.raises(InvalidTaxBranchCode):
        create_legal_entity(session, ACTOR, name="ООО", tax_id="0012345673", vat_mode="vat")
    with pytest.raises(InvalidVatMode):
        create_legal_entity(session, ACTOR, name="ООО", tax_id="0012345673", tax_branch_code="001601001", vat_mode="standard")


def test_section_workdays_mask(session):
    section = create_section(session, ACTOR, name="Сборка", position=1, people=4, shift_hours=D("8"), workdays={0, 1, 2, 3, 4, 5}, auto_approve=False, planned_rate=D("450"))
    assert section.workdays_mask == 63


def test_shop_timezone_validated(session):
    with pytest.raises(InvalidSettings):
        upsert_shop(session, ACTOR, name="Тест-цех", timezone="Mars/Olympus", unpaid_breaks=[(time(12), time(13))])
