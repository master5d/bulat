import { Button } from "@desops/ui-kit/components/button";
import { useEffect, useState } from "react";

import { ApiError, apiFetch } from "../api/client";
import { useApi } from "../api/use-api";
import { ErrorLine } from "../components/block";
import { ConfirmDialog } from "../components/confirm-dialog";
import { Table, type TableColumn, type TableRow } from "../components/table";
import { t } from "../i18n/t";
import { formatDateWithYear } from "../lib/format";
import { shopDay } from "../worker/shop-day";
import type { WorkerMeReply } from "../worker/worker-me";

export interface TabletItem {
  id: string;
  label: string;
  section_id: string;
  created_at: string;
  expires_at: string;
  revoked_at: string | null;
}

export interface TabletsListProps {
  sectionId?: string | null;
}

export function TabletsList({ sectionId = null }: TabletsListProps) {
  const tabletsApi = useApi<TabletItem[]>("/tablets");
  const workerMeApi = useApi<WorkerMeReply>("/worker/me");
  const [tablets, setTablets] = useState<TabletItem[]>([]);
  const [revoking, setRevoking] = useState<TabletItem | null>(null);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);

  useEffect(() => {
    if (tabletsApi.data) {
      setTablets(tabletsApi.data);
    }
  }, [tabletsApi.data]);

  const handleRevokeConfirm = async () => {
    if (!revoking) return;
    setSending(true);
    setError(null);
    try {
      const updated = await apiFetch<TabletItem>(`/tablets/${revoking.id}/revoke`, {
        method: "POST",
      });
      setTablets((prev) =>
        prev.map((tab) => (tab.id === revoking.id ? { ...tab, revoked_at: updated.revoked_at } : tab)),
      );
      setRevoking(null);
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err);
      } else {
        setError(new ApiError(0, "network_error", null));
      }
    } finally {
      setSending(false);
    }
  };

  const filtered = tablets.filter((t) => (sectionId ? t.section_id === sectionId : true));
  const timezone = workerMeApi.data?.timezone ?? "UTC";
  const sectionNames = new Map((workerMeApi.data?.sections ?? []).map((section) => [section.id, section.name]));

  const getStatusText = (tab: TabletItem) => {
    if (tab.revoked_at !== null) return t("credentials.tablet_revoked");
    if (new Date(tab.expires_at) < new Date()) return t("credentials.tablet_expired");
    return t("credentials.tablet_active");
  };

  const columns: TableColumn[] = [
    { key: "label", label: t("credentials.tablets.label") },
    { key: "section", label: t("credentials.tablets.section") },
    { key: "created_at", label: t("credentials.tablets.registered") },
    { key: "expires_at", label: t("credentials.tablets.expires") },
    { key: "status", label: t("credentials.tablets.status") },
    { key: "actions", label: "" },
  ];

  const rows: TableRow[] = filtered.map((tab) => ({
    id: tab.id,
    label: tab.label,
    section: sectionNames.get(tab.section_id) ?? tab.section_id,
    created_at: formatDateWithYear(shopDay(timezone, Date.parse(tab.created_at))),
    expires_at: formatDateWithYear(shopDay(timezone, Date.parse(tab.expires_at))),
    status: getStatusText(tab),
    actions: tab.revoked_at === null && (
      <Button
        type="button"
        size="sm"
        variant="ghost"
        onClick={() => {
          setError(null);
          setRevoking(tab);
        }}
      >
        {t("credentials.tablet_revoke")}
      </Button>
    ),
  }));

  return (
    <div className="flex flex-col gap-4">
      {tabletsApi.loading && <p className="text-sm text-text-secondary">{t("block.loading")}</p>}
      {tabletsApi.error && <ErrorLine error={tabletsApi.error} onRetry={tabletsApi.reload} />}

      {!tabletsApi.loading && filtered.length === 0 && (
        <p className="text-sm text-text-secondary">{t("credentials.tablets_empty")}</p>
      )}

      {filtered.length > 0 && <Table columns={columns} rows={rows} />}

      <ConfirmDialog
        open={revoking !== null}
        title={t("credentials.tablet_revoke_title")}
        text={t("credentials.tablet_revoke_warning")}
        confirm={t("credentials.tablet_revoke_confirm")}
        keep={t("credentials.tablet_revoke_keep")}
        danger
        sending={sending}
        error={error}
        onConfirm={handleRevokeConfirm}
        onClose={() => !sending && setRevoking(null)}
      />
    </div>
  );
}
