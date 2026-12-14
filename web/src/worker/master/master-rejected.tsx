import { Link } from "react-router";
import { useEffect, useState } from "react";

import { BlockFrame } from "../../components/block";
import { useApi } from "../../api/use-api";
import { useAuth } from "../../auth/auth-context";
import { t } from "../../i18n/t";
import { dismissRejected, rejectedItems, type RejectedItem } from "../queue";
import { isFeedbackItem, RejectedFeedbackCard } from "../rejected-feedback-card";
import { rejectedReason, rejectedWhen } from "../rejected-format";
import { useFlush } from "../use-flush";
import type { WorkerMeReply } from "../worker-me";
import { WorkerShell } from "../worker-shell";

interface WorkerInfo { id: string; full_name: string; section_id: string; }
interface OrderInfo { id: string; number: string; }

export function MasterRejectedPage() {
  const { me } = useAuth();
  const owner = me?.login ? `human:${me.login}` : null;
  const status = useFlush(owner, "master");
  const meApi = useApi<WorkerMeReply>("/worker/me");
  const workersApi = useApi<WorkerInfo[]>("/workers");
  const ordersApi = useApi<OrderInfo[]>("/worker/orders");
  const [items, setItems] = useState<RejectedItem[]>([]);

  useEffect(() => {
    if (!owner) return;
    void rejectedItems(owner).then((all) => setItems(all.filter((item) => item.channel === "master")));
  }, [owner, status?.rejected]);

  const sections = new Map((meApi.data?.sections ?? []).map((section) => [section.id, section.name]));
  const workers = new Map((workersApi.data ?? []).map((worker) => [worker.id, worker]));
  const orders = new Map((ordersApi.data ?? []).map((order) => [order.id, order.number]));

  async function dismiss(id: string) {
    await dismissRejected(id);
    setItems((current) => current.filter((item) => item.id !== id));
  }

  return (
    <WorkerShell title={t("master.title")} status={status} rejectedTo="/w/master/rejected">
      <div className="mx-auto flex w-full max-w-4xl flex-col gap-4">
        <Link to="/w/master" className="text-sm text-primary underline">{t("master.rejected.back")}</Link>
        <BlockFrame title={t("worker.rejected.title")}>
          {items.length === 0 ? <p className="text-sm text-text-secondary">{t("worker.rejected.empty")}</p> : (
            <div className="flex flex-col gap-3">
              {items.map((item) => {
                if (isFeedbackItem(item)) {
                  return <RejectedFeedbackCard key={item.id} item={item} onRemove={() => void dismiss(item.id)} />;
                }
                const worker = workers.get(String(item.body.worker_id ?? ""));
                const section = sections.get(String(item.body.section_id ?? ""));
                return (
                  <div key={item.id} className="flex flex-col gap-2 rounded border border-outline bg-surface-panel p-3">
                    <div className="flex items-start justify-between gap-3">
                      <div className="text-sm">
                        <p>{orders.get(String(item.body.order_id ?? "")) ?? t("worker.rejected.order_unknown")}</p>
                        <p>{worker?.full_name ?? t("master.rejected.worker_unknown")}</p>
                        <p className="text-text-secondary">{section ?? t("worker.rejected.section_unknown")}</p>
                        <p className="text-text-secondary">{rejectedWhen(item.body, meApi.data?.timezone ?? null)}</p>
                      </div>
                      <button type="button" className="min-h-touch shrink-0 rounded border border-outline px-3 text-sm" onClick={() => void dismiss(item.id)}>{t("worker.rejected.dismiss")}</button>
                    </div>
                    <p role="alert" className="text-sm text-status-critical">{rejectedReason(item)}</p>
                  </div>
                );
              })}
            </div>
          )}
        </BlockFrame>
      </div>
    </WorkerShell>
  );
}
