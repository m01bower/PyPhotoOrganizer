#!/usr/bin/env node
/*
 * Before electron-builder: the frozen engine and ExifTool it ships must be built.
 *
 * What: fails (exit 1) when v2/packaging/dist/engine/pyphoto-engine, its screens or
 * v2/packaging/dist/exiftool/exiftool is missing.
 * Why: electron-builder copies extraResources without complaint when a folder is absent, which
 * would make an installer that cannot start its engine.
 * Outcome: run by `npm run dist` and `npm run dist:dir`; build them with
 * `python ../packaging/build_engine.py` (see README.md, "Installers").
 */
'use strict';
const fs = require('fs');
const path = require('path');
const { ENGINE_EXE_NAME } = require('../src/engine');

const DIST = path.resolve(__dirname, '..', '..', 'packaging', 'dist');
const needed = [
  path.join(DIST, 'engine', ENGINE_EXE_NAME),
  path.join(DIST, 'engine', '_internal', 'screens', 'index.html'),
  path.join(DIST, 'engine', '_internal', 'core', 'db', 'schema.sql'),
  path.join(DIST, 'exiftool', process.platform === 'win32' ? 'exiftool.exe' : 'exiftool'),
];
const missing = needed.filter((f) => !fs.existsSync(f));
if (missing.length) {
  console.error('The installer needs the frozen engine and ExifTool; missing:\n  ' + missing.join('\n  ') +
    '\nBuild them with: ../../.venv/bin/python ../packaging/build_engine.py --screens');
  process.exit(1);
}
console.log('bundle check passed: frozen engine and ExifTool are built');
