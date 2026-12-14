// Copies the DesOps ui-kit into web/vendor/desops-ui-kit. The vendor copy is never edited by hand.
import { cp, readdir, rename, rm, stat } from "node:fs/promises";
import { basename, dirname, join, relative, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";

export const KIT_ENTRIES = [
  "components",
  "hooks",
  "lib",
  "index.ts",
  "globals.css",
  "tailwind-theme.ts",
  "tailwind.config.ts",
  "package.json",
];

/** @param {string} name */
function skipped(name) {
  return name === "node_modules" || name === "package-lock.json" || name === "__tests__" || /\.test\./.test(name);
}

/** @param {string} path */
async function exists(path) {
  try {
    await stat(path);
    return true;
  } catch {
    return false;
  }
}

/**
 * Copy kit entries into `dest + ".tmp-<pid>"`, then swap it in with two renames: `dest` to `dest + ".old"`, then the
 * temp dir to `dest`. If the second rename fails, the first is undone (`.old` back to `dest`), the temp dir is removed
 * and the original error is rethrown.
 * A missing entry aborts the sync: the temp dir is removed and `dest` stays untouched.
 * @param {string} src
 * @param {string} dest
 * @param {(from: string, to: string) => Promise<void>} [move] rename seam for tests; `rename` of node:fs/promises by default
 * @returns {Promise<{copied: string[]}>}
 */
export async function syncKit(src, dest, move = rename) {
  const tmp = `${dest}.tmp-${process.pid}`;
  const old = `${dest}.old`;
  /** @type {string[]} */
  let copied;
  await rm(tmp, { recursive: true, force: true });
  try {
    for (const entry of KIT_ENTRIES) {
      const from = join(src, entry);
      if (!(await exists(from))) throw new Error(`kit_entry_missing:${entry}`);
      await cp(from, join(tmp, entry), { recursive: true, filter: (path) => !skipped(basename(path)) });
    }
    copied = (await readdir(tmp, { recursive: true, withFileTypes: true }))
      .filter((item) => item.isFile())
      .map((item) => relative(tmp, join(item.parentPath, item.name)).split(sep).join("/"));
  } catch (error) {
    await rm(tmp, { recursive: true, force: true });
    throw error;
  }
  await rm(old, { recursive: true, force: true });
  const hadCopy = await exists(dest);
  if (hadCopy) await move(dest, old);
  try {
    await move(tmp, dest);
  } catch (error) {
    if (hadCopy) await move(old, dest);
    await rm(tmp, { recursive: true, force: true });
    throw error;
  }
  await rm(old, { recursive: true, force: true });
  return { copied: copied.sort() };
}

const invoked = process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url);
if (invoked) {
  const src = process.argv[2];
  const dest = join(dirname(fileURLToPath(import.meta.url)), "..", "vendor", "desops-ui-kit");
  if (!src) {
    console.error("usage: node scripts/sync-desops-kit.mjs <src>");
    process.exit(1);
  }
  try {
    const { copied } = await syncKit(resolve(src), dest);
    console.log(`synced ${copied.length} paths into vendor/desops-ui-kit`);
  } catch (error) {
    console.error(error instanceof Error ? error.message : String(error));
    process.exit(1);
  }
}
