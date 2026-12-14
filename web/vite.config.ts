import { readFileSync } from "node:fs";
import { availableParallelism } from "node:os";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";
import { bulatPwa } from "./scripts/pwa-plugin.mjs";
import { ru } from "./src/i18n/ru";

export default defineConfig({
  plugins: [
    react(),
    tailwindcss(),
    bulatPwa({
      name: ru["pwa.name"],
      shortName: ru["pwa.short_name"],
      tokensCss: readFileSync(new URL("./src/styles/tokens.css", import.meta.url), "utf8"),
    }),
  ],
  resolve: {
    // file: dependency installs node_modules inside vendor; keep a single React in the bundle.
    dedupe: ["react", "react-dom"],
  },
  server: {
    proxy: { "/api": "http://127.0.0.1:8000" },
  },
  build: {
    outDir: "dist",
    assetsDir: "assets",
  },
  test: {
    environment: "jsdom",
    setupFiles: ["src/test/setup.ts"],
    // On a 20-core dev laptop, async DOM assertions failed in different suites at 19 workers.
    maxWorkers: Math.min(8, Math.max(1, availableParallelism() - 1)),
    // userEvent typing under jsdom exceeds the 5 s default when the machine is loaded; the assertions stay the same.
    testTimeout: 20_000,
  },
});
