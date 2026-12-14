import { Lock } from "lucide-react";
import { useState } from "react";

import { type ApiError, apiFetch } from "../api/client";
import { useApi } from "../api/use-api";
import { Block, ErrorLine } from "../components/block";
import { asApiError } from "../components/field-error";
import { StatusBadge, type StatusTone } from "../components/status-badge";
import { Table, type TableColumn } from "../components/table";
import { Tabs } from "../components/tabs";
import { Tooltip } from "../components/tooltip";
import { hasKey, t } from "../i18n/t";

// A row of GET /actions, in the order of the name. never is the number of a "never" class or null; stage is 0–2, or
// null for an action that is not for agents (roles say which people may take it).
type Action = {
  name: string;
  title: string;
  risk: string;
  never: number | null;
  roles: string[];
  agent: boolean;
  stage: number | null;
};

// The stage switch: the ids of Tabs are strings, the index in STAGES is the stage.
const STAGES = ["0", "1", "2"] as const;
type StageId = (typeof STAGES)[number];
// A "never" action does not go above stage 1 (the server refuses with never_above_stage_1): its switch has no 2.
const UP_TO_ONE: readonly StageId[] = ["0", "1"];

const RISK_TONES: Record<string, StatusTone> = { low: "good", medium: "warning", high: "serious" };

const COLUMNS: TableColumn[] = [
  { key: "title", label: t("autonomy.action") },
  { key: "name", label: t("autonomy.code") },
  { key: "risk", label: t("autonomy.risk") },
  { key: "stage", label: t("autonomy.stage") },
];

// The risk is color, icon and words together (StatusBadge); a risk the cockpit has no words for is shown as it came.
function RiskBadge({ risk }: { risk: string }) {
  const key = `autonomy.risk.${risk}`;
  return <StatusBadge tone={RISK_TONES[risk] ?? "neutral"} label={hasKey(key) ? t(key) : risk} />;
}

function neverText(never: number): string {
  const key = `autonomy.never_class.${never}`;
  return hasKey(key)
    ? t("autonomy.never_why", { class: never, reason: t(key) })
    : t("autonomy.never_unknown", { class: never });
}

// The lock of a "never" action: the Lock icon with the words of autonomy.never, the class in a hint; not a color alone.
function NeverLock({ never }: { never: number }) {
  return (
    <Tooltip content={neverText(never)}>
      <span className="inline-flex items-center gap-1 text-sm text-text-secondary">
        <Lock aria-hidden="true" className="size-4 shrink-0" />
        <span>{t("autonomy.never")}</span>
      </span>
    </Tooltip>
  );
}

// An action that is not for agents has no switch, only words; a "never" action switches between 0 and 1 and shows the
// lock instead of 2. A choice of the switch is a write to the server, so its arrows only move the focus (manual
// activation): the stage changes by a click, Enter or Space.
function StageCell({ action, onChange }: { action: Action; onChange: (stage: number) => void }) {
  if (action.stage === null) {
    return <span className="text-sm text-text-secondary">{t("autonomy.not_for_agents")}</span>;
  }
  const value = STAGES[action.stage];
  if (value === undefined) return <span className="font-mono">{action.stage}</span>;
  const ids = action.never === null ? STAGES : UP_TO_ONE;
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Tabs
        label={t("autonomy.stage_for", { title: action.title })}
        items={ids.map((id) => ({ id, label: t(`autonomy.stage.${id}`) }))}
        value={value}
        onChange={(id) => onChange(STAGES.indexOf(id))}
        activation="manual"
      />
      {action.never !== null && <NeverLock never={action.never} />}
    </div>
  );
}

// The autonomy of the agent: the stage of every action from GET /actions, changed by PUT /actions/{name}/stage
// {stage}. Whatever the answer, the actions are read again: the server keeps the stages. A refusal (422
// never_above_stage_1, action_not_for_agents, 404 unknown_action) is said in words above the table.
export function AutonomyTab() {
  const actions = useApi<Action[]>("/actions");
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<ApiError | null>(null);
  const [saved, setSaved] = useState<string | null>(null);

  async function change(action: Action, stage: number) {
    if (busy || stage === action.stage) return;
    setBusy(true);
    setFailure(null);
    setSaved(null);
    try {
      await apiFetch(`/actions/${encodeURIComponent(action.name)}/stage`, { method: "PUT", json: { stage } });
      setSaved(t("autonomy.saved", { title: action.title, stage }));
    } catch (caught) {
      setFailure(asApiError(caught));
    } finally {
      setBusy(false);
      actions.reload();
    }
  }

  // Only the first read says "loading": while the table is read again after a change it stays in place, so the switch
  // keeps the focus and the rows do not jump.
  const state = { ...actions, loading: actions.loading && actions.data === null };
  return (
    <div className="flex flex-col gap-4">
      {failure !== null && <ErrorLine error={failure} />}
      <Block title={t("autonomy.title")} state={state} empty={(data) => data.length === 0} emptyText={t("autonomy.empty")}>
        {(data) => (
          <div className="flex flex-col gap-3">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <p className="text-sm text-text-secondary">{t("autonomy.hint")}</p>
              <p role="status" className="text-sm text-text-primary">
                {busy ? t("autonomy.sending") : (saved ?? "")}
              </p>
            </div>
            <Table
              caption={t("autonomy.title")}
              columns={COLUMNS}
              rows={data.map((action) => ({
                title: action.title,
                name: <span className="font-mono">{action.name}</span>,
                risk: <RiskBadge risk={action.risk} />,
                stage: <StageCell action={action} onChange={(stage) => void change(action, stage)} />,
              }))}
            />
          </div>
        )}
      </Block>
    </div>
  );
}
