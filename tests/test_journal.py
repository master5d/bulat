from datetime import datetime, timezone
from decimal import Decimal as D
import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from bulat.db.models import ApiToken, JournalEntry, LegalEntity, Section, User
from bulat.domain import TokenKind, UserRole
from bulat.errors import JournalActorMissing
from bulat.journal import Actor, Frame, acting, frame, parse_actor

ACTOR = Actor("human", "test")


def new_section():
    return Section(name="Сборка", position=2, people=4, shift_hours=D("8"), planned_rate=D("450"))


def test_insert_is_journaled(session):
    with acting(session, ACTOR, action="section.create"):
        s = new_section(); session.add(s); session.flush()
    j = session.scalars(select(JournalEntry)).one()
    assert (j.actor, j.action, j.entity, j.entity_id) == ("human:test", "section.create", "sections", str(s.id))
    assert j.before is None and j.after["name"] == "Сборка" and j.after["people"] == 4


def test_update_records_changed_columns(session):
    with acting(session, ACTOR):
        s = new_section(); session.add(s); session.flush()
        s.people = 5; session.flush()
    j = session.scalars(select(JournalEntry).order_by(JournalEntry.id.desc())).first()
    assert (j.action, j.before, j.after) == ("sections.update", {"people": 4}, {"people": 5})


def test_update_after_expire_keeps_before(session):
    with acting(session, ACTOR):
        s = new_section(); session.add(s); session.flush()
        session.expire(s)
        s.people = 6; session.flush()
    j = session.scalars(select(JournalEntry).order_by(JournalEntry.id.desc())).first()
    assert (j.before, j.after) == ({"people": 4}, {"people": 6})


def test_flush_without_actor_fails(session):
    session.add(new_section())
    with pytest.raises(JournalActorMissing):
        session.flush()


@pytest.mark.parametrize("sql", ["UPDATE journal SET actor = 'x'", "DELETE FROM journal", "TRUNCATE journal"])
def test_journal_is_append_only(session, sql):
    with acting(session, ACTOR):
        session.add(new_section()); session.flush()
    with pytest.raises(DBAPIError, match="journal is append-only"):
        with session.begin_nested():
            session.execute(text(sql))


def test_delete_is_journaled(session):
    with acting(session, ACTOR, action="section.create"):
        section = new_section()
        session.add(section)
        session.flush()
    with acting(session, ACTOR, action="section.delete"):
        session.delete(section)
        session.flush()
    j = session.scalars(select(JournalEntry).order_by(JournalEntry.id.desc())).first()
    assert (j.action, j.after) == ("section.delete", None)
    assert j.before["name"] == "Сборка" and j.before["people"] == 4


def test_insert_before_is_sql_null(session):
    with acting(session, ACTOR):
        session.add(new_section())
        session.flush()
    assert session.scalar(text("SELECT count(*) FROM journal WHERE before IS NULL")) == 1


def test_insert_after_lists_unset_nullable_columns(session):
    with acting(session, ACTOR):
        session.add(LegalEntity(name="ООО «Демо»", tax_id="0012345678", vat_mode="none"))
        session.flush()
    j = session.scalars(select(JournalEntry)).one()
    assert "archived_at" in j.after and j.after["archived_at"] is None
    assert "tax_branch_code" in j.after and j.after["tax_branch_code"] is None


def _last(session):
    return session.scalars(select(JournalEntry).order_by(JournalEntry.id.desc())).first()


def test_redacted_columns_never_reach_journal(session):
    with acting(session, ACTOR, action="user.add"):
        user = User(login="owner", display_name="Владелец", role=UserRole.OWNER,
                    password_hash="scrypt$16384$8$1$c2FsdA$aGFzaA")
        session.add(user)
        session.flush()
        token = ApiToken(token_hash="ab" * 32, kind=TokenKind.HUMAN, user_id=user.id,
                         expires_at=datetime(2026, 11, 2, 12, tzinfo=timezone.utc))
        session.add(token)
        session.flush()
    with acting(session, ACTOR, action="user.passwd"):
        user.password_hash = "scrypt$16384$8$1$c2FsdB$aGFzaB"
        token.revoked_at = datetime(2026, 11, 2, 13, tzinfo=timezone.utc)
        session.flush()
    entries = session.scalars(select(JournalEntry).order_by(JournalEntry.id)).all()
    inserts = {j.entity: j for j in entries if j.before is None}
    updates = {j.entity: j for j in entries if j.before is not None}
    assert inserts["users"].after["password_hash"] == inserts["api_tokens"].after["token_hash"] == "<redacted>"
    assert updates["users"].before["password_hash"] == updates["users"].after["password_hash"] == "<redacted>"
    assert "token_hash" not in updates["api_tokens"].before and "token_hash" not in updates["api_tokens"].after
    assert "revoked_at" in updates["api_tokens"].after
    for entry in entries:
        text_ = str(entry.before) + str(entry.after)
        for secret in ("aGFzaA", "aGFzaB", "c2FsdA", "c2FsdB", "abab"):
            assert secret not in text_
    # D1a: NULL остаётся NULL — пользователь без пароля не получает "<redacted>".
    with acting(session, ACTOR):
        session.add(User(login="nopass", display_name="Без пароля", role=UserRole.STAFF))
        session.flush()
    assert _last(session).after["password_hash"] is None


def test_frame_joins_reason_with_acting(session):
    with frame(session, reason="agent: оплата", source_doc="doc-1"), acting(session, ACTOR, reason="rule:x"):
        session.add(new_section()); session.flush()
    j = _last(session)
    assert (j.reason, j.source_doc) == ("agent: оплата; rule:x", "doc-1")


def test_frame_survives_nested_acting_none(session):
    with frame(session, reason="frame-r", source_doc=None):
        with acting(session, ACTOR, reason="r1"):
            with acting(session, ACTOR, reason=None):
                session.add(new_section()); session.flush()
    assert _last(session).reason == "frame-r"


def test_frame_source_doc_acting_wins(session):
    with frame(session, reason=None, source_doc="a"), acting(session, ACTOR, source_doc="b"):
        session.add(new_section()); session.flush()
    assert _last(session).source_doc == "b"


def test_nested_frames_merge(session):
    with frame(session, reason="decision:1", source_doc="d"):
        with frame(session, reason=None, source_doc="allocation_run:2"):
            with acting(session, ACTOR, reason="rule:x"):
                session.add(new_section()); session.flush()
        assert session.info["bulat.frame"] == Frame("decision:1", "d")
    j = _last(session)
    assert (j.reason, j.source_doc) == ("decision:1; rule:x", "allocation_run:2")


def test_frame_restored_after_exception(session):
    with pytest.raises(RuntimeError):
        with frame(session, reason="frame-r", source_doc="doc"):
            raise RuntimeError("boom")
    assert "bulat.frame" not in session.info
    with acting(session, ACTOR):
        session.add(new_section()); session.flush()
    j = _last(session)
    assert j.reason is None and j.source_doc is None


def test_without_frame_unchanged(session):
    with acting(session, ACTOR, reason="x", source_doc=None):
        session.add(new_section()); session.flush()
    j = _last(session)
    assert (j.reason, j.source_doc) == ("x", None)


def test_parse_actor_roundtrip():
    assert parse_actor("agent:bulat") == Actor("agent", "bulat")
    assert parse_actor(Actor("human", "test").label()) == Actor("human", "test")


@pytest.mark.parametrize("label", ["human", "robot:x", "agent:", ":x"])
def test_parse_actor_rejects_bad_label(label):
    with pytest.raises(ValueError):
        parse_actor(label)
