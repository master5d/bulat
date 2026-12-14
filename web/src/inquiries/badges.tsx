import { BookOpen, BrainCircuit, Clock, Cpu, type LucideIcon, Pencil } from "lucide-react";

import { StatusBadge } from "../components/status-badge";
import { t } from "../i18n/t";
import { parseKopecks } from "../lib/format";
import { share, statusOf } from "./format";
import type { Origin } from "./types";

const ORIGINS = ["reference", "program", "expert", "manual"] as const;
const ICONS: Record<Origin, LucideIcon> = { reference: BookOpen, program: Cpu, expert: BrainCircuit, manual: Pencil };
const SEGMENTS: Record<Origin, string> = {
  reference: "bg-seq-450",
  program: "bg-seq-600",
  expert: "bg-seq-200",
  manual: "bg-[repeating-linear-gradient(135deg,var(--color-surface)_0_3px,var(--color-text-secondary)_3px_4px)]",
};

export function InquiryStatusBadge({ row }: { row: Parameters<typeof statusOf>[0] }) {
  const { tone, key, icon } = statusOf(row);
  if (icon === "clock") {
    return (
      <span className="inline-flex items-center gap-1 text-sm text-text-primary">
        <Clock aria-hidden="true" className="size-4 shrink-0 text-text-secondary" />
        <span>{t(key)}</span>
      </span>
    );
  }
  return <StatusBadge tone={tone} label={t(key)} />;
}

export function OriginBadge({ origin }: { origin: Origin }) {
  const Icon = ICONS[origin];
  const color = origin === "reference" || origin === "program" ? "text-primary" : "text-text-secondary";
  return (
    <span data-origin={origin} className="inline-flex items-center gap-1 text-sm text-text-primary">
      <Icon aria-hidden="true" className={`size-4 shrink-0 ${color}`} />
      <span>{t(`inquiry.origin.${origin}`)}</span>
    </span>
  );
}

export function ProvenanceBar({ parts }: { parts: Record<Origin, string> }) {
  const segments = ORIGINS.map((origin) => ({ origin, weight: Number(parseKopecks(parts[origin])) }))
    .filter(({ weight }) => weight > 0);
  if (segments.length === 0) return null;

  return (
    <div className="space-y-2">
      <div aria-hidden="true" className="flex h-2 overflow-hidden rounded">
        {segments.map(({ origin, weight }) => (
          <span key={origin} data-origin={origin} className={`basis-0 ${SEGMENTS[origin]}`} style={{ flexGrow: weight }} />
        ))}
      </div>
      <ul className="space-y-1">
        {segments.map(({ origin }) => (
          <li key={origin} className="flex items-center justify-between gap-2 text-sm">
            <OriginBadge origin={origin} />
            <span className="font-mono tabular-nums">{share(parts[origin], parts)}{"\u00a0%"}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}
