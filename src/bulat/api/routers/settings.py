from datetime import datetime, time
from typing import Any
from uuid import UUID
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from bulat.api.serialize import (
    entity, json_value, load_factor_payload, material_rules_payload, metal_markup_payload, quote_operation_payload, section_payload,
    shop_payload, tablet_payload,
)
from bulat.api.deps import Principal, current_principal, get_session, human_action, now, reader
from bulat.autonomy.registry import ANY_HUMAN, FLOOR, OFFICE, OWNER
from bulat.autonomy.executors import execute
from bulat.api.schemas import (
    CoefficientsInput,
    CounterpartyInput,
    CounterpartyRequisitesInput,
    HolidayInput,
    LegalEntityInput,
    TaxIdInput,
    LegalRequisitesInput,
    LoadFactorInput,
    MetalMarkupInput,
    OperationRateInput,
    PayRateInput,
    PieceRateInput,
    PinInput,
    QuoteOperationInput,
    SectionInput,
    ShopInput,
    StartedOnInput,
    TabletInput,
    TonnageTariffInput,
    WorkerInput,
)
from bulat.services import materials as materials_service, quote_refs, settings as service, worker_auth
from bulat.services.inquiry_metal import set_metal_markup
from bulat.services.readiness import offer_readiness
from bulat.services.setup import setup_steps
from bulat.services.users import scope_of
from bulat.journal import Actor
from bulat.db.models import CostCoefficients, Counterparty, Holiday, LegalEntity, PayRate, PieceRate, Section, Worker
from bulat.errors import NotFound

router = APIRouter()
S = Depends(get_session, scope="function")
HUMAN_READ = Depends(reader(False, roles=OFFICE))
OFFICE_AGENT_READ = Depends(reader(True, roles=OFFICE))
OWNER_READ = Depends(reader(False, roles=OWNER))


def _require(session: Session, model, key: UUID) -> None:
    if session.get(model, key) is None:
        raise NotFound()


@router.put("/shop")
def put_shop(body: ShopInput, actor: Actor = Depends(human_action("shop.update")), session: Session = S):
    breaks = [(time.fromisoformat(a), time.fromisoformat(b)) for a, b in body.unpaid_breaks]
    fields = {}
    if "shift_start" in body.model_fields_set:
        fields["shift_start"] = time.fromisoformat(body.shift_start) if body.shift_start is not None else None
    shop = service.upsert_shop(session, actor, name=body.name, timezone=body.timezone, unpaid_breaks=breaks, **fields)
    return entity(shop)


@router.get("/shop", dependencies=[HUMAN_READ])
def get_shop(session: Session = S):
    return shop_payload(service.get_shop(session))


@router.put("/shop/started-on")
def put_started_on(body: StartedOnInput, actor: Actor = Depends(human_action("shop.started_on")), session: Session = S):
    return entity(service.set_started_on(session, actor, body.started_on))


@router.post("/holidays", status_code=201)
def post_holiday(body: HolidayInput, actor: Actor = Depends(human_action("holiday.add")), session: Session = S):
    return entity(service.add_holiday(session, actor, day=body.day, name=body.name))


@router.get("/holidays", dependencies=[HUMAN_READ])
def get_holidays(session: Session = S):
    return [entity(v) for v in session.scalars(select(Holiday).order_by(Holiday.day)).all()]


@router.post("/coefficients", status_code=201)
def post_coefficients(body: CoefficientsInput, actor: Actor = Depends(human_action("coefficients.add")), session: Session = S):
    return entity(service.add_coefficients(session, actor, **body.model_dump()))


@router.get("/coefficients", dependencies=[HUMAN_READ])
def get_coefficients(session: Session = S):
    return [entity(v) for v in session.scalars(select(CostCoefficients).order_by(CostCoefficients.valid_from)).all()]


@router.post("/legal-entities", status_code=201)
def post_legal(body: LegalEntityInput, actor: Actor = Depends(human_action("legal_entity.create")), session: Session = S):
    return entity(service.create_legal_entity(session, actor, **body.model_dump()))


@router.get("/legal-entities", dependencies=[HUMAN_READ])
def get_legal_entities(session: Session = S):
    return [entity(v) for v in session.scalars(select(LegalEntity).order_by(LegalEntity.name, LegalEntity.id)).all()]


@router.put("/legal-entities/{entity_id}/requisites")
def put_legal_requisites(
    entity_id: UUID,
    body: LegalRequisitesInput,
    actor: Actor = Depends(human_action("legal_entity.requisites")),
    session: Session = S,
):
    return entity(service.set_legal_requisites(session, actor, entity_id, body.model_dump(exclude_none=True)))


@router.put("/legal-entities/{entity_id}/tax-id")
def put_legal_tax_id(
    entity_id: UUID,
    body: TaxIdInput,
    actor: Actor = Depends(human_action("legal_entity.tax_id")),
    session: Session = S,
):
    return entity(service.set_legal_entity_tax_id(session, actor, entity_id, **body.model_dump()))


@router.post("/counterparties", status_code=201)
def post_counterparty(body: CounterpartyInput, actor: Actor = Depends(human_action("counterparty.create")), session: Session = S):
    return entity(service.create_counterparty(session, actor, **body.model_dump()))


@router.get("/counterparties", dependencies=[HUMAN_READ])
def get_counterparties(session: Session = S):
    return [entity(v) for v in session.scalars(select(Counterparty).order_by(Counterparty.name, Counterparty.id)).all()]


@router.put("/counterparties/{counterparty_id}/requisites")
def put_counterparty_requisites(
    counterparty_id: UUID,
    body: CounterpartyRequisitesInput,
    actor: Actor = Depends(human_action("counterparty.requisites")),
    session: Session = S,
):
    return entity(
        service.set_counterparty_requisites(session, actor, counterparty_id, body.model_dump(exclude_none=True))
    )


@router.put("/counterparties/{counterparty_id}/tax-id")
def put_counterparty_tax_id(
    counterparty_id: UUID,
    body: TaxIdInput,
    actor: Actor = Depends(human_action("counterparty.tax_id")),
    session: Session = S,
):
    return entity(service.set_counterparty_tax_id(session, actor, counterparty_id, **body.model_dump()))


@router.post("/sections", status_code=201)
def post_section(body: SectionInput, actor: Actor = Depends(human_action("section.create")), session: Session = S):
    return section_payload(service.create_section(session, actor, workdays=set(body.workdays), **body.model_dump(exclude={"workdays"})))


@router.put("/sections/{section_id}")
def put_section(
    section_id: UUID, body: SectionInput, actor: Actor = Depends(human_action("section.update")), session: Session = S,
):
    return section_payload(
        service.update_section(session, actor, section_id, workdays=set(body.workdays), **body.model_dump(exclude={"workdays"}))
    )


@router.get("/sections", dependencies=[HUMAN_READ])
def get_sections(session: Session = S):
    return [section_payload(v) for v in session.scalars(select(Section).order_by(Section.position, Section.id)).all()]


@router.post("/sections/{section_id}/piece-rates", status_code=201)
def post_piece(section_id: UUID, body: PieceRateInput, actor: Actor = Depends(human_action("piece_rate.add")), session: Session = S):
    return execute(session, actor, "piece_rate.add", {**body.model_dump(), "section_id": section_id})


@router.get("/sections/{section_id}/piece-rates", dependencies=[HUMAN_READ])
def get_piece_rates(section_id: UUID, session: Session = S):
    _require(session, Section, section_id)
    rows = session.scalars(select(PieceRate).where(PieceRate.section_id == section_id).order_by(PieceRate.valid_from.desc())).all()
    return [{key: row[key] for key in ("id", "valid_from", "unit", "rate")} for row in map(entity, rows)]


@router.post("/workers", status_code=201)
def post_worker(body: WorkerInput, actor: Actor = Depends(human_action("worker.create")), session: Session = S):
    worker = service.create_worker(session, actor, **body.model_dump())
    result = entity(worker)
    result["has_badge"] = False
    result["has_pin"] = False
    return result


@router.get("/workers", dependencies=[Depends(reader(False, roles=ANY_HUMAN))])
def get_workers(session: Session = S):
    workers = list(session.scalars(select(Worker).order_by(Worker.personnel_no)).all())
    flags = worker_auth.credential_flags(session, [w.id for w in workers])
    result = []
    for w in workers:
        item = entity(w)
        has_badge, has_pin = flags.get(w.id, (False, False))
        item["has_badge"] = has_badge
        item["has_pin"] = has_pin
        result.append(item)
    return result


@router.post("/workers/{worker_id}/badge", status_code=201)
def post_badge(
    worker_id: UUID,
    actor: Actor = Depends(human_action("worker.badge.issue")),
    principal: Principal = current_principal,
    session: Session = S,
    at: datetime = Depends(now),
):
    secret, credential = worker_auth.issue_badge(
        session, actor, scope=scope_of(principal.user), worker_id=worker_id, now=at
    )
    return {
        "worker_id": json_value(credential.worker_id),
        "badge": secret,
        "issued_at": json_value(credential.badge_issued_at),
    }


@router.put("/workers/{worker_id}/pin")
def put_pin(
    worker_id: UUID,
    body: PinInput,
    actor: Actor = Depends(human_action("worker.pin.set")),
    principal: Principal = current_principal,
    session: Session = S,
    at: datetime = Depends(now),
):
    credential = worker_auth.set_pin(
        session, actor, scope=scope_of(principal.user), worker_id=worker_id, pin=body.pin, now=at
    )
    return {
        "worker_id": json_value(credential.worker_id),
        "pin_set_at": json_value(credential.pin_set_at),
    }


@router.post("/tablets", status_code=201)
def post_tablet(
    body: TabletInput,
    actor: Actor = Depends(human_action("tablet.enroll")),
    principal: Principal = current_principal,
    session: Session = S,
    at: datetime = Depends(now),
):
    raw, token = worker_auth.enroll_tablet(
        session, actor, scope=scope_of(principal.user), section_id=body.section_id, label=body.label, now=at
    )
    return {
        "token": raw,
        "tablet": tablet_payload(token),
    }


@router.post("/tablets/{tablet_id}/revoke")
def post_revoke_tablet(
    tablet_id: UUID,
    actor: Actor = Depends(human_action("tablet.revoke")),
    principal: Principal = current_principal,
    session: Session = S,
    at: datetime = Depends(now),
):
    token = worker_auth.revoke_tablet(
        session, actor, scope=scope_of(principal.user), tablet_id=tablet_id, now=at
    )
    return tablet_payload(token)


@router.get("/tablets", dependencies=[Depends(reader(False, roles=FLOOR))])
def get_tablets(
    principal: Principal = current_principal,
    session: Session = S,
):
    tokens = worker_auth.list_tablets(session, scope=scope_of(principal.user))
    return [tablet_payload(t) for t in tokens]



@router.post("/workers/{worker_id}/pay-rates", status_code=201)
def post_pay(worker_id: UUID, body: PayRateInput, actor: Actor = Depends(human_action("pay_rate.add")), session: Session = S):
    return execute(session, actor, "pay_rate.add", {**body.model_dump(), "worker_id": worker_id})


@router.get("/workers/{worker_id}/pay-rates", dependencies=[HUMAN_READ])
def get_pay_rates(worker_id: UUID, session: Session = S):
    _require(session, Worker, worker_id)
    rows = session.scalars(select(PayRate).where(PayRate.worker_id == worker_id).order_by(PayRate.valid_from.desc())).all()
    return [{key: row[key] for key in ("id", "valid_from", "scheme", "amount")} for row in map(entity, rows)]


@router.get("/settings/material-rules", dependencies=[HUMAN_READ])
def get_material_rules(session: Session = S):
    return material_rules_payload(materials_service.material_rules(session))


@router.put("/settings/material-rules")
def put_material_rules(
    body: dict[str, Any],
    actor: Actor = Depends(human_action("shop.material_rules")),
    session: Session = S,
):
    rules = materials_service.set_material_rules(session, actor, body)
    return material_rules_payload(rules)


@router.post("/settings/tariffs", status_code=201)
def post_tariff(body: TonnageTariffInput, actor: Actor = Depends(human_action("tariff.add")), session: Session = S):
    return entity(quote_refs.add_tariff(session, actor, **body.model_dump()))


@router.get("/settings/offer-readiness", dependencies=[OFFICE_AGENT_READ])
def get_offer_readiness(session: Session = S):
    return offer_readiness(session)


@router.get("/setup", dependencies=[OWNER_READ])
def get_setup(session: Session = S, at: datetime = Depends(now)):
    return setup_steps(session, at)


@router.get("/settings/tariffs", dependencies=[OFFICE_AGENT_READ])
def get_tariffs(session: Session = S):
    return [entity(tariff) for tariff in quote_refs.list_tariffs(session)]


@router.post("/settings/operations", status_code=201)
def post_quote_operation(
    body: QuoteOperationInput, actor: Actor = Depends(human_action("operation.create")), session: Session = S,
):
    return entity(quote_refs.create_operation(session, actor, **body.model_dump()))


@router.get("/settings/operations", dependencies=[OFFICE_AGENT_READ])
def get_quote_operations(session: Session = S):
    return [quote_operation_payload(**row) for row in quote_refs.list_operations(session)]


@router.post("/settings/operations/{operation_id}/rates", status_code=201)
def post_operation_rate(
    operation_id: UUID, body: OperationRateInput, actor: Actor = Depends(human_action("operation_rate.add")),
    session: Session = S,
):
    return entity(quote_refs.add_operation_rate(session, actor, operation_id=operation_id, **body.model_dump()))


@router.put("/settings/load-factor")
def put_load_factor(
    body: LoadFactorInput, actor: Actor = Depends(human_action("shop.load_factor")), session: Session = S,
):
    return load_factor_payload(quote_refs.set_load_factor_default(session, actor, body.load_factor))


@router.get("/settings/load-factor", dependencies=[OFFICE_AGENT_READ])
def get_load_factor(session: Session = S):
    return load_factor_payload(service.get_shop(session))


@router.put("/settings/metal-markup")
def put_metal_markup(
    body: MetalMarkupInput, actor: Actor = Depends(human_action("shop.metal_markup")), session: Session = S,
):
    return metal_markup_payload(set_metal_markup(session, actor, body.metal_markup, km_waste=body.km_waste))


@router.get("/settings/metal-markup", dependencies=[OFFICE_AGENT_READ])
def get_metal_markup(session: Session = S):
    return metal_markup_payload(service.get_shop(session))
