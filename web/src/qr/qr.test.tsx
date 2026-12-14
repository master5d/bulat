import { describe, it, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { qrMatrix } from "./qr-matrix";
import { QrCode } from "./qr-code";
import { decodeQr } from "./qr-decode";
import { QrScanner } from "./qr-scanner";
import { orderLink } from "./links";

describe("qr", () => {
  it("qr round trip through jsqr", () => {
    const origin = "http://127.0.0.1:8000";
    const uuid = "e5a7b8c9-1234-4567-89ab-cdef01234567";
    const link = orderLink(origin, uuid);

    const matrix = qrMatrix(link);
    const count = matrix.length;
    expect(count).toBeGreaterThan(0);

    const quiet = 4;
    const modulePx = 4;
    const totalModules = count + quiet * 2;
    const width = totalModules * modulePx;
    const height = width;

    const data = new Uint8ClampedArray(width * height * 4);
    data.fill(255); // light zone is 255

    for (let r = 0; r < count; r++) {
      const row = matrix[r];
      if (!row) continue;
      for (let c = 0; c < count; c++) {
        if (row[c]) {
          for (let py = 0; py < modulePx; py++) {
            for (let px = 0; px < modulePx; px++) {
              const y = (r + quiet) * modulePx + py;
              const x = (c + quiet) * modulePx + px;
              const idx = (y * width + x) * 4;
              data[idx] = 0;     // R
              data[idx + 1] = 0; // G
              data[idx + 2] = 0; // B
              data[idx + 3] = 255;
            }
          }
        }
      }
    }

    const decoded = decodeQr({ data, width, height } as ImageData);
    expect(decoded).toBe(link);
  });

  it("qr svg has role img label and quiet zone", () => {
    const text = "http://127.0.0.1:8000/w/o/e5a7b8c9-1234-4567-89ab-cdef01234567";
    const label = "Маршрутный лист заказа";
    const matrix = qrMatrix(text);
    const count = matrix.length;
    const expectedSize = count + 8; // quiet zone 4 modules on each side

    render(<QrCode text={text} label={label} className="w-48 h-48" />);

    const svg = screen.getByRole("img", { name: label });
    expect(svg).toBeTruthy();
    expect(svg.getAttribute("data-qr-text")).toBe(text);
    expect(svg.getAttribute("aria-label")).toBe(label);
    expect(svg.getAttribute("viewBox")).toBe(`0 0 ${expectedSize} ${expectedSize}`);
    expect(svg.getAttribute("fill")).toBe("currentColor");
    expect(svg.getAttribute("shape-rendering")).toBe("crispEdges");
  });

  it("scanner reports camera_unavailable without mediaDevices", () => {
    const origMediaDevices = navigator.mediaDevices;
    try {
      // Ensure mediaDevices is absent
      Object.defineProperty(navigator, "mediaDevices", {
        value: undefined,
        configurable: true,
        writable: true,
      });

      const onResult = vi.fn();
      const onError = vi.fn();

      const { unmount } = render(<QrScanner onResult={onResult} onError={onError} />);

      expect(onError).toHaveBeenCalledWith("camera_unavailable");
      expect(onResult).not.toHaveBeenCalled();

      // Verify unmount does not throw
      expect(() => unmount()).not.toThrow();
    } finally {
      Object.defineProperty(navigator, "mediaDevices", {
        value: origMediaDevices,
        configurable: true,
        writable: true,
      });
    }
  });
});
