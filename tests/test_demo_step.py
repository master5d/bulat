"""Тесты демо-засева вымышленного STEP в заявку-черновик демо-цеха."""

from datetime import date

import pytest
from sqlalchemy import func, select

from bulat.cli import main
from bulat.db.models import Inquiry, InquiryIntake
from bulat.demo import seed_demo
from bulat.demo.step import STEP_INQUIRY_NUMBER, seed_step
from bulat.domain import InquiryStatus
from bulat.errors import DemoRefused
from bulat.services import inquiry_intake
from factories import make_shop
from test_demo_inquiries import cli_session

TODAY = date(2026, 11, 20)


def test_demo_step_idempotent(session):
    seed_demo(session, today=TODAY)

    first = seed_step(session)
    assert first == {"parts": 6}

    inquiry = session.scalar(select(Inquiry).where(Inquiry.number == STEP_INQUIRY_NUMBER))
    assert inquiry is not None
    assert inquiry.status is InquiryStatus.DRAFT

    state = inquiry_intake.intake_state(session, inquiry.id)
    assert state["status"] == "open"
    assert state["file"]["name"] == "demo-step.step"
    assert len(state["tables"]) == 1
    assert len(state["tables"][0]["rows"]) == 6

    inquiry_count = session.scalar(select(func.count()).select_from(Inquiry))
    intake_count = session.scalar(select(func.count()).select_from(InquiryIntake))

    second = seed_step(session)
    assert second == {"parts": 0}
    assert session.scalar(select(func.count()).select_from(Inquiry)) == inquiry_count
    assert session.scalar(select(func.count()).select_from(InquiryIntake)) == intake_count


def test_demo_step_refuses_foreign_shop(session):
    make_shop(session)
    with pytest.raises(DemoRefused):
        seed_step(session)
    assert session.scalar(select(func.count()).select_from(Inquiry)) == 0


def test_demo_step_cli_and_repeat(cli_session, capsys):
    cli_session("bulat_cli_demo_step")
    assert main(["demo", "seed", "--today", TODAY.isoformat()]) == 0
    capsys.readouterr()

    assert main(["demo", "step"]) == 0
    assert capsys.readouterr().out.strip() == "parts=6"

    assert main(["demo", "step"]) == 0
    assert capsys.readouterr().out.strip() == "parts=0"


def test_demo_step_cli_refuses_foreign_shop(cli_session, capsys):
    session = cli_session("bulat_cli_demo_step_foreign")
    make_shop(session)
    session.commit()

    assert main(["demo", "step"]) == 2
    assert "demo_refused" in capsys.readouterr().err
