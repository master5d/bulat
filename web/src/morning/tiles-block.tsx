import type { ReactNode } from "react";
import { Link } from "react-router";

import type { ApiState } from "../api/use-api";
import { t } from "../i18n/t";
import { type Morning, MorningBlock, rubles } from "./profit-block";

function Tile({ label, children }: { label: string; children: ReactNode }) {
  return (
    <li className="flex min-w-0 flex-col gap-1 px-3 first:pl-0 last:pr-0">
      <span className="text-sm text-text-secondary">{label}</span>
      <span className="font-mono text-xl font-semibold tabular-nums text-text-primary">{children}</span>
    </li>
  );
}

// Five tiles of one width in a row (variance 2); dividers instead of nested cards.
export function TilesBlock({ morning }: { morning: ApiState<Morning> }) {
  return (
    <MorningBlock title={t("tiles.title")} state={morning}>
      {({ tiles }) => (
        <ul className="grid grid-cols-5 divide-x divide-surface-variant">
          <Tile label={t("tiles.in_work")}>{tiles.in_work}</Tile>
          <Tile label={t("tiles.going_negative")}>
            <Link
              to="/orders?filter=going_negative"
              aria-label={`${t("tiles.going_negative")}: ${tiles.going_negative}`}
              className="text-primary underline underline-offset-2"
            >
              {tiles.going_negative}
            </Link>
          </Tile>
          <Tile label={t("tiles.pending_decisions")}>{tiles.pending_decisions}</Tile>
          <Tile label={t("tiles.owed")}>{rubles(tiles.owed)}</Tile>
          <Tile label={t("tiles.owed_overdue")}>{rubles(tiles.owed_overdue)}</Tile>
        </ul>
      )}
    </MorningBlock>
  );
}
