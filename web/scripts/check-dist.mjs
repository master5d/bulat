// Checks the built cockpit: no external references, the ui-kit Material classes made it into the CSS,
// no @keyframes, and the motion floor of styles/motion.css is present.
import { readdirSync, readFileSync } from "node:fs";
import { join, relative, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";

// Without these classes the ui-kit components render transparent (no MaterialThemeProvider in Bulat). The last two
// are the cockpit tokens of the field frame and of the dense text: a build without them loses both without a word.
export const REQUIRED_CLASSES = [
  ".bg-primary",
  ".text-on-primary",
  ".bg-surface-variant",
  ".text-on-surface",
  ".bg-error\\/10",
  ".bg-black\\/80",
  ".bg-background",
  ".text-text-primary",
  ".border-outline",
  ".text-dense",
];

const EXTERNAL = String.raw`(?:https?:|\/\/)`;
const HTML_REF = new RegExp(String.raw`\b(?:src|href)\s*=\s*["']?(${EXTERNAL}[^"'\s>]*)`, "gi");
const CSS_URL = new RegExp(String.raw`url\(\s*["']?(${EXTERNAL}[^"')\s]*)`, "gi");
const CSS_IMPORT = new RegExp(String.raw`@import\s+(?:url\(\s*)?["']?(${EXTERNAL}[^"')\s;]*)`, "gi");

const KEYFRAMES = /@(?:-[a-z]+-)?keyframes\s+([^\s{]+)/gi;

// Motion 2 from DESIGN.md: web/src/styles/motion.css leaves only color transitions (exactly these seven properties).
export const MOTION_FLOOR_PROPERTIES = [
  "color",
  "background-color",
  "border-color",
  "outline-color",
  "text-decoration-color",
  "fill",
  "stroke",
];

/**
 * Top-level rules without nested blocks: a rule inside @layer does not outrank the Tailwind utilities.
 * @param {string} css
 * @returns {{selector: string, body: string}[]}
 */
function topLevelRules(css) {
  const text = css.replace(/\/\*[\s\S]*?\*\//g, "");
  /** @type {{selector: string, body: string}[]} */
  const rules = [];
  let depth = 0;
  let start = 0;
  let open = 0;
  let nested = false;
  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i];
    if (ch === "{") {
      if (depth === 0) open = i;
      else nested = true;
      depth += 1;
    } else if (ch === "}") {
      depth -= 1;
      if (depth === 0) {
        if (!nested) rules.push({ selector: text.slice(start, open).trim(), body: text.slice(open + 1, i) });
        nested = false;
        start = i + 1;
      }
    } else if (ch === ";" && depth === 0) {
      start = i + 1;
    }
  }
  return rules;
}

/** @param {string} css */
function hasMotionFloor(css) {
  const wanted = [...MOTION_FLOOR_PROPERTIES].sort().join(",");
  return topLevelRules(css).some(({ selector, body }) => {
    if (!selector.split(",").some((part) => part.trim() === "*")) return false;
    const decls = new Map(
      body
        .split(";")
        .map((decl) => decl.split(":"))
        .filter((pair) => pair.length >= 2)
        .map(([name = "", ...value]) => [name.trim().toLowerCase(), value.join(":").trim().toLowerCase()]),
    );
    const properties = (decls.get("transition-property") ?? "").split(",").map((p) => p.trim()).filter(Boolean);
    return decls.get("animation") === "none" && [...properties].sort().join(",") === wanted;
  });
}

/** @param {string} text */
function escapeRegExp(text) {
  return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/**
 * @param {{path: string, text: string}[]} files
 * @param {{assets?: string[], sw?: string | null, manifest?: boolean}} [options]
 * @returns {string[]}
 */
export function checkDist(files, options) {
  /** @type {string[]} */
  const found = [];
  let css = "";
  for (const { path, text } of files) {
    const patterns = path.endsWith(".html") ? [HTML_REF] : path.endsWith(".css") ? [CSS_URL, CSS_IMPORT] : [];
    for (const pattern of patterns) {
      for (const match of text.matchAll(pattern)) found.push(`external_ref:${path}:${match[1]}`);
    }
    if (path.endsWith(".css")) {
      for (const match of text.matchAll(KEYFRAMES)) found.push(`keyframes:${path}:${match[1]}`);
      css += `${text}\n`;
    }
  }
  for (const cls of REQUIRED_CLASSES) {
    if (!new RegExp(`${escapeRegExp(cls)}(?![\\w-])`).test(css)) found.push(`missing_class:${cls}`);
  }
  if (!hasMotionFloor(css)) found.push("missing_motion_floor");

  if (options) {
    if (!options.sw) {
      found.push("missing_file:sw.js");
    } else {
      const lines = options.sw
        .split(/\r?\n/)
        .filter((line) => line.startsWith("const PRECACHE = "));
      let precacheArray = null;
      if (lines.length === 1) {
        let raw = lines[0].slice("const PRECACHE = ".length).trim();
        if (raw.endsWith(";")) {
          raw = raw.slice(0, -1).trim();
        }
        try {
          const parsed = JSON.parse(raw);
          if (Array.isArray(parsed) && parsed.every((item) => typeof item === "string")) {
            precacheArray = parsed;
          }
        } catch {
          // unreadable
        }
      }

      if (precacheArray === null) {
        found.push("precache_unreadable:sw.js");
      } else if (options.assets) {
        const precacheSet = new Set(precacheArray);
        for (const asset of options.assets) {
          const target = asset.startsWith("/") ? asset : "/" + asset;
          if (!precacheSet.has(target)) {
            const pathName = asset.startsWith("/") ? asset.slice(1) : asset;
            found.push(`precache_missing:${pathName}`);
          }
        }
        const assetPathsWithSlash = new Set(options.assets.map((a) => (a.startsWith("/") ? a : "/" + a)));
        for (const entry of precacheArray) {
          const entryWithSlash = entry.startsWith("/") ? entry : "/" + entry;
          if (!assetPathsWithSlash.has(entryWithSlash)) {
            found.push(`precache_extra:${entry}`);
          }
        }
      }
    }
    if (!options.manifest) {
      found.push("missing_file:manifest.webmanifest");
    }
  }

  return found;
}

/** @param {string} dir @returns {string[]} */
function walk(dir) {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) =>
    entry.isDirectory() ? walk(join(dir, entry.name)) : [join(dir, entry.name)],
  );
}

const invoked = process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url);
if (invoked) {
  const dist = resolve(process.argv[2] ?? "dist");
  const allEntries = walk(dist);
  const files = allEntries
    .filter((file) => file.endsWith(".html") || file.endsWith(".css"))
    .map((file) => ({ path: relative(dist, file).split(sep).join("/"), text: readFileSync(file, "utf8") }));

  const relPaths = allEntries.map((file) => relative(dist, file).split(sep).join("/"));
  const swEntry = allEntries.find((f) => relative(dist, f).split(sep).join("/") === "sw.js");
  const manifestExists = relPaths.includes("manifest.webmanifest");
  const assets = relPaths.filter((p) => p.startsWith("assets/"));

  const options = {
    assets,
    sw: swEntry ? readFileSync(swEntry, "utf8") : null,
    manifest: manifestExists,
  };

  const found = checkDist(files, options);
  for (const line of found) console.error(line);
  if (found.length > 0) process.exit(1);
  console.log(`check-dist: ${files.length} files clean`);
}
