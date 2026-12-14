"""Ведомость деталей заявки, сохранённый раскрой и потребность в металле."""

import hashlib
import json
from collections.abc import Sequence
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from decimal import Decimal, localcontext
from io import BytesIO
from uuid import UUID

from openpyxl import Workbook
from sqlalchemy import String, cast, func, select
from sqlalchemy.dialects.postgresql import aggregate_order_by
from sqlalchemy.orm import Session

from bulat.api.serialize import fixed, json_value
from bulat.cutting import input_fingerprint, plan_cutting, plan_to_json
from bulat.cutting.model import PartLine, Rules, canonical_decimal
from bulat.db.models import Inquiry, InquiryCuttingPlan, InquiryPart, JournalEntry, ShopSettings
from bulat.domain import InquiryStatus, MetalMode
from bulat.errors import (
    CuttingPlanMissing, CuttingPlanStale, EmptyParts, InquiryClosed, InquiryHasNoParts,
    InquiryNotDraft, InquiryStale, NotFound, PartsImportError,
)
from bulat.imports.estimate_table import RowError
from bulat.imports.parts_table import _find_header, _positive_int, _read_xlsx_rows, parse_parts_table
from bulat.intake.elements import ElementLine, elements_from_json, elements_to_json
from bulat.journal import _FRAME_KEY, Actor, acting
from bulat.money import q2
from bulat.quoting import MetalInput, mark_name_reason
from bulat.quoting.calc import _QUOTE_CONTEXT, ElementsMetalInput, product_precision
from bulat.quoting.model import Position, TonnagePosition, inquiry_error, manual_metal_amount_from_value, positions_from_json
from bulat.services.materials import cutting_budget, material_rules
from bulat.services.quote_refs import km_waste_value, metal_markup_value
from bulat.services.settings import get_shop


def require_inquiry(s: Session, inquiry_id: UUID, *, editable: bool = False, for_update: bool = False) -> Inquiry:
    query = select(Inquiry).where(Inquiry.id == inquiry_id).execution_options(populate_existing=True)
    if for_update:
        query = query.with_for_update()
    inquiry = s.scalar(query)
    if inquiry is None:
        raise NotFound()
    if editable:
        _require_editable(inquiry)
    return inquiry


def _require_editable(inquiry: Inquiry) -> None:
    require_open_inquiry(inquiry)
    if inquiry.status not in (InquiryStatus.DRAFT, InquiryStatus.REVIEW):
        raise InquiryNotDraft()


def require_open_inquiry(inquiry: Inquiry) -> None:
    if inquiry.outcome is not None:
        raise InquiryClosed()


def require_inquiry_revision(inquiry: Inquiry, revision: int) -> None:
    if inquiry.revision != revision:
        raise InquiryStale(inquiry.revision)


def inquiry_snapshot(inquiry: Inquiry) -> dict | None:
    # CHECK базы связывает наличие снимка с подтверждением или исходом.
    snapshot = inquiry.snapshot
    if snapshot is not None and (metal := snapshot.get("metal")) is not None and "manual_amount" not in metal:
        return {**snapshot, "metal": {**metal, "manual_amount": None}}
    return snapshot


def parse_inquiry_parts(data: bytes, filename: str) -> list[PartLine]:
    parts = parse_parts_table(data, filename)
    invalid = {}
    for part in parts:
        reasons = [reason for mark, _ in part.marks if (reason := mark_name_reason(mark))]
        if reasons:
            invalid[part.position] = reasons
    if invalid:
        # Номер позиции не равен номеру строки, если в книге есть шапка, пропуски или позиции вне порядка.
        rows = _read_xlsx_rows(data, filename)
        header, columns = _find_header(rows)
        position_column = columns["position"]
        errors = []
        for number, row in enumerate(rows[header + 1:], start=header + 2):
            try:
                position = _positive_int(row[position_column])
            except (IndexError, ValueError):
                continue
            errors.extend(RowError(number, reason) for reason in invalid.get(position, ()))
        raise PartsImportError(errors)
    return parts


def _part_rows(s: Session, inquiry_id: UUID) -> list[InquiryPart]:
    return list(s.scalars(
        select(InquiryPart).where(InquiryPart.inquiry_id == inquiry_id).order_by(InquiryPart.position)
    ))


def _part_lines(rows: list[InquiryPart]) -> list[PartLine]:
    return [
        PartLine(row.position, row.profile, row.standard, row.steel, row.length_mm, row.quantity,
                 row.weight_kg, tuple((mark, count) for mark, count in row.marks))
        for row in rows
    ]


def _parts(s: Session, inquiry_id: UUID) -> list[PartLine]:
    return _part_lines(_part_rows(s, inquiry_id))


def _read_metal_rows(s: Session, inquiry_id: UUID) -> tuple[Inquiry, list[PartLine], InquiryCuttingPlan | None]:
    # Один снимок READ COMMITTED для заявки, ведомости и плана. Агрегат передаёт план один раз.
    part = func.jsonb_build_array(
        InquiryPart.position, InquiryPart.profile, InquiryPart.standard, InquiryPart.steel,
        InquiryPart.length_mm, InquiryPart.quantity, cast(InquiryPart.weight_kg, String), InquiryPart.marks,
    )
    parts_json = (
        select(func.jsonb_agg(aggregate_order_by(part, InquiryPart.position)))
        .where(InquiryPart.inquiry_id == Inquiry.id)
        .correlate(Inquiry)
        .scalar_subquery()
    )
    row = s.execute(
        select(Inquiry, parts_json, InquiryCuttingPlan)
        .outerjoin(InquiryCuttingPlan, InquiryCuttingPlan.inquiry_id == Inquiry.id)
        .where(Inquiry.id == inquiry_id)
        .execution_options(populate_existing=True)
    ).one_or_none()
    if row is None:
        raise NotFound()
    inquiry, parts_data, plan = row
    parts = [
        PartLine(position, profile, standard, steel, length, quantity, Decimal(weight),
                 tuple((mark, count) for mark, count in marks))
        for position, profile, standard, steel, length, quantity, weight, marks in parts_data or ()
    ]
    return inquiry, parts, plan


def editable_inquiry_parts(s: Session, inquiry_id: UUID, *, for_update: bool) -> tuple[Inquiry, list[PartLine]]:
    if for_update:
        inquiry = require_inquiry(s, inquiry_id, editable=True, for_update=True)
        return inquiry, _parts(s, inquiry_id)
    inquiry, parts, _ = _read_metal_rows(s, inquiry_id)
    _require_editable(inquiry)
    return inquiry, parts


def _parts_fingerprint(parts: list[PartLine]) -> str:
    payload = [
        {
            "position": part.position,
            "profile": part.profile,
            "standard": part.standard,
            "steel": part.steel,
            "length_mm": part.length_mm,
            "quantity": part.quantity,
            "weight_kg": canonical_decimal(part.weight_kg),
            "marks": sorted(part.marks),
        }
        for part in sorted(parts, key=lambda part: part.position)
    ]
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def inquiry_parts(s: Session, inquiry_id: UUID) -> list[PartLine]:
    _, parts, _ = _read_metal_rows(s, inquiry_id)
    return parts


@dataclass(frozen=True)
class ElementPrice:
    mark: str
    profile: str
    steel: str
    total_kg: Decimal
    price_per_tonne: Decimal | None
    price_source: str
    amount: Decimal | None


def price_elements(
    elements: Sequence[ElementLine], rules: Rules, km_waste: Decimal,
) -> tuple[list[ElementPrice], Decimal | None]:
    prices = []
    purchase: Decimal | None = Decimal("0.00")
    with localcontext(_QUOTE_CONTEXT) as context:
        waste_factor = 1 + km_waste
        # Две цифры на копейки и запас на суммирование всех марок.
        sum_digits = 2 + len(str(len(elements)))
        for element in elements:
            rule = rules.rule_for(element.profile, element.steel)
            rate = rule.price_per_tonne
            amount = None
            if rate is not None:
                context.prec = max(context.prec, product_precision(element.total_kg, waste_factor, rate) + sum_digits)
                amount = q2(element.total_kg / 1000 * waste_factor * rate)
            source = "default" if rule is rules.default else "rule"
            prices.append(ElementPrice(element.mark, element.profile, element.steel, element.total_kg, rate, source, amount))
            if amount is None:
                purchase = None
            elif purchase is not None:
                purchase += amount
    return prices, purchase


def elements_fingerprint(prices: Sequence[ElementPrice], km_waste: Decimal) -> str:
    rows = [
        {
            "mark": row.mark, "profile": row.profile, "steel": row.steel,
            "total_kg": canonical_decimal(row.total_kg),
            "price_per_tonne": None if row.price_per_tonne is None else canonical_decimal(row.price_per_tonne),
            "price_source": row.price_source,
        }
        for row in sorted(prices, key=lambda row: row.mark)
    ]
    payload = {"elements": rows, "km_waste": canonical_decimal(km_waste)}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _mark_totals(
    parts: list[PartLine], elements: Sequence[ElementLine] = (),
) -> dict[str, tuple[Decimal, int | None]]:
    if elements:
        return {element.mark: (element.total_kg, None) for element in elements}
    totals: dict[str, tuple[Decimal, int | None]] = {}
    empty = (Decimal(0), 0)
    for part in parts:
        for mark, count in part.marks:
            kg, pieces = totals.get(mark, empty)
            totals[mark] = (kg + part.weight_kg * count, (pieces or 0) + count)
    return totals


def mark_masses(parts: list[PartLine], elements: Sequence[ElementLine] = ()) -> list[dict]:
    return [
        {"mark": mark, "mass_t": fixed(weight_kg / 1000, 3), "pieces": pieces}
        for mark, (weight_kg, pieces) in sorted(_mark_totals(parts, elements).items())
    ]


def resolve_part_masses(
    positions: tuple[Position, ...], parts: list[PartLine], elements: Sequence[ElementLine] = (),
    *, allow_small_mass: bool = False,
) -> tuple[tuple[Position, ...], list[dict]]:
    mark_totals = _mark_totals(parts, elements)

    used: set[str] = set()
    resolved = []
    for index, position in enumerate(positions, start=1):
        if isinstance(position, TonnagePosition) and position.mass_source == "parts":
            for mark in position.marks:
                if mark not in mark_totals:
                    raise inquiry_error("marks", "unknown_mark", position=index)
                if mark in used:
                    raise inquiry_error("marks", "mark_reused", position=index)
                used.add(mark)
            tonnes = sum(mark_totals[mark][0] for mark in position.marks) / 1000
            mass_t = Decimal(fixed(tonnes, 3))
            if not allow_small_mass and tonnes > 0 and mass_t == 0:
                raise inquiry_error("marks", "mass_too_small", position=index)
            position = replace(position, mass_t=mass_t)
        resolved.append(position)
    unassigned = [
        {"mark": mark, "mass_t": fixed(mark_totals[mark][0] / 1000, 3)}
        for mark in sorted(mark_totals.keys() - used)
    ]
    return tuple(resolved), unassigned


def position_facts(
    positions: tuple[Position, ...], parts: list[PartLine], elements: Sequence[ElementLine] = (),
) -> list[dict]:
    mark_totals = _mark_totals(parts, elements)
    result = []
    for index, position in enumerate(positions, start=1):
        facts = dict(
            index=index, mass_t=None, marks=None, pieces=None, pieces_per_t=None,
            mark_mass_min_t=None, mark_mass_max_t=None,
        )
        if isinstance(position, TonnagePosition):
            facts["mass_t"] = fixed(position.mass_t, 3)
            if position.mass_source == "parts":
                totals = [mark_totals[mark] for mark in position.marks]
                mark_kg = [kg for kg, _ in totals]
                tonnes = sum(mark_kg) / 1000
                pieces = None if elements else sum(count for _, count in totals if count is not None)
                facts.update(
                    mass_t=fixed(tonnes, 3),
                    marks=len(totals),
                    pieces=pieces,
                    pieces_per_t=fixed(pieces / tonnes, 1) if pieces is not None and tonnes else None,
                    mark_mass_min_t=fixed(min(mark_kg) / 1000, 3),
                    mark_mass_max_t=fixed(max(mark_kg) / 1000, 3),
                )
        result.append(facts)
    return result


def replace_inquiry_parts(s: Session, actor: Actor, inquiry_id: UUID, parts: list[PartLine]) -> int:
    inquiry = require_inquiry(s, inquiry_id, editable=True, for_update=True)
    if not parts:
        raise EmptyParts()
    resolve_part_masses(positions_from_json(inquiry.positions), parts)
    old_rows = _part_rows(s, inquiry_id)
    before = _parts_fingerprint(_part_lines(old_rows))
    with s.begin_nested(), acting(s, actor, action="inquiry.parts.replace"):
        for old in old_rows:
            s.delete(old)
        s.flush()
        s.add_all([
            InquiryPart(
                inquiry_id=inquiry_id, position=part.position, profile=part.profile, standard=part.standard,
                steel=part.steel, length_mm=part.length_mm, quantity=part.quantity, weight_kg=part.weight_kg,
                marks=json_value(part.marks),
            )
            for part in parts
        ])
        s.flush()
        if inquiry.elements or inquiry.metal_manual_amount is not None or before != _parts_fingerprint(_parts(s, inquiry_id)):
            inquiry.elements = []
            inquiry.metal_manual_amount = None
            inquiry.last_edited_by = actor.label()
            inquiry.revision += 1
            s.flush()
    return len(parts)


def replace_inquiry_elements(s: Session, actor: Actor, inquiry_id: UUID, elements: list[ElementLine]) -> int:
    inquiry = require_inquiry(s, inquiry_id, editable=True, for_update=True)
    if not elements:
        raise EmptyParts()
    resolve_part_masses(positions_from_json(inquiry.positions), [], elements)

    with s.begin_nested(), acting(s, actor, action="inquiry.intake.accept"):
        for part in _part_rows(s, inquiry_id):
            s.delete(part)
        plan = s.get(InquiryCuttingPlan, inquiry_id)
        if plan is not None:
            s.delete(plan)
        inquiry.elements = elements_to_json(elements)
        inquiry.revision += 1
        inquiry.last_edited_by = actor.label()
        s.flush()
    return len(elements)


def journal_unchanged_inquiry(s: Session, inquiry: Inquiry) -> None:
    # Для повтора без изменений ORM не создаёт запись автоматически.
    if s.is_modified(inquiry, include_collections=False):
        return
    frame = s.info.get(_FRAME_KEY)
    s.add(JournalEntry(
        actor=s.info["bulat.actor"].label(), action=s.info["bulat.action"],
        entity=Inquiry.__tablename__, entity_id=str(inquiry.id), before={}, after={},
        reason=frame.reason if frame else None, source_doc=frame.source_doc if frame else None,
    ))


def has_tonnage(positions: list[dict]) -> bool:
    """Есть ли в сохранённых позициях заявки хотя бы одна по тоннажу."""
    return any(position.get("method") == "tonnage" for position in positions)


def check_inquiry_metal(
    s: Session, inquiry_id: UUID, *, mode: MetalMode, variant: str, revision: int, manual_amount: Decimal | None,
) -> tuple[Inquiry, Decimal | None]:
    inquiry = require_inquiry(s, inquiry_id, editable=True, for_update=True)
    require_inquiry_revision(inquiry, revision)
    if variant not in ("no_splice", "splice"):
        raise inquiry_error("variant", "invalid")
    if manual_amount is not None:
        if inquiry.elements:
            raise inquiry_error("manual_amount", "elements_present")
        if mode == MetalMode.CUSTOMER:
            raise inquiry_error("manual_amount", "customer_metal")
        parts_exist = select(InquiryPart.inquiry_id).where(InquiryPart.inquiry_id == inquiry_id).exists()
        if s.scalar(select(parts_exist)):
            raise inquiry_error("manual_amount", "parts_present")
        if not has_tonnage(inquiry.positions):
            raise inquiry_error("manual_amount", "no_tonnage")
        manual_amount = manual_metal_amount_from_value(manual_amount)
    return inquiry, manual_amount


def set_inquiry_metal(
    s: Session, actor: Actor, inquiry_id: UUID, *, mode: MetalMode, variant: str, revision: int,
    manual_amount: Decimal | None,
) -> Inquiry:
    inquiry, manual_amount = check_inquiry_metal(
        s, inquiry_id, mode=mode, variant=variant, revision=revision, manual_amount=manual_amount,
    )
    previous = (inquiry.metal_mode, inquiry.metal_variant, inquiry.metal_manual_amount)
    with acting(s, actor, action="inquiry.metal.set"):
        if previous != (mode, variant, manual_amount):
            inquiry.metal_mode = mode
            inquiry.metal_variant = variant
            inquiry.metal_manual_amount = manual_amount
            inquiry.last_edited_by = actor.label()
            inquiry.revision += 1
        journal_unchanged_inquiry(s, inquiry)
        s.flush()
    return inquiry


def cutting_parts(s: Session, inquiry_id: UUID, *, for_update: bool = False) -> list[PartLine]:
    _, parts = editable_inquiry_parts(s, inquiry_id, for_update=for_update)
    if not parts:
        raise InquiryHasNoParts()
    return parts


def compute_inquiry_cutting(
    s: Session, actor: Actor, inquiry_id: UUID, *, budget_seconds: float | None = None,
) -> InquiryCuttingPlan:
    parts = cutting_parts(s, inquiry_id, for_update=True)
    rules = material_rules(s)
    budget = cutting_budget() if budget_seconds is None else budget_seconds
    data = plan_to_json(plan_cutting(parts, rules, budget_seconds=budget), rules)
    fingerprint = input_fingerprint(parts, rules)
    with acting(s, actor, action="inquiry.metal.compute"):
        plan = s.get(InquiryCuttingPlan, inquiry_id, populate_existing=True)
        if plan is None:
            plan = InquiryCuttingPlan(inquiry_id=inquiry_id)
            s.add(plan)
        plan.computed_at = datetime.now(timezone.utc)
        plan.fingerprint = fingerprint
        plan.data = data
        s.flush()
    return plan


def set_metal_markup(
    s: Session, actor: Actor, value: Decimal | None, *, km_waste: Decimal | None = None,
) -> ShopSettings:
    markup = None if value is None else metal_markup_value(value)
    waste = None if km_waste is None else km_waste_value(km_waste)
    shop = get_shop(s)
    with acting(s, actor, action="shop.metal_markup"):
        if markup is not None:
            shop.metal_markup = markup
        if waste is not None:
            shop.km_waste = waste
        s.flush()
    return shop


def _need_total_t(need: list[dict]) -> str | None:
    if not need:
        return None
    purchased_kg = sum(Decimal(row["purchased_kg"]) for row in need)
    return fixed(purchased_kg / 1000, 3)


@dataclass(frozen=True)
class MetalContext:
    inquiry: Inquiry
    parts: list[PartLine]
    elements: list[ElementLine]
    plan: InquiryCuttingPlan | None
    stale: bool
    markup: Decimal
    flat_allowance: Decimal
    splice_price: Decimal
    km_waste: Decimal
    element_prices: list[ElementPrice]
    elements_purchase: Decimal | None

    def chosen_variant(self) -> dict | None:
        if self.plan is None or self.stale:
            return None
        return next(variant for variant in self.plan.data["variants"] if variant["key"] == self.inquiry.metal_variant)

    def quote_input(self) -> MetalInput:
        variant = self.inquiry.metal_variant
        mode = self.inquiry.metal_mode
        if self.elements:
            return ElementsMetalInput(
                mode, variant, self.markup, self.elements_purchase, 0, Decimal(0),
                "no_metal_price" if self.elements_purchase is None else None, None,
                has_parts=False, has_elements=True,
                elements_fingerprint=elements_fingerprint(self.element_prices, self.km_waste),
                missing_marks=tuple(row.mark for row in self.element_prices if row.price_per_tonne is None),
            )
        if not self.parts:
            return MetalInput(
                mode, variant, self.markup, None, 0, Decimal(0), None, None,
                has_parts=False, manual_amount=self.inquiry.metal_manual_amount,
            )
        selected = self.chosen_variant()
        parts_fingerprint = _parts_fingerprint(self.parts)
        if selected is None:
            return MetalInput(
                mode, variant, self.markup, None, 0, Decimal(0), "metal_not_computed", None, parts_fingerprint,
            )

        splices = selected["splices"]
        purchase = Decimal(selected["cost"]) - q2(splices * self.splice_price) if selected["cost_complete"] else None
        missing = None
        if selected["uncuttable"]:
            missing = "metal_uncuttable"
        elif mode == MetalMode.SHOP and purchase is None:
            missing = "no_metal_price"
        return MetalInput(
            mode, variant, self.markup, purchase, splices, self.splice_price, missing, self.plan.fingerprint,
            parts_fingerprint,
        )

    def need(self) -> list[dict]:
        selected = self.chosen_variant()
        if selected is None:
            return []
        rows = [
            {
                "kind": "rolled", "profile": group["group"], "standard": group["standard"], "steel": group["steel"],
                "bars_by_stock": group["bars_by_stock"], "purchased_kg": group["purchased_kg"],
            }
            for group in selected["groups"]
        ]
        multiplier = Decimal(1) + self.flat_allowance
        allowance = format(self.flat_allowance, "f")
        plate_net = plate_purchased = Decimal(0)
        for group in self.plan.data["summary"]:
            if not group["plate"]:
                continue
            # Разность округлённых накопленных масс сохраняет итог плана до сотых кг.
            plate_net += Decimal(group["net_kg"])
            next_purchased = q2(plate_net * multiplier)
            rows.append({
                "kind": "plate", "profile": group["group"], "standard": group["standard"], "steel": group["steel"],
                "bars_by_stock": {}, "purchased_kg": format(next_purchased - plate_purchased, ".2f"),
                "allowance": allowance,
            })
            plate_purchased = next_purchased
        return rows

    def state(self, unassigned_marks: list[dict]) -> dict:
        plan = self.plan
        need = self.need()
        manual_amount = self.inquiry.metal_manual_amount
        return {
            "mode": self.inquiry.metal_mode.value,
            "variant": self.inquiry.metal_variant,
            "manual_amount": None if manual_amount is None else format(manual_amount, ".2f"),
            "markup": format(self.markup, ".4f"),
            "km_waste": format(self.km_waste, ".4f"),
            "elements": [{key: format(value, "f") if isinstance(value, Decimal) else value
                          for key, value in asdict(row).items()} for row in self.element_prices],
            "elements_purchase": json_value(self.elements_purchase),
            "flat_allowance": format(self.flat_allowance, "f"),
            "parts": len(self.parts),
            "plan": None if plan is None else {
                "stale": self.stale, "computed_at": json_value(plan.computed_at), "variants": plan.data["variants"],
            },
            "need": need,
            "need_total_t": _need_total_t(need),
            "unassigned_marks": unassigned_marks,
        }


def metal_context(s: Session, inquiry_id: UUID) -> MetalContext:
    inquiry, parts, plan = _read_metal_rows(s, inquiry_id)
    shop = get_shop(s)
    s.refresh(shop, attribute_names=["material_rules", "metal_markup", "km_waste"])
    rules = material_rules(s)
    stale = plan is not None and plan.fingerprint != input_fingerprint(parts, rules)
    elements = elements_from_json(inquiry.elements)
    prices, purchase = price_elements(elements, rules, shop.km_waste)
    return MetalContext(
        inquiry, parts, elements, plan, stale, shop.metal_markup,
        rules.flat_allowance, rules.splice_price, shop.km_waste, prices, purchase if elements else None,
    )


def metal_input(s: Session, inquiry: Inquiry) -> MetalInput:
    return metal_context(s, inquiry.id).quote_input()


def inquiry_metal_state(s: Session, inquiry_id: UUID) -> dict:
    context = metal_context(s, inquiry_id)
    snapshot = inquiry_snapshot(context.inquiry)
    if snapshot is not None:
        return snapshot["metal"]
    _, unassigned = resolve_part_masses(
        positions_from_json(context.inquiry.positions), context.parts, context.elements, allow_small_mass=True,
    )
    return context.state(unassigned)


def metal_need_xlsx(s: Session, inquiry_id: UUID) -> bytes:
    metal = inquiry_metal_state(s, inquiry_id)
    plan = metal["plan"]
    if plan is None:
        raise CuttingPlanMissing()
    if plan["stale"]:
        raise CuttingPlanStale()
    variant_label = {"no_splice": "без стыков", "splice": "со стыками"}
    variant = metal["variant"]
    allowance_percent = format((Decimal(metal["flat_allowance"]) * 100).normalize(), "f")
    with BytesIO() as output:
        book = Workbook()
        sheet = book.active
        sheet.title = "Потребность в металле"
        sheet.append(["Ведомость потребности в металле с учётом раскроя"])
        sheet.append([f"Вариант: {variant_label[variant]}"])
        sheet.append([f"Надбавка на лист: {allowance_percent} %"])
        uncuttable = next(item["uncuttable"] for item in plan["variants"] if item["key"] == variant)
        if uncuttable:
            positions = ", ".join(str(position) for position in uncuttable)
            sheet.append([f"Потребность неполная. Не раскраиваются позиции: {positions}"])
        sheet.append(["Вид", "Профиль", "Стандарт", "Марка стали", "Хлысты по длинам, мм × шт.", "Масса к закупке, кг"])
        need = metal["need"]
        for row in need:
            bars = ", ".join(
                f"{stock} × {count}" for stock, count in sorted(row["bars_by_stock"].items(), key=lambda pair: int(pair[0]))
            )
            kg = Decimal(row["purchased_kg"])
            sheet.append(["Прокат" if row["kind"] == "rolled" else "Лист",
                          row["profile"], row["standard"], row["steel"], bars, kg])
            for cell in sheet[sheet.max_row][1:4]:
                if cell.value is not None:
                    cell.data_type = "s"
        total = metal["need_total_t"] if "need_total_t" in metal else _need_total_t(need)
        sheet.append(["Итого, т", None, None, None, None, None if total is None else Decimal(total)])
        sheet.cell(sheet.max_row, 6).number_format = "0.000"
        book.save(output)
        book.close()
        return output.getvalue()
