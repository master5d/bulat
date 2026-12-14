import { Button } from "@desops/ui-kit/components/button";
import { useId, useState } from "react";
import { useSearchParams } from "react-router";

import { type ApiError, apiFetch } from "../api/client";
import { useApi } from "../api/use-api";
import { Block } from "../components/block";
import { ConfirmDialog } from "../components/confirm-dialog";
import { asApiError } from "../components/field-error";
import { FormField } from "../components/form-field";
import { Select } from "../components/select";
import { StatusBadge } from "../components/status-badge";
import { Table, type TableColumn, type TableRow } from "../components/table";
import { TextInput } from "../components/text-input";
import { hasKey, t } from "../i18n/t";
import { formatDate } from "../lib/format";
import { money } from "../orders/economics-block";
import type { Order } from "../orders/order-card";
import type { Account } from "./accounts-tab";
import { AllocateDialog, type Allocation, type Operation, operationParams, signedAmount } from "./allocate-dialog";
import { categoryLabel } from "./categories";

type Status = Operation["status"];
type Filter = { account_id: string; from: string; to: string; status: Status | "" };
type FilterKey = keyof Filter;

// The query keys of GET /operations, in the order they are sent.
const FILTER_KEYS: FilterKey[] = ["account_id", "from", "to", "status"];
const STATUSES: Status[] = ["unallocated", "allocated"];
const DAY = /^\d{4}-\d{2}-\d{2}$/;
const ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

// The filter lives in the query next to ?tab=, so the morning screen links straight to the unallocated operations
// (/money?tab=operations&status=unallocated). A value the server would refuse counts as no filter.
function filterOf(params: URLSearchParams): Filter {
  const account = params.get("account_id") ?? "";
  const from = params.get("from") ?? "";
  const to = params.get("to") ?? "";
  const status = params.get("status");
  return {
    account_id: ID.test(account) ? account : "",
    from: DAY.test(from) ? from : "",
    to: DAY.test(to) ? to : "",
    status: STATUSES.find((item) => item === status) ?? "",
  };
}

function operationsPath(filter: Filter): string {
  const query = new URLSearchParams();
  for (const key of FILTER_KEYS) if (filter[key] !== "") query.set(key, filter[key]);
  const text = query.toString();
  return text === "" ? "/operations" : `/operations?${text}`;
}

function methodText(method: string): string {
  const key = `money.method.${method}`;
  return hasKey(key) ? t(key) : t("money.method_unknown", { method });
}

// A line names its category and, when it has one, its order by number; an order the cockpit has not loaded is still
// named as an order.
function lineText(line: Allocation, orders: Order[] | null): string {
  const category = categoryLabel(line.category);
  if (line.order_id === null) return category;
  const order = orders?.find((item) => item.id === line.order_id);
  return order === undefined
    ? t("money.allocation.some_order", { category })
    : t("money.allocation.order", { category, number: order.number });
}

// One line on the whole amount is named without its amount; several lines (from the agent or the API) name theirs.
function allocationText(lines: Allocation[], orders: Order[] | null): string {
  const [only] = lines;
  const text =
    lines.length === 1 && only !== undefined
      ? lineText(only, orders)
      : lines
          .map((line) => t("money.allocation.amount", { line: lineText(line, orders), amount: money(line.amount) }))
          .join(t("money.join.lines"));
  const methods = [...new Set(lines.map((line) => methodText(line.method)))].join(t("money.join.list"));
  return t("money.allocation.summary", { lines: text, method: methods });
}

function AllocationCell({ operation, orders }: { operation: Operation; orders: Order[] | null }) {
  if (operation.status === "unallocated" || operation.allocations.length === 0) {
    return <StatusBadge tone="warning" label={t("money.operations.unallocated")} />;
  }
  return <StatusBadge tone="good" label={allocationText(operation.allocations, orders)} />;
}

// The amount of /operations is positive: the sign and the word of the direction come from direction, so money out
// reads as "−15 000,00 ₽" followed by its word, without relying on color.
function AmountCell({ operation }: { operation: Operation }) {
  return (
    <span className="inline-flex items-baseline justify-end gap-2 whitespace-nowrap">
      <span>{signedAmount(operation)}</span>
      <span className="font-sans text-text-secondary">{t(`money.direction.${operation.direction}`)}</span>
    </span>
  );
}

type FilterBarProps = { filter: Filter; accounts: Account[] | null; onChange: (key: FilterKey, value: string) => void };

// The filter of the list: account, period and allocation status. Each change goes to the query at once.
function FilterBar({ filter, accounts, onChange }: FilterBarProps) {
  const id = useId();
  const known = accounts === null || filter.account_id === "" || accounts.some((item) => item.id === filter.account_id);
  return (
    <form
      role="search"
      aria-label={t("money.operations.filters")}
      className="grid grid-cols-4 gap-3"
      onSubmit={(event) => event.preventDefault()}
    >
      <FormField id={`${id}-account`} label={t("money.operations.account")} error={undefined}>
        {(aria) => (
          <Select {...aria} value={filter.account_id} onChange={(event) => onChange("account_id", event.target.value)}>
            <option value="">{t("money.operations.all_accounts")}</option>
            {!known && <option value={filter.account_id}>{t("money.operations.account_unknown")}</option>}
            {(accounts ?? []).map((account) => (
              <option key={account.id} value={account.id}>
                {account.name}
              </option>
            ))}
          </Select>
        )}
      </FormField>
      <FormField id={`${id}-from`} label={t("money.operations.from")} error={undefined}>
        {(aria) => (
          <TextInput
            {...aria}
            type="date"
            value={filter.from}
            max={filter.to === "" ? undefined : filter.to}
            onChange={(event) => onChange("from", event.target.value)}
          />
        )}
      </FormField>
      <FormField id={`${id}-to`} label={t("money.operations.to")} error={undefined}>
        {(aria) => (
          <TextInput
            {...aria}
            type="date"
            value={filter.to}
            min={filter.from === "" ? undefined : filter.from}
            onChange={(event) => onChange("to", event.target.value)}
          />
        )}
      </FormField>
      <FormField id={`${id}-status`} label={t("money.operations.status")} error={undefined}>
        {(aria) => (
          <Select {...aria} value={filter.status} onChange={(event) => onChange("status", event.target.value)}>
            <option value="">{t("money.operations.status_all")}</option>
            {STATUSES.map((status) => (
              <option key={status} value={status}>
                {t(`money.operations.status_${status}`)}
              </option>
            ))}
          </Select>
        )}
      </FormField>
    </form>
  );
}

// Operations of the shop accounts with their allocation. Allocating is one line on the whole amount (AllocateDialog);
// removing an allocation asks first and only then sends DELETE.
export function OperationsTab() {
  const [params, setParams] = useSearchParams();
  const filter = filterOf(params);
  const operations = useApi<Operation[]>(operationsPath(filter));
  const accounts = useApi<Account[]>("/accounts");
  const orders = useApi<Order[]>("/orders");
  const [allocating, setAllocating] = useState<Operation | null>(null);
  const [clearing, setClearing] = useState<Operation | null>(null);
  const [sending, setSending] = useState(false);
  const [failure, setFailure] = useState<ApiError | null>(null);

  function setFilter(key: FilterKey, value: string) {
    setParams(
      (previous) => {
        const next = new URLSearchParams(previous);
        if (value === "") next.delete(key);
        else next.set(key, value);
        return next;
      },
      { replace: true },
    );
  }

  function closeClearing() {
    setClearing(null);
    setFailure(null);
  }

  async function unallocate(operation: Operation) {
    if (sending) return;
    setSending(true);
    setFailure(null);
    try {
      await apiFetch(`/operations/${operation.id}/allocation`, { method: "DELETE" });
      setClearing(null);
      operations.reload();
    } catch (caught) {
      setFailure(asApiError(caught));
    } finally {
      setSending(false);
    }
  }

  // The account column helps only when the list mixes accounts.
  const accountNames = filter.account_id === "" ? accounts.data : null;
  const columns: TableColumn[] = [
    { key: "day", label: t("money.operations.day") },
    ...(accountNames === null ? [] : [{ key: "account", label: t("money.operations.account") }]),
    { key: "counterparty", label: t("money.operations.counterparty") },
    { key: "purpose", label: t("money.operations.purpose") },
    { key: "amount", label: t("money.operations.amount"), numeric: true },
    { key: "allocation", label: t("money.operations.allocation") },
    { key: "actions", label: t("money.operations.actions") },
  ];

  function rowOf(operation: Operation): TableRow {
    const named = operationParams(operation);
    const account = accountNames?.find((item) => item.id === operation.account_id);
    return {
      day: <span className="whitespace-nowrap tabular-nums">{formatDate(operation.day)}</span>,
      account: account?.name ?? <span className="text-text-secondary">{t("money.operations.account_unknown")}</span>,
      counterparty: operation.counterparty_name ?? (
        <span className="text-text-secondary">{t("money.operations.no_counterparty")}</span>
      ),
      purpose: operation.purpose ?? <span className="text-text-secondary">{t("money.operations.no_purpose")}</span>,
      amount: <AmountCell operation={operation} />,
      allocation: <AllocationCell operation={operation} orders={orders.data} />,
      actions:
        operation.status === "unallocated" ? (
          <Button
            type="button"
            size="sm"
            aria-label={t("money.operations.allocate_for", named)}
            onClick={() => setAllocating(operation)}
          >
            {t("money.operations.allocate")}
          </Button>
        ) : (
          <Button
            type="button"
            size="sm"
            variant="outline"
            aria-label={t("money.operations.unallocate_for", named)}
            onClick={() => setClearing(operation)}
          >
            {t("money.operations.unallocate")}
          </Button>
        ),
    };
  }

  return (
    <div className="flex flex-col gap-4">
      <FilterBar filter={filter} accounts={accounts.data} onChange={setFilter} />
      <Block
        title={t("money.operations.title")}
        state={operations}
        empty={(data) => data.length === 0}
        emptyText={t("money.operations.empty")}
      >
        {(data) => <Table caption={t("money.operations.title")} columns={columns} rows={data.map(rowOf)} />}
      </Block>
      {allocating !== null && (
        <AllocateDialog
          operation={allocating}
          orders={orders}
          onClose={() => setAllocating(null)}
          onDone={() => {
            setAllocating(null);
            operations.reload();
          }}
        />
      )}
      {clearing !== null && (
        <ConfirmDialog
          open
          title={t("money.unallocate.title", operationParams(clearing))}
          text={t("money.unallocate.text")}
          confirm={t("money.unallocate.confirm")}
          keep={t("money.unallocate.keep")}
          sending={sending}
          error={failure}
          onConfirm={() => void unallocate(clearing)}
          onClose={closeClearing}
        />
      )}
    </div>
  );
}
