"""Транспорт-заглушка API Контур.Эльбы v1 по контракту D7."""

from __future__ import annotations

import datetime
import json
import re
import urllib.parse
import uuid
from typing import Any

from bulat.country.ru.elba.contract import CONTRACT, Endpoint, FieldSpec, ObjectSpec

_UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


def _is_valid_uuid(val: str) -> bool:
    return bool(_UUID_RE.fullmatch(val))


def _is_valid_date(val: str) -> bool:
    if len(val) != 10:
        return False
    try:
        datetime.date.fromisoformat(val)
        return True
    except ValueError:
        return False


def _validate_field(value: Any, spec: FieldSpec, path: str) -> str | None:
    if value is None:
        if spec.nullable:
            return None
        return f"null_not_allowed:{path}"

    if spec.kind == "string":
        if not isinstance(value, str):
            return f"invalid_type:{path}"
        if spec.min_len is not None and len(value) < spec.min_len:
            return f"min_length:{path}"
        if spec.max_len is not None and len(value) > spec.max_len:
            return f"max_length:{path}"
        if spec.enum is not None and value not in spec.enum:
            return f"invalid_enum:{path}"
        return None

    if spec.kind == "uuid":
        if not isinstance(value, str) or not _is_valid_uuid(value):
            return f"invalid_uuid:{path}"
        return None

    if spec.kind == "date":
        if not isinstance(value, str) or not _is_valid_date(value):
            return f"invalid_date:{path}"
        return None

    if spec.kind == "boolean":
        if not isinstance(value, bool):
            return f"invalid_boolean:{path}"
        return None

    if spec.kind == "integer":
        if isinstance(value, bool) or not isinstance(value, int):
            return f"invalid_integer:{path}"
        if spec.min_val is not None and value < spec.min_val:
            return f"min_value:{path}"
        if spec.max_val is not None and value > spec.max_val:
            return f"max_value:{path}"
        return None

    if spec.kind == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return f"invalid_number:{path}"
        if spec.min_val is not None and value < spec.min_val:
            return f"min_value:{path}"
        if spec.max_val is not None and value > spec.max_val:
            return f"max_value:{path}"
        return None

    if spec.kind == "object":
        if not isinstance(value, dict):
            return f"invalid_object:{path}"
        if spec.nested is not None:
            return _validate_object(value, spec.nested, path)
        return None

    if spec.kind == "array":
        if not isinstance(value, list):
            return f"invalid_array:{path}"
        for idx, item in enumerate(value):
            item_path = f"{path}[{idx}]"
            if isinstance(spec.item_spec, ObjectSpec):
                if not isinstance(item, dict):
                    return f"invalid_object:{item_path}"
                err = _validate_object(item, spec.item_spec, item_path)
                if err:
                    return err
            elif isinstance(spec.item_spec, FieldSpec):
                err = _validate_field(item, spec.item_spec, item_path)
                if err:
                    return err
        return None

    return f"unknown_kind:{path}"


def _validate_object(data: Any, spec: ObjectSpec, prefix: str = "") -> str | None:
    if not isinstance(data, dict):
        return f"expected_object:{prefix or spec.name}"
    for req in spec.required:
        if req not in data or data[req] is None:
            return f"missing_required:{prefix}.{req}" if prefix else f"missing_required:{req}"
    if not spec.additional_properties:
        for key in data:
            if key not in spec.fields:
                return f"unexpected_field:{prefix}.{key}" if prefix else f"unexpected_field:{key}"
    for key, val in data.items():
        field_spec = spec.fields.get(key)
        if field_spec is None:
            continue
        field_path = f"{prefix}.{key}" if prefix else key
        err = _validate_field(val, field_spec, field_path)
        if err:
            return err
    return None


def _match_endpoint(method: str, path: str) -> tuple[Endpoint | None, dict[str, str], bool]:
    """Ищет подходящий шаблон пути в CONTRACT. Возвращает (endpoint, path_params, path_found_with_other_method)."""
    parts = [p for p in path.split("/") if p]
    path_matched_any_method = False
    for (ep_method, ep_path), ep in CONTRACT.items():
        ep_parts = [p for p in ep_path.split("/") if p]
        if len(parts) != len(ep_parts):
            continue
        params: dict[str, str] = {}
        matched = True
        for actual, template in zip(parts, ep_parts):
            if template.startswith("{") and template.endswith("}"):
                params[template[1:-1]] = actual
            elif actual != template:
                matched = False
                break
        if matched:
            path_matched_any_method = True
            if ep_method.upper() == method.upper():
                return ep, params, True
    return None, {}, path_matched_any_method


class ElbaStub:
    """Транспорт-заглушка `(method, url, headers, body) -> (status, body)` с проверкой контракта D7."""

    def __init__(self, *, api_key: str = "test-elba-key"):
        self.api_key = api_key
        self.requests: list[dict[str, Any]] = []
        self.request_count = 0
        self.matched_endpoints: set[tuple[str, str]] = set()

        self.organizations: dict[str, dict[str, Any]] = {}
        self.bank_accounts: dict[str, list[dict[str, Any]]] = {}
        self.contractors: dict[str, list[dict[str, Any]]] = {}
        self.bills: dict[str, dict[str, dict[str, Any]]] = {}
        self.acts: dict[str, dict[str, dict[str, Any]]] = {}
        self.upds: dict[str, dict[str, dict[str, Any]]] = {}
        self.subscriptions: set[str] = set()
        self.news: dict[str, list[dict[str, Any]]] = {}
        self.tasks: dict[str, dict[str, Any]] = {}

        self.search_mode: str = "sync"  # "sync" (200) или "async" (202)
        self.search_poll_steps: int = 1
        self._next_news_id: int = 1

    def add_organization(
        self,
        *,
        id: str | None = None,
        inn: str | None = "0066558004",
        kpp: str | None = "006655001",
    ) -> dict[str, Any]:
        org_id = id or str(uuid.uuid4())
        org = {"id": org_id, "inn": inn, "kpp": kpp}
        self.organizations[org_id] = org
        self.bank_accounts.setdefault(org_id, [])
        self.contractors.setdefault(org_id, [])
        self.bills.setdefault(org_id, {})
        self.acts.setdefault(org_id, {})
        self.upds.setdefault(org_id, {})
        self.news.setdefault(org_id, [])
        return org

    def add_bank_account(
        self,
        org_id: str,
        *,
        id: str | None = None,
        account_number: str = "40702810000000000001",
        bik: str = "046577904",
        bank_name: str = "Демо-Банк",
        closed: bool = False,
    ) -> dict[str, Any]:
        acc_id = id or str(uuid.uuid4())
        acc = {
            "id": acc_id,
            "accountNumber": account_number,
            "bank": {
                "name": bank_name,
                "bik": bik,
                "corrAccount": "30101810500000000904",
                "city": "Екатеринбург",
                "cityType": "г.",
            },
            "closed": closed,
        }
        self.bank_accounts.setdefault(org_id, []).append(acc)
        return acc

    def add_contractor(
        self,
        org_id: str,
        *,
        id: str | None = None,
        name: str,
        inn: str | None = None,
        kpp: str | None = None,
        short_name: str | None = None,
        address: str | None = None,
    ) -> dict[str, Any]:
        cid = id or str(uuid.uuid4())
        item = {
            "id": cid,
            "name": name,
            "shortName": short_name,
            "inn": inn,
            "kpp": kpp,
            "address": address,
        }
        self.contractors.setdefault(org_id, []).append(item)
        return item

    def add_bill_payment_news(
        self,
        org_id: str,
        *,
        bill_id: str,
        bill_status: str = "paid",
        bill_sum: float = 0.0,
        related_payments_sum: float = 0.0,
    ) -> dict[str, Any]:
        news_item = {
            "id": self._next_news_id,
            "newsType": "billPaymentNews",
            "newsContent": {
                "billId": bill_id,
                "billStatus": bill_status,
                "billSum": float(bill_sum),
                "relatedPaymentsSum": float(related_payments_sum),
            },
        }
        self._next_news_id += 1
        self.news.setdefault(org_id, []).append(news_item)
        if org_id in self.bills and bill_id in self.bills[org_id]:
            self.bills[org_id][bill_id]["status"] = bill_status
        return news_item

    def _error_response(self, status: int, code: str) -> tuple[int, bytes]:
        payload = {
            "statusCode": status,
            "traceId": f"trace-{uuid.uuid4().hex[:12]}",
            "error": {
                "code": code,
                "message": f"Stub error: {code}",
            },
        }
        return status, json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def _json_response(self, status: int, payload: Any) -> tuple[int, bytes]:
        if status == 204 or payload is None:
            return status, b""
        return status, json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def __call__(
        self, method: str, url: str, headers: dict[str, str], body: bytes | None = None
    ) -> tuple[int, bytes]:
        self.request_count += 1
        self.requests.append(
            {
                "method": method.upper(),
                "url": url,
                "headers": dict(headers),
                "body": body,
            }
        )

        # Проверка заголовка ключа X-Kontur-ApiKey
        headers_lower = {k.lower(): v for k, v in headers.items()}
        key_val = headers_lower.get("x-kontur-apikey")
        if not key_val or key_val != self.api_key:
            return self._error_response(401, "Unauthorized")

        parsed_url = urllib.parse.urlsplit(url)
        endpoint, path_params, path_found = _match_endpoint(method, parsed_url.path)
        if endpoint is None:
            if path_found:
                return self._error_response(400, "MethodNotAllowed")
            return self._error_response(404, "NotFound")

        # Проверка UUID в параметрах пути
        for p_name in endpoint.path_params:
            p_val = path_params.get(p_name, "")
            if not _is_valid_uuid(p_val):
                return self._error_response(400, f"InvalidPathParam:{p_name}")

        # Проверка query-параметров
        raw_query = urllib.parse.parse_qs(parsed_url.query, keep_blank_values=True)
        for req_q in endpoint.query_required:
            if req_q not in raw_query:
                return self._error_response(400, f"MissingQueryParam:{req_q}")
        query_vals: dict[str, Any] = {}
        for q_key, q_list in raw_query.items():
            if q_key not in endpoint.query_fields:
                return self._error_response(400, f"UnexpectedQueryParam:{q_key}")
            q_spec = endpoint.query_fields[q_key]
            if len(q_list) != 1:
                return self._error_response(400, f"DuplicateQueryParam:{q_key}")
            if q_spec.kind == "integer":
                try:
                    q_int = int(q_list[0])
                except ValueError:
                    return self._error_response(400, f"InvalidQueryParam:{q_key}")
                err = _validate_field(q_int, q_spec, f"query.{q_key}")
                if err:
                    return self._error_response(400, err)
                query_vals[q_key] = q_int
            else:
                query_vals[q_key] = q_list[0]

        # Проверка тела запроса по контракту
        parsed_body: dict[str, Any] | None = None
        if endpoint.body is not None:
            if not body:
                return self._error_response(400, "EmptyRequestBody")
            try:
                loaded = json.loads(body.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                return self._error_response(400, "InvalidJson")
            err = _validate_object(loaded, endpoint.body)
            if err:
                return self._error_response(400, err)
            parsed_body = loaded
        else:
            if body:
                return self._error_response(400, "UnexpectedRequestBody")

        self.matched_endpoints.add((endpoint.method, endpoint.path))
        return self._dispatch(endpoint, path_params, query_vals, parsed_body)

    def _dispatch(
        self,
        endpoint: Endpoint,
        path_params: dict[str, str],
        query: dict[str, Any],
        body: dict[str, Any] | None,
    ) -> tuple[int, bytes]:
        key = (endpoint.method, endpoint.path)

        if key == ("GET", "/v1/organizations"):
            orgs = list(self.organizations.values())
            offset = query.get("offset", 0)
            limit = query.get("limit", 100)
            return self._json_response(200, {"organizations": orgs[offset : offset + limit]})

        if key == ("GET", "/v1/long-running-tasks/{taskId}"):
            task_id = path_params["taskId"]
            task = self.tasks.get(task_id)
            if task is None:
                return self._error_response(404, "TaskNotFound")
            if task["remaining_polls"] > 0:
                task["remaining_polls"] -= 1
                state = {
                    "id": task_id,
                    "status": "inProcess",
                    "type": task["type"],
                    "result": None,
                    "errorDescription": None,
                }
            elif task.get("failed"):
                state = {
                    "id": task_id,
                    "status": "failed",
                    "type": task["type"],
                    "result": None,
                    "errorDescription": {
                        "traceId": f"trace-{uuid.uuid4().hex[:8]}",
                        "message": "Task execution failed",
                    },
                }
            else:
                state = {
                    "id": task_id,
                    "status": "completed",
                    "type": task["type"],
                    "result": task["result"],
                    "errorDescription": None,
                }
            return self._json_response(200, state)

        org_id = path_params.get("organizationId", "")
        if org_id not in self.organizations:
            return self._error_response(404, "OrganizationNotFound")

        if key == ("GET", "/v1/organizations/{organizationId}/bank-accounts"):
            accounts = self.bank_accounts.get(org_id, [])
            offset = query.get("offset", 0)
            limit = query.get("limit", 100)
            return self._json_response(200, {"bankAccounts": accounts[offset : offset + limit]})

        if key == ("POST", "/v1/organizations/{organizationId}/contractors/search"):
            assert body is not None
            flt = body.get("filter") or {}
            inn = flt.get("inn")
            kpp = flt.get("kpp")
            name = flt.get("name")
            matched: list[dict[str, Any]] = []
            for c in self.contractors.get(org_id, []):
                if inn is not None and c.get("inn") != inn:
                    continue
                if kpp is not None and c.get("kpp") != kpp:
                    continue
                if name is not None and (name.lower() not in (c.get("name") or "").lower()):
                    continue
                matched.append(
                    {
                        "id": c["id"],
                        "name": c["name"],
                        "shortName": c.get("shortName"),
                        "inn": c.get("inn"),
                        "kpp": c.get("kpp"),
                        "address": c.get("address"),
                    }
                )
            offset = body.get("offset") or 0
            limit = body.get("limit") or 100
            result_payload = {"contractors": matched[offset : offset + limit]}
            if self.search_mode == "async":
                task_id = str(uuid.uuid4())
                self.tasks[task_id] = {
                    "id": task_id,
                    "type": "searchContractors",
                    "remaining_polls": self.search_poll_steps,
                    "result": result_payload,
                }
                return self._json_response(
                    202,
                    {
                        "id": task_id,
                        "status": "inProcess",
                        "type": "searchContractors",
                    },
                )
            return self._json_response(200, result_payload)

        if key == ("POST", "/v1/organizations/{organizationId}/contractors"):
            assert body is not None
            inn = body.get("inn")
            kpp = body.get("kpp")
            if inn:
                for existing in self.contractors.get(org_id, []):
                    if existing.get("inn") == inn and existing.get("kpp") == kpp:
                        return self._error_response(409, "ContractorAlreadyExists")
            created = self.add_contractor(
                org_id,
                name=body["name"],
                inn=inn,
                kpp=kpp,
                short_name=body.get("shortName"),
                address=body.get("address"),
            )
            return self._json_response(201, {"id": created["id"]})

        if key == ("POST", "/v1/organizations/{organizationId}/bills"):
            assert body is not None
            bill_id = str(uuid.uuid4())
            items_out = []
            for raw_item in body.get("warehouseItems") or []:
                qty = float(raw_item["quantity"])
                price = float(raw_item.get("price") or 0.0)
                items_out.append(
                    {
                        "id": str(uuid.uuid4()),
                        "productName": raw_item["productName"],
                        "unitName": raw_item["unitName"],
                        "quantity": qty,
                        "price": price,
                        "sum": round(qty * price, 2),
                        "ndsRate": raw_item.get("ndsRate") or "withoutNds",
                        "discount": raw_item.get("discount"),
                    }
                )
            bill_obj = {
                "id": bill_id,
                "number": body.get("number") or "1",
                "date": body["date"],
                "withNDS": body.get("withNDS"),
                "withDiscount": body.get("withDiscount"),
                "comment": body.get("comment"),
                "bankAccountId": body.get("bankAccountId"),
                "contractorId": body.get("contractorId"),
                "warehouseItems": items_out,
                "sumsWithNds": body.get("sumsWithNDS"),
                "status": "notPaid",
                "templateId": body.get("templateId"),
                "placeholderItems": None,
            }
            self.bills.setdefault(org_id, {})[bill_id] = bill_obj
            return self._json_response(201, {"id": bill_id})

        if key == ("GET", "/v1/organizations/{organizationId}/bills/{billId}"):
            bill_id = path_params["billId"]
            bill_obj = self.bills.get(org_id, {}).get(bill_id)
            if bill_obj is None:
                return self._error_response(404, "BillNotFound")
            return self._json_response(200, bill_obj)

        if key == ("POST", "/v1/organizations/{organizationId}/acts"):
            assert body is not None
            act_id = str(uuid.uuid4())
            self.acts.setdefault(org_id, {})[act_id] = {"id": act_id, **body}
            return self._json_response(201, {"id": act_id})

        if key == ("POST", "/v1/organizations/{organizationId}/universal-transfer-documents"):
            assert body is not None
            upd_id = str(uuid.uuid4())
            self.upds.setdefault(org_id, {})[upd_id] = {"id": upd_id, **body}
            return self._json_response(201, {"id": upd_id})

        if key == ("POST", "/v1/organizations/{organizationId}/document-news/subscription"):
            self.subscriptions.add(org_id)
            return self._json_response(204, None)

        if key == ("GET", "/v1/organizations/{organizationId}/document-news"):
            offset = query["offset"]
            limit = query.get("limit", 100)
            items = self.news.get(org_id, [])
            return self._json_response(200, {"news": items[offset : offset + limit]})

        return self._error_response(404, "NotFound")


def test_stub_smoke():
    from bulat.country.ru.elba.client import ElbaClient

    stub = ElbaStub()
    org = stub.add_organization(inn="0012345673", kpp="001601001")
    client = ElbaClient("https://elba.example", stub.api_key, transport=stub)
    assert client.organizations() == [org]

