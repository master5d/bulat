import { Button } from "@desops/ui-kit/components/button";
import { ArrowDown, ArrowUp } from "lucide-react";
import { useState } from "react";

import { type ApiError, apiFetch } from "../api/client";
import { useApi } from "../api/use-api";
import { Block, ErrorLine } from "../components/block";
import { ConfirmDialog } from "../components/confirm-dialog";
import { asApiError } from "../components/field-error";
import { StatusBadge } from "../components/status-badge";
import { Table, type TableColumn, type TableRow } from "../components/table";
import { t } from "../i18n/t";
import type { Order } from "../orders/order-card";
import { categoryLabel } from "./categories";
import type { AllocationReport } from "./statement-report";

// A row of GET /allocation-rules: all rules, switched-off ones too, in the order of position, then id.
export type Rule = {
  id: string;
  position: number;
  name: string;
  direction: "in" | "out" | null;
  counterparty_tax_id: string | null;
  purpose_contains: string | null;
  category: string;
  order_id: string | null;
  active: boolean;
};

// The answer of POST /allocation/run: the counters of the report over all unallocated operations.
type RunResult = AllocationReport & { run_id: string; initiated_by: string };

const ACTIVE_COLUMNS: TableColumn[] = [
  { key: "position", label: t("money.rules.position"), numeric: true },
  { key: "name", label: t("money.rules.name") },
  { key: "condition", label: t("money.rules.condition") },
  { key: "category", label: t("money.rules.category") },
  { key: "actions", label: t("money.rules.actions") },
];

const INACTIVE_COLUMNS: TableColumn[] = [
  { key: "name", label: t("money.rules.name") },
  { key: "condition", label: t("money.rules.condition") },
  { key: "category", label: t("money.rules.category") },
  { key: "state", label: t("money.rules.state") },
];

// What a rule looks at: the direction, the tax id of the counterparty and a part of the purpose, all of them at once.
function conditionText(rule: Rule): string {
  const parts: string[] = [];
  if (rule.direction !== null) parts.push(t(`money.direction.${rule.direction}`));
  if (rule.counterparty_tax_id !== null) parts.push(t("money.rules.tax_id", { tax_id: rule.counterparty_tax_id }));
  if (rule.purpose_contains !== null) parts.push(t("money.rules.purpose", { text: rule.purpose_contains }));
  return parts.join(t("money.join.list"));
}

function targetText(rule: Rule, orders: Order[] | null): string {
  const category = categoryLabel(rule.category);
  if (rule.order_id === null) return category;
  const order = orders?.find((item) => item.id === rule.order_id);
  return order === undefined
    ? t("money.allocation.some_order", { category })
    : t("money.allocation.order", { category, number: order.number });
}

// Allocation rules: the active ones top down in the order the server tries them, then the switched-off ones apart.
// Up and down move a rule to the position of its active neighbour (with no gaps that is position ∓ 1); the server
// refuses to move a switched-off rule, so those have no buttons.
export function RulesTab() {
  const rules = useApi<Rule[]>("/allocation-rules");
  const orders = useApi<Order[]>("/orders");
  const [busy, setBusy] = useState(false);
  const [running, setRunning] = useState(false);
  const [failure, setFailure] = useState<ApiError | null>(null);
  const [result, setResult] = useState<RunResult | null>(null);
  const [switching, setSwitching] = useState<Rule | null>(null);
  const [switchError, setSwitchError] = useState<ApiError | null>(null);

  async function send(path: string, json?: unknown): Promise<unknown> {
    setBusy(true);
    setFailure(null);
    try {
      return await apiFetch<unknown>(path, json === undefined ? { method: "POST" } : { method: "POST", json });
    } finally {
      setBusy(false);
    }
  }

  async function move(rule: Rule, position: number) {
    if (busy) return;
    try {
      await send(`/allocation-rules/${rule.id}/move`, { position });
      rules.reload();
    } catch (caught) {
      setFailure(asApiError(caught));
    }
  }

  async function run() {
    if (busy) return;
    setResult(null);
    setRunning(true);
    try {
      setResult((await send("/allocation/run")) as RunResult);
    } catch (caught) {
      setFailure(asApiError(caught));
    } finally {
      setRunning(false);
    }
  }

  async function deactivate(rule: Rule) {
    if (busy) return;
    setSwitchError(null);
    try {
      await send(`/allocation-rules/${rule.id}/deactivate`);
      setSwitching(null);
      rules.reload();
    } catch (caught) {
      setSwitchError(asApiError(caught));
    }
  }

  function activeRow(rule: Rule, index: number, active: Rule[]): TableRow {
    const above = active[index - 1];
    const below = active[index + 1];
    const named = { name: rule.name };
    return {
      position: index + 1,
      name: rule.name,
      condition: conditionText(rule),
      category: targetText(rule, orders.data),
      actions: (
        <div className="flex flex-wrap gap-2">
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={busy || above === undefined}
            aria-label={t("money.rules.up_for", named)}
            onClick={() => {
              if (above !== undefined) void move(rule, above.position);
            }}
          >
            <ArrowUp aria-hidden="true" className="mr-1 size-4" />
            {t("money.rules.up")}
          </Button>
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={busy || below === undefined}
            aria-label={t("money.rules.down_for", named)}
            onClick={() => {
              if (below !== undefined) void move(rule, below.position);
            }}
          >
            <ArrowDown aria-hidden="true" className="mr-1 size-4" />
            {t("money.rules.down")}
          </Button>
          <Button
            type="button"
            size="sm"
            variant="ghost"
            disabled={busy}
            aria-label={t("money.rules.deactivate_for", named)}
            onClick={() => {
              setSwitchError(null);
              setSwitching(rule);
            }}
          >
            {t("money.rules.deactivate")}
          </Button>
        </div>
      ),
    };
  }

  function inactiveRow(rule: Rule): TableRow {
    return {
      name: rule.name,
      condition: conditionText(rule),
      category: targetText(rule, orders.data),
      state: <StatusBadge tone="neutral" label={t("money.rules.inactive")} />,
    };
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3">
        <Button type="button" size="sm" disabled={busy} onClick={() => void run()}>
          {running ? t("money.rules.running") : t("money.rules.run")}
        </Button>
        {result !== null && (
          <div role="status">
            <StatusBadge
              tone={result.queue === 0 ? "good" : "warning"}
              label={t("money.run.result", { total: result.total, by_rules: result.by_rules, queue: result.queue })}
            />
          </div>
        )}
      </div>
      {failure !== null && <ErrorLine error={failure} />}
      <Block
        title={t("money.rules.title")}
        state={rules}
        empty={(data) => data.length === 0}
        emptyText={t("money.rules.empty")}
      >
        {(data) => {
          const active = data.filter((rule) => rule.active);
          const inactive = data.filter((rule) => !rule.active);
          return (
            <div className="flex flex-col gap-3">
              <p className="text-sm text-text-secondary">{t("money.rules.hint")}</p>
              {active.length === 0 ? (
                <p className="text-sm text-text-secondary">{t("money.rules.no_active")}</p>
              ) : (
                <Table
                  caption={t("money.rules.title")}
                  columns={ACTIVE_COLUMNS}
                  rows={active.map((rule, index) => activeRow(rule, index, active))}
                />
              )}
              {inactive.length > 0 && (
                <>
                  <h3 className="text-sm font-semibold text-text-primary">{t("money.rules.inactive_title")}</h3>
                  <Table caption={t("money.rules.inactive_title")} columns={INACTIVE_COLUMNS} rows={inactive.map(inactiveRow)} />
                </>
              )}
            </div>
          );
        }}
      </Block>
      {switching !== null && (
        <ConfirmDialog
          open
          danger
          title={t("money.rules.deactivate_title", { name: switching.name })}
          text={t("money.rules.deactivate_text")}
          confirm={t("money.rules.deactivate_confirm")}
          keep={t("money.rules.keep")}
          sending={busy}
          error={switchError}
          onConfirm={() => void deactivate(switching)}
          onClose={() => setSwitching(null)}
        />
      )}
    </div>
  );
}
