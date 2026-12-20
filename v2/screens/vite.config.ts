/// <reference types="vitest" />
/**
 * Dev setup: `npm run engine` starts the engine with stand-ins on ENGINE_PORT (8765) and writes
 * .engine.json; `npm run dev` serves the screens and proxies /api and /img to it.
 *
 * The engine refuses foreign page origins and calls without its key (api/security.py), so the
 * proxy drops the dev server's Origin header and adds the key header from .engine.json.
 * In a real run the engine serves the built screens itself and the key comes in the launch cookie.
 */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { defineConfig, type ProxyOptions } from "vite";
import react from "@vitejs/plugin-react";

const ENGINE_FILE = resolve(__dirname, ".engine.json");

function engineInfo(): { url?: string; key?: string } {
  try {
    return JSON.parse(readFileSync(ENGINE_FILE, "utf8"));
  } catch {
    return {};
  }
}

const target = process.env.ENGINE_URL ?? `http://127.0.0.1:${process.env.ENGINE_PORT ?? "8765"}`;

const toEngine: ProxyOptions = {
  target,
  changeOrigin: true,
  configure(proxy) {
    proxy.on("proxyReq", (req) => {
      req.removeHeader("origin");
      req.removeHeader("referer");
      const key = process.env.ENGINE_KEY ?? engineInfo().key;
      if (key) req.setHeader("X-PyPhoto-Key", key);
    });
  },
};

export default defineConfig({
  plugins: [react()],
  server: { port: 5173, proxy: { "/api": toEngine, "/img": toEngine, "/maps": toEngine, "/screen-choices.js": toEngine } },
  build: { outDir: "dist", sourcemap: true },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["src/test/setup.ts"],
    css: false,
    // Child processes, one file at a time: vitest's thread pool stalls between jsdom files on Node 18.
    pool: "forks",
    fileParallelism: false,
    testTimeout: 15000,
  },
});
