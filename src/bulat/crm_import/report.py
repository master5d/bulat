from collections import Counter
from dataclasses import asdict, dataclass, field
from decimal import Decimal

MATERIAL_INCONSISTENT = "material_inconsistent"
MATERIAL_WITHOUT_ORDER = "material_without_order"
ROW_FAILURE_CODES = frozenset({"customer_failed", "deal_failed", "order_type_failed", MATERIAL_INCONSISTENT})


def _counts() -> dict[str, dict[str, int]]:
    counts = {kind: dict(created=0, linked=0, skipped=0, discrepancies=0)
              for kind in ("customers", "inquiries", "orders", "stages", "receipts", "accounts", "order_types")}
    counts["materials"] = dict(lines_created=0, movements_created=0, lines_linked=0, movements_linked=0)
    return counts


@dataclass(frozen=True)
class ReportItem:
    code: str
    deal_number: int | None = None
    field: str | None = None
    amount_gap: Decimal | None = None


@dataclass(frozen=True, kw_only=True)
class PaymentPlanPrecision(ReportItem):
    affected_stages: int
    max_deviation: Decimal
    total_deviation: Decimal


@dataclass
class ImportReport:
    counts: dict[str, dict[str, int]] = field(default_factory=_counts)
    by_crm_stage: dict[str, int] = field(default_factory=dict)
    items: list[ReportItem] = field(default_factory=list)

    def note(self, kind, code, number=None, field=None, gap=None, *, outcome="discrepancies"):
        self.counts[kind][outcome] += 1
        self.items.append(ReportItem(code, number, field, gap))

    def merge(self, row: "ImportReport") -> None:
        for kind, outcomes in row.counts.items():
            for outcome, count in outcomes.items():
                self.counts[kind][outcome] += count
        self.items.extend(row.items)


def render_json(report: ImportReport) -> dict:
    return {
        "counts": report.counts,
        "by_crm_stage": dict(report.by_crm_stage),
        "items": [{key: str(value) if isinstance(value, Decimal) else value
                   for key, value in asdict(item).items()} for item in report.items],
    }


def render_text(report: ImportReport) -> str:
    lines = [kind + " " + " ".join(f"{key}={value}" for key, value in outcomes.items())
             for kind, outcomes in report.counts.items()]
    lines.extend(f"{stage} {n}" for stage, n in sorted(report.by_crm_stage.items()))
    lines.extend(f"{code} {n}" for code, n in sorted(Counter(i.code for i in report.items).items()))
    return "\n".join(lines)
