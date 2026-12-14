import { useSearchParams } from "react-router";

import { Tabs } from "../components/tabs";
import { t } from "../i18n/t";
import { AccountsTab } from "./accounts-tab";
import { InvoicesTab } from "./invoices-tab";
import { OperationsTab } from "./operations-tab";
import { RulesTab } from "./rules-tab";

type Tab = "accounts" | "operations" | "invoices" | "rules";

const TABS: Tab[] = ["accounts", "operations", "invoices", "rules"];

// The tab comes from ?tab= (one of TABS); anything else, or nothing, opens the accounts.
function tabOf(value: string | null): Tab {
  return TABS.find((id) => id === value) ?? "accounts";
}

// The money screen for owner and staff. The tab and the operations filter live in the query, so the morning screen
// opens the unallocated operations directly: /money?tab=operations&status=unallocated.
export function MoneyPage() {
  const [params, setParams] = useSearchParams();
  const tab = tabOf(params.get("tab"));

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
    <div className="flex flex-col gap-4">
      <h1 className="text-lg font-semibold text-text-primary">{t("nav.money")}</h1>
      <Tabs
        label={t("money.tabs_label")}
        items={TABS.map((id) => ({ id, label: t(`money.tab.${id}`) }))}
        value={tab}
        onChange={choose}
      />
      {tab === "accounts" && <AccountsTab />}
      {tab === "operations" && <OperationsTab />}
      {tab === "invoices" && <InvoicesTab />}
      {tab === "rules" && <RulesTab />}
    </div>
  );
}
