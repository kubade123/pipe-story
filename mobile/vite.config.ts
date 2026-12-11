/// <reference types="vitest/config" />
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";
import { svelte } from "@sveltejs/vite-plugin-svelte";
import { svelteTesting } from "@testing-library/svelte/vite";

// The phone reuses the desktop journal components (app/src/lib) and their CSS.
// `dedupe` makes those files use this project's svelte, never a second copy.
const shared = fileURLToPath(new URL("../app/src/lib", import.meta.url));
const host = process.env.TAURI_DEV_HOST;

export default defineConfig({
  plugins: [svelte(), svelteTesting()],
  clearScreen: false,
  resolve: { alias: { $shared: shared }, dedupe: ["svelte", "@tauri-apps/api"] },
  server: {
    port: 5174,
    strictPort: true,
    host: host || false,
    hmr: host ? { protocol: "ws", host, port: 5175 } : undefined,
    fs: { allow: [".", "../app/src", "../app/public/demo", "../pipeline/pipestory/locales"] },
  },
  build: { target: "es2022", outDir: "dist", emptyOutDir: true },
  test: { environment: "jsdom", include: ["src/**/*.test.ts"], setupFiles: ["src/test-setup.ts"], testTimeout: 30000, hookTimeout: 30000 },
});
