import { createContext, type ReactNode, useContext, useEffect, useRef, useState } from "react";

import { apiRequest } from "../api/client";
import { t } from "../i18n/t";
import { DemoBanner } from "./demo-banner";

const DemoModeContext = createContext(false);
const DEMO_KEY = "bulat.demo";
const RETRY_DELAYS = [5_000, 15_000, 60_000] as const;

function readCachedDemo(): boolean {
  try {
    return localStorage.getItem(DEMO_KEY) === "true";
  } catch {
    return false;
  }
}

function readHealthDemo(): Promise<boolean> {
  return apiRequest<{ demo?: unknown }>("/health").then((reply) => reply?.demo === true);
}

export function useDemoMode(): boolean {
  return useContext(DemoModeContext);
}

export function DemoModeProvider({ children }: { children: ReactNode }) {
  const [demo, setDemo] = useState(readCachedDemo);
  const initialHealth = useRef<Promise<boolean> | null>(null);

  useEffect(() => {
    let active = true;
    let lastStarted = 0;
    let lastApplied = 0;
    let retries = 0;
    let retryTimer: number | undefined;

    function clearRetry() {
      window.clearTimeout(retryTimer);
      retryTimer = undefined;
    }

    function applyHealth(request: Promise<boolean>) {
      const requestId = ++lastStarted;
      void request.then((enabled) => {
        if (!active || requestId <= lastApplied) return;
        lastApplied = requestId;
        clearRetry();
        retries = 0;
        try {
          localStorage.setItem(DEMO_KEY, String(enabled));
        } catch {
          // The live flag still applies when storage is unavailable.
        }
        setDemo(enabled);
      }, () => {
        if (!active || requestId <= lastApplied || retryTimer !== undefined) return;
        const delay = RETRY_DELAYS[Math.min(retries++, RETRY_DELAYS.length - 1)];
        retryTimer = window.setTimeout(refresh, delay);
      });
    }

    function refresh() {
      clearRetry();
      applyHealth(readHealthDemo());
    }
    // Share the read when StrictMode replays this effect.
    initialHealth.current ??= readHealthDemo();
    applyHealth(initialHealth.current);
    window.addEventListener("online", refresh);
    return () => {
      active = false;
      clearRetry();
      window.removeEventListener("online", refresh);
    };
  }, []);

  useEffect(() => {
    if (!demo) return;
    const { dataset } = document.documentElement;
    const previousTheme = dataset.theme;
    const previousTitle = document.title;
    dataset.theme = "demo";
    document.title = t("demo.title_prefix") + previousTitle;
    return () => {
      if (previousTheme === undefined) delete dataset.theme;
      else dataset.theme = previousTheme;
      document.title = previousTitle;
    };
  }, [demo]);

  return (
    <DemoModeContext.Provider value={demo}>
      {demo && <DemoBanner />}
      {children}
    </DemoModeContext.Provider>
  );
}
