import { Button } from "@desops/ui-kit/components/button";
import { useParams } from "react-router";

import { useApi } from "../api/use-api";
import { ErrorLine } from "../components/block";
import { Table, type TableColumn, type TableRow } from "../components/table";
import { t } from "../i18n/t";
import { formatDate, formatHours, formatQuantity } from "../lib/format";
import { orderLink } from "../qr/links";
import { QrCode } from "../qr/qr-code";

interface Order {
  id: string;
  number: string;
  title: string;
  mass_t: string | null;
  status: string;
}

interface OrderSection {
  section_id: string;
  position: number;
  norm_hours: string | null;
  planned_quantity: string | null;
  unit: string | null;
  planned_start: string | null;
  planned_end: string | null;
  completed_at?: string | null;
}

interface ShopSection {
  id: string;
  name: string;
  position: number;
}

export function RouteSheet() {
  const { orderId = "" } = useParams();
  const orderApi = useApi<Order>(`/orders/${orderId}`);
  const sectionsApi = useApi<OrderSection[]>(`/orders/${orderId}/sections`);
  const shopSectionsApi = useApi<ShopSection[]>("/sections");

  if (orderApi.loading || sectionsApi.loading || shopSectionsApi.loading) {
    return <p className="text-sm text-text-secondary">{t("block.loading")}</p>;
  }

  if (orderApi.error) return <ErrorLine error={orderApi.error} onRetry={orderApi.reload} />;
  if (sectionsApi.error) return <ErrorLine error={sectionsApi.error} onRetry={sectionsApi.reload} />;
  if (shopSectionsApi.error) return <ErrorLine error={shopSectionsApi.error} onRetry={shopSectionsApi.reload} />;
  if (!orderApi.data) return <p className="text-sm text-text-secondary">{t("block.empty")}</p>;

  const order = orderApi.data;
  const sections = sectionsApi.data ?? [];
  const shopSections = shopSectionsApi.data ?? [];

  const origin = window.location.origin;
  const link = orderLink(origin, order.id);

  const columns: TableColumn[] = [
    { key: "position", label: t("route_sheet.position"), numeric: true },
    { key: "name", label: t("route_sheet.section") },
    { key: "dates", label: t("route_sheet.dates") },
    { key: "norm_hours", label: t("route_sheet.norm_hours"), numeric: true },
    { key: "volume", label: t("route_sheet.volume"), numeric: true },
  ];

  const sortedSections = [...sections].sort((a, b) => a.position - b.position);
  const rows: TableRow[] = sortedSections.map((sec) => {
    const shopSec = shopSections.find((s) => s.id === sec.section_id);
    const dates =
      sec.planned_start && sec.planned_end
        ? `${formatDate(sec.planned_start)} — ${formatDate(sec.planned_end)}`
        : sec.planned_start
          ? formatDate(sec.planned_start)
          : sec.planned_end
            ? formatDate(sec.planned_end)
            : "—";
    const volume = sec.planned_quantity
      ? `${formatQuantity(sec.planned_quantity)}${sec.unit ? ` ${sec.unit}` : ""}`
      : "—";
    return {
      position: sec.position,
      name: shopSec ? shopSec.name : sec.section_id,
      dates,
      norm_hours: sec.norm_hours ? formatHours(sec.norm_hours) : "—",
      volume,
    };
  });

  return (
    <div className="flex flex-col gap-6">
      <div className="flex items-start justify-between gap-6 border-b border-surface-variant pb-6">
        <div className="flex flex-col gap-2">
          <div className="flex items-center gap-3">
            <h1 className="text-2xl font-bold text-text-primary">
              {t("route_sheet.title")}
            </h1>
            <Button
              type="button"
              size="sm"
              variant="outline"
              onClick={() => window.print()}
              className="print:hidden"
              data-print="hide"
            >
              {t("route_sheet.print")}
            </Button>
          </div>
          <div className="text-lg font-semibold text-text-primary">
            {t("order.heading", { number: order.number, title: order.title })}
          </div>
          {order.mass_t && (
            <div className="text-sm text-text-secondary">
              {t("route_sheet.mass", { mass: formatQuantity(order.mass_t) })}
            </div>
          )}
        </div>

        <div className="flex flex-col items-center gap-2">
          <div className="size-36 p-1 bg-surface border border-outline rounded-lg flex items-center justify-center">
            <QrCode text={link} label={t("route_sheet.qr_label")} />
          </div>
          <p className="break-all text-center text-dense text-text-secondary max-w-48">
            {link}
          </p>
        </div>
      </div>

      {sortedSections.length === 0 ? (
        <p className="text-sm text-text-secondary">{t("route_sheet.no_sections")}</p>
      ) : (
        <Table columns={columns} rows={rows} caption={t("route_sheet.title")} />
      )}
    </div>
  );
}

export default RouteSheet;
