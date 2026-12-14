import { Button } from "@desops/ui-kit/components/button";
import { useContext, useEffect, useState } from "react";
import { useLocation, useNavigate } from "react-router";

import { t } from "../i18n/t";
import { InShellContext } from "../auth/require-role";
import { badgeLink } from "../qr/links";
import { QrCode } from "../qr/qr-code";

interface BadgePrintState {
  secret: string;
  worker: {
    full_name: string;
    personnel_no: string;
  };
  origin: string;
}

export function BadgePrintPage() {
  const location = useLocation();
  const navigate = useNavigate();
  const inShell = useContext(InShellContext);

  const [badgeData] = useState<BadgePrintState | null>(() => {
    const s = location.state as Partial<BadgePrintState> | null;
    if (s?.secret && s?.worker && s?.origin) {
      return {
        secret: s.secret,
        worker: s.worker,
        origin: s.origin,
      };
    }
    return null;
  });

  useEffect(() => {
    if (location.state !== null) {
      navigate(location.pathname, { replace: true, state: null });
    }
  }, [location.pathname, location.state, navigate]);

  if (!badgeData) {
    const content = (
        <p className="text-sm text-text-secondary">{t("credentials.badge_shown")}</p>
    );
    return inShell
      ? <div className="mx-auto mt-16 w-full max-w-md px-4">{content}</div>
      : <main className="mx-auto mt-16 w-full max-w-md px-4">{content}</main>;
  }

  const url = badgeLink(badgeData.origin, badgeData.secret);

  const content = (
      <div className="flex w-full flex-col items-center rounded-2xl border border-outline bg-surface-panel p-6 shadow-sm">
        <h1 className="mb-4 text-center text-lg font-semibold text-text-primary">
          {t("credentials.badge_title")}
        </h1>

        {/* The QR is the badge itself: a screenshot for feedback paints it over. */}
        <div className="mb-4 flex size-64 items-center justify-center p-2" data-feedback-mask="">
          <QrCode text={url} label={t("credentials.badge_title")} />
        </div>

        <div className="mb-2 text-center">
          <p className="text-base font-medium text-text-primary">
            {badgeData.worker.full_name}
          </p>
          <p className="text-sm text-text-secondary">
            {t("worker.personnel_no")}: {badgeData.worker.personnel_no}
          </p>
        </div>

        <p className="mb-6 break-all text-center text-dense text-text-secondary">
          {t("credentials.badge_address", { url: badgeData.origin })}
        </p>

        <Button
          type="button"
          onClick={() => window.print()}
          className="w-full"
        >
          {t("credentials.print")}
        </Button>
      </div>
  );
  return inShell
    ? <div className="mx-auto mt-8 flex w-full max-w-md flex-col items-center gap-6 px-4">{content}</div>
    : <main className="mx-auto mt-8 flex w-full max-w-md flex-col items-center gap-6 px-4">{content}</main>;
}
