from dataclasses import replace
from datetime import date
from decimal import Decimal as D
from decimal import localcontext
from uuid import UUID

import pytest

from bulat.errors import InquiryInvalid
from bulat.money import q2
from bulat.quoting import MetalInput, MetalMode, OperationRef, References, price_inquiry, quote_to_json
from bulat.quoting.model import (
    InquiryInput,
    OperationMode,
    Origin,
    factor_from_value,
    other_lines_from_json,
    positions_from_json,
)


LOAD_ID = UUID(int=1)
PIECE_ID = UUID(int=2)
PRODUCT = "Фермы"
CLASS = "Серийные простые"
ALT_CLASS = "Со сложными узлами"


@pytest.fixture
def refs():
    return References(
        {(PRODUCT, CLASS): D("1000.00"), (PRODUCT, ALT_CLASS): D("1200.00")},
        {
            LOAD_ID: OperationRef("Раскрой листа", OperationMode.PER_LOAD, D("600.00"), D("20")),
            PIECE_ID: OperationRef("Фрезеровка", OperationMode.PER_PIECE, D("900.00"), D("3")),
        },
    )


def inquiry(*positions, load="1", urgency="1", other=(), metal=None):
    return InquiryInput(
        date(2026, 11, 23), D(load), D(urgency),
        positions_from_json(list(positions)), other_lines_from_json(list(other)), metal=metal,
    )


def tonnage(**values):
    return {
        "method": "tonnage", "title": "Опора", "product_type": PRODUCT,
        "class_name": CLASS, "mass_t": "12.500", "mass_source": "manual", **values,
    }


def operation(**values):
    return {
        "operation_id": str(PIECE_ID), "program_minutes": "2.5",
        "program_origin": "expert", **values,
    }


def load_operation(**values):
    return operation(**{
        "operation_id": str(LOAD_ID), "program_minutes": "90",
        "program_origin": "program", "loads": 3, **values,
    })


def operations(*lines, **values):
    return {
        "method": "operations", "title": "Фланцы", "quantity": 40,
        "lines": list(lines), **values,
    }


def test_tonnage_single_class(refs):
    position, = price_inquiry(inquiry(tonnage()), refs).positions
    line, = position.lines
    assert position.index == 1
    assert line.label == "tonnage"
    assert line.amount_min == line.amount_max == D("12500.00")
    assert line.origin == Origin.MANUAL


@pytest.mark.parametrize("classes", [(CLASS, ALT_CLASS), (ALT_CLASS, CLASS)])
def test_tonnage_two_classes_fork(refs, classes):
    primary, secondary = classes
    quote = price_inquiry(inquiry(tonnage(class_name=primary, alt_class_name=secondary)), refs)
    assert quote.total_min == D("12500.00")
    assert quote.total_max == D("15000.00")
    assert quote.complete is True


def test_per_load(refs):
    position, = price_inquiry(inquiry(operations(load_operation())), refs).positions
    assert [(line.label, line.amount_min, line.origin) for line in position.lines] == [
        ("program", D("900.00"), Origin.PROGRAM),
        ("loads", D("600.00"), Origin.REFERENCE),
    ]


@pytest.mark.parametrize("override, amount, origin", [
    (None, "1800.00", Origin.REFERENCE), ("1", "600.00", Origin.EXPERT),
    ("0", "0.00", Origin.EXPERT),
])
def test_per_piece(refs, override, amount, origin):
    position, = price_inquiry(inquiry(operations(operation(default_minutes=override))), refs).positions
    assert [(line.label, line.amount_min, line.origin) for line in position.lines] == [
        ("program", D("1500.00"), Origin.EXPERT),
        ("per_piece_default", D(amount), origin),
    ]


def test_one_time_not_multiplied(refs):
    position, = price_inquiry(
        inquiry(operations(operation(setup_minutes=30, setup_origin="program"), fixture_amount=5000)), refs,
    ).positions
    setup, fixture = position.lines[-2:]
    assert (setup.label, setup.amount_min, setup.origin, setup.factored) == (
        "setup", D("450.00"), Origin.PROGRAM, True,
    )
    assert (fixture.label, fixture.amount_min, fixture.origin, fixture.factored) == (
        "fixture", D("5000.00"), Origin.EXPERT, False,
    )


def mixed_inquiry():
    return inquiry(
        tonnage(alt_class_name=ALT_CLASS, mass_t="12.501"),
        operations(operation(program_minutes="0.01", setup_minutes="0.02", setup_origin="program"),
                   load_operation(program_minutes="0.01"), fixture_amount="6.01", quantity=1),
        load="1.0375", urgency="1.2", other=({"kind": "logistics", "amount": "3.17"},),
    )


def test_factors(refs):
    quote = price_inquiry(mixed_inquiry(), refs)
    lines = [line for position in quote.positions for line in position.lines]
    for line in [*lines, *quote.other]:
        factored = line.label not in {"fixture", "other"}
        assert line.factored is factored
        factor = D("1.245") if factored else D("1")
        assert line.amount_min == q2(line.base_min * factor)
        assert line.amount_max == q2(line.base_max * factor)
    program, = (line for line in lines if line.label == "program" and line.origin == Origin.EXPERT)
    assert program.base_min == D("0.15")
    assert program.amount_min == D("0.19")
    assert quote.work_base_min == sum(line.base_min for line in lines)
    assert quote.work_base_max == sum(line.base_max for line in lines)
    assert quote.work_min == sum(line.amount_min for line in lines)
    assert quote.work_max == sum(line.amount_max for line in lines)


def test_provenance_sums_to_total(refs):
    quote = price_inquiry(mixed_inquiry(), refs)
    assert quote.provenance_min == {
        Origin.MANUAL: D("15566.92"), Origin.EXPERT: D("6.20"),
        Origin.PROGRAM: D("0.49"), Origin.REFERENCE: D("803.03"),
    }
    assert sum(quote.provenance_min.values()) == quote.total_min == D("16376.64")
    assert sum(quote.provenance_max.values()) == quote.total_max == D("19489.38")


def test_max_values_do_not_break(refs):
    max_rate = D("9999999999.99")
    refs = replace(refs, operations={
        operation_id: replace(operation_ref, hour_price=max_rate, default_minutes=D("100000"))
        for operation_id, operation_ref in refs.operations.items()
    })
    minutes = {
        "program_minutes": "100000", "default_minutes": "100000",
        "setup_minutes": "100000", "setup_origin": "program",
    }
    position = operations(
        *([operation(**minutes), load_operation(loads=100000, **minutes)] * 100),
        quantity=100000, compare_quantities=[100000], fixture_amount="999999999.99",
    )
    payload = inquiry(
        *([position] * 200), load="100", urgency="100",
        other=({"kind": "logistics", "amount": "999999999.99"},),
    )

    quote = price_inquiry(payload, refs)

    assert quote.complete is True
    assert len(quote.positions) == 200
    assert len(quote.positions[0].lines) == 601
    with localcontext() as context:
        context.prec = 60
        assert sum(quote.provenance_min.values()) == quote.total_min
        assert sum(quote.provenance_max.values()) == quote.total_max
    assert quote_to_json(quote)["total_max"] == str(quote.total_max)


def test_low_precision_context(refs):
    payload = mixed_inquiry()
    expected = price_inquiry(payload, refs)
    expected_json = quote_to_json(expected)
    with localcontext() as context:
        context.prec = 6
        assert price_inquiry(payload, refs) == expected
        assert quote_to_json(expected) == expected_json
        assert context.prec == 6


def test_factors_parsed_at_model_limits_apply_to_work(refs):
    payload = replace(
        inquiry(tonnage(mass_t="1.500")),
        load_factor=factor_from_value("99.999900", "load_factor"),
        urgency_factor=factor_from_value("0.000100", "urgency_factor"),
    )
    quote = price_inquiry(payload, refs)
    assert quote.total_min == quote.total_max == D("15.00")


def test_rounds_base_before_applying_factors(refs):
    refs = replace(refs, operations={PIECE_ID: replace(refs.operations[PIECE_ID], hour_price=D("30.00"))})
    quote = price_inquiry(inquiry(operations(operation(program_minutes="0.01"), quantity=1), load="1.5"), refs)
    program = quote.positions[0].lines[0]
    assert program.base_min == D("0.01")
    assert program.amount_min == D("0.02")


@pytest.mark.parametrize("classes", [("Без тарифа", None), (CLASS, "Без тарифа"), ("Без тарифа", CLASS)])
def test_missing_tariff(refs, classes):
    primary, secondary = classes
    quote = price_inquiry(inquiry(tonnage(class_name=primary, alt_class_name=secondary)), refs)
    line, = quote.positions[0].lines
    assert line.amount_min == line.amount_max == D("0.00")
    assert line.missing == "no_tariff"
    assert quote.complete is False


def test_missing_rate(refs):
    refs = replace(refs, operations={PIECE_ID: replace(refs.operations[PIECE_ID], hour_price=None)})
    quote = price_inquiry(
        inquiry(operations(operation(setup_minutes=30, setup_origin="expert"), fixture_amount=5000)), refs,
    )
    program, default, setup, fixture = quote.positions[0].lines
    for line in (program, default, setup):
        assert line.missing == "no_rate"
        assert line.base_min == line.base_max == line.amount_min == line.amount_max == D("0.00")
    assert fixture.missing is None
    assert quote.total_min == quote.total_max == D("5000.00")
    assert quote.complete is False


@pytest.mark.parametrize("with_load", [False, True])
def test_comparisons(refs, with_load):
    lines = [operation(setup_minutes=30, setup_origin="program")]
    if with_load:
        lines.append(load_operation())
    quote = price_inquiry(inquiry(operations(*lines, fixture_amount=5000, compare_quantities=[10, 100])), refs)
    position, = quote.positions
    small, large = position.comparisons
    assert (small.quantity, large.quantity) == (10, 100)
    assert small.approximate is large.approximate is with_load
    assert large.per_piece < small.per_piece
    # At 100 pieces, the load operation contributes 225 minutes and 8 loads of 20 minutes.
    assert large.batch == (D("17550.00") if with_load else D("13700.00"))
    assert large.per_piece == (D("175.50") if with_load else D("137.00"))
    assert quote.total_min == position.total_min == (D("10250.00") if with_load else D("8750.00"))


@pytest.mark.parametrize("line, field, reason", [
    (operation(loads=1), "loads", "loads_forbidden"),
    (load_operation(loads=None), "loads", "loads_required"),
    (operation(operation_id=str(UUID(int=3))), "operation_id", "unknown_operation"),
])
def test_loads_mode_mismatch(refs, line, field, reason):
    with pytest.raises(InquiryInvalid) as exc:
        price_inquiry(inquiry(tonnage(), operations(operation(), line)), refs)
    assert exc.value.detail == {"position": 2, "line": 2, "field": field, "reason": reason}


def test_empty_inquiry(refs):
    quote = price_inquiry(inquiry(), refs)
    assert (quote.work_base_min, quote.work_base_max, quote.work_min, quote.work_max,
            quote.total_min, quote.total_max) == (D("0.00"),) * 6
    assert quote.positions == quote.work == quote.metal == quote.other == ()
    assert quote.metal_total == D("0.00")
    assert quote.complete is True


def test_quote_to_json(refs):
    quote = price_inquiry(inquiry(operations(operation(), compare_quantities=[100])), refs)
    payload = quote_to_json(quote)
    assert payload["work_base_max"] == payload["total_min"] == "3300.00"
    position, = payload["positions"]
    assert position["total_max"] == "3300.00"
    assert position["lines"][0] == {
        "label": "program", "origin": "expert", "base_min": "1500.00", "base_max": "1500.00",
        "amount_min": "1500.00", "amount_max": "1500.00", "factored": True, "missing": None,
    }
    assert position["comparisons"] == [
        {"quantity": 100, "batch": "8250.00", "per_piece": "82.50", "approximate": False},
    ]
    assert payload["provenance_min"]["expert"] == "1500.00"


@pytest.fixture
def metal_input():
    return MetalInput(MetalMode.SHOP, "splice", D("0.05"), D("100000.00"),
                      4, D("1500.00"), None, "demo-plan")


@pytest.fixture
def elements_metal():
    return MetalInput(MetalMode.SHOP, "no_splice", D("0.1"), D("52185.00"),
                      0, D(0), None, None, has_parts=False, has_elements=True)


def test_metal_elements_line_shop(refs, elements_metal):
    quote = price_inquiry(inquiry(tonnage(), metal=elements_metal), refs)
    line, = quote.metal
    assert (line.label, line.origin) == ("metal_elements", Origin.REFERENCE)
    assert line.amount_min == line.amount_max == quote.metal_total == D("57403.50")
    assert quote.complete


def test_metal_elements_missing_price(refs, elements_metal):
    metal = replace(elements_metal, purchase=None, missing="no_metal_price")
    quote = price_inquiry(inquiry(tonnage(), metal=metal), refs)
    line, = quote.metal
    assert (line.label, line.missing, line.amount_min) == ("metal_elements", "no_metal_price", D("0.00"))
    assert quote.complete is False


def test_large_elements_purchase_with_markup_preserves_cents(refs, elements_metal):
    purchase = D("1" + "0" * 72 + ".05")
    payload = quote_to_json(price_inquiry(inquiry(tonnage(), metal=replace(elements_metal, purchase=purchase)), refs))
    assert payload["metal_total"] == "11" + "0" * 71 + ".06"


def test_customer_mode_with_elements_has_no_metal_line(refs, elements_metal):
    metal = replace(elements_metal, mode=MetalMode.CUSTOMER, purchase=None, missing="no_metal_price")
    quote = price_inquiry(inquiry(tonnage(), metal=metal), refs)
    assert quote.metal == () and quote.complete


@pytest.fixture
def metal_without_parts(metal_input):
    return replace(
        metal_input, has_parts=False, purchase=None, splices=0, plan_fingerprint=None, markup=D("0.2000"),
    )


def test_manual_metal_line_for_tonnage_without_parts(refs, metal_without_parts):
    metal = replace(metal_without_parts, manual_amount=D("1000.00"))
    quote = price_inquiry(inquiry(tonnage(), metal=metal), refs)
    line, = quote.metal
    assert line.label == "metal_manual"
    assert line.origin == Origin.MANUAL
    assert line.amount_min == line.amount_max == D("1000.00")
    assert line.missing is None
    assert quote.complete


def test_missing_manual_metal_makes_quote_incomplete(refs, metal_without_parts):
    quote = price_inquiry(inquiry(tonnage(), metal=metal_without_parts), refs)
    line, = quote.metal
    assert (line.label, line.origin, line.missing) == ("metal_manual", Origin.MANUAL, "no_manual_metal")
    assert quote.complete is False


def test_zero_manual_metal_is_a_value(refs, metal_without_parts):
    metal = replace(metal_without_parts, manual_amount=D("0"))
    quote = price_inquiry(inquiry(tonnage(), metal=metal), refs)
    line, = quote.metal
    assert (line.label, line.missing, line.amount_min, line.amount_max) == ("metal_manual", None, D(0), D(0))
    assert quote.complete


def test_no_manual_line_for_customer_metal_or_operations_only(refs, metal_without_parts):
    operations_metal = replace(metal_without_parts, manual_amount=D("1000"))
    customer = replace(operations_metal, mode=MetalMode.CUSTOMER)
    for payload in (
        inquiry(tonnage(), metal=customer),
        inquiry(operations(operation()), metal=operations_metal),
    ):
        quote = price_inquiry(payload, refs)
        assert quote.metal == ()
        assert quote.complete


def test_metal_shop(refs, metal_input):
    quote = price_inquiry(inquiry(load="1.05", metal=metal_input), refs)
    metal, = quote.metal
    assert (metal.label, metal.origin, metal.factored) == ("metal_parts", Origin.REFERENCE, False)
    assert metal.base_min == metal.base_max == metal.amount_min == metal.amount_max == D("105000.00")
    splices, = quote.work
    assert (splices.label, splices.origin, splices.factored) == ("splices", Origin.REFERENCE, True)
    assert splices.base_min == splices.base_max == quote.work_base_min == quote.work_base_max == D("6000.00")
    assert splices.amount_min == splices.amount_max == quote.work_min == quote.work_max == D("6300.00")
    assert quote.metal_total == D("105000.00")
    assert quote.total_min == quote.total_max == D("111300.00")
    assert quote.complete is True
    payload = quote_to_json(quote)
    assert payload["metal_total"] == payload["metal"][0]["amount_min"] == "105000.00"
    assert payload["work"][0]["amount_min"] == "6300.00"


def test_metal_customer(refs, metal_input):
    shop = price_inquiry(inquiry(load="1.05", metal=metal_input), refs)
    customer = price_inquiry(inquiry(load="1.05", metal=replace(metal_input, mode=MetalMode.CUSTOMER)), refs)
    line, = customer.metal
    assert line.label == "metal_parts"
    assert line.amount_min == line.amount_max == customer.metal_total == D("0.00")
    assert customer.work == shop.work
    assert shop.total_min - customer.total_min == shop.total_max - customer.total_max == D("105000.00")
    assert customer.complete is True


def test_no_splices_no_line(refs, metal_input):
    quote = price_inquiry(inquiry(metal=replace(metal_input, splices=0)), refs)
    assert quote.work == ()
    assert quote.work_min == quote.work_max == D("0.00")


@pytest.mark.parametrize("reason", ["metal_not_computed", "metal_uncuttable", "no_metal_price"])
def test_metal_missing(refs, metal_input, reason):
    quote = price_inquiry(inquiry(metal=replace(metal_input, missing=reason)), refs)
    line, = quote.metal
    assert line.label == "metal_parts"
    assert line.missing == reason
    assert line.amount_min == line.amount_max == quote.metal_total == D("0.00")
    assert quote.complete is False


def test_customer_ignores_missing_price(refs, metal_input):
    entry = inquiry(load="1.05", metal=replace(metal_input, mode=MetalMode.CUSTOMER, purchase=None))
    quote = price_inquiry(entry, refs)
    assert quote.complete is True
    assert quote.metal[0].missing is None
    assert quote.metal_total == D("0.00")
    assert quote.work_min == quote.work_max == D("6300.00")


def test_shop_requires_purchase_price(refs, metal_input):
    quote = price_inquiry(inquiry(metal=replace(metal_input, purchase=None)), refs)
    assert quote.complete is False
    assert quote.metal[0].missing == "no_metal_price"
    assert quote.metal_total == D("0.00")
    assert quote.work_min == quote.work_max == D("6000.00")


@pytest.mark.parametrize("mode", ["shop", "customer", "none"])
def test_position_material(refs, mode):
    amount = "2500.00" if mode == "shop" else "0.00"
    quote = price_inquiry(inquiry(operations(operation(), material_mode=mode, material_amount=amount),
                                load="1.05"), refs)
    assert quote.work_min == quote.work_max == D("3465.00")
    if mode == "shop":
        line, = quote.metal
        assert (line.label, line.origin, line.factored) == ("metal_position", Origin.MANUAL, False)
        assert line.base_min == line.base_max == line.amount_min == line.amount_max == D("2500.00")
        assert quote.metal_total == D("2500.00")
        assert quote.total_min == quote.total_max == D("5965.00")
    else:
        assert quote.metal == ()
        assert quote.metal_total == D("0.00")
        assert quote.total_min == quote.total_max == D("3465.00")


def test_provenance_with_metal(refs, metal_input):
    entry = inquiry(
        tonnage(alt_class_name=ALT_CLASS),
        operations(operation(), material_mode="shop", material_amount="2500.00"),
        load="1.05", metal=metal_input, other=({"kind": "logistics", "amount": "50.00"},),
    )
    quote = price_inquiry(entry, refs)
    assert quote.metal_total == D("107500.00")
    assert quote.provenance_min == {
        Origin.REFERENCE: D("113190.00"), Origin.EXPERT: D("1575.00"),
        Origin.MANUAL: D("15675.00"), Origin.PROGRAM: D("0.00"),
    }
    assert quote.provenance_max == {**quote.provenance_min, Origin.MANUAL: D("18300.00")}
    assert sum(quote.provenance_min.values()) == quote.total_min == D("130440.00")
    assert sum(quote.provenance_max.values()) == quote.total_max == D("133065.00")


def test_parts_mass_priced_as_reference(refs):
    entry = inquiry(tonnage(mass_source="parts", mass_t=None, marks=["К1"]))
    draft = price_inquiry(entry, refs)
    assert draft.complete is False
    assert draft.positions[0].lines[0].missing == "no_mass"
    position, = entry.positions
    priced = price_inquiry(replace(entry, positions=(replace(position, mass_t=D("2.500")),)), refs)
    line, = priced.positions[0].lines
    assert line.origin == Origin.REFERENCE
    assert line.amount_min == line.amount_max == D("2500.00")
    assert priced.complete is True
