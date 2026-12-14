import { Alert } from "@desops/ui-kit/components/alert";

import { t } from "../i18n/t";

export function DemoBanner() {
  return (
    <Alert
      role="status"
      className="rounded-none border-0 bg-primary px-4 py-2 text-center text-sm font-semibold text-on-primary"
    >
      {t("demo.banner")}
    </Alert>
  );
}
