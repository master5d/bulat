import { newId } from "../worker/new-id";

// The limits of the server per message (plan 44): at most 3 attachments and 10 MiB together.
export const ATTACH_MAX_FILES = 3;
export const ATTACH_MAX_BYTES = 10 * 1024 * 1024;
export const ATTACH_MIMES = ["image/png", "image/jpeg", "image/webp", "application/pdf"] as const;

// An ArrayBuffer, not a Blob: it is cloned into IndexedDB everywhere, fake-indexeddb included. The id comes from the
// client, so a retry of the same file is the same record on the server (200 instead of a second row).
export type FeedbackAttachment = { id: string; name: string; mime: string; size: number; bytes: ArrayBuffer };

export type AddRefusal = "count" | "size" | "type";

// Why the next file does not fit, or null. The server checks the bytes again; this only spares a useless upload.
export function checkAdd(current: FeedbackAttachment[], size: number, mime: string): null | AddRefusal {
  if (!(ATTACH_MIMES as readonly string[]).includes(mime)) return "type";
  if (current.length >= ATTACH_MAX_FILES) return "count";
  const used = current.reduce((sum, a) => sum + a.size, 0);
  if (used + size > ATTACH_MAX_BYTES) return "size";
  return null;
}

export async function toAttachment(file: File): Promise<FeedbackAttachment> {
  const bytes = await file.arrayBuffer();
  return { id: newId(), name: file.name, mime: file.type, size: bytes.byteLength, bytes };
}

// Which step of a send failed: the feedback itself or one of its files. Only a failure of the feedback may give the
// message a new id (409 feedback_conflict); after a file failure the feedback is on the server under its id already.
export type SendStep = "feedback" | "file";

export class FeedbackSendError extends Error {
  constructor(
    readonly step: SendStep,
    readonly error: unknown,
    // The files that reached the server before the failure.
    readonly sent: readonly string[],
    // The file that failed, on the file step.
    readonly fileId: string | null = null,
  ) {
    super(`feedback send failed at the ${step} step`);
    this.name = "FeedbackSendError";
  }
}

// The feedback first, then its files one by one; a failure says at which step and which files went before it.
export async function sendInSteps(
  files: FeedbackAttachment[],
  postFeedback: () => Promise<unknown>,
  postFile: (file: FeedbackAttachment) => Promise<unknown>,
): Promise<void> {
  try {
    await postFeedback();
  } catch (error) {
    throw new FeedbackSendError("feedback", error, []);
  }
  const sent: string[] = [];
  for (const file of files) {
    try {
      await postFile(file);
    } catch (error) {
      throw new FeedbackSendError("file", error, sent, file.id);
    }
    sent.push(file.id);
  }
}

// The body of POST /feedback/{id}/files: the id of the file and the file under its name.
export function attachmentForm(a: FeedbackAttachment): FormData {
  const form = new FormData();
  form.append("id", a.id);
  form.append("file", new File([a.bytes], a.name, { type: a.mime }));
  return form;
}
