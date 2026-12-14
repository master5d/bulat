import { describe, it, expect } from "vitest";
import { badgeLink, orderLink, parseWorkerLink } from "./links";
import { badgeHash } from "./badge-hash";

describe("links", () => {
  it("parseWorkerLink badge and order", () => {
    const origin = "http://127.0.0.1:8000";
    const secret43 = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNO_1"; // exactly 43 chars
    const orderUuid = "12345678-1234-4234-8234-123456789abc";

    const badgeUrl = badgeLink(origin, secret43);
    expect(badgeUrl).toBe("http://127.0.0.1:8000/w/enter#b=abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNO_1");
    expect(parseWorkerLink(badgeUrl, origin)).toEqual({
      kind: "badge",
      secret: secret43,
    });

    const orderUrl = orderLink(origin, orderUuid);
    expect(orderUrl).toBe("http://127.0.0.1:8000/w/o/12345678-1234-4234-8234-123456789abc");
    expect(parseWorkerLink(orderUrl, origin)).toEqual({
      kind: "order",
      orderId: orderUuid,
    });

    // uuid with error
    const brokenUuidUrl = `${origin}/w/o/12345678-1234-4234-8234-123456789abg`; // 'g' is invalid hex
    expect(parseWorkerLink(brokenUuidUrl, origin)).toBeNull();

    const shortUuidUrl = `${origin}/w/o/12345678-1234-4234-8234-123456789ab`; // too short
    expect(parseWorkerLink(shortUuidUrl, origin)).toBeNull();

    // secret with 42 chars
    const secret42 = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNO_";
    const brokenBadgeUrl = `${origin}/w/enter#b=${secret42}`;
    expect(parseWorkerLink(brokenBadgeUrl, origin)).toBeNull();

    // secret with 44 chars
    const secret44 = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNO_12";
    expect(parseWorkerLink(`${origin}/w/enter#b=${secret44}`, origin)).toBeNull();
  });

  it("parseWorkerLink accepts own origin only", () => {
    const ownOrigin = "http://127.0.0.1:8000";
    const foreignOrigin = "http://evil.com:8000";
    const secret43 = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNO_1";
    const orderUuid = "12345678-1234-4234-8234-123456789abc";

    // foreign origin
    const foreignBadge = badgeLink(foreignOrigin, secret43);
    expect(parseWorkerLink(foreignBadge, ownOrigin)).toBeNull();

    const foreignOrder = orderLink(foreignOrigin, orderUuid);
    expect(parseWorkerLink(foreignOrder, ownOrigin)).toBeNull();

    // javascript:
    expect(parseWorkerLink("javascript:alert(1)", ownOrigin)).toBeNull();

    // /w/enter?b= (query instead of fragment)
    expect(parseWorkerLink(`${ownOrigin}/w/enter?b=${secret43}`, ownOrigin)).toBeNull();

    // non-canonical URLs (review r1)
    const s1 = "1234567890123456789012345678901234567890123";
    expect(parseWorkerLink(`${ownOrigin}/w/enter?b=${s1}&x=1#b=${secret43}`, ownOrigin)).toBeNull();
    expect(parseWorkerLink(`${ownOrigin}/w/enter?x=1#b=${secret43}`, ownOrigin)).toBeNull();
    expect(parseWorkerLink(`${ownOrigin}/w/enter#b=${secret43}&x=1`, ownOrigin)).toBeNull();
    expect(parseWorkerLink(`${ownOrigin}/w/o/${orderUuid}?x=1`, ownOrigin)).toBeNull();
    expect(parseWorkerLink(`${ownOrigin}/w/o/${orderUuid}#b=${secret43}`, ownOrigin)).toBeNull();
    expect(parseWorkerLink(`${ownOrigin}/w/o/${orderUuid}/`, ownOrigin)).toBeNull();
    expect(parseWorkerLink(`http://user:pass@127.0.0.1:8000/w/enter#b=${secret43}`, ownOrigin)).toBeNull();

    // unrelated paths
    expect(parseWorkerLink(`${ownOrigin}/api/v1/shop`, ownOrigin)).toBeNull();
    expect(parseWorkerLink("not-a-valid-url", ownOrigin)).toBeNull();
  });

  it("badgeHash matches python sha256", async () => {
    const hash = await badgeHash("abc");
    expect(hash).toBe("ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");

    // Test insecure context (without crypto.subtle)
    const originalSubtle = crypto.subtle;
    try {
      Object.defineProperty(crypto, "subtle", {
        value: undefined,
        configurable: true,
      });
      await expect(badgeHash("abc")).rejects.toThrow("insecure_context");
    } finally {
      Object.defineProperty(crypto, "subtle", {
        value: originalSubtle,
        configurable: true,
      });
    }
  });
});
