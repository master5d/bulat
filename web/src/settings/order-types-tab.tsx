import { Button } from "@desops/ui-kit/components/button";
import { useId, useState } from "react";

import { ApiError, apiFetch } from "../api/client";
import { useApi } from "../api/use-api";
import { Block, ErrorLine } from "../components/block";
import { Checkbox } from "../components/checkbox";
import { FormField } from "../components/form-field";
import { StatusBadge } from "../components/status-badge";
import { Table } from "../components/table";
import { TextInput } from "../components/text-input";
import { t } from "../i18n/t";

type OrderType = { id: string; name: string; position: number; archived: boolean };
type Changes = Partial<Pick<OrderType, "name" | "position" | "archived">>;

export function OrderTypesTab() {
  const types = useApi<OrderType[]>("/order-types?include_archived=true");
  const addId = useId();
  const renameId = useId();
  const [showArchive, setShowArchive] = useState(false);
  const [newName, setNewName] = useState("");
  const [rename, setRename] = useState<{ id: string; name: string } | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const busy = pending || types.loading;
  const title = t("settings.tab.order-types");
  const visible = (rows: OrderType[]) => rows.filter((row) => showArchive || !row.archived);

  async function write(item: OrderType | null, changes: Changes, onSuccess?: () => void) {
    if (busy) return;
    setPending(true);
    setError(null);
    try {
      await apiFetch<OrderType>(item === null ? "/order-types" : `/order-types/${item.id}`, {
        method: item === null ? "POST" : "PATCH",
        json: changes,
      });
      onSuccess?.();
      types.reload();
    } catch (caught) {
      setError(caught instanceof ApiError ? caught : new ApiError(0, "unexpected_error", null));
    } finally {
      setPending(false);
    }
  }

  function rowCells(item: OrderType, previous: OrderType | undefined, next: OrderType | undefined) {
    const edit = rename?.id === item.id ? rename : null;
    const canRename = edit !== null && edit.name.trim() !== "" && edit.name.trim() !== item.name;

    return {
      name: edit === null ? item.name : (
        <form className="flex flex-wrap items-end gap-2 py-1"
          onSubmit={(event) => {
            event.preventDefault();
            if (canRename) void write(item, { name: edit.name.trim() }, () => setRename(null));
          }}>
          <FormField id={renameId} label={t("settings.order_types.name")} error={undefined}>
            {(aria) => <TextInput {...aria} autoFocus maxLength={255} value={edit.name} disabled={busy}
              onChange={(event) => setRename({ id: item.id, name: event.currentTarget.value })} />}
          </FormField>
          <Button type="submit" size="sm" disabled={busy || !canRename}>{t("order.meta.save")}</Button>
          <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => {
            setRename(null);
            setError(null);
          }}>
            {t("settings.order_types.cancel")}
          </Button>
        </form>
      ),
      status: item.archived ? <StatusBadge tone="neutral" label={t("settings.order_types.archived")} /> : null,
      actions: (
        <div className="flex flex-wrap gap-1 py-1">
          {edit === null && (
            <Button size="sm" variant="outline" disabled={busy} onClick={() => {
              setRename({ id: item.id, name: item.name });
              setError(null);
            }}>
              {t("settings.order_types.rename")}
            </Button>
          )}
          <Button size="sm" variant="outline" disabled={busy || previous === undefined}
            onClick={() => { if (previous) void write(item, { position: previous.position }); }}>
            {t("settings.order_types.up")}
          </Button>
          <Button size="sm" variant="outline" disabled={busy || next === undefined}
            onClick={() => { if (next) void write(item, { position: next.position }); }}>
            {t("settings.order_types.down")}
          </Button>
          <Button size="sm" variant="outline" disabled={busy}
            onClick={() => { void write(item, { archived: !item.archived }, () => {
              if (rename?.id === item.id) setRename(null);
            }); }}>
            {t(item.archived ? "settings.order_types.restore" : "settings.order_types.archive")}
          </Button>
        </div>
      ),
    };
  }

  return (
    <div className="flex flex-col gap-3">
      <form className="flex flex-wrap items-end gap-2" onSubmit={(event) => {
        event.preventDefault();
        if (newName.trim() !== "") void write(null, { name: newName.trim() }, () => setNewName(""));
      }}>
        <FormField id={addId} label={t("settings.order_types.new_name")} error={undefined}>
          {(aria) => <TextInput {...aria} maxLength={255} value={newName} disabled={busy}
            onChange={(event) => setNewName(event.currentTarget.value)} />}
        </FormField>
        <Button type="submit" size="sm" disabled={busy || newName.trim() === ""}>{t("settings.order_types.add")}</Button>
      </form>
      <Checkbox label={t("settings.order_types.show_archive")} checked={showArchive}
        onChange={(event) => setShowArchive(event.currentTarget.checked)} />
      {error !== null && <ErrorLine error={error} />}
      <Block title={title} state={{ ...types, loading: types.loading && types.data === null }}
        empty={(rows) => visible(rows).length === 0}
        emptyText={t(types.data?.length ? "settings.order_types.empty_active" : "settings.order_types.empty")}>
        {(rows) => {
          const items = visible(rows);
          return (
            <Table
              caption={title}
              columns={[
                { key: "name", label: t("settings.order_types.name") },
                { key: "status", label: t("order.status") },
                { key: "actions", label: t("settings.order_types.actions") },
              ]}
              rowKeys={items.map((item) => item.id)}
              rows={items.map((item, index) => rowCells(item, items[index - 1], items[index + 1]))}
            />
          );
        }}
      </Block>
    </div>
  );
}
