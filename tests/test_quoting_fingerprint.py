import hashlib
from dataclasses import replace
from datetime import date
from decimal import Decimal as D
from decimal import localcontext

import pytest

from bulat.domain import MetalMode
from bulat.quoting import References, inquiry_fingerprint, used_refs
from bulat.services.inquiry_metal import ElementPrice, elements_fingerprint

from test_quoting_calc import ALT_CLASS, CLASS, LOAD_ID, PIECE_ID, PRODUCT
from test_quoting_calc import elements_metal, inquiry, metal_input, operation, operations, refs, tonnage


def test_elements_fingerprint_in_metal_payload(refs, elements_metal):
    metal = replace(elements_metal, elements_fingerprint="a" * 64)
    original = inquiry(tonnage(), metal=metal)
    expected = inquiry_fingerprint(original, refs)
    for changed in (replace(metal, elements_fingerprint="b" * 64), replace(metal, purchase=D("52185.01"))):
        assert inquiry_fingerprint(replace(original, metal=changed), refs) != expected


def test_elements_fingerprint_includes_waste_and_price_independently():
    price = ElementPrice("К1", "Гн.□150×6", "С245", D("497"), D("100000"), "rule", D("52185.00"))
    waste = D("0.05")
    original = elements_fingerprint([price], waste)
    assert elements_fingerprint([replace(price)], waste) == original
    assert elements_fingerprint([price], D("0.06")) != original
    assert elements_fingerprint([replace(price, price_per_tonne=D("100001"))], waste) != original


def test_order_of_keys_does_not_change_fingerprint(refs):
    def reversed_keys(mapping):
        return dict(reversed(list(mapping.items())))

    first = inquiry(tonnage(alt_class_name=ALT_CLASS), operations(operation()))
    second = inquiry(
        reversed_keys(tonnage(alt_class_name=ALT_CLASS)),
        reversed_keys(operations(reversed_keys(operation()))),
    )
    reordered = References(reversed_keys(refs.tariffs), reversed_keys(refs.operations))
    fingerprint = inquiry_fingerprint(first, refs)
    assert len(fingerprint) == 64
    assert all(char in "0123456789abcdef" for char in fingerprint)
    assert fingerprint == inquiry_fingerprint(second, reordered)


def test_fingerprint_matches_literal_canonical_json(refs):
    payload = inquiry(tonnage(alt_class_name=ALT_CLASS), operations(operation()))
    canonical = (
        '{"inquiry_date":"2026-11-23","load_factor":"1","metal":null,"other_lines":[],"positions":['
        '{"alt_class_name":"Со сложными узлами","class_name":"Серийные простые",'
        '"marks":[],"mass_source":"manual","mass_t":"12.5","method":"tonnage","product_type":"Фермы","title":"Опора"},'
        '{"compare_quantities":[],"fixture_amount":"0","lines":[{"default_minutes":null,"loads":null,'
        '"operation_id":"00000000-0000-0000-0000-000000000002","program_minutes":"2.5","program_origin":"expert",'
        '"setup_minutes":"0","setup_origin":null}],"material_amount":"0","material_mode":"none",'
        '"method":"operations","quantity":40,"title":"Фланцы"}],'
        '"references":{"operations":{"00000000-0000-0000-0000-000000000002":'
        '{"default_minutes":"3","hour_price":"900","mode":"per_piece"}},'
        '"tariffs":{"Фермы":{"Серийные простые":"1000","Со сложными узлами":"1200"}}},"urgency_factor":"1"}'
    )
    assert inquiry_fingerprint(payload, refs) == hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def test_manual_metal_fingerprint_preserves_previous_value_without_amount(refs, metal_input):
    metal = replace(metal_input, has_parts=False, purchase=None, splices=0, plan_fingerprint=None)
    payload = inquiry(tonnage(), metal=metal)
    previous = "cd0f6d37e92171d84b50d01ca57ceacf82c6346ad1a7a9c5100103d879810a90"
    assert inquiry_fingerprint(payload, refs) == previous

    def fingerprint(amount):
        return inquiry_fingerprint(replace(payload, metal=replace(metal, manual_amount=D(amount))), refs)

    assert fingerprint("1000") == fingerprint("1000.00") != previous
    assert fingerprint("0") != previous


@pytest.mark.parametrize("field", [
    "mass_t", "program_minutes", "default_minutes", "setup_minutes", "fixture_amount",
    "amount", "load", "urgency",
])
def test_equal_inquiry_decimals_have_same_fingerprint(refs, field):
    def payload(value):
        return inquiry(
            tonnage(mass_t=value if field == "mass_t" else "2.5"),
            operations(operation(**{
                name: value if field == name else "2.5"
                for name in ("program_minutes", "default_minutes", "setup_minutes")
            }, setup_origin="expert"), fixture_amount=value if field == "fixture_amount" else "2.5"),
            load=value if field == "load" else "2.5",
            urgency=value if field == "urgency" else "2.5",
            other=({"kind": "logistics", "amount": value if field == "amount" else "2.5"},),
        )

    expected = inquiry_fingerprint(payload("2.5"), refs)
    assert inquiry_fingerprint(payload("2.500" if field in {"mass_t", "load", "urgency"} else "2.50"), refs) == expected
    assert inquiry_fingerprint(payload("2.6"), refs) != expected


@pytest.mark.parametrize("field", ["tariff", "hour_price", "default_minutes"])
def test_equal_reference_decimals_have_same_fingerprint(refs, field):
    entry = inquiry(tonnage(), operations(operation()))

    def references(value):
        if field == "tariff":
            return replace(refs, tariffs={**refs.tariffs, (PRODUCT, CLASS): D(value)})
        return replace(refs, operations={
            **refs.operations, PIECE_ID: replace(refs.operations[PIECE_ID], **{field: D(value)}),
        })

    expected = inquiry_fingerprint(entry, references("2.5"))
    assert inquiry_fingerprint(entry, references("2.500")) == expected
    assert inquiry_fingerprint(entry, references("2.6")) != expected


def test_fingerprint_canonicalizes_exponents_and_signed_zero_without_rounding(refs):
    plain = inquiry(tonnage(mass_t="123.456"), operations(operation(), fixture_amount="0"), load="100")
    equivalent = inquiry(tonnage(mass_t="123456e-3"), operations(operation(), fixture_amount="-0.00"), load="1E+2")
    expected = inquiry_fingerprint(plain, refs)
    with localcontext() as context:
        context.prec = 2
        assert inquiry_fingerprint(plain, refs) == expected
        assert inquiry_fingerprint(equivalent, refs) == expected


@pytest.mark.parametrize("change", [
    {"positions": inquiry(tonnage(mass_t="12.501"), operations(operation())).positions},
    {"load_factor": D("1.0375")},
    {"urgency_factor": D("1.2")},
    {"inquiry_date": date(2026, 11, 24)},
    {"other_lines": inquiry(other=({"kind": "logistics", "amount": "3.17"},)).other_lines},
])
def test_changed_inquiry_changes_fingerprint(refs, change):
    original = inquiry(tonnage(), operations(operation()))
    assert inquiry_fingerprint(original, refs) != inquiry_fingerprint(replace(original, **change), refs)


@pytest.mark.parametrize("used", [True, False])
def test_fingerprint_uses_only_relevant_tariffs(refs, used):
    original = inquiry(tonnage())
    class_name = CLASS if used else ALT_CLASS
    revised = replace(refs, tariffs={**refs.tariffs, (PRODUCT, class_name): D("1111.00")})
    assert (inquiry_fingerprint(original, refs) != inquiry_fingerprint(original, revised)) is used


@pytest.mark.parametrize("used", [True, False])
@pytest.mark.parametrize("change", [{"hour_price": D("711.00")}, {"default_minutes": D("7")}])
def test_fingerprint_uses_only_relevant_operation_values(refs, used, change):
    original = inquiry(operations(operation()))
    operation_id = PIECE_ID if used else LOAD_ID
    revised = replace(refs, operations={
        **refs.operations, operation_id: replace(refs.operations[operation_id], **change),
    })
    assert (inquiry_fingerprint(original, refs) != inquiry_fingerprint(original, revised)) is used


def test_used_refs_include_alternate_tariff_and_deduplicate(refs):
    original = inquiry(tonnage(alt_class_name=ALT_CLASS), tonnage(), operations(operation(), operation()))
    assert used_refs(original, refs) == {
        "tariffs": {PRODUCT: {CLASS: "1000.00", ALT_CLASS: "1200.00"}},
        "operations": {str(PIECE_ID): {"mode": "per_piece", "hour_price": "900.00", "default_minutes": "3"}},
    }


def test_missing_reference_values_change_fingerprint_when_available(refs):
    original = inquiry(tonnage(), operations(operation()))
    missing_tariff = replace(refs, tariffs={})
    missing_rate = replace(refs, operations={PIECE_ID: replace(refs.operations[PIECE_ID], hour_price=None)})
    assert used_refs(original, missing_tariff)["tariffs"] == {PRODUCT: {CLASS: None}}
    assert used_refs(original, missing_rate)["operations"][str(PIECE_ID)]["hour_price"] is None
    expected = inquiry_fingerprint(original, refs)
    assert inquiry_fingerprint(original, missing_tariff) != expected
    assert inquiry_fingerprint(original, missing_rate) != expected


@pytest.mark.parametrize("field, value", [
    ("mode", MetalMode.CUSTOMER), ("variant", "no_splice"), ("markup", D("0.06")),
    ("plan_fingerprint", "revised-demo-plan"), ("plan_fingerprint", None),
    ("parts_fingerprint", "revised-demo-parts"),
    ("purchase", D("100001.00")), ("splices", 5), ("splice_price", D("1501.00")),
    ("missing", "metal_uncuttable"),
])
def test_changed_metal_changes_fingerprint(refs, metal_input, field, value):
    original = inquiry(metal=metal_input)
    changed = replace(original, metal=replace(metal_input, **{field: value}))
    assert inquiry_fingerprint(original, refs) != inquiry_fingerprint(changed, refs)


def test_equal_metal_decimals_have_same_fingerprint(refs, metal_input):
    original = inquiry(metal=metal_input)
    changed = replace(original, metal=replace(metal_input, markup=D("0.0500"), purchase=D("1e5")))
    assert inquiry_fingerprint(original, refs) == inquiry_fingerprint(changed, refs)


def test_markup_scale_does_not_change_fingerprint(refs, metal_input):
    shorter = inquiry(metal=replace(metal_input, markup=D("0.15")))
    longer = inquiry(metal=replace(metal_input, markup=D("0.1500")))
    assert inquiry_fingerprint(shorter, refs) == inquiry_fingerprint(longer, refs)


def test_customer_metal_excludes_shop_markup(refs, metal_input):
    customer = replace(metal_input, mode=MetalMode.CUSTOMER)
    original = inquiry(metal=customer)
    changed = inquiry(metal=replace(customer, markup=D("0.19")))
    assert inquiry_fingerprint(original, refs) == inquiry_fingerprint(changed, refs)


def test_changed_marks_or_resolved_mass_change_fingerprint(refs):
    original = inquiry(tonnage(mass_source="parts", mass_t=None, marks=["К1"]))
    changed = inquiry(tonnage(mass_source="parts", mass_t=None, marks=["К2"]))
    resolved = replace(original, positions=(replace(original.positions[0], mass_t=D("2.500")),))
    assert inquiry_fingerprint(original, refs) != inquiry_fingerprint(changed, refs)
    assert inquiry_fingerprint(original, refs) != inquiry_fingerprint(resolved, refs)


@pytest.mark.parametrize("before, after", [
    ({"material_mode": "none"}, {"material_mode": "customer"}),
    ({"material_mode": "shop"}, {"material_mode": "shop", "material_amount": "2500.00"}),
])
def test_changed_position_material_changes_fingerprint(refs, before, after):
    original = inquiry(operations(operation(), **before))
    changed = inquiry(operations(operation(), **after))
    assert inquiry_fingerprint(original, refs) != inquiry_fingerprint(changed, refs)
