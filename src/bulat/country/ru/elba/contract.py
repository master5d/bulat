"""Контракт вызываемого подмножества API Контур.Эльбы v1 (D7)."""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class FieldSpec:
    kind: str
    nullable: bool = False
    min_len: int | None = None
    max_len: int | None = None
    min_val: float | int | None = None
    max_val: float | int | None = None
    enum: tuple[str, ...] | None = None
    nested: "ObjectSpec | None" = None
    item_spec: "ObjectSpec | FieldSpec | None" = None


@dataclass(frozen=True)
class ObjectSpec:
    name: str
    required: tuple[str, ...] = ()
    fields: dict[str, FieldSpec] = field(default_factory=dict)
    additional_properties: bool = False


@dataclass(frozen=True)
class Endpoint:
    method: str
    path: str
    status: int = 200
    path_params: tuple[str, ...] = ()
    query_required: tuple[str, ...] = ()
    query_fields: dict[str, FieldSpec] = field(default_factory=dict)
    body: ObjectSpec | None = None
    response: ObjectSpec | None = None


NDS_RATE_TO_SAVE: tuple[str, ...] = (
    "withoutNds",
    "nds0",
    "nds5",
    "nds10",
    "nds20",
    "nds22",
)

NDS_RATE: tuple[str, ...] = (
    "withoutNds",
    "nds0",
    "nds5",
    "nds10",
    "nds18",
    "nds20",
    "nds22",
)

BILL_STATUS: tuple[str, ...] = (
    "notPaid",
    "paid",
    "partiallyPaid",
    "rejected",
    "overdue",
)

UPD_STATUS: tuple[str, ...] = (
    "status1",
    "status2",
)

PRODUCT_TYPE: tuple[str, ...] = (
    "product",
    "service",
)

LONG_RUNNING_TASK_STATUS: tuple[str, ...] = (
    "inProcess",
    "completed",
    "failed",
)

LONG_RUNNING_TASK_TYPE: tuple[str, ...] = (
    "searchContractors",
    "searchProducts",
    "createProduct",
    "updateProduct",
)

NEWS_TYPE: tuple[str, ...] = ("billPaymentNews",)


PLACEHOLDER_ITEM_TO_CREATE = ObjectSpec(
    name="PlaceholderItemToCreate",
    required=("name", "value"),
    fields={
        "name": FieldSpec("string"),
        "value": FieldSpec("string"),
    },
)

PLACEHOLDER_ITEM_TO_READ = ObjectSpec(
    name="PlaceholderItemToRead",
    required=("formatName", "name", "value"),
    fields={
        "name": FieldSpec("string"),
        "formatName": FieldSpec("string"),
        "value": FieldSpec("string"),
    },
)

CONTRACTOR_CONTACT = ObjectSpec(
    name="ContractorContact",
    required=("emails",),
    fields={
        "name": FieldSpec("string", nullable=True, min_len=1, max_len=400),
        "post": FieldSpec("string", nullable=True, min_len=1, max_len=400),
        "phone": FieldSpec("string", nullable=True, min_len=1, max_len=400),
        "emails": FieldSpec("array", nullable=True, item_spec=FieldSpec("string", min_len=1, max_len=400)),
        "comment": FieldSpec("string", nullable=True, min_len=1, max_len=400),
    },
)

CREATE_CONTRACTOR_REQUEST = ObjectSpec(
    name="CreateContractorRequest",
    required=("name",),
    fields={
        "name": FieldSpec("string", min_len=1, max_len=400),
        "inn": FieldSpec("string", nullable=True, min_len=10, max_len=12),
        "kpp": FieldSpec("string", nullable=True, min_len=9, max_len=9),
        "shortName": FieldSpec("string", nullable=True, min_len=1, max_len=400),
        "address": FieldSpec("string", nullable=True, min_len=1, max_len=2000),
        "postAddress": FieldSpec("string", nullable=True, min_len=1, max_len=2000),
        "okpo": FieldSpec("string", nullable=True, min_len=8, max_len=10),
        "ogrn": FieldSpec("string", nullable=True, min_len=13, max_len=15),
        "contacts": FieldSpec("array", nullable=True, item_spec=CONTRACTOR_CONTACT),
    },
)

CREATE_CONTRACTOR_RESPONSE = ObjectSpec(
    name="CreateContractorResponse",
    required=("id",),
    fields={"id": FieldSpec("uuid")},
)

SEARCH_CONTRACTORS_FILTER = ObjectSpec(
    name="SearchContractorsFilter",
    required=(),
    fields={
        "inn": FieldSpec("string", nullable=True, min_len=10, max_len=12),
        "kpp": FieldSpec("string", nullable=True, min_len=9, max_len=9),
        "name": FieldSpec("string", nullable=True, min_len=1, max_len=400),
    },
)

SEARCH_CONTRACTORS_REQUEST = ObjectSpec(
    name="SearchContractorsRequest",
    required=(),
    fields={
        "offset": FieldSpec("integer", nullable=True, min_val=0),
        "limit": FieldSpec("integer", nullable=True, min_val=1, max_val=100),
        "filter": FieldSpec("object", nullable=True, nested=SEARCH_CONTRACTORS_FILTER),
    },
)

FOUND_CONTRACTOR = ObjectSpec(
    name="FoundContractor",
    required=("id", "name"),
    fields={
        "id": FieldSpec("uuid"),
        "name": FieldSpec("string"),
        "shortName": FieldSpec("string", nullable=True),
        "inn": FieldSpec("string", nullable=True),
        "kpp": FieldSpec("string", nullable=True),
        "address": FieldSpec("string", nullable=True),
    },
)

SEARCH_CONTRACTORS_TASK_RESULT = ObjectSpec(
    name="SearchContractorsTaskResult",
    required=("contractors",),
    fields={
        "contractors": FieldSpec("array", item_spec=FOUND_CONTRACTOR),
    },
)

ACCEPTED_LONG_RUNNING_TASK = ObjectSpec(
    name="AcceptedLongRunningTask",
    required=("id", "status", "type"),
    fields={
        "id": FieldSpec("uuid"),
        "status": FieldSpec("string", enum=LONG_RUNNING_TASK_STATUS),
        "type": FieldSpec("string", enum=LONG_RUNNING_TASK_TYPE),
    },
)

LONG_RUNNING_TASK_EXECUTION_ERROR = ObjectSpec(
    name="LongRunningTaskExecutionError",
    required=("message", "traceId"),
    fields={
        "traceId": FieldSpec("string"),
        "message": FieldSpec("string"),
    },
)

LONG_RUNNING_TASK_STATE = ObjectSpec(
    name="LongRunningTaskState",
    required=("id", "status", "type"),
    fields={
        "id": FieldSpec("uuid"),
        "status": FieldSpec("string", enum=LONG_RUNNING_TASK_STATUS),
        "type": FieldSpec("string", enum=LONG_RUNNING_TASK_TYPE),
        "result": FieldSpec("object", nullable=True),
        "errorDescription": FieldSpec("object", nullable=True, nested=LONG_RUNNING_TASK_EXECUTION_ERROR),
    },
)

BILL_ITEM_TO_CREATE = ObjectSpec(
    name="BillItemToCreate",
    required=("productName", "quantity", "unitName"),
    fields={
        "productName": FieldSpec("string", min_len=1, max_len=2000),
        "unitName": FieldSpec("string", min_len=1, max_len=1000),
        "quantity": FieldSpec("number", min_val=0, max_val=99999999999.9999),
        "price": FieldSpec("number", nullable=True, min_val=0, max_val=99999999.99999999),
        "ndsRate": FieldSpec("string", nullable=True, enum=NDS_RATE_TO_SAVE),
        "discount": FieldSpec("number", nullable=True, min_val=0, max_val=100),
    },
)

CREATE_BILL_REQUEST = ObjectSpec(
    name="CreateBillRequest",
    required=("date",),
    fields={
        "number": FieldSpec("string", nullable=True, min_len=1, max_len=30),
        "date": FieldSpec("date"),
        "withNDS": FieldSpec("boolean", nullable=True),
        "comment": FieldSpec("string", nullable=True, min_len=1, max_len=10000),
        "bankAccountId": FieldSpec("uuid", nullable=True),
        "contractorId": FieldSpec("uuid", nullable=True),
        "sumsWithNDS": FieldSpec("boolean", nullable=True),
        "withDiscount": FieldSpec("boolean", nullable=True),
        "templateId": FieldSpec("uuid", nullable=True),
        "placeholderItems": FieldSpec("array", nullable=True, item_spec=PLACEHOLDER_ITEM_TO_CREATE),
        "warehouseItems": FieldSpec("array", nullable=True, item_spec=BILL_ITEM_TO_CREATE),
    },
)

CREATE_BILL_RESPONSE = ObjectSpec(
    name="CreateBillResponse",
    required=("id",),
    fields={"id": FieldSpec("uuid")},
)

BILL_ITEM = ObjectSpec(
    name="BillItem",
    required=("id", "ndsRate", "quantity"),
    fields={
        "id": FieldSpec("uuid"),
        "productName": FieldSpec("string", nullable=True),
        "unitName": FieldSpec("string", nullable=True),
        "quantity": FieldSpec("number"),
        "price": FieldSpec("number", nullable=True),
        "sum": FieldSpec("number", nullable=True),
        "ndsRate": FieldSpec("string", enum=NDS_RATE),
        "discount": FieldSpec("number", nullable=True),
    },
)

BILL = ObjectSpec(
    name="Bill",
    required=("date", "id", "number", "status"),
    fields={
        "id": FieldSpec("uuid"),
        "number": FieldSpec("string"),
        "date": FieldSpec("date"),
        "withNDS": FieldSpec("boolean", nullable=True),
        "withDiscount": FieldSpec("boolean", nullable=True),
        "comment": FieldSpec("string", nullable=True),
        "bankAccountId": FieldSpec("uuid", nullable=True),
        "contractorId": FieldSpec("uuid", nullable=True),
        "warehouseItems": FieldSpec("array", nullable=True, item_spec=BILL_ITEM),
        "sumsWithNds": FieldSpec("boolean", nullable=True),
        "status": FieldSpec("string", enum=BILL_STATUS),
        "templateId": FieldSpec("uuid", nullable=True),
        "placeholderItems": FieldSpec("array", nullable=True, item_spec=PLACEHOLDER_ITEM_TO_READ),
    },
)

ACT_ITEM_TO_CREATE = ObjectSpec(
    name="ActItemToCreate",
    required=("productName", "quantity", "unitName"),
    fields={
        "productName": FieldSpec("string", min_len=1, max_len=2000),
        "unitName": FieldSpec("string", min_len=1, max_len=1000),
        "quantity": FieldSpec("number", min_val=0, max_val=99999999999.9999),
        "price": FieldSpec("number", nullable=True, min_val=0, max_val=99999999.99999999),
        "ndsRate": FieldSpec("string", nullable=True, enum=NDS_RATE_TO_SAVE),
        "discount": FieldSpec("number", nullable=True, min_val=0, max_val=100),
    },
)

CREATE_ACT_REQUEST = ObjectSpec(
    name="CreateActRequest",
    required=("date",),
    fields={
        "number": FieldSpec("string", nullable=True, min_len=1, max_len=30),
        "date": FieldSpec("date"),
        "withNDS": FieldSpec("boolean", nullable=True),
        "reasonName": FieldSpec("string", nullable=True, min_len=1, max_len=10000),
        "reasonNumber": FieldSpec("string", nullable=True),
        "comment": FieldSpec("string", nullable=True, min_len=1, max_len=10000),
        "reasonDate": FieldSpec("date", nullable=True),
        "bankAccountId": FieldSpec("uuid", nullable=True),
        "contractorId": FieldSpec("uuid", nullable=True),
        "sumsWithNDS": FieldSpec("boolean", nullable=True),
        "withDiscount": FieldSpec("boolean", nullable=True),
        "templateId": FieldSpec("uuid", nullable=True),
        "placeholderItems": FieldSpec("array", nullable=True, item_spec=PLACEHOLDER_ITEM_TO_CREATE),
        "warehouseItems": FieldSpec("array", nullable=True, item_spec=ACT_ITEM_TO_CREATE),
    },
)

CREATE_ACT_RESPONSE = ObjectSpec(
    name="CreateActResponse",
    required=("id",),
    fields={"id": FieldSpec("uuid")},
)

UPD_ITEM_TO_CREATE = ObjectSpec(
    name="UniversalTransferDocumentItemToCreate",
    required=("productName", "productType", "quantity", "unitName"),
    fields={
        "productName": FieldSpec("string", min_len=1, max_len=2000),
        "productType": FieldSpec("string", enum=PRODUCT_TYPE),
        "unitName": FieldSpec("string", min_len=1, max_len=1000),
        "quantity": FieldSpec("number", min_val=0, max_val=99999999999.9999),
        "price": FieldSpec("number", nullable=True, min_val=0, max_val=99999999.99999999),
        "ndsRate": FieldSpec("string", nullable=True, enum=NDS_RATE_TO_SAVE),
        "rnpt": FieldSpec("string", nullable=True, min_len=25, max_len=29),
        "originOfProductCountry": FieldSpec("string", nullable=True, min_len=1, max_len=200),
        "discount": FieldSpec("number", nullable=True, min_val=0, max_val=100),
    },
)

CREATE_UPD_REQUEST = ObjectSpec(
    name="CreateUniversalTransferDocumentRequest",
    required=("date", "status"),
    fields={
        "number": FieldSpec("string", nullable=True, min_len=1, max_len=30),
        "date": FieldSpec("date"),
        "bankAccountId": FieldSpec("uuid", nullable=True),
        "contractorId": FieldSpec("uuid", nullable=True),
        "sumsWithNDS": FieldSpec("boolean", nullable=True),
        "consigneeId": FieldSpec("uuid", nullable=True),
        "withProductTracing": FieldSpec("boolean", nullable=True),
        "status": FieldSpec("string", enum=UPD_STATUS),
        "stateContractIdentifier": FieldSpec("string", nullable=True, min_len=1, max_len=300),
        "reasonName": FieldSpec("string", nullable=True, min_len=1, max_len=10000),
        "reasonNumber": FieldSpec("string", nullable=True),
        "reasonDate": FieldSpec("date", nullable=True),
        "withDiscount": FieldSpec("boolean", nullable=True),
        "warehouseItems": FieldSpec("array", nullable=True, item_spec=UPD_ITEM_TO_CREATE),
    },
)

CREATE_UPD_RESPONSE = ObjectSpec(
    name="CreateUniversalTransferDocumentResponse",
    required=("id",),
    fields={"id": FieldSpec("uuid")},
)

ORGANIZATION = ObjectSpec(
    name="Organization",
    required=("id",),
    fields={
        "id": FieldSpec("uuid"),
        "inn": FieldSpec("string", nullable=True),
        "kpp": FieldSpec("string", nullable=True),
    },
)

GET_ORGANIZATIONS_RESPONSE = ObjectSpec(
    name="GetOrganizationsResponse",
    required=("organizations",),
    fields={
        "organizations": FieldSpec("array", item_spec=ORGANIZATION),
    },
)

BANK = ObjectSpec(
    name="Bank",
    required=(),
    fields={
        "name": FieldSpec("string", nullable=True),
        "bik": FieldSpec("string", nullable=True),
        "corrAccount": FieldSpec("string", nullable=True),
        "city": FieldSpec("string", nullable=True),
        "cityType": FieldSpec("string", nullable=True),
    },
)

BANK_ACCOUNT = ObjectSpec(
    name="BankAccount",
    required=("bank", "closed", "id"),
    fields={
        "id": FieldSpec("uuid"),
        "accountNumber": FieldSpec("string", nullable=True),
        "bank": FieldSpec("object", nested=BANK),
        "closed": FieldSpec("boolean"),
    },
)

GET_BANK_ACCOUNTS_RESPONSE = ObjectSpec(
    name="GetBankAccountsResponse",
    required=("bankAccounts",),
    fields={
        "bankAccounts": FieldSpec("array", item_spec=BANK_ACCOUNT),
    },
)

BILL_PAYMENT_NEWS_CONTENT = ObjectSpec(
    name="BillPaymentNewsContent",
    required=("billId", "billStatus", "billSum", "relatedPaymentsSum"),
    fields={
        "billId": FieldSpec("uuid"),
        "billStatus": FieldSpec("string", enum=BILL_STATUS),
        "relatedPaymentsSum": FieldSpec("number"),
        "billSum": FieldSpec("number"),
    },
)

DOCUMENT_NEWS = ObjectSpec(
    name="DocumentNews",
    required=("id", "newsContent", "newsType"),
    fields={
        "id": FieldSpec("integer"),
        "newsType": FieldSpec("string", enum=NEWS_TYPE),
        "newsContent": FieldSpec("object", nested=BILL_PAYMENT_NEWS_CONTENT),
    },
)

GET_DOCUMENT_NEWS_RESPONSE = ObjectSpec(
    name="GetDocumentNewsResponse",
    required=("news",),
    fields={
        "news": FieldSpec("array", item_spec=DOCUMENT_NEWS),
    },
)


_ENDPOINTS: tuple[Endpoint, ...] = (
    Endpoint(
        method="GET",
        path="/v1/organizations",
        status=200,
        query_fields={
            "offset": FieldSpec("integer", min_val=0, max_val=2147483647),
            "limit": FieldSpec("integer", min_val=1, max_val=100),
        },
        response=GET_ORGANIZATIONS_RESPONSE,
    ),
    Endpoint(
        method="GET",
        path="/v1/organizations/{organizationId}/bank-accounts",
        status=200,
        path_params=("organizationId",),
        query_fields={
            "offset": FieldSpec("integer", min_val=0, max_val=2147483647),
            "limit": FieldSpec("integer", min_val=1, max_val=100),
        },
        response=GET_BANK_ACCOUNTS_RESPONSE,
    ),
    Endpoint(
        method="POST",
        path="/v1/organizations/{organizationId}/contractors/search",
        status=200,
        path_params=("organizationId",),
        body=SEARCH_CONTRACTORS_REQUEST,
        response=SEARCH_CONTRACTORS_TASK_RESULT,
    ),
    Endpoint(
        method="GET",
        path="/v1/long-running-tasks/{taskId}",
        status=200,
        path_params=("taskId",),
        response=LONG_RUNNING_TASK_STATE,
    ),
    Endpoint(
        method="POST",
        path="/v1/organizations/{organizationId}/contractors",
        status=201,
        path_params=("organizationId",),
        body=CREATE_CONTRACTOR_REQUEST,
        response=CREATE_CONTRACTOR_RESPONSE,
    ),
    Endpoint(
        method="POST",
        path="/v1/organizations/{organizationId}/bills",
        status=201,
        path_params=("organizationId",),
        body=CREATE_BILL_REQUEST,
        response=CREATE_BILL_RESPONSE,
    ),
    Endpoint(
        method="GET",
        path="/v1/organizations/{organizationId}/bills/{billId}",
        status=200,
        path_params=("organizationId", "billId"),
        response=BILL,
    ),
    Endpoint(
        method="POST",
        path="/v1/organizations/{organizationId}/acts",
        status=201,
        path_params=("organizationId",),
        body=CREATE_ACT_REQUEST,
        response=CREATE_ACT_RESPONSE,
    ),
    Endpoint(
        method="POST",
        path="/v1/organizations/{organizationId}/universal-transfer-documents",
        status=201,
        path_params=("organizationId",),
        body=CREATE_UPD_REQUEST,
        response=CREATE_UPD_RESPONSE,
    ),
    Endpoint(
        method="POST",
        path="/v1/organizations/{organizationId}/document-news/subscription",
        status=204,
        path_params=("organizationId",),
    ),
    Endpoint(
        method="GET",
        path="/v1/organizations/{organizationId}/document-news",
        status=200,
        path_params=("organizationId",),
        query_required=("offset",),
        query_fields={
            "offset": FieldSpec("integer", min_val=0),
            "limit": FieldSpec("integer", min_val=1, max_val=1000),
        },
        response=GET_DOCUMENT_NEWS_RESPONSE,
    ),
)

CONTRACT: dict[tuple[str, str], Endpoint] = {(ep.method, ep.path): ep for ep in _ENDPOINTS}
