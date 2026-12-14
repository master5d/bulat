import { Button } from "@desops/ui-kit/components/button";
import { type FormEvent, useId, useState } from "react";

import { ApiError } from "../api/client";
import { useApi } from "../api/use-api";
import { useAuth } from "../auth/auth-context";
import { Block, ErrorLine } from "../components/block";
import { Checkbox } from "../components/checkbox";
import { asApiError } from "../components/field-error";
import { FormField } from "../components/form-field";
import { StatusBadge } from "../components/status-badge";
import { Table } from "../components/table";
import { TextInput } from "../components/text-input";
import { t } from "../i18n/t";
import {
  type BlockReason,
  type BlockReasonUpdateInput,
  createBlockReason,
  updateBlockReason,
} from "../tasks/tasks-api";

export function BlockReasonsBlock() {
  const { me } = useAuth();
  const isOwner = me?.role === "owner";
  const reasons = useApi<BlockReason[]>(isOwner ? "/block-reasons?all=true" : null);

  const codeId = useId();
  const nameId = useId();
  const renameId = useId();

  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [requiresNote, setRequiresNote] = useState(false);
  const [rename, setRename] = useState<{ id: string; name: string } | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);

  if (!isOwner) return null;

  const busy = pending || reasons.loading;
  const title = t("settings.block_reasons.title");

  async function addReason(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const trimmedCode = code.trim();
    const trimmedName = name.trim();
    if (trimmedCode === "" || trimmedName === "") return;
    setPending(true);
    setError(null);
    try {
      await createBlockReason({ code: trimmedCode, name: trimmedName, requires_note: requiresNote });
      setCode("");
      setName("");
      setRequiresNote(false);
      reasons.reload();
    } catch (caught) {
      setError(asApiError(caught));
    } finally {
      setPending(false);
    }
  }

  async function patchReason(item: BlockReason, changes: BlockReasonUpdateInput, onSuccess?: () => void) {
    if (busy) return;
    setPending(true);
    setError(null);
    try {
      await updateBlockReason(item.id, changes);
      onSuccess?.();
      reasons.reload();
    } catch (caught) {
      setError(asApiError(caught));
    } finally {
      setPending(false);
    }
  }

  // Equal positions are ordered by id on the server: renumber the whole list 1..N, send only the rows that changed.
  async function move(list: readonly BlockReason[], index: number, delta: -1 | 1) {
    if (busy) return;
    const target = index + delta;
    if (target < 0 || target >= list.length) return;
    const order = [...list];
    const [moved] = order.splice(index, 1);
    if (moved === undefined) return;
    order.splice(target, 0, moved);
    setPending(true);
    setError(null);
    try {
      for (const [i, row] of order.entries()) {
        if (row.position !== i + 1) await updateBlockReason(row.id, { position: i + 1 });
      }
    } catch (caught) {
      setError(asApiError(caught));
    } finally {
      setPending(false);
      reasons.reload();
    }
  }

  function rowCells(
    item: BlockReason,
    previous: BlockReason | undefined,
    next: BlockReason | undefined,
    list: readonly BlockReason[],
    index: number,
  ) {
    const edit = rename?.id === item.id ? rename : null;
    const canRename = edit !== null && edit.name.trim() !== "" && edit.name.trim() !== item.name;

    return {
      name:
        edit === null ? (
          <div>
            <div>{item.name}</div>
            <div className="font-mono text-dense text-text-secondary">{item.code}</div>
          </div>
        ) : (
          <form
            className="flex flex-wrap items-end gap-2 py-1"
            onSubmit={(event) => {
              event.preventDefault();
              if (canRename) void patchReason(item, { name: edit.name.trim() }, () => setRename(null));
            }}
          >
            <FormField id={renameId} label={t("settings.block_reasons.name")} error={undefined}>
              {(aria) => (
                <TextInput
                  {...aria}
                  autoFocus
                  maxLength={255}
                  value={edit.name}
                  disabled={busy}
                  onChange={(event) => setRename({ id: item.id, name: event.currentTarget.value })}
                />
              )}
            </FormField>
            <Button type="submit" size="sm" disabled={busy || !canRename}>
              {t("settings.block_reasons.save")}
            </Button>
            <Button
              type="button"
              size="sm"
              variant="outline"
              disabled={busy}
              onClick={() => {
                setRename(null);
                setError(null);
              }}
            >
              {t("settings.block_reasons.cancel")}
            </Button>
          </form>
        ),
      note: t(item.requires_note ? "settings.block_reasons.note_required" : "settings.block_reasons.note_optional"),
      status: (
        <StatusBadge
          tone={item.active ? "good" : "neutral"}
          label={t(item.active ? "settings.block_reasons.active" : "settings.block_reasons.inactive")}
        />
      ),
      actions: (
        <div className="flex flex-wrap gap-1 py-1">
          {edit === null && (
            <Button
              type="button"
              size="sm"
              variant="outline"
              disabled={busy}
              onClick={() => {
                setRename({ id: item.id, name: item.name });
                setError(null);
              }}
            >
              {t("settings.block_reasons.rename")}
            </Button>
          )}
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={busy || previous === undefined}
            onClick={() => {
              void move(list, index, -1);
            }}
          >
            {t("settings.block_reasons.up")}
          </Button>
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={busy || next === undefined}
            onClick={() => {
              void move(list, index, 1);
            }}
          >
            {t("settings.block_reasons.down")}
          </Button>
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={busy}
            onClick={() => {
              void patchReason(item, { active: !item.active }, () => {
                if (rename?.id === item.id) setRename(null);
              });
            }}
          >
            {t(item.active ? "settings.block_reasons.disable" : "settings.block_reasons.enable")}
          </Button>
        </div>
      ),
    };
  }

  return (
    <Block
      title={title}
      state={{ ...reasons, loading: reasons.loading && reasons.data === null }}
      empty={() => false}
      emptyText={t("settings.block_reasons.empty")}
    >
      {(rows) => (
        <div className="flex flex-col gap-3">
          <form className="flex flex-wrap items-end gap-2" onSubmit={addReason}>
            <FormField id={codeId} label={t("settings.block_reasons.code")} error={undefined}>
              {(aria) => (
                <TextInput
                  {...aria}
                  maxLength={64}
                  value={code}
                  disabled={busy}
                  onChange={(event) => setCode(event.currentTarget.value)}
                />
              )}
            </FormField>
            <FormField id={nameId} label={t("settings.block_reasons.name")} error={undefined}>
              {(aria) => (
                <TextInput
                  {...aria}
                  maxLength={255}
                  value={name}
                  disabled={busy}
                  onChange={(event) => setName(event.currentTarget.value)}
                />
              )}
            </FormField>
            <div className="pb-1">
              <Checkbox
                label={t("settings.block_reasons.requires_note")}
                checked={requiresNote}
                disabled={busy}
                onChange={(event) => setRequiresNote(event.currentTarget.checked)}
              />
            </div>
            <Button type="submit" size="sm" disabled={busy || code.trim() === "" || name.trim() === ""}>
              {t("settings.block_reasons.add")}
            </Button>
          </form>
          {error !== null && <ErrorLine error={error} />}
          {rows.length === 0 ? (
            <p className="text-sm text-text-secondary">{t("settings.block_reasons.empty")}</p>
          ) : (
            <Table
              caption={title}
              columns={[
                { key: "name", label: t("settings.block_reasons.name") },
                { key: "note", label: t("settings.block_reasons.requires_note") },
                { key: "status", label: t("order.status") },
                { key: "actions", label: t("settings.block_reasons.actions") },
              ]}
              rowKeys={rows.map((item) => item.id)}
              rows={rows.map((item, index) => rowCells(item, rows[index - 1], rows[index + 1], rows, index))}
            />
          )}
        </div>
      )}
    </Block>
  );
}
