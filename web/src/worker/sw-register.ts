export function registerWorkerSw(onUpdate: (apply: () => void) => void): void {
  if (
    typeof window === "undefined" ||
    !window.isSecureContext ||
    typeof navigator === "undefined" ||
    !("serviceWorker" in navigator)
  ) {
    return;
  }

  const hadController = Boolean(navigator.serviceWorker.controller);
  let refreshing = false;
  navigator.serviceWorker.addEventListener("controllerchange", () => {
    if (hadController && !refreshing) {
      refreshing = true;
      window.location.reload();
    }
  });
  let registration: ServiceWorkerRegistration | undefined;
  const update = () => {
    void registration?.update();
  };
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") update();
  });
  const interval = window.setInterval(update, 60 * 60 * 1000);

  navigator.serviceWorker
    .register("/sw.js", { scope: "/w/", updateViaCache: "none" })
    .then((reg) => {
      registration = reg;
      const handleWaiting = (worker: ServiceWorker) => {
        onUpdate(() => {
          worker.postMessage({ type: "skip-waiting" });
        });
      };

      if (reg.waiting) {
        handleWaiting(reg.waiting);
        return;
      }

      reg.addEventListener("updatefound", () => {
        const installing = reg.installing;
        if (!installing) return;
        installing.addEventListener("statechange", () => {
          if (installing.state === "installed" && navigator.serviceWorker.controller) {
            handleWaiting(installing);
          }
        });
      });
    })
    .catch((err) => {
      window.clearInterval(interval);
      console.error("worker_sw_register_failed", err);
    });
}
