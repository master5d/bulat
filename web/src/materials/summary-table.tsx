import { ChevronDown, ChevronRight } from "lucide-react";
import { Fragment, useState } from "react";

import { t } from "../i18n/t";
import { CutMap } from "./cut-map";
import { groupOf, kg, meters, stockText, variantOf } from "./format";
import type { PlanData, SummaryRow, VariantKey } from "./types";

const NUMERIC = "text-right font-mono tabular-nums";

function rowId(row: SummaryRow): string {
  return `${row.group}|${row.standard}|${row.steel}`;
}

export function SummaryTable({
  data,
  summary,
  variant,
}: {
  data: PlanData | null;
  summary: SummaryRow[];
  variant: VariantKey;
}) {
  const [openRow, setOpenRow] = useState<string | null>(null);
  const activeVariant = data === null ? null : variantOf(data, variant);
  const plateCount = summary.filter((row) => row.plate).length;
  const colCount = data === null ? 5 : 8;

  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-dense text-text-primary">
        <thead>
          <tr className="h-8 border-b border-surface-variant">
            <th scope="col" className="px-2 text-left font-medium text-text-secondary">
              {t("materials.col.profile")}
            </th>
            <th scope="col" className="px-2 text-left font-medium text-text-secondary">
              {t("materials.col.steel")}
            </th>
            <th scope="col" className={`px-2 font-medium text-text-secondary ${NUMERIC}`}>
              {t("materials.col.parts")}
            </th>
            <th scope="col" className={`px-2 font-medium text-text-secondary ${NUMERIC}`}>
              {t("materials.col.meters")}
            </th>
            <th scope="col" className={`px-2 font-medium text-text-secondary ${NUMERIC}`}>
              {t("materials.col.net_kg")}
            </th>
            {data !== null && (
              <>
                <th scope="col" className="px-2 text-left font-medium text-text-secondary">
                  {t("materials.col.bars")}
                </th>
                <th scope="col" className={`px-2 font-medium text-text-secondary ${NUMERIC}`}>
                  {t("materials.col.purchased_kg")}
                </th>
                <th scope="col" className={`px-2 font-medium text-text-secondary ${NUMERIC}`}>
                  {t("materials.col.waste")}
                </th>
              </>
            )}
          </tr>
        </thead>
        <tbody>
          {summary.map((row) => {
            const key = rowId(row);
            const group = activeVariant === null ? null : groupOf(activeVariant, row);
            const expandable = !row.plate && group !== null;
            const isOpen = expandable && openRow === key;
            const noValue = t("materials.no_value");

            return (
              <Fragment key={key}>
                <tr
                  onClick={expandable ? () => setOpenRow((prev) => (prev === key ? null : key)) : undefined}
                  className={`h-8 border-b border-surface-variant last:border-b-0 ${
                    expandable ? "cursor-pointer" : ""
                  } ${isOpen ? "bg-accent" : ""}`}
                >
                  <td className="px-2 text-left">
                    {expandable ? (
                      <button
                        type="button"
                        aria-expanded={isOpen}
                        className="inline-flex items-center gap-1 text-left font-medium text-text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
                      >
                        {isOpen ? (
                          <ChevronDown aria-hidden="true" className="size-3.5 shrink-0 text-text-secondary" />
                        ) : (
                          <ChevronRight aria-hidden="true" className="size-3.5 shrink-0 text-text-secondary" />
                        )}
                        <span>{row.group}</span>
                      </button>
                    ) : (
                      row.group
                    )}
                  </td>
                  <td className="px-2 text-left">{row.steel}</td>
                  <td className={`px-2 ${NUMERIC}`}>{row.parts}</td>
                  <td className={`px-2 ${NUMERIC} ${row.plate ? "text-text-secondary" : ""}`}>
                    {row.plate ? noValue : meters(row.length_mm)}
                  </td>
                  <td className={`px-2 ${NUMERIC}`}>{kg(row.net_kg)}</td>
                  {data !== null && activeVariant !== null && (
                    <>
                      <td className={`px-2 text-left ${row.plate ? "text-text-secondary" : ""}`}>
                        {row.plate
                          ? t("materials.plate_bars", { pct: data.flat.allowance_pct })
                          : group === null
                            ? noValue
                            : stockText(group)}
                      </td>
                      <td className={`px-2 ${NUMERIC}`}>
                        {row.plate
                          ? plateCount === 1
                            ? kg(activeVariant.plate_kg)
                            : noValue
                          : group === null
                            ? noValue
                            : kg(group.purchased_kg)}
                      </td>
                      <td className={`px-2 ${NUMERIC} ${row.plate ? "text-text-secondary" : ""}`}>
                        {row.plate || group === null ? noValue : kg(group.waste_kg)}
                      </td>
                    </>
                  )}
                </tr>
                {isOpen && group !== null && (
                  <tr className="border-b border-surface-variant last:border-b-0">
                    <td colSpan={colCount} className="p-3">
                      <CutMap group={group} />
                    </td>
                  </tr>
                )}
              </Fragment>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
