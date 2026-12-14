// @vitest-environment node
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import zlib from "node:zlib";
import { describe, expect, test, vi } from "vitest";

import {
  buildManifest,
  bulatPwa,
  encodePng,
  iconRgb,
  iconSvg,
  precacheList,
  readTokens,
  renderSw,
  swVersion,
} from "./pwa-plugin.mjs";
import { activateVersion, installVersion, onSwMessage, routeFor } from "../pwa/sw-core.js";

describe("pwa-plugin", () => {
  test("manifest scope and colors from tokens", () => {
    const tokensCss = readFileSync(resolve(import.meta.dirname, "../src/styles/tokens.css"), "utf8");
    const tokens = readTokens(tokensCss);
    const manifest: Record<string, any> = buildManifest(tokens, {
      name: "Булат — приложение рабочего",
      shortName: "Булат",
    });

    expect(manifest.start_url).toBe("/w/");
    expect(manifest.scope).toBe("/w/");
    expect(manifest.display).toBe("standalone");
    expect(manifest.lang).toBe("ru");
    expect(manifest.background_color).toBe(tokens["--color-background"]);
    expect(manifest.theme_color).toBe(tokens["--color-primary"]);

    // bulatPwa with CSS missing --color-on-primary
    const cssWithoutOnPrimary = tokensCss.replace(/--color-on-primary\s*:[^;]+;/g, "");
    const emit1 = vi.fn();
    const p1 = bulatPwa({
      name: "Булат — приложение рабочего",
      shortName: "Булат",
      tokensCss: cssWithoutOnPrimary,
    });
    expect(() => {
      (p1 as any).generateBundle.call(
        {
          emitFile: emit1,
          error: (msg: string) => {
            throw new Error(msg);
          },
        },
        {},
        {},
      );
    }).toThrow(/--color-on-primary/);
    expect(emit1).not.toHaveBeenCalled();

    // bulatPwa with CSS missing --color-background
    const cssWithoutBackground = tokensCss.replace(/--color-background\s*:[^;]+;/g, "");
    const emit2 = vi.fn();
    const p2 = bulatPwa({
      name: "Булат — приложение рабочего",
      shortName: "Булат",
      tokensCss: cssWithoutBackground,
    });
    expect(() => {
      (p2 as any).generateBundle.call(
        {
          emitFile: emit2,
          error: (msg: string) => {
            throw new Error(msg);
          },
        },
        {},
        {},
      );
    }).toThrow(/--color-background/);
    expect(emit2).not.toHaveBeenCalled();
  });

  test("precache lists every asset", () => {
    const list = precacheList(["assets/b.css", "assets/a.js", "index.html"]);
    expect(list).toEqual(["/assets/a.js", "/assets/b.css"]);

    const version = swVersion(list);
    expect(version).toMatch(/^[0-9a-f]{12}$/);
    expect(version).not.toBe(swVersion(["/assets/a.js"]));

    const template = 'const VERSION = "__SW_VERSION__";\nconst PRECACHE = __PRECACHE__;\n/* __SW_CORE__ */\nself.addEventListener("message", () => self.skipWaiting());';
    const core = "export function dummy() { return 1; }";
    const sw = renderSw(template, core, list);
    expect(sw).toContain(JSON.stringify(list));
    expect(sw).toContain(version);
  });

  test("png icons decode", () => {
    const tokensCss = readFileSync(resolve(import.meta.dirname, "../src/styles/tokens.css"), "utf8");
    const tokens = readTokens(tokensCss);

    function hexToRgb(hex: string): [number, number, number] {
      const clean = hex.replace("#", "").trim();
      if (clean.length === 3) {
        const c0 = clean[0] ?? "";
        const c1 = clean[1] ?? "";
        const c2 = clean[2] ?? "";
        return [
          parseInt(c0 + c0, 16),
          parseInt(c1 + c1, 16),
          parseInt(c2 + c2, 16),
        ];
      }
      return [
        parseInt(clean.slice(0, 2), 16),
        parseInt(clean.slice(2, 4), 16),
        parseInt(clean.slice(4, 6), 16),
      ];
    }

    const expectedPrimary = hexToRgb(tokens["--color-primary"]!);
    const expectedOnPrimary = hexToRgb(tokens["--color-on-primary"]!);

    const emittedFiles = new Map<string, any>();
    const fakeContext = {
      emitFile: vi.fn((file: any) => {
        emittedFiles.set(file.fileName, file);
      }),
      error: vi.fn((msg: string) => {
        throw new Error(msg);
      }),
    };

    const plugin = bulatPwa({
      name: "Булат — приложение рабочего",
      shortName: "Булат",
      tokensCss,
    });

    (plugin as any).generateBundle.call(fakeContext, {}, {});

    for (const size of [192, 512]) {
      const emitted = emittedFiles.get(`icon-${size}.png`);
      expect(emitted).toBeDefined();
      const png: Buffer = emitted.source;

      // Signature
      const signature = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
      expect(png.subarray(0, 8)).toEqual(signature);

      // IHDR
      expect(png.readUInt32BE(8)).toBe(13);
      expect(png.toString("ascii", 12, 16)).toBe("IHDR");
      expect(png.readUInt32BE(16)).toBe(size);
      expect(png.readUInt32BE(20)).toBe(size);

      // Find IDAT
      let offset = 8;
      let idatData: Buffer | null = null;
      while (offset < png.length) {
        const len = png.readUInt32BE(offset);
        const type = png.toString("ascii", offset + 4, offset + 8);
        if (type === "IDAT") {
          idatData = png.subarray(offset + 8, offset + 8 + len);
          break;
        }
        offset += 12 + len;
      }
      expect(idatData).not.toBeNull();

      const inflated = zlib.inflateSync(idatData!);
      expect(inflated.length).toBe(size * (1 + size * 3));

      const rowLength = 1 + size * 3;
      // Corner pixel (0, 0)
      const cornerR = inflated[1];
      const cornerG = inflated[2];
      const cornerB = inflated[3];
      expect([cornerR, cornerG, cornerB]).toEqual(expectedPrimary);

      // Pixel in the center of top flange: grid x = 12, y = 7.5
      const px = Math.floor((12 * size) / 24);
      const py = Math.floor((7.5 * size) / 24);
      const shelfOffset = py * rowLength + 1 + px * 3;
      const shelfR = inflated[shelfOffset];
      const shelfG = inflated[shelfOffset + 1];
      const shelfB = inflated[shelfOffset + 2];
      expect([shelfR, shelfG, shelfB]).toEqual(expectedOnPrimary);
    }
  });

  test("sw routes shell assets and passes api", () => {
    const origin = "https://example.com";

    expect(routeFor(new URL("https://example.com/w/"), "GET", "navigate", origin)).toBe("shell");
    expect(routeFor(new URL("https://example.com/w/o/123"), "GET", "navigate", origin)).toBe("shell");
    expect(routeFor(new URL("https://example.com/assets/x.js"), "GET", "cors", origin)).toBe("asset");

    expect(routeFor(new URL("https://example.com/api/v1/worker/me"), "GET", "cors", origin)).toBe("pass");
    expect(routeFor(new URL("https://example.com/orders"), "GET", "navigate", origin)).toBe("pass");
    expect(routeFor(new URL("https://other.com/assets/x.js"), "GET", "cors", origin)).toBe("pass");
    expect(routeFor(new URL("https://example.com/assets/x.js"), "POST", "cors", origin)).toBe("pass");
  });

  test("sw install is all or nothing", async () => {
    // Success case
    const successCache = {
      addAll: vi.fn().mockResolvedValue(undefined),
      put: vi.fn(),
    };
    const successCaches = {
      open: vi.fn().mockResolvedValue(successCache),
    };
    await installVersion(successCaches as unknown as CacheStorage, "v1", ["/w/", "/assets/a.js"]);
    expect(successCaches.open).toHaveBeenCalledTimes(1);
    expect(successCaches.open).toHaveBeenCalledWith("bulat-w-v1");
    expect(successCache.addAll).toHaveBeenCalledTimes(1);
    expect(successCache.addAll).toHaveBeenCalledWith(["/w/", "/assets/a.js"]);
    expect(successCache.put).not.toHaveBeenCalled();

    // Fake CacheStorage rejected
    const fakeCache = {
      addAll: vi.fn().mockRejectedValue(new Error("network error")),
      put: vi.fn(),
    };
    const fakeCaches = {
      open: vi.fn().mockResolvedValue(fakeCache),
    };

    await expect(
      installVersion(fakeCaches as unknown as CacheStorage, "v1", ["/w/", "/assets/a.js"]),
    ).rejects.toThrow("network error");
    expect(fakeCaches.open).toHaveBeenCalledTimes(1);
    expect(fakeCaches.open).toHaveBeenCalledWith("bulat-w-v1");
    expect(fakeCache.addAll).toHaveBeenCalledTimes(1);
    expect(fakeCache.addAll).toHaveBeenCalledWith(["/w/", "/assets/a.js"]);
    expect(fakeCache.put).not.toHaveBeenCalled();

    // Activate
    const deleted: string[] = [];
    const deleteFn = vi.fn().mockImplementation((k: string) => {
      deleted.push(k);
      return Promise.resolve(true);
    });
    const fakeCachesActivate = {
      keys: vi.fn().mockResolvedValue(["bulat-w-v1", "bulat-w-v2", "other"]),
      delete: deleteFn,
    };
    const claim = vi.fn().mockResolvedValue(undefined);
    await activateVersion(fakeCachesActivate as unknown as CacheStorage, "v2", claim);
    expect(deleted).toEqual(["bulat-w-v1"]);
    expect(claim).toHaveBeenCalledTimes(1);
    const lastDeleteOrder = Math.max(...deleteFn.mock.invocationCallOrder);
    const claimOrder = claim.mock.invocationCallOrder[0];
    expect(claimOrder).toBeGreaterThan(lastDeleteOrder);

    // onSwMessage
    const skipWaiting = vi.fn().mockResolvedValue(undefined);
    onSwMessage({ type: "other" }, skipWaiting);
    onSwMessage("string", skipWaiting);
    onSwMessage(null, skipWaiting);
    expect(skipWaiting).not.toHaveBeenCalled();
    onSwMessage({ type: "skip-waiting" }, skipWaiting);
    expect(skipWaiting).toHaveBeenCalledTimes(1);

    // renderSw template check
    const template = readFileSync(resolve(import.meta.dirname, "../pwa/sw-template.js"), "utf8");
    const core = readFileSync(resolve(import.meta.dirname, "../pwa/sw-core.js"), "utf8");
    const rendered = renderSw(template, core, ["/assets/a.js"]);

    const skipWaitingMatches = rendered.match(/self\.skipWaiting/g) || [];
    expect(skipWaitingMatches.length).toBe(1);
    expect(rendered.includes(".put(")).toBe(false);
  });
});
