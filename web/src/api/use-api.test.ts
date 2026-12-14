import { expect, test, vi } from "vitest";

import { ApiError } from "./client";
import { reloadReads } from "./use-api";

function read(error: ApiError | null) {
  return { error, reload: vi.fn() };
}

test("reload reads failed or all", () => {
  // One read failed: only it is read again, the answer of the other one stands.
  const failed = read(new ApiError(500, "bulat_error", null));
  const fine = read(null);
  reloadReads([fine, failed]);
  expect(failed.reload).toHaveBeenCalledTimes(1);
  expect(fine.reload).not.toHaveBeenCalled();
  // No read failed, so the body of the block did: every read is read again.
  const reads = [read(null), read(null), read(null)];
  reloadReads(reads);
  expect(reads.map((one) => one.reload.mock.calls.length)).toEqual([1, 1, 1]);
});
