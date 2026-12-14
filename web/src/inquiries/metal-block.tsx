import { Button } from "@desops/ui-kit/components/button";
import { useId, useRef, useState } from "react";
import { useNavigate } from "react-router";

import { type ApiError, apiFetch, COMPUTE_TIMEOUT_MS } from "../api/client";
import { BlockFrame, ErrorLine } from "../components/block";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "../components/dialog";
import { asApiError, decimalText } from "../components/field-error";
import { FormField } from "../components/form-field";
import { StatusBadge } from "../components/status-badge";
import { Table, type TableRow } from "../components/table";
import { TextInput } from "../components/text-input";
import { t } from "../i18n/t";
import { IntakeStatusLine } from "../intake/intake-status-line";
import { ProjectUpload } from "../intake/project-upload";
import { kg, meters } from "../materials/format";
import { PartsImport } from "../materials/parts-import";
import type { Variant } from "../materials/types";
import { fork, tonnes } from "./format";
import type { InquiryBlockProps } from "./inquiry-card";
import { QuoteLinesTable, quoteLineValue, quoteRows } from "./positions-block";
import { invalidOf, isInquiryStale, reasonText } from "./save";
import type { InquiryMetalUpdate, MetalState, NeedRow } from "./types";

const NUMERIC = "font-mono tabular-nums";
const integer = new Intl.NumberFormat("ru-RU");
const percent = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 });
const METAL_MODES = ["shop", "customer"] as const;
const CUTTING_VARIANTS = ["no_splice", "splice"] as const;
const NEED_FILENAME = "metal-need.xlsx";
const DECIMAL = /^\d+(\.\d+)?$/;

function tonnePrice(value: string) {
  if (!DECIMAL.test(value)) return `${value}\u00a0₽`;
  const [whole = "0", rawFraction = ""] = value.split(".");
  const fraction = rawFraction.replace(/0+$/, "");
  return `${integer.format(BigInt(whole))}${fraction ? `,${fraction}` : ""}\u00a0₽`;
}

async function downloadMetalNeed(basePath: string) {
  const workbook = await apiFetch<Blob>(`${basePath}/${NEED_FILENAME}`, { method: "GET", responseType: "blob" });

  const link = document.createElement("a");
  const url = URL.createObjectURL(workbook);
  link.href = url;
  link.download = NEED_FILENAME;
  try {
    document.body.append(link);
    link.click();
  } finally {
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 0);
  }
}

function stockLengths(row: NeedRow) {
  return Object.entries(row.bars_by_stock ?? {}).map(([mm, count]) => {
    const lengthMm = Number(mm);
    const length = lengthMm % 1000 === 0 ? integer.format(lengthMm / 1000) : meters(lengthMm);
    return t("materials.stock_item", { count, length });
  }).join(t("materials.stock_join"));
}

function MetalNeed({ need, total, partial }: { need: NeedRow[]; total: MetalState["need_total_t"]; partial: boolean }) {
  const rows: TableRow[] = need.map((row) => ({
    profile: row.profile,
    standard: row.standard,
    steel: row.steel,
    stock: <span className={NUMERIC}>{stockLengths(row) || t("materials.no_value")}</span>,
    mass: kg(row.purchased_kg),
  }));
  if (total != null) {
    rows.push({
      profile: <div className="flex flex-wrap items-center gap-x-2">
        <strong>{t("inquiry.card.metal.need_total")}</strong>
        {partial && <StatusBadge tone="warning" label={t("inquiry.card.metal.need_partial")} />}
      </div>,
      mass: <strong>{tonnes(total)}</strong>,
    });
  }

  return (
    <details>
      <summary className="cursor-pointer text-dense font-medium">{t("inquiry.card.metal.need")}</summary>
      <Table caption={t("inquiry.card.metal.need")} columns={[
        { key: "profile", label: t("materials.col.profile") },
        { key: "standard", label: t("inquiry.card.metal.standard") },
        { key: "steel", label: t("materials.col.steel") },
        { key: "stock", label: t("materials.col.bars") },
        { key: "mass", label: t("materials.col.purchased_kg"), numeric: true },
      ]} rows={rows} />
    </details>
  );
}

function PlanVariants({ variants, selected }: { variants: Variant[]; selected: MetalState["variant"] }) {
  return (
    <Table caption={t("inquiry.card.metal.variants")} columns={[
      { key: "variant", label: t("inquiry.card.metal.variant") },
      { key: "bars", label: t("materials.col.bars"), numeric: true },
      { key: "splices", label: t("inquiry.line.splices"), numeric: true },
    ]} rows={variants.map((variant) => ({
      variant: variant.key === selected ? <>
        <strong>{t(`materials.variant.${variant.key}`)}</strong>{" · "}
        <span className="text-text-secondary">{t("inquiry.card.metal.selected")}</span>
      </> : t(`materials.variant.${variant.key}`),
      bars: integer.format(variant.bars),
      splices: integer.format(variant.splices),
    }))} />
  );
}

export function MetalBlock({ card, canEdit, onChanged, onStale }: InquiryBlockProps & { onStale: (error: ApiError) => void }) {
  const manualId = useId();
  const navigate = useNavigate();
  const [importOpen, setImportOpen] = useState(false);
  const [projectOpen, setProjectOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const pending = useRef(false);

  const basePath = `/inquiries/${encodeURIComponent(card.inquiry.id)}`;
  const metal = card.metal;
  const plan = metal?.plan;
  const mode = metal?.mode ?? card.inquiry.metal_mode;
  const variant = metal?.variant ?? card.inquiry.metal_variant;
  const variants = plan?.variants ?? [];
  const selectedVariant = variants.find(({ key }) => key === variant);
  const need = metal?.need ?? [];
  const status = plan == null ? "not_calculated" : plan.stale ? "stale" : "current";
  const lines = card.quote?.metal ?? [];
  const missing = lines.find((line) => line.missing != null);
  const metalTotal = card.quote?.metal_total;
  const hasTonnage = (card.positions ?? []).some((position) => position.method === "tonnage");
  const elements = metal?.elements ?? [];
  const showManual = mode === "shop" && metal?.parts === 0 && elements.length === 0 && hasTonnage;
  const canSaveManual = canEdit && card.status === "draft" && card.inquiry.outcome === null;
  const manualAmount = metal?.manual_amount ?? null;
  const invalid = error === null ? null : invalidOf(error);
  const manualError = showManual && invalid?.field === "manual_amount" ? reasonText(invalid.reason) : undefined;
  let price: string | null = null;
  if (missing !== undefined) {
    price = quoteLineValue(missing);
  } else if (mode === "customer") {
    const zero = fork("0", "0");
    const total = metalTotal == null ? zero : fork(metalTotal, metalTotal);
    price = t("inquiry.card.metal.customer_price", { amount: zero });
    if (total !== zero) price += ` · ${t("inquiry.card.metal.position_price", { amount: total })}`;
  } else if (metalTotal != null) {
    price = fork(metalTotal, metalTotal);
  }
  const marks = card.unassigned_marks ?? [];

  function setActionPending(value: boolean) {
    pending.current = value;
    setBusy(value);
  }

  async function runAction(action: () => Promise<void>) {
    if (pending.current) return;
    setActionPending(true);
    setError(null);
    try {
      await action();
    } catch (caught) {
      const failed = asApiError(caught);
      if (isInquiryStale(failed)) onStale(failed);
      else setError(failed);
    } finally {
      setActionPending(false);
    }
  }

  function saveMetal(
    nextMode: MetalState["mode"], nextVariant: MetalState["variant"], amount: InquiryMetalUpdate["manual_amount"],
  ) {
    void runAction(async () => {
      const update: InquiryMetalUpdate = {
        mode: nextMode,
        variant: nextVariant,
        revision: card.inquiry.revision,
        manual_amount: amount,
      };
      await apiFetch(`${basePath}/metal`, { method: "PUT", json: update });
      onChanged();
    });
  }

  function changeMetal(nextMode: MetalState["mode"], nextVariant: MetalState["variant"]) {
    if (nextMode === mode && nextVariant === variant) return;
    saveMetal(nextMode, nextVariant, nextMode === "shop" && showManual ? manualAmount : null);
  }

  function compute() {
    void runAction(async () => {
      await apiFetch(`${basePath}/cutting-plan`, { method: "POST", timeoutMs: COMPUTE_TIMEOUT_MS });
      onChanged();
    });
  }

  return (
    <BlockFrame title={t("inquiry.card.metal.title")}>
      <div className="space-y-3">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
          {canEdit ? (
            <div role="group" aria-label={t("inquiry.card.metal.mode_label")} className="flex flex-wrap gap-1">
              {METAL_MODES.map((key) => <Button key={key} type="button" size="sm"
                variant={mode === key ? "secondary" : "outline"} aria-pressed={mode === key} disabled={busy}
                onClick={() => changeMetal(key, variant)}>
                {t(`inquiry.card.metal.mode.${key}`)}
              </Button>)}
            </div>
          ) : <p className="text-sm font-medium">{t(`inquiry.card.metal.mode.${mode}`)}</p>}
          {(plan != null || (metal?.parts ?? 0) > 0) && <StatusBadge
            tone={status === "current" ? "good" : "warning"}
            label={t(`inquiry.card.metal.plan.${status}`)}
          />}
        </div>
        {(canEdit || status === "current") && <div className="flex flex-wrap items-center gap-2">
          {canEdit && <>
            <div role="group" aria-label={t("inquiry.card.metal.variants")} className="flex flex-wrap gap-1">
              {CUTTING_VARIANTS.map((key) => <Button key={key} type="button" size="sm"
                variant={variant === key ? "secondary" : "outline"} aria-pressed={variant === key} disabled={busy}
                onClick={() => changeMetal(mode, key)}>
                {t(`materials.variant.${key}`)}
              </Button>)}
            </div>
            <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => {
              if (pending.current) return;
              setError(null);
              setImportOpen(true);
            }}>
              {t("materials.import.open")}
            </Button>
            <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => {
              if (pending.current) return;
              setError(null);
              setProjectOpen(true);
            }}>
              {t("intake.upload.open")}
            </Button>
            <Button type="button" size="sm" variant="outline" disabled={busy || metal?.parts === 0}
              title={metal?.parts === 0 ? t("errors.inquiry_has_no_parts") : undefined} onClick={compute}>
              {plan == null ? t("inquiry.card.metal.compute") : t("materials.recompute")}
            </Button>
          </>}
          {status === "current" && <Button type="button" size="sm" variant="outline" disabled={busy}
            onClick={() => void runAction(() => downloadMetalNeed(basePath))}>
            {t("inquiry.card.metal.download")}
          </Button>}
        </div>}
        <IntakeStatusLine inquiryId={card.inquiry.id} />
        {error !== null && manualError === undefined && <ErrorLine error={error} />}
        {showManual ? (
          <form key={`${card.inquiry.revision}:${manualAmount}:${canSaveManual}`}
            className="space-y-2" onSubmit={(event) => {
              event.preventDefault();
              if (!canSaveManual || pending.current) return;
              const raw = new FormData(event.currentTarget).get("manual_amount");
              if (typeof raw === "string") saveMetal(mode, variant, decimalText(raw) || null);
            }}>
            <FormField id={manualId} label={t("inquiry.metal.manual.label")} hint={t("inquiry.metal.manual.hint")} error={manualError}>
              {(aria) => <TextInput {...aria} name="manual_amount" inputMode="decimal" defaultValue={manualAmount ?? ""}
                className={`max-w-48 ${NUMERIC}`} readOnly={!canSaveManual} disabled={busy} />}
            </FormField>
            {canSaveManual && <Button type="submit" size="sm" variant="outline" disabled={busy}>
              {t("inquiry.metal.manual.save")}
            </Button>}
          </form>
        ) : metal?.parts === 0 && elements.length === 0 && <StatusBadge tone="neutral" label={t("inquiry.card.metal.no_parts")} />}
        {elements.length > 0 && <Table caption={t("inquiry.card.metal.elements")} columns={[
          { key: "mark", label: t("inquiry.card.metal.mark") },
          { key: "profile", label: t("materials.col.profile") },
          { key: "steel", label: t("materials.col.steel") },
          { key: "mass", label: t("inquiry.card.metal.mass"), numeric: true },
          { key: "price", label: t("inquiry.card.metal.tonne_price"), numeric: true },
          { key: "amount", label: t("inquiry.card.amount"), numeric: true },
        ]} rows={elements.map((row) => ({
          mark: row.mark, profile: row.profile, steel: row.steel,
          mass: DECIMAL.test(row.total_kg) ? kg(row.total_kg) : t("inquiry.card.kilograms", { mass: row.total_kg }),
          price: row.price_per_tonne == null ? <>—<StatusBadge tone="warning" label={t("inquiry.card.metal.no_price")} /></> : <>{tonnePrice(row.price_per_tonne)} · {t(row.price_source === "rule" ? "inquiry.card.metal.price_source.rule" : "inquiry.card.metal.price_source.default")}</>,
          amount: row.amount == null ? "—" : fork(row.amount, row.amount),
        }))} />}
        {elements.length > 0 && lines.filter((line) => line.label === "metal_elements" && line.missing == null).map((line) => <p key={line.label}>{t("inquiry.card.metal.elements_total", { waste: percent.format(Number(metal.km_waste ?? 0) * 100), markup: percent.format(Number(metal.markup) * 100), amount: quoteLineValue(line) })}</p>)}
        {variants.length > 0 && <PlanVariants variants={variants} selected={variant} />}
        {price != null && <dl className="flex flex-wrap items-baseline gap-x-2 text-dense">
          <dt className="text-text-secondary">{t("inquiry.card.metal.price")}</dt>
          <dd className={missing === undefined ? NUMERIC : undefined}>{price}</dd>
        </dl>}
        {lines.length > 0 && <QuoteLinesTable caption={t("inquiry.card.metal.lines")} rows={quoteRows(lines)} />}
        {need.length > 0 && <MetalNeed need={need} total={metal?.need_total_t}
          partial={(selectedVariant?.uncuttable?.length ?? 0) > 0} />}
        {marks.length > 0 && <div>
          <h3 className="text-sm font-medium">{t("inquiry.card.metal.unassigned")}</h3>
          <dl className="text-dense">
            {marks.map(({ mark, mass_t }) => <div key={mark} className="flex justify-between gap-2">
              <dt className="break-words">{mark}</dt>
              <dd className={NUMERIC}>{t("inquiry.card.tonnes", { mass: tonnes(mass_t) })}</dd>
            </div>)}
          </dl>
        </div>}
      </div>
      {canEdit && <Dialog open={importOpen} onOpenChange={(open) => {
        if (!open && !pending.current) setImportOpen(false);
      }}>
        <DialogContent aria-describedby={undefined}>
          <DialogHeader>
            <DialogTitle>{t("materials.import.title")}</DialogTitle>
          </DialogHeader>
          <PartsImport basePath={basePath} onSendingChange={setActionPending} onImported={() => {
            setImportOpen(false);
            onChanged();
          }} />
        </DialogContent>
      </Dialog>}
      {canEdit && <Dialog open={projectOpen} onOpenChange={(open) => {
        if (!open && !pending.current) setProjectOpen(false);
      }}>
        <DialogContent aria-describedby={undefined}>
          <DialogHeader>
            <DialogTitle>{t("intake.upload.title")}</DialogTitle>
          </DialogHeader>
          <ProjectUpload inquiryId={card.inquiry.id} onSendingChange={setActionPending} onDone={() => {
            setProjectOpen(false);
            void navigate(`/inquiries/${encodeURIComponent(card.inquiry.id)}/intake`);
          }} />
        </DialogContent>
      </Dialog>}
    </BlockFrame>
  );
}
