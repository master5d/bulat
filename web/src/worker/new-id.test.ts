import { describe, expect, it } from "vitest";
import { newId } from "./new-id";

describe("new-id", () => {
  it("newId without randomUUID is v4", () => {
    const originalRandomUUID = crypto.randomUUID;
    try {
      // Simulate insecure context where crypto.randomUUID is absent
      // @ts-expect-error test override
      delete crypto.randomUUID;

      const set = new Set<string>();
      const uuidV4Regex =
        /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

      for (let i = 0; i < 1000; i++) {
        const id = newId();
        expect(id).toMatch(uuidV4Regex);
        set.add(id);
      }
      expect(set.size).toBe(1000);
    } finally {
      if (originalRandomUUID) {
        crypto.randomUUID = originalRandomUUID;
      }
    }
  });
});
