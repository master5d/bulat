"""Контрактные тесты клиента и заглушки Эльбы против описанного подмножества и спецификации v1 (D7)."""

import json
import os
from pathlib import Path

import pytest

from bulat.country.ru.elba import (
    BILL_STATUS,
    CONTRACT,
    LONG_RUNNING_TASK_STATUS,
    LONG_RUNNING_TASK_TYPE,
    NDS_RATE,
    NDS_RATE_TO_SAVE,
    NEWS_TYPE,
    PRODUCT_TYPE,
    UPD_STATUS,
    ElbaClient,
    ElbaError,
    FieldSpec,
    ObjectSpec,
)
from elba_stub import ElbaStub

ORG_ID = "972252c5-6551-4ec4-90ad-cb5b296490cb"
CONTRACTOR_ID = "b79d3808-beef-4ce8-b27a-1192e7366d4e"
BANK_ACCOUNT_ID = "c01999df-7dc3-4f5a-b815-f7cd35573012"


def test_contract_covers_client_methods():
    stub = ElbaStub(api_key="k-contract-1")
    stub.add_organization(id=ORG_ID, inn="0066558004", kpp="006655001")
    stub.add_bank_account(ORG_ID, id=BANK_ACCOUNT_ID, account_number="40702810000000000001")
    stub.search_mode = "async"
    stub.search_poll_steps = 1

    client = ElbaClient("https://elba.example", "k-contract-1", transport=stub, sleep=lambda _: None)

    orgs = client.organizations()
    assert orgs == [{"id": ORG_ID, "inn": "0066558004", "kpp": "006655001"}]

    accounts = client.bank_accounts(ORG_ID)
    assert accounts[0]["id"] == BANK_ACCOUNT_ID

    created_contractor = client.create_contractor(
        ORG_ID,
        {"name": 'ООО "Северсталь-Демо"', "inn": "0077001122", "kpp": "007701001"},
    )
    assert "id" in created_contractor

    found = client.search_contractors(ORG_ID, "0077001122", "007701001")
    assert len(found) == 1
    assert found[0]["id"] == created_contractor["id"]

    bill = client.create_bill(
        ORG_ID,
        {
            "number": "СЧ-1",
            "date": "2026-11-07",
            "contractorId": created_contractor["id"],
            "bankAccountId": BANK_ACCOUNT_ID,
            "withNDS": True,
            "sumsWithNDS": True,
            "warehouseItems": [
                {
                    "productName": "Оплата по заказу З-01: Каркас",
                    "unitName": "усл.",
                    "quantity": 1,
                    "price": 120000.0,
                    "ndsRate": "nds20",
                }
            ],
        },
    )
    loaded_bill = client.get_bill(ORG_ID, bill["id"])
    assert loaded_bill["id"] == bill["id"]
    assert loaded_bill["number"] == "СЧ-1"

    act = client.create_act(
        ORG_ID,
        {
            "number": "СЧ-1",
            "date": "2026-11-07",
            "contractorId": created_contractor["id"],
            "bankAccountId": BANK_ACCOUNT_ID,
            "withNDS": True,
            "sumsWithNDS": True,
            "warehouseItems": [
                {
                    "productName": "Оплата по заказу З-01: Каркас",
                    "unitName": "усл.",
                    "quantity": 1,
                    "price": 120000.0,
                    "ndsRate": "nds20",
                }
            ],
        },
    )
    assert "id" in act

    upd = client.create_upd(
        ORG_ID,
        {
            "number": "СЧ-1",
            "date": "2026-11-07",
            "status": "status1",
            "contractorId": created_contractor["id"],
            "bankAccountId": BANK_ACCOUNT_ID,
            "sumsWithNDS": True,
            "warehouseItems": [
                {
                    "productName": "Оплата по заказу З-01: Каркас",
                    "productType": "service",
                    "unitName": "усл.",
                    "quantity": 1,
                    "price": 120000.0,
                    "ndsRate": "nds20",
                }
            ],
        },
    )
    assert "id" in upd

    client.subscribe_news(ORG_ID)
    stub.add_bill_payment_news(
        ORG_ID,
        bill_id=bill["id"],
        bill_status="paid",
        bill_sum=120000.0,
        related_payments_sum=120000.0,
    )
    news_items = client.news(ORG_ID, 0, limit=100)
    assert len(news_items) == 1
    assert news_items[0]["newsType"] == "billPaymentNews"

    assert set(CONTRACT.keys()) == stub.matched_endpoints
    assert len(CONTRACT) == 11


def test_stub_rejects_contract_violation():
    stub = ElbaStub(api_key="k-violation")
    stub.add_organization(id=ORG_ID, inn="0066558004", kpp="006655001")
    client = ElbaClient("https://elba.example", "k-violation", transport=stub)

    # 1. Лишнее поле (additionalProperties: false)
    with pytest.raises(ElbaError) as exc_extra:
        client.create_contractor(ORG_ID, {"name": "ООО Тест", "unknownField": "123"})
    assert exc_extra.value.code == "elba_rejected"
    assert "traceId" in exc_extra.value.detail
    assert "message" not in exc_extra.value.detail

    # 2. Пропущенное обязательное поле (date в CreateBillRequest)
    with pytest.raises(ElbaError) as exc_missing:
        client.create_bill(ORG_ID, {"number": "10"})
    assert exc_missing.value.code == "elba_rejected"
    assert "traceId" in exc_missing.value.detail
    assert "message" not in exc_missing.value.detail

    # 3. productName длиннее 2000 символов
    with pytest.raises(ElbaError) as exc_long:
        client.create_bill(
            ORG_ID,
            {
                "date": "2026-11-07",
                "warehouseItems": [
                    {
                        "productName": "А" * 2001,
                        "unitName": "усл.",
                        "quantity": 1,
                    }
                ],
            },
        )
    assert exc_long.value.code == "elba_rejected"
    assert "traceId" in exc_long.value.detail

    # 4. ndsRate: "nds18" при создании (в NDSRateToSave его нет)
    with pytest.raises(ElbaError) as exc_nds18:
        client.create_bill(
            ORG_ID,
            {
                "date": "2026-11-07",
                "warehouseItems": [
                    {
                        "productName": "Изготовление балки",
                        "unitName": "шт.",
                        "quantity": 1,
                        "price": 1000,
                        "ndsRate": "nds18",
                    }
                ],
            },
        )
    assert exc_nds18.value.code == "elba_rejected"
    assert "traceId" in exc_nds18.value.detail

    # 5. Повторное создание контрагента с тем же ИНН-КПП → 409 elba_conflict
    client.create_contractor(ORG_ID, {"name": 'ООО "Первичная"', "inn": "0077009900", "kpp": "007701001"})
    with pytest.raises(ElbaError) as exc_conflict:
        client.create_contractor(ORG_ID, {"name": 'ООО "Дубль"', "inn": "0077009900", "kpp": "007701001"})
    assert exc_conflict.value.code == "elba_conflict"

    # Проверим также сырой ответ заглушки на нарушение контракта: статус 400 и форма ErrorResponse
    status, raw = stub(
        "POST",
        f"https://elba.example/v1/organizations/{ORG_ID}/bills",
        {"X-Kontur-ApiKey": "k-violation", "Content-Type": "application/json"},
        json.dumps({"date": "2026-11-07", "extra": 1}).encode("utf-8"),
    )
    assert status == 400
    payload = json.loads(raw.decode("utf-8"))
    assert payload["statusCode"] == 400
    assert isinstance(payload.get("traceId"), str) and payload["traceId"]
    assert isinstance(payload.get("error"), dict)
    assert isinstance(payload["error"].get("code"), str)


def _resolve_schema(spec: dict, schema: dict) -> dict:
    if "$ref" in schema:
        ref = schema["$ref"]
        assert ref.startswith("#/components/schemas/")
        name = ref.split("/")[-1]
        return spec["components"]["schemas"][name]
    if "allOf" in schema and len(schema["allOf"]) == 1:
        return _resolve_schema(spec, schema["allOf"][0])
    return schema


def _assert_object_matches_spec(spec: dict, contract_obj: ObjectSpec):
    schemas = spec["components"]["schemas"]
    assert contract_obj.name in schemas, f"Схема {contract_obj.name} отсутствует в спецификации"
    oa_schema = schemas[contract_obj.name]
    assert oa_schema.get("type") == "object"
    assert bool(oa_schema.get("additionalProperties", True)) == contract_obj.additional_properties
    assert set(oa_schema.get("required", ())) == set(contract_obj.required)

    oa_props = oa_schema.get("properties", {})
    for field_name, field_spec in contract_obj.fields.items():
        assert field_name in oa_props, f"Поле {contract_obj.name}.{field_name} отсутствует в спецификации"
        prop = oa_props[field_name]
        assert bool(prop.get("nullable", False)) == field_spec.nullable
        if field_spec.min_len is not None:
            assert prop.get("minLength") == field_spec.min_len
        if field_spec.max_len is not None:
            assert prop.get("maxLength") == field_spec.max_len
        if field_spec.min_val is not None:
            assert prop.get("minimum") == field_spec.min_val
        if field_spec.max_val is not None:
            assert prop.get("maximum") == field_spec.max_val
        if field_spec.enum is not None:
            target = _resolve_schema(spec, prop)
            assert tuple(target.get("enum", ())) == field_spec.enum
        if field_spec.nested is not None:
            _assert_object_matches_spec(spec, field_spec.nested)
        if isinstance(field_spec.item_spec, ObjectSpec):
            items_schema = _resolve_schema(spec, prop["items"])
            assert items_schema == schemas[field_spec.item_spec.name]
            _assert_object_matches_spec(spec, field_spec.item_spec)
        elif isinstance(field_spec.item_spec, FieldSpec):
            items_prop = prop["items"]
            if field_spec.item_spec.min_len is not None:
                assert items_prop.get("minLength") == field_spec.item_spec.min_len
            if field_spec.item_spec.max_len is not None:
                assert items_prop.get("maxLength") == field_spec.item_spec.max_len


def test_contract_matches_published_spec():
    spec_path = os.environ.get("BULAT_ELBA_SPEC") or ""
    if not spec_path:
        pytest.skip("BULAT_ELBA_SPEC не задан")

    spec = json.loads(Path(spec_path).read_text(encoding="utf-8"))
    paths = spec["paths"]
    schemas = spec["components"]["schemas"]

    # Сверяем перечисления
    assert tuple(schemas["NDSRateToSave"]["enum"]) == NDS_RATE_TO_SAVE
    assert tuple(schemas["NDSRate"]["enum"]) == NDS_RATE
    assert tuple(schemas["BillStatus"]["enum"]) == BILL_STATUS
    assert tuple(schemas["UniversalTransferDocumentStatus"]["enum"]) == UPD_STATUS
    assert tuple(schemas["ProductType"]["enum"]) == PRODUCT_TYPE
    assert tuple(schemas["LongRunningTaskStatus"]["enum"]) == LONG_RUNNING_TASK_STATUS
    assert tuple(schemas["LongRunningTaskType"]["enum"]) == LONG_RUNNING_TASK_TYPE
    assert tuple(schemas["NewsType"]["enum"]) == NEWS_TYPE

    # Сверяем каждый путь и метод контракта со спецификацией
    for (method, path), endpoint in CONTRACT.items():
        oa_path = "/v{version}" + path[len("/v1") :]
        assert oa_path in paths, f"Путь {oa_path} отсутствует в спецификации"
        oa_op = paths[oa_path].get(method.lower())
        assert oa_op is not None, f"Метод {method} для {oa_path} отсутствует в спецификации"

        # Проверка заголовка X-Kontur-ApiKey и параметров
        params = {p["name"]: p for p in oa_op.get("parameters", ())}
        assert "X-Kontur-ApiKey" in params
        assert params["X-Kontur-ApiKey"]["in"] == "header"
        assert params["X-Kontur-ApiKey"].get("required") is True

        for p_name in endpoint.path_params:
            assert p_name in params and params[p_name]["in"] == "path"
            assert params[p_name].get("required") is True

        for q_name, q_spec in endpoint.query_fields.items():
            assert q_name in params and params[q_name]["in"] == "query"
            q_schema = params[q_name]["schema"]
            if q_spec.min_val is not None:
                assert q_schema.get("minimum") == q_spec.min_val
            if q_spec.max_val is not None:
                assert q_schema.get("maximum") == q_spec.max_val

        oa_query_req = {
            p["name"] for p in oa_op.get("parameters", ()) if p["in"] == "query" and p.get("required")
        }
        assert oa_query_req == set(endpoint.query_required)

        # Проверка тела запроса
        if endpoint.body is not None:
            req_body = oa_op["requestBody"]
            assert req_body.get("required") is True
            req_schema = _resolve_schema(spec, req_body["content"]["application/json"]["schema"])
            assert req_schema == schemas[endpoint.body.name]
            _assert_object_matches_spec(spec, endpoint.body)
        else:
            assert "requestBody" not in oa_op

        # Проверка успешного ответа
        assert str(endpoint.status) in oa_op["responses"]
        if endpoint.response is not None:
            resp_schema = _resolve_schema(
                spec, oa_op["responses"][str(endpoint.status)]["content"]["application/json"]["schema"]
            )
            assert resp_schema == schemas[endpoint.response.name]
            _assert_object_matches_spec(spec, endpoint.response)
