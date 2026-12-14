"""Синтетические справочники и два предрасчёта для демо-цеха."""

from datetime import date, timedelta
from decimal import Decimal
from importlib.resources import files
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from bulat.api.schemas import InquiryUpdate, IntakeSetMark
from bulat.country import get_package
from bulat.cutting.model import rules_to_json
from bulat.db.models import Inquiry, Operation, OperationRate, ShopSettings, TonnageTariff
from bulat.demo.kmd_package import FILES, OBJECT, build_package, demo_rules
from bulat.demo.materials import _require_demo_shop
from bulat.domain import MetalMode
from bulat.errors import DemoRefused, DuplicateReference
from bulat.journal import Actor
from bulat.money import q2
from bulat.quoting.model import OperationMode
from bulat.services import inquiries, inquiry_intake, inquiry_metal, inquiry_review, materials, offers, quote_refs, settings

_ACTOR = Actor("system", "demo-inquiries")
_REVIEWER = Actor("system", "demo-inquiries-reviewer")
_KMD = "ДЕМО-ЗАЯВКА-КМД"
_BATCH = "ДЕМО-ЗАЯВКА-ПАРТИЯ"
_PROJECT_MARK_COUNTS = {"Ф1": 2, "Ф2": 3}
_DEMO_LEGAL_REQUISITES = {
    "address": "000000, г. Демо, ул. Заводская, д. 1",
    "bank_name": "ПАО «Демо-Банк»",
    "bank_account": "00702810000000000001",
    "bik": "004525001",
    "signer_name": "Демо-Директор А.А.",
    "signer_title": "Генеральный директор",
}
_DEMO_COUNTERPARTY_REQUISITES = {
    "address": "000000, г. Демо, пр. Складской, д. 5",
}
_TARIFFS = (
    ("Рамы склада Демо", "Прямые узлы", "Составные узлы", Decimal("27340"), Decimal("32980"), ("К1", "ФС1", "Б1")),
    ("Элементы связей Демо", "Один профиль", "Сборные", Decimal("21670"), Decimal("25810"), ("П1", "П2", "РС1", "СВ1")),
)
_OPERATIONS = (
    ("Сверление ушек Демо", OperationMode.PER_PIECE, Decimal("1850"), Decimal("2.40")),
    ("Галтовка ушек Демо", OperationMode.PER_LOAD, Decimal("1370"), Decimal("13.60")),
)


def _matching_tariff(
    s: Session, effective: date, product: str, class_name: str, price: Decimal,
) -> TonnageTariff | None:
    tariff = s.scalar(select(TonnageTariff).where(
        TonnageTariff.product_type == product, TonnageTariff.class_name == class_name,
        TonnageTariff.valid_from == effective,
    ))
    if tariff is not None and tariff.price_per_t != price:
        raise DemoRefused({"message": (
            f"Тариф для «{product}» / «{class_name}» на {effective} отличается по цене за тонну."
        )})
    return tariff


def _matching_operation(s: Session, name: str, mode: OperationMode) -> Operation | None:
    operation = s.scalar(select(Operation).where(Operation.name == name))
    if operation is not None and operation.mode != mode:
        raise DemoRefused({"message": f"Операция «{name}» отличается по режиму учёта."})
    return operation


def _matching_rate(
    s: Session, effective: date, operation: Operation, hour_price: Decimal, minutes: Decimal,
) -> OperationRate | None:
    rate = s.scalar(select(OperationRate).where(
        OperationRate.operation_id == operation.id, OperationRate.valid_from == effective,
    ))
    if rate is not None and (rate.hour_price != hour_price or rate.default_minutes != minutes):
        raise DemoRefused({"message": (
            f"Ставка операции «{operation.name}» на {effective} отличается по цене часа или времени по умолчанию."
        )})
    return rate


def _seed_quote_references(s: Session, effective: date) -> list[UUID]:
    # Проверяем все существующие записи до первой вставки.
    missing_tariffs = []
    for product, first_class, second_class, first_rate, second_rate, _ in _TARIFFS:
        for class_name, price in ((first_class, first_rate), (second_class, second_rate)):
            if _matching_tariff(s, effective, product, class_name, price) is None:
                missing_tariffs.append((product, class_name, price))

    operations = []
    for name, mode, hour_price, minutes in _OPERATIONS:
        operation = _matching_operation(s, name, mode)
        rate = _matching_rate(s, effective, operation, hour_price, minutes) if operation is not None else None
        operations.append((operation, rate))

    # При параллельной вставке проверяем запись, занявшую тот же ключ.
    for product, class_name, price in missing_tariffs:
        try:
            quote_refs.add_tariff(
                s, _ACTOR, product_type=product, class_name=class_name, description=None,
                valid_from=effective, price_per_t=price,
            )
        except DuplicateReference:
            if _matching_tariff(s, effective, product, class_name, price) is None:
                raise

    operation_ids = []
    for (name, mode, hour_price, minutes), (operation, rate) in zip(_OPERATIONS, operations, strict=True):
        if operation is None:
            try:
                operation = quote_refs.create_operation(s, _ACTOR, name=name, mode=mode)
            except DuplicateReference:
                operation = _matching_operation(s, name, mode)
                if operation is None:
                    raise
                rate = _matching_rate(s, effective, operation, hour_price, minutes)
        if rate is None:
            try:
                quote_refs.add_operation_rate(
                    s, _ACTOR, operation_id=operation.id, valid_from=effective, hour_price=hour_price,
                    default_minutes=minutes,
                )
            except DuplicateReference:
                if _matching_rate(s, effective, operation, hour_price, minutes) is None:
                    raise
        operation_ids.append(operation.id)
    return operation_ids


def _tonnage_positions() -> list[dict]:
    return [
        {
            "method": "tonnage", "title": product, "product_type": product, "class_name": first_class,
            "alt_class_name": second_class, "mass_source": "parts", "marks": list(marks),
        }
        for product, first_class, second_class, _, _, marks in _TARIFFS
    ]


def _batch_position(drill_id: UUID, deburr_id: UUID) -> dict:
    lines = [
        {"operation_id": str(drill_id), "program_minutes": "2.70", "program_origin": "program",
         "setup_minutes": "16.50", "setup_origin": "expert"},
        {"operation_id": str(deburr_id), "program_minutes": "14.20", "program_origin": "expert", "loads": 3},
    ]
    return {
        "method": "operations", "title": "Крепёжные ушки Демо", "quantity": 36, "lines": lines,
        "fixture_amount": "1740.00", "compare_quantities": [18, 72],
        "material_mode": "shop", "material_amount": "2835.00",
    }


def _seed_project(s: Session, inquiry_id: UUID) -> None:
    project_file = files("bulat.demo").joinpath("data", "demo-project.pdf")
    with project_file.open("rb") as stream:
        inquiry_intake.upload_project(
            s, _ACTOR, inquiry_id, stream, project_file.name,
            max_bytes=inquiry_intake.MAX_PROJECT_BYTES, replace=False,
        )
    project = inquiry_intake.intake_state(s, inquiry_id)
    inquiry_intake.edit_intake(s, _ACTOR, inquiry_id, project["revision"], [
        IntakeSetMark(op="set_mark", table=table["id"], mark=table["mark"], mark_count=_PROJECT_MARK_COUNTS[table["mark"]])
        for table in project["tables"] if table["mark"] in _PROJECT_MARK_COUNTS
    ])


def seed_inquiries(s: Session, *, budget_seconds: float | None = None) -> dict:
    """Засевает комплект в одной точке сохранения, если в демо-базе ещё нет заявок."""
    with s.begin_nested():
        # Блокировка настроек сериализует два одновременных запуска засева заявок.
        s.get(ShopSettings, 1, with_for_update=True, populate_existing=True)
        shop, entity, counterparty = _require_demo_shop(s)
        existing = s.scalar(select(func.count()).select_from(Inquiry))
        if existing:
            return {"inquiries": existing, "already_seeded": True}

        effective = shop.started_on or date(2026, 11, 1)
        if not entity.requisites:
            settings.set_legal_requisites(s, _ACTOR, entity.id, _DEMO_LEGAL_REQUISITES)
        if not counterparty.requisites:
            settings.set_counterparty_requisites(s, _ACTOR, counterparty.id, _DEMO_COUNTERPARTY_REQUISITES)
        drill_id, deburr_id = _seed_quote_references(s, effective)
        materials.set_material_rules(s, _ACTOR, rules_to_json(demo_rules()))
        inquiry_metal.set_metal_markup(s, _ACTOR, Decimal("0.0675"))
        header = {
            "inquiry_date": effective, "client_name": counterparty.name,
            "counterparty_id": counterparty.id, "legal_entity_id": entity.id,
        }
        structure = {**header, "number": _KMD, "title": OBJECT}
        kmd = inquiries.create_inquiry(s, _ACTOR, **structure)
        # В ведомости КМД есть детали длиннее хлыста. Вариант со стыками даёт полный предрасчёт.
        inquiry_metal.set_inquiry_metal(
            s, _ACTOR, kmd.id, mode=MetalMode.CUSTOMER, variant="splice", revision=kmd.revision,
            manual_amount=None,
        )
        parts_name = FILES["parts"]
        parts = inquiry_metal.parse_inquiry_parts(build_package()[parts_name], parts_name)
        inquiry_metal.replace_inquiry_parts(s, _ACTOR, kmd.id, parts)
        inquiries.update_inquiry(s, _ACTOR, kmd.id, InquiryUpdate(
            **structure, revision=kmd.revision,
            load_factor=Decimal("1.03"), urgency_factor=Decimal(1), positions=_tonnage_positions(),
            other_lines=[{"kind": "purchased", "amount": "4186.50"}, {"kind": "logistics", "amount": "6925.00"}],
        ))
        inquiry_metal.compute_inquiry_cutting(s, _ACTOR, kmd.id, budget_seconds=budget_seconds)
        inquiry_review.submit_inquiry(s, _ACTOR, kmd.id)
        snapshot = inquiries.inquiry_state(s, kmd.id)
        inquiry_review.confirm_inquiry(s, _REVIEWER, kmd.id, fingerprint=snapshot["fingerprint"])
        vat_rate = Decimal("0.20") if get_package(shop.country).is_vat_payer(entity.vat_mode) else Decimal("0")
        offer = offers.create_offer(s, _ACTOR, kmd.id, vat_rate=vat_rate)
        quote = snapshot["quote"]
        price_net = q2((Decimal(quote["total_min"]) + Decimal(quote["total_max"])) / Decimal(2))
        offers.update_offer(
            s,
            _ACTOR,
            offer.id,
            offers.OfferUpdate(
                revision=offer.revision,
                price_net=price_net,
                valid_until=effective + timedelta(days=45),
                lead_time="20 рабочих дней",
                payment_terms=[{"share": "30", "days": 0}, {"share": "70", "days": 14}],
            ),
        )

        parts_batch = {**header, "number": _BATCH, "title": "Партия крепёжных ушек Демо"}
        draft = inquiries.create_inquiry(s, _ACTOR, **parts_batch)
        inquiries.update_inquiry(s, _ACTOR, draft.id, InquiryUpdate(
            **parts_batch, revision=draft.revision, load_factor=Decimal(1), urgency_factor=Decimal(1),
            positions=[_batch_position(drill_id, deburr_id)], other_lines=[],
        ))
        _seed_project(s, draft.id)
    return {"inquiries": 2, "already_seeded": False}
