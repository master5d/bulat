// Vite plugin for Bulat PWA (W7): service worker, manifest, icons.
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";
import zlib from "node:zlib";

/**
 * @param {string} css
 * @returns {Record<string, string>}
 */
export function readTokens(css) {
  /** @type {Record<string, string>} */
  const tokens = {};
  const cleaned = css.replace(/\/\*[\s\S]*?\*\//g, "");
  const regex = /(--color-[a-zA-Z0-9_-]+)\s*:\s*([^;]+);/g;
  for (const match of cleaned.matchAll(regex)) {
    tokens[match[1]] = match[2].trim();
  }
  return tokens;
}

/**
 * @param {Record<string, string>} tokens
 * @param {{name: string, shortName: string}} options
 * @returns {Record<string, any>}
 */
export function buildManifest(tokens, { name, shortName }) {
  return {
    name,
    short_name: shortName,
    lang: "ru",
    start_url: "/w/",
    scope: "/w/",
    display: "standalone",
    background_color: tokens["--color-background"],
    theme_color: tokens["--color-primary"],
    icons: [
      {
        src: "/icon-192.png",
        sizes: "192x192",
        type: "image/png",
      },
      {
        src: "/icon-512.png",
        sizes: "512x512",
        type: "image/png",
      },
      {
        src: "/icon.svg",
        sizes: "any",
        type: "image/svg+xml",
      },
    ],
  };
}

/**
 * @param {string[]} fileNames
 * @returns {string[]}
 */
export function precacheList(fileNames) {
  return fileNames
    .filter((f) => f.startsWith("assets/") || f.startsWith("/assets/"))
    .map((f) => (f.startsWith("/") ? f : "/" + f))
    .sort();
}

/**
 * @param {string[]} precache
 * @returns {string}
 */
export function swVersion(precache) {
  return createHash("sha256").update(JSON.stringify(precache)).digest("hex").slice(0, 12);
}

/**
 * @param {string} template
 * @param {string} core
 * @param {string[]} precache
 * @returns {string}
 */
export function renderSw(template, core, precache) {
  const version = swVersion(precache);
  const precacheJson = JSON.stringify(precache);
  const strippedCore = core
    .replace(/^\s*export\s*\{[^}]*\}\s*;?/gm, "")
    .replace(/^\s*export\s+(?:async\s+)?(?:function\*?|class|const|let|var)\s+/gm, (m) => m.replace(/export\s+/, ""))
    .replace(/^\s*export\s+/gm, "");
  return template
    .replace(/["']__SW_VERSION__["']|__SW_VERSION__/g, JSON.stringify(version))
    .replace(/__PRECACHE__/g, precacheJson)
    .replace(/\/\*\s*__SW_CORE__\s*\*\/|__SW_CORE__/g, strippedCore);
}

/**
 * @param {Record<string, string>} colors
 * @returns {{primary: string, onPrimary: string}}
 */
function resolveColors(colors) {
  const primary = colors.primary ?? colors["--color-primary"];
  const onPrimary = colors.onPrimary ?? colors["--color-on-primary"];
  return { primary, onPrimary };
}

/**
 * @param {string} hex
 * @returns {[number, number, number]}
 */
function parseHex(hex) {
  const clean = hex.replace("#", "").trim();
  if (clean.length === 3) {
    return [
      parseInt(clean[0] + clean[0], 16),
      parseInt(clean[1] + clean[1], 16),
      parseInt(clean[2] + clean[2], 16),
    ];
  }
  return [
    parseInt(clean.slice(0, 2), 16),
    parseInt(clean.slice(2, 4), 16),
    parseInt(clean.slice(4, 6), 16),
  ];
}

/**
 * @param {number} size
 * @param {Record<string, string>} colors
 * @returns {Uint8Array}
 */
export function iconRgb(size, colors) {
  const { primary, onPrimary } = resolveColors(colors);
  const primaryRgb = parseHex(primary);
  const onPrimaryRgb = parseHex(onPrimary);
  const out = new Uint8Array(size * size * 3);
  const scale = size / 24;

  const topMinX = 6 * scale;
  const topMaxX = 18 * scale;
  const topMinY = 6 * scale;
  const topMaxY = 9 * scale;

  const webMinX = 10.5 * scale;
  const webMaxX = 13.5 * scale;
  const webMinY = 9 * scale;
  const webMaxY = 15 * scale;

  const botMinX = 6 * scale;
  const botMaxX = 18 * scale;
  const botMinY = 15 * scale;
  const botMaxY = 18 * scale;

  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      const inTop = x >= topMinX && x < topMaxX && y >= topMinY && y < topMaxY;
      const inWeb = x >= webMinX && x < webMaxX && y >= webMinY && y < webMaxY;
      const inBot = x >= botMinX && x < botMaxX && y >= botMinY && y < botMaxY;
      const color = inTop || inWeb || inBot ? onPrimaryRgb : primaryRgb;
      const idx = (y * size + x) * 3;
      out[idx] = color[0];
      out[idx + 1] = color[1];
      out[idx + 2] = color[2];
    }
  }
  return out;
}

/**
 * @param {Record<string, string>} colors
 * @returns {string}
 */
export function iconSvg(colors) {
  const { primary, onPrimary } = resolveColors(colors);
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="100%" height="100%">
  <rect width="24" height="24" fill="${primary}"/>
  <rect x="6" y="6" width="12" height="3" fill="${onPrimary}"/>
  <rect x="10.5" y="9" width="3" height="6" fill="${onPrimary}"/>
  <rect x="6" y="15" width="12" height="3" fill="${onPrimary}"/>
</svg>
`;
}

// CRC32 table
const crcTable = new Uint32Array(256);
for (let n = 0; n < 256; n++) {
  let c = n;
  for (let k = 0; k < 8; k++) {
    c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
  }
  crcTable[n] = c >>> 0;
}

/**
 * @param {Buffer} buf
 * @returns {number}
 */
function crc32(buf) {
  let c = 0xffffffff;
  for (let i = 0; i < buf.length; i++) {
    c = crcTable[(c ^ buf[i]) & 0xff] ^ (c >>> 8);
  }
  return (c ^ 0xffffffff) >>> 0;
}

/**
 * @param {string} type
 * @param {Buffer | null} data
 * @returns {Buffer}
 */
function createChunk(type, data) {
  const typeBuf = Buffer.from(type, "ascii");
  const len = data ? data.length : 0;
  const chunk = Buffer.alloc(4 + 4 + len + 4);
  chunk.writeUInt32BE(len, 0);
  typeBuf.copy(chunk, 4);
  if (data) {
    data.copy(chunk, 8);
  }
  const crcData = Buffer.concat([typeBuf, data ?? Buffer.alloc(0)]);
  const crcVal = crc32(crcData);
  chunk.writeUInt32BE(crcVal, 8 + len);
  return chunk;
}

/**
 * @param {number} width
 * @param {number} height
 * @param {Uint8Array} rgb
 * @returns {Buffer}
 */
export function encodePng(width, height, rgb) {
  const signature = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);

  const ihdrData = Buffer.alloc(13);
  ihdrData.writeUInt32BE(width, 0);
  ihdrData.writeUInt32BE(height, 4);
  ihdrData.writeUInt8(8, 8); // bit depth 8
  ihdrData.writeUInt8(2, 9); // color type 2 (RGB)
  ihdrData.writeUInt8(0, 10); // compression method 0
  ihdrData.writeUInt8(0, 11); // filter method 0
  ihdrData.writeUInt8(0, 12); // interlace method 0
  const ihdrChunk = createChunk("IHDR", ihdrData);

  const rowSize = 1 + width * 3;
  const rawData = Buffer.alloc(height * rowSize);
  for (let y = 0; y < height; y++) {
    const rawOffset = y * rowSize;
    rawData[rawOffset] = 0; // filter 0 (None)
    const rgbOffset = y * width * 3;
    Buffer.from(rgb.buffer, rgb.byteOffset + rgbOffset, width * 3).copy(rawData, rawOffset + 1);
  }

  const compressedData = zlib.deflateSync(rawData);
  const idatChunk = createChunk("IDAT", compressedData);
  const iendChunk = createChunk("IEND", Buffer.alloc(0));

  return Buffer.concat([signature, ihdrChunk, idatChunk, iendChunk]);
}

/**
 * @param {{name: string, shortName: string, tokensCss: string}} config
 * @returns {import("vite").Plugin}
 */
export function bulatPwa({ name, shortName, tokensCss }) {
  return {
    name: "bulat-pwa",
    enforce: "post",
    generateBundle(options, bundle) {
      const css = typeof tokensCss === "string" ? tokensCss : "";
      const tokens = readTokens(css);

      for (const token of ["--color-primary", "--color-on-primary", "--color-background"]) {
        if (!tokens[token]) {
          this.error(`Missing required token: ${token}`);
          return;
        }
      }

      const colors = {
        primary: tokens["--color-primary"],
        onPrimary: tokens["--color-on-primary"],
      };

      const precache = precacheList(Object.keys(bundle));
      const __dirname = fileURLToPath(new URL(".", import.meta.url));
      const templatePath = resolve(__dirname, "../pwa/sw-template.js");
      const corePath = resolve(__dirname, "../pwa/sw-core.js");
      const template = readFileSync(templatePath, "utf8");
      const core = readFileSync(corePath, "utf8");

      const swContent = renderSw(template, core, precache);
      this.emitFile({
        type: "asset",
        fileName: "sw.js",
        source: swContent,
      });

      const manifest = buildManifest(tokens, { name, shortName });
      this.emitFile({
        type: "asset",
        fileName: "manifest.webmanifest",
        source: JSON.stringify(manifest, null, 2),
      });

      this.emitFile({
        type: "asset",
        fileName: "icon.svg",
        source: iconSvg(colors),
      });

      this.emitFile({
        type: "asset",
        fileName: "icon-192.png",
        source: encodePng(192, 192, iconRgb(192, colors)),
      });

      this.emitFile({
        type: "asset",
        fileName: "icon-512.png",
        source: encodePng(512, 512, iconRgb(512, colors)),
      });
    },
  };
}
