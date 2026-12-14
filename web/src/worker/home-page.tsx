import { Clock, Play, QrCode } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";

import { ApiError, errorText } from "../api/client";
import { BlockFrame } from "../components/block";
import { t } from "../i18n/t";
import { formatDuration, formatQuantity } from "../lib/format";
import { cachedGet } from "./offline-cache";
import { TasksBlock } from "./tasks-block";
import { elapsedMs, type Timer, timersOf } from "./timers";

export interface WorkerOrderSection {
  section_id: string;
  name: string;
  position: number;
  unit: string | null;
  planned_quantity: string | null;
  completed: boolean;
}

export interface WorkerOrder {
  id: string;
  number: string;
  title: string;
  mass_t: string | null;
  status: string;
  sections: WorkerOrderSection[];
}

export interface HomePageProps {
  channel: "worker" | "tablet";
  owner: string;
  workerId: string;
  sectionFilter?: string | null;
  scheme?: string | null;
}

export function HomePage({ channel, owner, workerId, sectionFilter, scheme }: HomePageProps) {
  const [orders, setOrders] = useState<WorkerOrder[]>([]);
  const [timers, setTimers] = useState<Timer[]>([]);
  const [now, setNow] = useState(Date.now());
  const [ordersError, setOrdersError] = useState<ApiError | null>(null);

  const requestedOrdersRef = useRef<Set<string>>(new Set());

  useEffect(() => {
    let mounted = true;
    const loadOrders = () => {
      cachedGet<WorkerOrder[]>(channel, "/worker/orders", "orders")
        .then(({ data }) => {
          if (mounted && Array.isArray(data)) {
            setOrders(data);
            setOrdersError(null);
          }
        })
        .catch((err: unknown) => {
          if (mounted) {
            if (err instanceof ApiError) {
              setOrdersError(err);
            } else {
              setOrdersError(new ApiError(0, "network_error", null));
            }
          }
        });
    };

    loadOrders();
    window.addEventListener("online", loadOrders);

    void timersOf(owner, workerId).then((all) => {
      if (!mounted) return;
      const sorted = [...all].sort((a, b) => {
        const aRunning = a.segments.length > 0 && a.segments[a.segments.length - 1]?.end === null;
        const bRunning = b.segments.length > 0 && b.segments[b.segments.length - 1]?.end === null;
        if (aRunning && !bRunning) return -1;
        if (!aRunning && bRunning) return 1;
        return 0;
      });
      setTimers(sorted);
    });

    const interval = setInterval(() => {
      setNow(Date.now());
    }, 1000);

    return () => {
      mounted = false;
      window.removeEventListener("online", loadOrders);
      clearInterval(interval);
    };
  }, [channel, owner, workerId]);

  const ordersMap = new Map<string, WorkerOrder>();
  for (const o of orders) {
    ordersMap.set(o.id, o);
  }

  useEffect(() => {
    const knownIds = new Set(orders.map((o) => o.id));
    timers.forEach((timer) => {
      if (!knownIds.has(timer.orderId) && !requestedOrdersRef.current.has(timer.orderId)) {
        requestedOrdersRef.current.add(timer.orderId);
        void cachedGet<WorkerOrder>(channel, `/worker/orders/${timer.orderId}`, `order:${timer.orderId}`)
          .then(({ data }) => {
            if (data) {
              setOrders((prev) => (prev.some((o) => o.id === data.id) ? prev : [...prev, data]));
            }
          })
          .catch(() => {});
      }
    });
  }, [channel, timers, orders]);

  const displayedOrders = sectionFilter ? orders.filter(o => o.sections.some(s => s.section_id === sectionFilter)) : orders;

  return (
    <div className="flex flex-col gap-6">
      <TasksBlock channel={channel} owner={owner} workerId={workerId} scheme={scheme} />

      {/* Active Timers */}
      {timers.length > 0 && (
        <BlockFrame title={t("worker.home.timers")}>
          <div className="flex flex-col gap-3">
            {timers.map((timer) => {
              const last = timer.segments[timer.segments.length - 1];
              const isRunning = last !== undefined && last.end === null;
              const order = ordersMap.get(timer.orderId);
              const orderLabel = order ? `№ ${order.number}` : timer.orderId;
              const elapsed = formatDuration(elapsedMs(timer, now));

              return (
                <Link
                  key={timer.key}
                  to={`/w/o/${timer.orderId}`}
                  className="flex min-h-touch items-center justify-between rounded border border-outline bg-surface-panel p-3 hover:bg-surface-subtle"
                >
                  <div className="flex items-center gap-3">
                    <Clock
                      aria-hidden="true"
                      className={`size-5 ${isRunning ? "text-status-good" : "text-text-secondary"}`}
                    />
                    <div>
                      <p className="font-semibold text-text-primary">{orderLabel}</p>
                      <p className="text-dense text-text-secondary">
                        {isRunning ? t("worker.home.timer_running") : t("worker.home.timer_paused")}
                      </p>
                    </div>
                  </div>
                  <span className="font-mono text-xl font-medium tabular-nums text-text-primary">
                    {elapsed}
                  </span>
                </Link>
              );
            })}
          </div>
        </BlockFrame>
      )}

      {/* QR hint */}
      <div className="flex items-center gap-3 rounded border border-outline bg-surface-panel p-4">
        <QrCode aria-hidden="true" className="size-6 shrink-0 text-primary" />
        <p className="text-sm text-text-secondary">{t("worker.home.scan_hint")}</p>
      </div>

      {/* Active Orders List */}
      <BlockFrame title={t("worker.home.orders")}>
        {ordersError && ordersError.status !== 0 ? (
          <div role="alert" className="text-sm text-status-critical">
            {errorText(ordersError)}
          </div>
        ) : displayedOrders.length === 0 ? (
          <p className="text-sm text-text-secondary">
            {ordersError?.status === 0
              ? t("worker.home.orders_offline")
              : t("worker.home.no_orders")}
          </p>
        ) : (
          <div className="flex flex-col gap-2">
            {displayedOrders.map((ord) => (
              <Link
                key={ord.id}
                to={`/w/o/${ord.id}`}
                className="flex min-h-touch items-center justify-between rounded border border-outline bg-surface-panel px-4 py-3 hover:bg-surface-subtle"
              >
                <div>
                  <p className="font-medium text-text-primary">
                    № {ord.number} · {ord.title}
                  </p>
                  {ord.mass_t && (
                    <p className="text-dense text-text-secondary">
                      {t("worker.timer.mass", { mass: formatQuantity(ord.mass_t) })}
                    </p>
                  )}
                </div>
                <Play aria-hidden="true" className="size-5 text-text-secondary" />
              </Link>
            ))}
          </div>
        )}
      </BlockFrame>
    </div>
  );
}
