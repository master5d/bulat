import { Button, buttonVariants } from "@desops/ui-kit/components/button";
import { Card } from "@desops/ui-kit/components/card";
import { Circle, CircleAlert, CircleCheck } from "lucide-react";
import { Link } from "react-router";

import { useApi } from "../api/use-api";
import { useAuth } from "../auth/auth-context";
import { t } from "../i18n/t";
import type { MessageKey } from "../i18n/ru";

export type StepKey = "shop" | "requisites" | "sections" | "workers" | "pricing" | "coefficients" | "access";

export type SetupStep = { key: StepKey; done: boolean; count: number | null; missing: string[] };
export type SetupReply = { steps: SetupStep[]; done: number; total: number; complete: boolean };

// The settings tab of each step (ids of TABS in settings-page.tsx). `pricing` has no tab of its own: it opens the first
// missing one, in the order the owner meets them (the tariff of a position first, then operations, then material rules).
const TAB_OF: Record<Exclude<StepKey, "pricing">, string> = {
  shop: "shop",
  requisites: "requisites",
  sections: "sections",
  workers: "workers",
  coefficients: "coefficients",
  access: "users",
};
const PRICING_TABS: readonly [code: string, tab: string][] = [
  ["tariffs_empty", "tariffs"],
  ["operations_empty", "quote-operations"],
  ["material_rules_empty", "materials"],
];

function tabHref(step: SetupStep): string {
  const tab =
    step.key === "pricing"
      ? PRICING_TABS.find(([code]) => step.missing.includes(code))?.[1]
      : TAB_OF[step.key];
  return tab === undefined ? "/settings" : `/settings?tab=${tab}`;
}

function StepItem({ step }: { step: SetupStep }) {
  const name = t(`setup.step.${step.key}` as MessageKey);
  const Icon = step.done ? CircleCheck : Circle;
  return (
    <li className="flex flex-wrap items-center gap-x-3 gap-y-1 py-3 first:pt-0 last:pb-0">
      <Icon
        aria-hidden="true"
        className={`size-4 shrink-0 ${step.done ? "text-status-good" : "text-text-secondary"}`}
      />
      <div className="flex min-w-0 flex-1 flex-col gap-0.5">
        <span className="flex flex-wrap items-baseline gap-x-2 text-sm font-medium text-text-primary">
          <span>{name}</span>
          {step.done && step.count !== null && (
            <span className="font-normal text-text-secondary">{t("setup.count", { count: step.count })}</span>
          )}
        </span>
        {!step.done && <span className="text-sm text-text-secondary">{t(`setup.why.${step.key}` as MessageKey)}</span>}
      </div>
      <span className="text-sm text-text-primary">{t(step.done ? "setup.status.done" : "setup.status.todo")}</span>
      {!step.done && (
        <Link
          to={tabHref(step)}
          aria-label={`${t("setup.open")}: ${name}`}
          className={buttonVariants({ variant: "outline", size: "sm" })}
        >
          {t("setup.open")}
        </Link>
      )}
    </li>
  );
}

// "Getting started" of the morning screen, for the owner only. Nothing is drawn for other roles (no request is made),
// before the first answer, or when every step is done: the block is there to be finished and gone. A failed read says
// so in one line with a retry; the rest of the screen stands.
export function SetupChecklist() {
  const { me } = useAuth();
  const setup = useApi<SetupReply>(me?.role === "owner" ? "/setup" : null, { refresh: true });
  if (me?.role !== "owner") return null;
  const title = t("setup.title");
  if (setup.error !== null) {
    return (
      <section aria-label={title} className="min-w-0">
        <Card className="p-4">
          <h2 className="mb-3 text-sm font-semibold text-text-primary">{title}</h2>
          <div aria-live="polite" className="flex flex-wrap items-center gap-2 text-sm text-text-primary">
            <CircleAlert aria-hidden="true" className="size-4 shrink-0 text-status-critical" />
            <span>{t("setup.error")}</span>
            <Button type="button" size="sm" variant="outline" onClick={setup.reload}>
              {t("block.retry")}
            </Button>
          </div>
        </Card>
      </section>
    );
  }
  if (setup.data === null || setup.data.complete) return null;
  const { steps, done, total } = setup.data;
  return (
    <section aria-label={title} className="min-w-0">
      <Card className="p-4">
        <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="text-sm font-semibold text-text-primary">{title}</h2>
          <span className="text-sm text-text-secondary">{t("setup.progress", { done, total })}</span>
        </div>
        <ol className="divide-y divide-surface-variant">
          {steps.map((step) => (
            <StepItem key={step.key} step={step} />
          ))}
        </ol>
        {/* The footer is empty on purpose: plan 47 puts the "look at the demo" link here once the demo copy exists. */}
      </Card>
    </section>
  );
}
