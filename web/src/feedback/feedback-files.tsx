import { FileText } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { apiFetch } from "../api/client";
import { t } from "../i18n/t";
import { sizeText } from "./feedback-dialog";

// A file of GET /feedback: what the server knows of it, without the bytes.
export type FeedbackFileMeta = { id: string; name: string; mime: string; size: number };

type FileProps = { feedbackId: string; file: FeedbackFileMeta };

// The bytes need the owner's token in a header, so a bare <img src> cannot read them: they come as a blob.
function readFile(feedbackId: string, fileId: string, signal?: AbortSignal): Promise<Blob> {
  return apiFetch<Blob>(`/feedback/${feedbackId}/files/${fileId}`, { method: "GET", responseType: "blob", signal });
}

function Failed({ name }: { name: string }) {
  return (
    <span className="flex max-w-48 flex-col">
      <span className="break-all text-sm text-text-primary">{name}</span>
      <span className="text-dense text-text-secondary">{t("feedback.page.file_failed")}</span>
    </span>
  );
}

// A picture: read at once, shown 6rem high, a link to the full size in a new tab. Its object URL dies with the row.
function Thumbnail({ feedbackId, file }: FileProps) {
  const [state, setState] = useState<{ url: string } | "loading" | "failed">("loading");
  useEffect(() => {
    const controller = new AbortController();
    let url: string | null = null;
    setState("loading");
    readFile(feedbackId, file.id, controller.signal).then(
      (blob) => {
        if (controller.signal.aborted) return;
        url = URL.createObjectURL(blob);
        setState({ url });
      },
      () => {
        if (!controller.signal.aborted) setState("failed");
      },
    );
    return () => {
      controller.abort();
      if (url !== null) URL.revokeObjectURL(url);
    };
  }, [feedbackId, file.id]);

  if (state === "failed") return <Failed name={file.name} />;
  if (state === "loading") return <span aria-hidden="true" className="block size-24 rounded-md bg-surface-variant" />;
  return (
    <a
      href={state.url}
      target="_blank"
      rel="noopener noreferrer"
      className="block rounded-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
    >
      <img src={state.url} alt={file.name} className="h-24 w-auto max-w-48 rounded-md border border-outline object-contain" />
    </a>
  );
}

// A PDF: read only on a press and opened in a new tab; a second press opens the same blob.
function PdfLink({ feedbackId, file }: FileProps) {
  const urlRef = useRef<string | null>(null);
  const alive = useRef(true);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      if (urlRef.current !== null) URL.revokeObjectURL(urlRef.current);
      urlRef.current = null;
    };
  }, []);

  async function open() {
    if (urlRef.current !== null) {
      window.open(urlRef.current, "_blank", "noopener");
      return;
    }
    if (busy) return;
    setBusy(true);
    setFailed(false);
    try {
      const blob = await readFile(feedbackId, file.id);
      if (!alive.current) return;
      urlRef.current = URL.createObjectURL(blob);
      window.open(urlRef.current, "_blank", "noopener");
    } catch {
      if (alive.current) setFailed(true);
    } finally {
      if (alive.current) setBusy(false);
    }
  }

  if (failed) return <Failed name={file.name} />;
  return (
    <button
      type="button"
      aria-busy={busy}
      onClick={() => void open()}
      className="inline-flex items-center gap-1 rounded-sm text-sm text-primary underline underline-offset-2 hover:no-underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
    >
      <FileText aria-hidden="true" className="size-4 shrink-0" />
      <span className="break-all">{t("feedback.page.file_open", { name: file.name, size: sizeText(file.size) })}</span>
    </button>
  );
}

// The attachments under the text of a message on the owner's page; nothing at all when there are none.
export function FeedbackFiles({ feedbackId, files }: { feedbackId: string; files: FeedbackFileMeta[] }) {
  if (files.length === 0) return null;
  return (
    <ul aria-label={t("feedback.page.files")} className="flex flex-wrap items-end gap-3">
      {files.map((file) => (
        <li key={file.id}>
          {file.mime.startsWith("image/") ? (
            <Thumbnail feedbackId={feedbackId} file={file} />
          ) : (
            <PdfLink feedbackId={feedbackId} file={file} />
          )}
        </li>
      ))}
    </ul>
  );
}
