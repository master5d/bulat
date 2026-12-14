import { useEffect } from "react";
import { useSearchParams } from "react-router";

import { useApi } from "../api/use-api";
import { Block } from "../components/block";
import { Select } from "../components/select";
import { Tabs } from "../components/tabs";
import { TextInput } from "../components/text-input";
import { t } from "../i18n/t";
import { DealsBoard } from "./deals-board";
import { DealsList } from "./deals-list";
import type { DealCard, DealsReply, DealsView } from "./types";

type Option = { id: string; name: string };

const VIEWS: DealsView[] = ["board", "list"];

function collectOptions(
  deals: DealCard[],
  idOf: (deal: DealCard) => string | null,
  nameOf: (deal: DealCard) => string | null,
): Option[] {
  const map = new Map<string, string>();
  for (const deal of deals) {
    const id = idOf(deal);
    const name = nameOf(deal);
    if (id !== null && name !== null && !map.has(id)) map.set(id, name);
  }
  return [...map.entries()]
    .map(([id, name]) => ({ id, name }))
    .sort((a, b) => a.name.localeCompare(b.name, "ru"));
}

function matchesQuery(deal: DealCard, needle: string): boolean {
  if (needle === "") return true;
  return (
    deal.title.toLocaleLowerCase("ru").includes(needle) ||
    deal.number.toLocaleLowerCase("ru").includes(needle) ||
    (deal.counterparty_name ?? "").toLocaleLowerCase("ru").includes(needle)
  );
}

// One /deals request; view mode and filters stay in the query string and narrow the loaded list on the client so
// the type and responsible filter options always come from the full reply.
export function DealsPage() {
  const [params, setParams] = useSearchParams();
  const deals = useApi<DealsReply>("/deals", { refresh: true });

  const view: DealsView = params.get("view") === "list" ? "list" : "board";
  const typeId = params.get("type") ?? "";
  const responsibleId = params.get("responsible") ?? "";
  const query = params.get("q") ?? "";

  function updateParam(key: string, value: string) {
    const next = new URLSearchParams(params);
    if (value === "" || (key === "view" && value === "board")) next.delete(key);
    else next.set(key, value);
    setParams(next, { replace: true });
  }

  const allDeals = deals.data?.deals ?? [];
  const typeOptions = collectOptions(allDeals, (d) => d.order_type_id, (d) => d.order_type_name);
  const responsibleOptions = collectOptions(allDeals, (d) => d.responsible_user_id, (d) => d.responsible_name);
  const effectiveTypeId =
    deals.data === null || typeOptions.some((opt) => opt.id === typeId) ? typeId : "";
  const effectiveResponsibleId =
    deals.data === null || responsibleOptions.some((opt) => opt.id === responsibleId) ? responsibleId : "";

  useEffect(() => {
    if (deals.data === null) return;
    if (typeId === effectiveTypeId && responsibleId === effectiveResponsibleId) return;
    const next = new URLSearchParams(params);
    if (effectiveTypeId === "") next.delete("type");
    if (effectiveResponsibleId === "") next.delete("responsible");
    setParams(next, { replace: true });
  }, [deals.data, typeId, effectiveTypeId, responsibleId, effectiveResponsibleId, params, setParams]);

  const needle = query.toLocaleLowerCase("ru");
  const hasFilters = effectiveTypeId !== "" || effectiveResponsibleId !== "" || needle !== "";

  const select = (list: DealCard[]) =>
    list.filter(
      (deal) =>
        (effectiveTypeId === "" || deal.order_type_id === effectiveTypeId) &&
        (effectiveResponsibleId === "" || deal.responsible_user_id === effectiveResponsibleId) &&
        matchesQuery(deal, needle),
    );

  return (
    <div className="flex min-w-0 flex-col gap-4">
      <div className="flex min-w-0 flex-wrap items-center justify-between gap-3">
        <h1 className="text-lg font-semibold text-text-primary">{t("nav.deals")}</h1>
        <Tabs
          label={t("deals.view.label")}
          items={VIEWS.map((id) => ({ id, label: t(`deals.view.${id}`) }))}
          value={view}
          onChange={(next) => updateParam("view", next)}
        />
      </div>
      <div className="flex min-w-0 flex-wrap items-center gap-3">
        <Select
          className="w-auto min-w-0 max-w-full sm:max-w-64"
          aria-label={t("deals.filter.type")}
          value={effectiveTypeId}
          onChange={(event) => updateParam("type", event.currentTarget.value)}
        >
          <option value="">{t("deals.filter.type_all")}</option>
          {typeOptions.map((opt) => (
            <option key={opt.id} value={opt.id}>
              {opt.name}
            </option>
          ))}
        </Select>
        <Select
          className="w-auto min-w-0 max-w-full sm:max-w-64"
          aria-label={t("deals.filter.responsible")}
          value={effectiveResponsibleId}
          onChange={(event) => updateParam("responsible", event.currentTarget.value)}
        >
          <option value="">{t("deals.filter.responsible_all")}</option>
          {responsibleOptions.map((opt) => (
            <option key={opt.id} value={opt.id}>
              {opt.name}
            </option>
          ))}
        </Select>
        <TextInput
          type="search"
          className="w-full min-w-0 max-w-full sm:w-64"
          aria-label={t("deals.filter.search")}
          placeholder={t("deals.filter.search_placeholder")}
          value={query}
          onChange={(event) => updateParam("q", event.currentTarget.value)}
        />
      </div>
      <Block
        title={t(`deals.view.${view}`)}
        state={deals}
        empty={(data) => select(data.deals).length === 0}
        emptyText={hasFilters ? t("deals.empty_filtered") : t("deals.empty")}
      >
        {(data) => {
          const rows = select(data.deals);
          return view === "board" ? (
            <DealsBoard stages={data.stages} deals={rows} />
          ) : (
            <DealsList deals={rows} />
          );
        }}
      </Block>
    </div>
  );
}
