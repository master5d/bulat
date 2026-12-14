import { useEffect, useState } from "react";

import { BlockFrame } from "../components/block";
import { t } from "../i18n/t";
import { cachedGet } from "./offline-cache";
import { dismissRejected, rejectedItems, type RejectedItem, taskAction } from "./queue";
import { isFeedbackItem, RejectedFeedbackCard } from "./rejected-feedback-card";
import { rejectedReason, rejectedWhen } from "./rejected-format";
import { useWorkerMe } from "./worker-me";

interface OrderInfo {
  number: string;
}

export function RejectedPage({ owner, workerId }: { owner: string; workerId?: string | null }) {
  const { me } = useWorkerMe();
  const [items, setItems] = useState<RejectedItem[]>([]);
  const [orders, setOrders] = useState<Record<string, OrderInfo>>({});

  const load = async () => {
    const all = await rejectedItems(owner);
    // A feedback has no worker_id: it is shown under its owner (the device), or it would hang in the count unseen.
    // A task action of a phone has no worker_id (the device is the worker); on a shared tablet it names the worker.
    const visible = workerId
      ? all.filter((item) => {
          if (isFeedbackItem(item)) return true;
          if (taskAction(item.path) !== null) return item.body.worker_id === undefined || item.body.worker_id === workerId;
          return item.body.worker_id === workerId;
        })
      : all;
    setItems(visible);
    const kind = owner.startsWith("tablet:") ? "tablet" : "worker";
    const ids = [...new Set(visible.filter((item) => !isFeedbackItem(item)).map((item) => String(item.body.order_id ?? "")))].filter(Boolean);
    const loaded = await Promise.all(ids.map(async (id) => {
      try {
        const result = await cachedGet<OrderInfo>(kind, `/worker/orders/${id}`, `order:${id}`);
        return [id, result.data] as const;
      } catch {
        return null;
      }
    }));
    setOrders(Object.fromEntries(loaded.filter((entry): entry is readonly [string, OrderInfo] => entry !== null)));
  };

  useEffect(() => {
    void load();
  }, [owner, workerId]);

  async function dismiss(id: string) {
    await dismissRejected(id);
    setItems((current) => current.filter((item) => item.id !== id));
  }

  return (
    <BlockFrame title={t("worker.rejected.title")}>
      {items.length === 0 ? (
        <p className="text-sm text-text-secondary">{t("worker.rejected.empty")}</p>
      ) : (
        <div className="flex flex-col gap-3">
          {items.map((item) => {
            if (isFeedbackItem(item)) {
              return <RejectedFeedbackCard key={item.id} item={item} onRemove={() => void dismiss(item.id)} />;
            }
            const section = me?.sections.find((candidate) => candidate.id === item.body.section_id);
            const when = rejectedWhen(item.body, me?.timezone ?? null);
            return (
              <div key={item.id} className="flex flex-col gap-2 rounded border border-outline bg-surface-panel p-3">
                <div className="flex items-start justify-between gap-3">
                  <div className="text-sm">
                    {taskAction(item.path) !== null ? (
                      <p>{t("worker.rejected.task_label")}</p>
                    ) : (
                      <>
                        <p>{orders[String(item.body.order_id ?? "")]?.number ?? t("worker.rejected.order_unknown")}</p>
                        <p className="text-text-secondary">{section?.name ?? t("worker.rejected.section_unknown")}</p>
                      </>
                    )}
                    <p className="text-text-secondary">{when}</p>
                  </div>
                  <button type="button" className="min-h-touch shrink-0 rounded border border-outline px-3 text-sm" onClick={() => void dismiss(item.id)}>
                    {t("worker.rejected.dismiss")}
                  </button>
                </div>
                <p role="alert" className="text-sm text-status-critical">
                  {rejectedReason(item)}
                </p>
              </div>
            );
          })}
        </div>
      )}
    </BlockFrame>
  );
}
