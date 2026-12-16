#!/usr/bin/env node
/*
 * What: fetches the Electron runtime into node_modules/electron/dist when the electron
 * package's own install step could not (it needs Node 22; this machine's tooling is Node 18).
 * Why: Electron 40 and later ship an ESM-only downloader that install.js require()s; a dynamic
 * import works on Node 18. The runtime Electron bundles is its own Node, so only tooling is affected.
 * Outcome: `npx electron --version` works; does nothing when the runtime is already there.
 * Run by "postinstall"; safe to run again.
 */
'use strict';
const fs = require('fs');
const path = require('path');

const pkgDir = path.dirname(require.resolve('electron/package.json'));
const { version } = require(path.join(pkgDir, 'package.json'));
const platformPath = { darwin: 'Electron.app/Contents/MacOS/Electron', win32: 'electron.exe' }[process.platform] || 'electron';

function installed() {
  try {
    return fs.readFileSync(path.join(pkgDir, 'dist', 'version'), 'utf8').replace(/^v/, '').trim() === version &&
      fs.readFileSync(path.join(pkgDir, 'path.txt'), 'utf8') === platformPath &&
      fs.existsSync(path.join(pkgDir, 'dist', platformPath));
  } catch {
    return false;
  }
}

async function main() {
  if (installed()) return;
  const { downloadArtifact } = await import('@electron/get');
  const zip = await downloadArtifact({
    version, artifactName: 'electron', platform: process.platform, arch: process.arch,
    checksums: require(path.join(pkgDir, 'checksums.json')),
  });
  const { extract } = await import('@electron-internal/extract-zip');
  await extract(zip, { dir: path.join(pkgDir, 'dist') });
  const dts = path.join(pkgDir, 'dist', 'electron.d.ts');
  if (fs.existsSync(dts)) fs.renameSync(dts, path.join(pkgDir, 'electron.d.ts'));
  fs.writeFileSync(path.join(pkgDir, 'path.txt'), platformPath);
  console.log(`Electron ${version} runtime installed`);
}

main().catch((e) => { console.error(e.stack || e); process.exit(1); });
