import { CircleCheck, CircleX, Info, type LucideIcon, OctagonAlert, TriangleAlert } from "lucide-react";

export type StatusTone = "good" | "warning" | "serious" | "critical" | "neutral";

const ICONS: Record<StatusTone, LucideIcon> = {
  good: CircleCheck,
  warning: TriangleAlert,
  serious: OctagonAlert,
  critical: CircleX,
  neutral: Info,
};

// The contract has no status-neutral token: the neutral icon takes the secondary text color.
const TONES: Record<StatusTone, string> = {
  good: "text-status-good",
  warning: "text-status-warning",
  serious: "text-status-serious",
  critical: "text-status-critical",
  neutral: "text-text-secondary",
};

// Status is color, a lucide icon and words together; the color sits on the icon, the words stay primary text.
export function StatusBadge({ tone, label }: { tone: StatusTone; label: string }) {
  const Icon = ICONS[tone];
  return (
    <span className="inline-flex items-center gap-1 text-sm text-text-primary">
      <Icon aria-hidden="true" className={`size-4 shrink-0 ${TONES[tone]}`} />
      <span>{label}</span>
    </span>
  );
}
