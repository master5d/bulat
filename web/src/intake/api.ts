import { useMemo } from "react";

import { apiFetch } from "../api/client";
import { useApi } from "../api/use-api";
import type { IntakeEditView, IntakeOp, IntakeView } from "./types";

function base(inquiryId: string): string {
  return `/inquiries/${encodeURIComponent(inquiryId)}`;
}

// 404 not_found means there was no intake yet: no data and no error.
export function useIntake(inquiryId: string): {
  loading: boolean;
  error: ReturnType<typeof useApi<IntakeView>>["error"];
  data: IntakeView | null;
  reload: () => void;
} {
  const state = useApi<IntakeView>(`${base(inquiryId)}/intake`);
  return useMemo(() => {
    const none = state.error !== null && state.error.status === 404 && state.error.code === "not_found";
    return { loading: state.loading, error: none ? null : state.error, data: state.data, reload: state.reload };
  }, [state.loading, state.error, state.data, state.reload]);
}

export function sendIntakeOps(inquiryId: string, revision: number, ops: IntakeOp[]): Promise<IntakeEditView> {
  return apiFetch<IntakeEditView>(`${base(inquiryId)}/intake/edits`, { method: "POST", json: { revision, ops } });
}

export function acceptIntake(inquiryId: string, revision: number, inquiryRevision: number): Promise<{ parts: number; elements: number }> {
  return apiFetch<{ parts: number; elements: number }>(`${base(inquiryId)}/intake/accept`, {
    method: "POST",
    json: { revision, inquiry_revision: inquiryRevision },
  });
}

export function cancelIntake(inquiryId: string, revision: number): Promise<IntakeView> {
  return apiFetch<IntakeView>(`${base(inquiryId)}/intake/cancel`, { method: "POST", json: { revision } });
}

export function uploadProject(
  inquiryId: string,
  file: File,
  replace?: { revision: number },
): Promise<{ file_id: string; intake_id: string }> {
  const body = new FormData();
  body.append("file", file);
  if (replace !== undefined) {
    body.append("replace", "true");
    body.append("revision", String(replace.revision));
  }
  return apiFetch<{ file_id: string; intake_id: string }>(`${base(inquiryId)}/project-files`, { method: "POST", body });
}

export function projectFileUrl(inquiryId: string, fileId: string, page?: number): string {
  const url = `/api/v1${base(inquiryId)}/project-files/${encodeURIComponent(fileId)}`;
  return page === undefined ? url : `${url}#page=${page}`;
}
