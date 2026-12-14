import {
  createContext,
  type ReactNode,
  useCallback,
  useContext,
  useEffect,
  useState,
} from "react";

import { ApiError, apiFetch } from "../api/client";
import { type DeviceKind, getDeviceToken } from "./device-session";
import { cachedGet } from "./offline-cache";

export interface WorkerMeReply {
  kind: "worker" | "tablet" | "human";
  worker: {
    id: string;
    full_name: string;
    personnel_no: string;
    section_id: string;
    scheme: string | null;
  } | null;
  tablet: {
    id: string;
    label: string;
    section_id: string;
  } | null;
  today: string;
  timezone: string;
  sections: Array<{
    id: string;
    name: string;
    position: number;
  }>;
}

export interface WorkerMeContextValue {
  me: WorkerMeReply | null;
  error: ApiError | null;
  reload: () => Promise<void>;
}

const WorkerMeContext = createContext<WorkerMeContextValue | null>(null);

export function useWorkerMe(): WorkerMeContextValue {
  const ctx = useContext(WorkerMeContext);
  if (!ctx) {
    throw new Error("useWorkerMe must be used within WorkerMeProvider");
  }
  return ctx;
}

export function WorkerMeProvider({
  kind: propKind,
  children,
}: {
  kind?: DeviceKind;
  children: ReactNode;
}) {
  const [me, setMe] = useState<WorkerMeReply | null>(null);
  const [error, setError] = useState<ApiError | null>(null);

  const fetchMe = useCallback(async () => {
    const kind: DeviceKind | null =
      propKind ??
      (getDeviceToken("tablet")
        ? "tablet"
        : getDeviceToken("worker")
          ? "worker"
          : null);

    try {
      let reply: WorkerMeReply;
      let cached = false;

      if (kind) {
        const result = await cachedGet<WorkerMeReply>(kind, "/worker/me", "me");
        reply = result.data;
        cached = result.cached;

        if (cached && reply.kind !== kind) {
          setMe(null);
          setError(new ApiError(0, "network_error", null));
          return;
        }
      } else {
        if (typeof navigator !== "undefined" && navigator.onLine === false) {
          return;
        }
        reply = await apiFetch<WorkerMeReply>("/worker/me");
      }

      setMe(reply);
      setError(null);
    } catch (caught: unknown) {
      if (caught instanceof ApiError) {
        setError(caught);
      } else {
        setError(new ApiError(0, "network_error", null));
      }
    }
  }, [propKind]);

  useEffect(() => {
    fetchMe();
    const handleOnline = () => {
      void fetchMe();
    };
    const handleVisibility = () => {
      if (typeof document !== "undefined" && document.visibilityState === "visible") {
        void fetchMe();
      }
    };
    window.addEventListener("online", handleOnline);
    if (typeof document !== "undefined") {
      document.addEventListener("visibilitychange", handleVisibility);
    }
    return () => {
      window.removeEventListener("online", handleOnline);
      if (typeof document !== "undefined") {
        document.removeEventListener("visibilitychange", handleVisibility);
      }
    };
  }, [fetchMe]);

  return (
    <WorkerMeContext.Provider value={{ me, error, reload: fetchMe }}>
      {children}
    </WorkerMeContext.Provider>
  );
}
