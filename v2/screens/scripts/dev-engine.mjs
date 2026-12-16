#!/usr/bin/env node
/**
 * Start the engine for screen development: a fresh database, every module from its stand-in.
 *
 *   npm run engine               (port 8765; ENGINE_PORT to change it)
 *   PYPHOTO_PYTHON=/path/python npm run engine
 *   npm run engine -- --keep     (reuse the database from the last run)
 *
 * Writes .engine.json ({url, key, launch_url}) for the dev server's proxy (vite.config.ts).
 * The stand-ins serve sample photos 1-48 with real thumbnails.
 */
import { spawn, spawnSync } from "node:child_process";
import { existsSync, mkdirSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const screens = resolve(here, "..");
const v2 = resolve(screens, "..");

function findPython() {
  if (process.env.PYPHOTO_PYTHON) return process.env.PYPHOTO_PYTHON;
  let dir = v2;
  for (let i = 0; i < 8; i++) {
    const candidate = join(dir, ".venv", "bin", "python");
    if (existsSync(candidate)) return candidate;
    const parent = dirname(dir);
    if (parent === dir) break;
    dir = parent;
  }
  return "python3";
}

const python = findPython();
const port = process.env.ENGINE_PORT ?? "8765";
const dbDir = join(screens, ".dev-db");
const db = join(dbDir, "dev.db");
const keep = process.argv.includes("--keep");

mkdirSync(dbDir, { recursive: true });
if (!keep || !existsSync(db)) {
  for (const suffix of ["", "-wal", "-shm"]) rmSync(db + suffix, { force: true });
  const made = spawnSync(python, ["-c", `import core.db as d; d.create_database(${JSON.stringify(db)})`],
    { cwd: v2, stdio: "inherit" });
  if (made.status !== 0) process.exit(made.status ?? 1);
}

const engine = spawn(python, ["-m", "api", "--db", db, "--standins", "all", "--port", port],
  { cwd: v2, stdio: ["ignore", "pipe", "inherit"] });
let buffer = "";
engine.stdout.on("data", (chunk) => {
  buffer += chunk.toString();
  let nl;
  while ((nl = buffer.indexOf("\n")) >= 0) {
    const line = buffer.slice(0, nl);
    buffer = buffer.slice(nl + 1);
    try {
      const msg = JSON.parse(line);
      if (msg.event === "ready") {
        writeFileSync(join(screens, ".engine.json"), JSON.stringify(msg, null, 2));
        console.log(`engine ready at ${msg.url} - now run: npm run dev`);
        continue;
      }
    } catch { /* not JSON: the engine's own output */ }
    console.log(line);
  }
});
const stop = () => engine.kill("SIGINT");
process.on("SIGINT", stop);
process.on("SIGTERM", stop);
engine.on("exit", (code) => {
  rmSync(join(screens, ".engine.json"), { force: true });
  process.exit(code ?? 0);
});
