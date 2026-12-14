import { Button } from "@desops/ui-kit/components/button";
import { useState } from "react";
import { Route, Routes } from "react-router";

import { useApi } from "../../api/use-api";
import { useAuth } from "../../auth/auth-context";
import { ErrorLine } from "../../components/block";
import { Select } from "../../components/select";
import { Table, type TableColumn, type TableRow } from "../../components/table";
import { Tabs } from "../../components/tabs";
import { BadgePrintPage } from "../../credentials/badge-print";
import { IssueBadgeButton } from "../../credentials/issue-badge";
import { PinDialog } from "../../credentials/pin-dialog";
import { TabletsList } from "../../credentials/tablets-list";
import { t } from "../../i18n/t";
import { useFlush } from "../use-flush";
import { useShopDay } from "../use-shop-day";
import type { WorkerMeReply } from "../worker-me";
import { WorkerShell } from "../worker-shell";
import { BrigadeEntry } from "./brigade-entry";
import { DayApproval } from "./day-approval";
import { MasterRejectedPage } from "./master-rejected";
import { TaskAcceptance } from "./task-acceptance";

interface WorkerItem {
  id: string;
  full_name: string;
  personnel_no: string;
  section_id: string;
  archived_at: string | null;
  has_badge?: boolean;
  has_pin?: boolean;
}

type MasterTab = "brigade" | "day" | "credentials" | "tablets";

function MasterDashboard() {
  const { me } = useAuth();
  const workerMeApi = useApi<WorkerMeReply>("/worker/me");
  const workersApi = useApi<WorkerItem[]>("/workers");

  const [activeTab, setActiveTab] = useState<MasterTab>("brigade");
  const [dayReload, setDayReload] = useState(0);
  const [ownerSectionId, setOwnerSectionId] = useState<string | null>(null);
  const [pinWorker, setPinWorker] = useState<WorkerItem | null>(null);

  const sections = workerMeApi.data?.sections ?? [];
  const today = useShopDay(workerMeApi.data?.timezone ?? null);

  const activeSectionId =
    me?.role === "master"
      ? (me.section_id ?? sections[0]?.id ?? "")
      : (ownerSectionId ?? sections[0]?.id ?? "");

  const owner = me?.login ? `human:${me.login}` : null;
  const queue = useFlush(owner, "master");

  const tabItems = [
    { id: "brigade" as const, label: t("master.tabs.brigade") },
    { id: "day" as const, label: t("master.tabs.day") },
    { id: "credentials" as const, label: t("master.tabs.credentials") },
    { id: "tablets" as const, label: t("master.tabs.tablets") },
  ];

  const sectionWorkers = (workersApi.data ?? []).filter(
    (w) => w.section_id === activeSectionId && !w.archived_at,
  );

  const credentialsColumns: TableColumn[] = [
    { key: "full_name", label: t("settings.workers.full_name") },
    { key: "personnel_no", label: t("settings.workers.personnel_no") },
    { key: "badge", label: t("credentials.badge_status") },
    { key: "pin", label: t("credentials.pin_status") },
    { key: "actions", label: "" },
  ];

  const credentialsRows: TableRow[] = sectionWorkers.map((w) => ({
    id: w.id,
    full_name: w.full_name,
    personnel_no: w.personnel_no,
    badge: w.has_badge ? t("credentials.status_yes") : t("credentials.status_no"),
    pin: w.has_pin ? t("credentials.status_yes") : t("credentials.status_no"),
    actions: (
      <div className="flex items-center gap-2">
        <IssueBadgeButton
          worker={w}
          printPath="/w/master/badge"
          onIssued={workersApi.reload}
        />
        <Button
          type="button"
          size="sm"
          variant="outline"
          onClick={() => setPinWorker(w)}
        >
          {t("credentials.set_pin")}
        </Button>
      </div>
    ),
  }));

  return (
    <WorkerShell
      title={t("master.title")}
      status={queue}
      rejectedTo="/w/master/rejected"
    >
      <div className="mx-auto flex w-full max-w-4xl flex-col gap-6">
        {/* Section selection for owner */}
        {me?.role === "owner" && sections.length > 1 && (
          <div className="flex items-center gap-3 rounded-lg border border-outline bg-surface-panel p-3">
            <label htmlFor="owner-section" className="text-sm font-medium text-text-primary">
              {t("master.section")}:
            </label>
            <Select
              id="owner-section"
              value={activeSectionId}
              onChange={(e) => setOwnerSectionId(e.target.value)}
              className="max-w-xs"
            >
              {sections.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </Select>
          </div>
        )}

        {/* Tab navigation */}
        <div className="border-b border-outline pb-2">
          <Tabs
            items={tabItems}
            value={activeTab}
            onChange={(val) => setActiveTab(val)}
            label={t("master.title")}
          />
        </div>

        {/* Tab content */}
        <div>
          {!workerMeApi.data ? (
            <p className="text-sm text-text-secondary">{t("block.loading")}</p>
          ) : (
            <>
              {activeTab === "brigade" && (
                <BrigadeEntry
                  sectionId={activeSectionId}
                  today={today}
                  login={me?.login ?? undefined}
                />
              )}

              {activeTab === "day" && (
                <div className="flex flex-col gap-6">
                  <TaskAcceptance sectionId={activeSectionId} today={today} onAccepted={() => setDayReload((n) => n + 1)} />
                  <DayApproval
                    sectionId={activeSectionId}
                    today={today}
                    reloadKey={dayReload}
                  />
                </div>
              )}

              {activeTab === "credentials" && (
                <div className="flex flex-col gap-4">
                  {workersApi.loading && <p className="text-sm text-text-secondary">{t("block.loading")}</p>}
                  {workersApi.error && <ErrorLine error={workersApi.error} onRetry={workersApi.reload} />}

                  {!workersApi.loading && sectionWorkers.length === 0 && (
                    <p className="text-sm text-text-secondary">{t("credentials.empty")}</p>
                  )}

                  {sectionWorkers.length > 0 && (
                    <Table columns={credentialsColumns} rows={credentialsRows} />
                  )}

                  <PinDialog
                    worker={pinWorker}
                    open={pinWorker !== null}
                    onClose={() => setPinWorker(null)}
                    onDone={() => {
                      setPinWorker(null);
                      workersApi.reload();
                    }}
                  />
                </div>
              )}

              {activeTab === "tablets" && (
                <TabletsList sectionId={activeSectionId} />
              )}
            </>
          )}
        </div>
      </div>
    </WorkerShell>
  );
}

export function MasterApp() {
  return (
    <Routes>
      <Route path="badge" element={<BadgePrintPage />} />
      <Route path="rejected" element={<MasterRejectedPage />} />
      <Route path="*" element={<MasterDashboard />} />
    </Routes>
  );
}
