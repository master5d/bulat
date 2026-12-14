import { Button } from "@desops/ui-kit/components/button";
import { Label } from "@desops/ui-kit/components/label";
import { Scan } from "lucide-react";
import {
  createContext,
  lazy,
  type ReactNode,
  Suspense,
  useContext,
  useEffect,
  useState,
} from "react";

import { ApiError, errorText } from "../api/client";
import { BlockFrame } from "../components/block";
import { TextInput } from "../components/text-input";
import { t } from "../i18n/t";
import { badgeHash } from "../qr/badge-hash";
import { parseWorkerLink } from "../qr/links";
import { openWorkerDb, promisifyRequest, waitTx } from "./db";
import { workerFetch } from "./worker-client";
import { type WorkerSummary } from "./hours-page";
import { useWorkerMe } from "./worker-me";

const QrScanner = lazy(() =>
  import("../qr/qr-scanner").then((m) => ({ default: m.QrScanner })),
);

export interface RosterEntry {
  worker_id: string;
  full_name: string;
  personnel_no: string;
  section_id: string;
  badge_hash: string | null;
  has_pin: boolean;
  scheme: string | null;
}

export interface ActiveWorker {
  id: string;
  full_name: string;
  personnel_no: string;
  section_id: string;
  scheme: string | null;
}

export interface KioskSessionContextValue {
  worker: ActiveWorker | null;
  summary: WorkerSummary | null;
  signIn: (w: ActiveWorker, summary?: WorkerSummary | null) => void;
  signOut: () => void;
}

const KioskSessionContext = createContext<KioskSessionContextValue | null>(null);

export function useKioskSession(): KioskSessionContextValue {
  const ctx = useContext(KioskSessionContext);
  if (!ctx) {
    throw new Error("useKioskSession must be used within KioskSessionProvider");
  }
  return ctx;
}

export function KioskSessionProvider({ children }: { children: ReactNode }) {
  const [worker, setWorker] = useState<ActiveWorker | null>(null);
  const [summary, setSummary] = useState<WorkerSummary | null>(null);

  const signIn = (w: ActiveWorker, s?: WorkerSummary | null) => {
    setWorker(w);
    setSummary(s ?? null);
  };

  const signOut = () => {
    setWorker(null);
    setSummary(null);
  };

  // 60-second inactivity auto-logout
  useEffect(() => {
    if (!worker) return;

    let timeoutId = setTimeout(() => {
      setWorker(null);
      setSummary(null);
    }, 60_000);

    const resetTimer = () => {
      clearTimeout(timeoutId);
      timeoutId = setTimeout(() => {
        setWorker(null);
        setSummary(null);
      }, 60_000);
    };

    window.addEventListener("pointerdown", resetTimer);
    window.addEventListener("keydown", resetTimer);

    return () => {
      clearTimeout(timeoutId);
      window.removeEventListener("pointerdown", resetTimer);
      window.removeEventListener("keydown", resetTimer);
    };
  }, [worker]);

  return (
    <KioskSessionContext.Provider value={{ worker, summary, signIn, signOut }}>
      {children}
    </KioskSessionContext.Provider>
  );
}

export function TabletLogin() {
  const { signIn } = useKioskSession();
  const { me } = useWorkerMe();
  const [isScanning, setIsScanning] = useState(false);
  const [personnelNo, setPersonnelNo] = useState("");
  const [pin, setPin] = useState("");
  const [error, setError] = useState<ApiError | null>(null);
  const [loading, setLoading] = useState(false);

  const isSecure = typeof window !== "undefined" && Boolean(window.isSecureContext);

  // Sync roster from server to IndexedDB on mount (if online) and on online event
  useEffect(() => {
    const syncRoster = async () => {
      try {
        const roster = await workerFetch<RosterEntry[]>("tablet", "/worker/tablet/roster");
        if (!Array.isArray(roster)) return;
        const db = await openWorkerDb();
        try {
          const tx = db.transaction("roster", "readwrite");
          const store = tx.objectStore("roster");
          store.clear();
          for (const item of roster) {
            store.put(item);
          }
          await waitTx(tx);
        } finally {
          db.close();
        }
      } catch (err: unknown) {
        if (!(err instanceof ApiError) || err.status !== 401) {
          console.error(err);
        }
      }
    };

    if (typeof window !== "undefined") {
      if (typeof navigator !== "undefined" && navigator.onLine) {
        void syncRoster();
      }
      window.addEventListener("online", syncRoster);
      return () => {
        window.removeEventListener("online", syncRoster);
      };
    }
  }, []);

  async function handleBadgeResult(text: string) {
    setError(null);
    const parsed = parseWorkerLink(text, window.location.origin);
    if (!parsed || parsed.kind !== "badge") {
      setError(new ApiError(400, "not_a_badge", null));
      return;
    }

    try {
      const hash = await badgeHash(parsed.secret);
      const db = await openWorkerDb();
      try {
        const tx = db.transaction("roster", "readonly");
        const all: RosterEntry[] = await promisifyRequest(tx.objectStore("roster").getAll());
        const match = all.find((r) => r.badge_hash === hash);
        if (match) {
          signIn({
            id: match.worker_id,
            full_name: match.full_name,
            personnel_no: match.personnel_no,
            section_id: match.section_id,
            scheme: match.scheme,
          }, null);
          setIsScanning(false);
        } else {
          setError(new ApiError(403, "badge_rejected", null));
        }
      } finally {
        db.close();
      }
    } catch {
      setError(new ApiError(403, "badge_rejected", null));
    }
  }

  async function handlePinSubmit(e: React.FormEvent) {
    e.preventDefault();
    setLoading(true);
    setError(null);

    try {
      const reply = await workerFetch<{
        worker: ActiveWorker;
        summary: WorkerSummary | null;
      }>("tablet", "/worker/tablet/pin", {
        method: "POST",
        json: {
          personnel_no: personnelNo.trim(),
          pin: pin.trim(),
        },
      });

      signIn(reply.worker, reply.summary);
      setPersonnelNo("");
      setPin("");
    } catch (err: unknown) {
      setPin("");
      if (err instanceof ApiError) {
        setError(err);
      } else {
        setError(new ApiError(0, "network_error", null));
      }
    } finally {
      setLoading(false);
    }
  }

  return (
    <main className="mx-auto mt-16 w-full max-w-md px-4">
      <BlockFrame title={t("worker.title")}>
        <div className="flex flex-col gap-6">
          {error && (
            <div role="alert" className="text-sm text-status-critical">
              {error.code === "not_a_badge"
                ? t("worker.kiosk.not_a_badge")
                : error.code === "pin_locked" && (error.detail as { until?: string })?.until && me?.timezone
                  ? t("errors.pin_locked_until", {
                      time: new Intl.DateTimeFormat("ru-RU", {
                        timeZone: me.timezone,
                        hour: "2-digit",
                        minute: "2-digit",
                      }).format(new Date((error.detail as { until: string }).until)),
                    })
                  : errorText(error)}
            </div>
          )}

          {/* Badge scan (secure context only) */}
          {isSecure && (
            <div className="flex flex-col gap-2">
              <Button
                type="button"
                variant="outline"
                onClick={() => setIsScanning((prev) => !prev)}
                className="w-full min-h-touch"
              >
                <Scan aria-hidden="true" className="mr-2 size-5" />
                {isScanning ? t("worker.stop_scan") : t("worker.scan_badge")}
              </Button>

              {isScanning && (
                <div className="mt-2 flex flex-col gap-2">
                  <Suspense fallback={null}>
                    <QrScanner
                      onResult={handleBadgeResult}
                      onError={(code) => setError(new ApiError(400, code, null))}
                    />
                  </Suspense>
                </div>
              )}
            </div>
          )}

          {/* PIN form (always present) */}
          <form onSubmit={handlePinSubmit} className="flex flex-col gap-4">
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="tablet-personnel-no">{t("worker.personnel_no")}</Label>
              <TextInput
                id="tablet-personnel-no"
                inputMode="text"
                autoComplete="off"
                value={personnelNo}
                onChange={(e) => setPersonnelNo(e.target.value)}
                required
                disabled={loading}
              />
            </div>

            <div className="flex flex-col gap-1.5">
              <Label htmlFor="tablet-pin">{t("worker.pin")}</Label>
              <TextInput
                id="tablet-pin"
                type="password"
                inputMode="numeric"
                autoComplete="off"
                value={pin}
                onChange={(e) => setPin(e.target.value)}
                required
                disabled={loading}
              />
            </div>

            <Button type="submit" disabled={loading} className="w-full min-h-touch">
              {t("worker.login")}
            </Button>
          </form>
        </div>
      </BlockFrame>
    </main>
  );
}
