import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router";

import { ApiError, apiRequest, errorText } from "../api/client";
import { BlockFrame } from "../components/block";
import { t } from "../i18n/t";
import { getDeviceToken, setDeviceToken } from "./device-session";

export function EnterPage() {
  const navigate = useNavigate();
  const [error, setError] = useState<ApiError | null>(null);
  const badgeRef = useRef<string | null>(null);
  const requestedRef = useRef(false);

  useEffect(() => {
    // 1. Read badge from hash once and immediately strip fragment from address bar
    if (badgeRef.current === null) {
      const hash = window.location.hash;
      badgeRef.current = hash.startsWith("#b=") ? hash.slice(3) : "";
      window.history.replaceState(null, "", "/w/");
    }

    // 2. Tablet kiosk device check
    if (getDeviceToken("tablet")) {
      navigate("/w/", { replace: true });
      return;
    }

    const badge = badgeRef.current;
    if (!badge) {
      setError(new ApiError(403, "badge_rejected", null));
      return;
    }

    // 3. Ensure single request per page even under StrictMode
    if (requestedRef.current) {
      return;
    }
    requestedRef.current = true;

    // 4. Authenticate with badge
    apiRequest<{
      token: string;
      expires_at: string;
      worker: unknown;
    }>("/worker/sign-in", {
      method: "POST",
      json: { badge },
    })
      .then((data) => {
        setDeviceToken("worker", data.token);
        navigate("/w/", { replace: true });
      })
      .catch((err: unknown) => {
        if (err instanceof ApiError) {
          setError(err);
        } else {
          setError(new ApiError(403, "badge_rejected", null));
        }
      });
  }, [navigate]);

  if (error) {
    return (
      <main className="mx-auto mt-16 w-full max-w-md px-4">
        <BlockFrame title={t("app.title")}>
          <div role="alert" className="text-sm text-status-critical">
            {errorText(error)}
          </div>
        </BlockFrame>
      </main>
    );
  }

  return (
    <main className="mx-auto mt-16 w-full max-w-md px-4">
      <BlockFrame title={t("app.title")}>
        <p role="status" className="text-sm text-text-secondary">
          {t("auth.checking")}
        </p>
      </BlockFrame>
    </main>
  );
}
