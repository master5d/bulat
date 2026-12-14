import { useSearchParams } from "react-router";

import { Tabs } from "../components/tabs";
import { t } from "../i18n/t";
import { AutonomyTab } from "./autonomy-tab";
import { CoefficientsTab } from "./coefficients-tab";
import { HolidaysTab } from "./holidays-tab";
import { MaterialRulesTab } from "./material-rules-tab";
import { OrderTypesTab } from "./order-types-tab";
import { QuoteOperationsTab } from "./quote-operations-tab";
import { RequisitesTab } from "./requisites-tab";
import { SectionsTab } from "./sections-tab";
import { ShopTab } from "./shop-tab";
import { TabletsTab } from "./tablets-tab";
import { TariffsTab } from "./tariffs-tab";
import { UsersTab } from "./users-tab";
import { WorkersTab } from "./workers-tab";

const TABS = [
  "shop", "requisites", "sections", "workers", "users", "tablets", "coefficients", "materials", "tariffs", "quote-operations",
  "holidays", "order-types", "autonomy",
] as const;
type Tab = (typeof TABS)[number];

// The tab comes from ?tab= (one of TABS); anything else, or nothing, opens the shop.
function tabOf(value: string | null): Tab {
  return TABS.find((id) => id === value) ?? "shop";
}

// The settings of the shop, for the owner only: routes.tsx puts the page behind RequireRole roles={["owner"]}. The tab
// lives in the query, so the no_effective_rate words of the morning screen lead straight to /settings?tab=sections.
// CLI is still needed for master accounts and worker bindings.
export function SettingsPage() {
  const [params, setParams] = useSearchParams();
  const rawTab = params.get("tab");
  const tab = tabOf(rawTab);

  function choose(next: Tab) {
    setParams(
      (previous) => {
        const copy = new URLSearchParams(previous);
        copy.set("tab", next);
        return copy;
      },
      { replace: true },
    );
  }

  return (
    <div className="flex min-w-0 flex-col gap-4">
      <div className="flex flex-col gap-1">
        <h1 className="text-lg font-semibold text-text-primary">{t("nav.settings")}</h1>
        <p className="text-sm text-text-secondary">{t("settings.users_cli")}</p>
      </div>
      <Tabs
        label={t("settings.tabs_label")}
        items={TABS.map((id) => ({ id, label: t(`settings.tab.${id}`) }))}
        value={tab}
        onChange={choose}
      />
      {tab === "shop" && <ShopTab />}
      {tab === "requisites" && <RequisitesTab />}
      {tab === "sections" && <SectionsTab />}
      {tab === "workers" && <WorkersTab />}
      {tab === "users" && <UsersTab />}
      {tab === "tablets" && <TabletsTab />}
      {tab === "coefficients" && <CoefficientsTab />}
      {tab === "materials" && <MaterialRulesTab />}
      {tab === "tariffs" && <TariffsTab />}
      {tab === "quote-operations" && <QuoteOperationsTab />}
      {tab === "holidays" && <HolidaysTab />}
      {tab === "order-types" && <OrderTypesTab />}
      {tab === "autonomy" && <AutonomyTab />}
    </div>
  );
}
