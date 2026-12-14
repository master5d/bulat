import { useApi } from "../api/use-api";
import { Block } from "../components/block";
import { StatusBadge, type StatusTone } from "../components/status-badge";
import { Table } from "../components/table";
import { Tooltip } from "../components/tooltip";
import { hasKey, t } from "../i18n/t";
import { formatPercent, formatRub, parseKopecks } from "../lib/format";

export type Labor = { wages: string; charges: string; overhead: string; total: string };
export type SectionState = "not_started" | "in_progress" | "done";

export type SectionEconomics = {
  section_id: string;
  state: SectionState;
  readiness: string | null;
  method: string;
  estimate: Labor | null;
  fact: Labor | null;
  forecast: Labor | null;
};

export type OrderEconomics = {
  price_net: string;
  sections: SectionEconomics[];
  estimate_total: string;
  fact_total: string | null;
  forecast_total: string;
  margin_estimate: string;
  margin_fact: string | null;
  margin_forecast: string;
};

type ShopSection = { id: string; name: string; position: number };

const STATE_TONE: Record<SectionState, StatusTone> = {
  not_started: "neutral",
  in_progress: "neutral",
  done: "good",
};

// Tables show money with kopecks (D6); the client only formats the server strings.
export function money(value: string): string {
  return formatRub(parseKopecks(value), { kopecks: true });
}

function methodText(method: string): string {
  const key = `forecast.method.${method}`;
  return hasKey(key) ? t(key) : t("forecast.method_unknown", { method });
}

function isNegative(value: string): boolean {
  return parseKopecks(value) < 0n;
}

export function NegativeBadge() {
  return <StatusBadge tone="critical" label={t("economics.negative")} />;
}

function Margin({ label, value, flag }: { label: string; value: string; flag: boolean }) {
  return (
    <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm text-text-primary">
      <span className="text-text-secondary">{label}</span>
      <span className="font-mono tabular-nums">{money(value)}</span>
      {flag && isNegative(value) && <NegativeBadge />}
    </p>
  );
}

// Section rows follow the shop order of /sections; a section the shop list does not know goes last, by its id.
function ordered(list: SectionEconomics[], shop: ShopSection[]): SectionEconomics[] {
  const rank = new Map(shop.map((section, index) => [section.id, index]));
  const known = (id: string) => rank.get(id) ?? Number.MAX_SAFE_INTEGER;
  return [...list].sort((a, b) => known(a.section_id) - known(b.section_id) || a.section_id.localeCompare(b.section_id));
}

// Estimate / fact / forecast by section. A missing fact is said in words, never as a zero or a dash; the forecast
// method sits in a hint on the forecast value; a negative margin gets the critical badge.
export function EconomicsBlock({ orderId, on }: { orderId: string; on: string | null }) {
  const query = on === null ? "" : `?on=${on}`;
  const economics = useApi<OrderEconomics>(`/orders/${orderId}/economics${query}`);
  const shop = useApi<ShopSection[]>("/sections");
  // Without /sections the rows keep the server order and show the section id: the economics stays readable.
  const state = { ...economics, loading: economics.loading || shop.loading };
  const names = new Map((shop.data ?? []).map((section) => [section.id, section.name]));

  return (
    <section aria-label={t("economics.title")} className="min-w-0">
      <Block
        title={t("economics.title")}
        state={state}
        empty={(data) => data.sections.length === 0}
        emptyText={t("economics.empty")}
      >
        {(data) => (
          <div className="flex flex-col gap-3">
            <Table
              caption={t("economics.title")}
              columns={[
                { key: "section", label: t("economics.section") },
                { key: "state", label: t("economics.state") },
                { key: "readiness", label: t("economics.readiness"), numeric: true },
                { key: "estimate", label: t("economics.estimate"), numeric: true },
                { key: "fact", label: t("economics.fact"), numeric: true },
                { key: "forecast", label: t("economics.forecast"), numeric: true },
              ]}
              rows={[
                ...ordered(data.sections, shop.data ?? []).map((section) => ({
                  section: names.get(section.section_id) ?? t("economics.section_unknown", { id: section.section_id }),
                  state: <StatusBadge tone={STATE_TONE[section.state]} label={t(`economics.state.${section.state}`)} />,
                  readiness:
                    section.readiness === null ? t("economics.readiness_none") : formatPercent(section.readiness),
                  estimate: section.estimate === null ? t("economics.no_estimate") : money(section.estimate.total),
                  fact: section.fact === null ? t("economics.no_fact") : money(section.fact.total),
                  forecast:
                    section.forecast === null ? (
                      t("economics.no_forecast")
                    ) : (
                      <Tooltip content={methodText(section.method)}>{money(section.forecast.total)}</Tooltip>
                    ),
                })),
                {
                  section: <span className="font-semibold">{t("economics.total")}</span>,
                  state: "",
                  readiness: "",
                  estimate: money(data.estimate_total),
                  fact: data.fact_total === null ? t("economics.no_fact") : money(data.fact_total),
                  forecast: money(data.forecast_total),
                },
              ]}
            />
            <div className="flex flex-col gap-1">
              <Margin label={t("economics.margin_estimate")} value={data.margin_estimate} flag={false} />
              <Margin label={t("economics.margin_forecast")} value={data.margin_forecast} flag />
            </div>
          </div>
        )}
      </Block>
    </section>
  );
}
