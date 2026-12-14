import { TriangleAlert } from "lucide-react";
import { Link } from "react-router";
import { useApi } from "../api/use-api";
import { ErrorLine } from "../components/block";
import { StatusBadge } from "../components/status-badge";
import { hasKey, t } from "../i18n/t";

type Item = { code: string; scope: "shop" | "legal_entity"; entity_id: string | null; entity_name: string | null; missing: string[] };
// warnings (план 40): what the shop lacks but still issues offers with; absent in older server answers.
type Report = { ready: boolean; items: Item[]; warnings?: Item[] };
const destinations: Record<string, string> = {
  tariffs_empty: "/settings?tab=tariffs",
  operations_empty: "/settings?tab=quote-operations",
  material_rules_empty: "/settings?tab=materials",
};
export function ReadinessBlock() {
  const report = useApi<Report>("/settings/offer-readiness");
  if (report.error) return <ErrorLine error={report.error} onRetry={report.reload} />;
  if (!report.data) return null;
  const warnings = report.data.warnings ?? [];
  return <section aria-label={t("readiness.title")} className="flex flex-col gap-2 rounded-lg border border-surface-variant bg-surface p-4 text-dense">
    {report.data.ready && <StatusBadge tone="good" label={t("readiness.ready")} />}
    {!report.data.ready && <>
      <StatusBadge tone="warning" label={t("readiness.missing")} />
      <ul className="flex flex-col">{report.data.items.map((item, index) => {
        const codeKey = `readiness.code.${item.code}`;
        const legal = item.scope === "legal_entity";
        return <li key={`${item.code}-${item.entity_id ?? index}`} className="flex flex-wrap items-start justify-between gap-2 border-t border-surface-variant py-2">
          <div>
            <span className="font-medium">{hasKey(codeKey) ? t(codeKey) : t("readiness.unknown_code", { code: item.code })}</span>
            {legal && <div className="text-text-secondary">{item.entity_name}</div>}
            {legal && item.missing.length > 0 && <>
              <p className="mt-1 text-text-secondary">{t("readiness.missing_fields")}</p>
              <ul className="flex flex-wrap gap-x-3 gap-y-1">{item.missing.map((field) => {
                const key = `offer.missing.field.${field}`;
                return <li key={field}>{hasKey(key) ? t(key) : t("readiness.unknown_field", { code: field })}</li>;
              })}</ul>
            </>}
          </div>
          <Link className="text-primary underline underline-offset-2" to={legal ? "/settings?tab=requisites" : Object.hasOwn(destinations, item.code) ? destinations[item.code]! : "/settings"}>
            {t(legal ? "readiness.open_settings" : "readiness.set_settings")}
          </Link>
        </li>;
      })}</ul>
    </>}
    {warnings.length > 0 &&
      <ul aria-label={t("readiness.warnings")} className="flex flex-col">{warnings.map((item, index) => {
        const key = `readiness.warning.${item.code}`;
        return <li key={`${item.code}-${item.entity_id ?? index}`} className="flex items-start gap-2 border-t border-surface-variant py-2">
          <TriangleAlert aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-status-warning" />
          <span>{hasKey(key) ? t(key) : t("readiness.warning.unknown", { code: item.code })}{item.entity_name ? ` — ${item.entity_name}` : ""}</span>
        </li>;
      })}</ul>}
  </section>;
}
