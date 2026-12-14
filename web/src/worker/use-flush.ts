import { useEffect, useState } from "react";

import {
  type Channel,
  flush,
  pending,
  QUEUE_EVENT,
  rejectedItems,
  resetBackoff,
} from "./queue";
import { makeSender } from "./worker-client";

export function useFlush(
  owner: string | null,
  channel: Channel,
): {
  pending: number;
  rejected: number;
  online: boolean;
  sending: boolean;
} | null {
  const [online, setOnline] = useState<boolean>(() => {
    return typeof navigator !== "undefined" && typeof navigator.onLine === "boolean"
      ? navigator.onLine
      : true;
  });
  const [pendingCount, setPendingCount] = useState<number>(0);
  const [rejectedCount, setRejectedCount] = useState<number>(0);
  const [statusKnown, setStatusKnown] = useState(false);
  const [sending, setSending] = useState<boolean>(false);

  useEffect(() => {
    if (!owner) {
      setPendingCount(0);
      setRejectedCount(0);
      setStatusKnown(false);
      return;
    }

    let mounted = true;

    const updateCounts = async () => {
      try {
        const [p, r] = await Promise.all([pending(owner), rejectedItems(owner)]);
        if (mounted) {
          setPendingCount(p.filter((x) => x.channel === channel).length);
          setRejectedCount(r.filter((x) => x.channel === channel).length);
          setStatusKnown(true);
        }
      } catch (err) {
        if (mounted) setStatusKnown(false);
        console.error("worker_queue_status_failed", err);
      }
    };

    const runFlush = async () => {
      if (!mounted) return;
      const isOnline = typeof navigator !== "undefined" && typeof navigator.onLine === "boolean"
        ? navigator.onLine
        : true;
      if (!isOnline) {
        await updateCounts();
        return;
      }
      setSending(true);
      try {
        await flush({
          owner,
          channel,
          send: makeSender(channel),
          now: Date.now(),
        });
      } catch {
        // ignore
      } finally {
        if (mounted) {
          await updateCounts();
          setSending(false);
        }
      }
    };

    // Initial run
    runFlush();

    const handleOnline = async () => {
      setOnline(true);
      try {
        await resetBackoff(owner, channel, Date.now());
      } catch {
        // A failed reset must not prevent the normal online flush attempt.
      }
      await runFlush();
    };
    const handleOffline = () => {
      setOnline(false);
    };
    const handleVisibility = () => {
      if (typeof document !== "undefined" && document.visibilityState === "visible") {
        runFlush();
      }
    };
    const handleQueueEvent = () => {
      runFlush();
    };

    if (typeof window !== "undefined") {
      window.addEventListener("online", handleOnline);
      window.addEventListener("offline", handleOffline);
      window.addEventListener(QUEUE_EVENT, handleQueueEvent);
    }
    if (typeof document !== "undefined") {
      document.addEventListener("visibilitychange", handleVisibility);
    }

    const intervalId = setInterval(runFlush, 30_000);

    return () => {
      mounted = false;
      if (typeof window !== "undefined") {
        window.removeEventListener("online", handleOnline);
        window.removeEventListener("offline", handleOffline);
        window.removeEventListener(QUEUE_EVENT, handleQueueEvent);
      }
      if (typeof document !== "undefined") {
        document.removeEventListener("visibilitychange", handleVisibility);
      }
      clearInterval(intervalId);
    };
  }, [owner, channel]);

  if (!statusKnown) return null;
  return {
    pending: pendingCount,
    rejected: rejectedCount,
    online,
    sending,
  };
}
