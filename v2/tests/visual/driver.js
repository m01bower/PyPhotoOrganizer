/*
 * The board shooter's Electron side: electron driver.js --config FILE (run by shoot.py).
 *
 * What: starts the real engine the way the desktop app does (desktop/src/engine.js) on the
 * prepared database, opens the screens in an offscreen 1600 x 1000 window, and for each board
 * reloads the app, drives it into the board's state through the real UI (boards.js: clicks
 * and keys at the elements' places, found by their aria labels and words), and saves
 * capturePage() as <out>/<file>.png. Writes <out>/results.json with each board's notes.
 * Why: a screen is accepted only when a screenshot of the real app matches its design board.
 * Outcome: one PNG per board; the engine is stopped and the app quits, even after an error.
 */
'use strict';

const fs = require('fs');
const path = require('path');
const { app, BrowserWindow, ipcMain } = require('electron');

const cfg = JSON.parse(fs.readFileSync(process.argv[process.argv.indexOf('--config') + 1], 'utf8'));
const { startEngine } = require(path.join(cfg.v2, 'desktop', 'src', 'engine.js'));
const BOARDS = require('./boards.js');
const W = 1600;
const H = 1000;

app.commandLine.appendSwitch('force-device-scale-factor', '1');
// The GPU stays on: the map needs WebGL, which offscreen windows only get from it.

const log = fs.createWriteStream(path.join(cfg.out, 'engine.log'));
let engine = null;
const inflight = new Map();   // requests in flight (id -> url), for "the page has settled"

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/** Page-side helpers, installed once per page load. */
const PAGE_LIB = `(() => {
  if (window.__v) return true;
  const visible = (el) => {
    if (!el || !el.getClientRects().length) return false;
    const s = getComputedStyle(el);
    return s.visibility !== 'hidden' && s.display !== 'none' && Number(s.opacity) !== 0;
  };
  const words = (el) => (el.getAttribute('aria-label') || el.textContent || '').replace(/\\s+/g, ' ').trim();
  const CLICKABLE = 'button, a, [role=menuitem], [role=menuitemcheckbox], [role=menuitemradio], [role=tab], [role=option], ' +
    '[role=radio], [role=checkbox], [role=switch], [role=treeitem], [role=gridcell], [role=row], [role=link], [role=button], ' +
    'input, select, textarea, label, summary, li';
  window.__v = {
    els: [],
    find(spec) {
      const o = typeof spec === 'string' ? { name: spec } : spec;
      const root = o.within ? this.find(o.within) : document;
      if (!root) return null;
      let list;
      if (o.selector) {
        list = [...root.querySelectorAll(o.selector)].filter(visible);
        if (o.name) list = list.filter((e) => words(e) === o.name || words(e).startsWith(o.name));
      } else {
        const all = [...root.querySelectorAll('[aria-label]')].filter((e) => visible(e) && e.getAttribute('aria-label') === o.name);
        const exact = [...root.querySelectorAll(CLICKABLE)].filter((e) => visible(e) && words(e) === o.name);
        const starts = [...root.querySelectorAll(CLICKABLE)].filter((e) => visible(e) && words(e).startsWith(o.name));
        const leaf = [...root.querySelectorAll('*')].filter((e) => visible(e) && !e.children.length && e.textContent.trim() === o.name);
        list = all.length ? all : exact.length ? exact : starts.length ? starts : leaf;
      }
      if (!list.length) return null;
      const i = o.nth === undefined ? (o.last ? list.length - 1 : 0) : (o.nth < 0 ? list.length + o.nth : o.nth);
      return list[i] || null;
    },
    point(spec, noClick, dom) {
      const el = this.find(spec);
      if (!el) return null;
      el.scrollIntoView({ block: 'nearest', inline: 'nearest' });
      const r = el.getBoundingClientRect();
      const x = Math.round(r.left + Math.min(r.width / 2, 40)), y = Math.round(r.top + r.height / 2);
      const hit = document.elementFromPoint(x, y);
      if (dom || !noClick && (!hit || !(el === hit || el.contains(hit) || hit.contains(el)))) { el.click(); return { clicked: true }; }
      return { x, y };
    },
    focus(spec) { const el = this.find(spec); if (el) el.focus(); return !!el; },
    busy() { return [...document.images].some((i) => !i.complete) || !!document.querySelector('.cell.loading'); },
  };
  return true;
})()`;

/** Every board starts on one "All photos" tab: the tabs (and each tab's view) are kept in the database,
 * so the previous board's are closed; with none left, the app opens All photos. */
const RESET_TABS = `(async () => {
  const post = (fn, p) => fetch('/api/v1/' + fn, { method: 'POST', credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', Accept: 'application/json' }, body: JSON.stringify(p) }).then((r) => r.json());
  const page = await post('filters/list_viewer_tabs', { page_size: 50 });
  for (const t of (page && page.items) || []) await post('filters/delete_viewer_tab', { tab_id: t.tab_id });
  return true;
})()`;

function ui(win, notes) {
  const wc = win.webContents;
  const js = (code) => wc.executeJavaScript(`${PAGE_LIB}; ${code}`, true);
  const q = (spec) => JSON.stringify(spec);
  const api = {
    note(text) { notes.push(text); },
    async settle(extra = 100) {
      const until = Date.now() + 8000;
      let quiet = 0;
      while (Date.now() < until && quiet < 3) {
        await sleep(100);
        quiet = inflight.size === 0 && !(await js('window.__v.busy()')) ? quiet + 1 : 0;
      }
      if (quiet < 3 && process.env.PYPHOTO_BOARDS_DEBUG) process.stdout.write(`  not settled: ${[...inflight.values()].join(' ')}\n`);
      await sleep(extra);
    },
    async value(spec) { return js(`(window.__v.find(${q(spec)}) || {}).value`); },
    async has(spec) { return js(`!!window.__v.find(${q(spec)})`); },
    async waitFor(spec, ms = 4000) {
      const until = Date.now() + ms;
      // a photo further down the grid is not drawn until it is scrolled to (the grid draws only
      // the rows on screen): after a moment, scroll the grid down a screen at a time to find it
      const inGrid = typeof spec === 'object' && /data-photo-id/.test(spec.selector || '');
      let tries = 0;
      while (Date.now() < until) {
        if (await api.has(spec)) return;
        if (inGrid && ++tries > 10) {
          const moved = await js(`(() => { const g = document.querySelector('.grid-scroll'); if (!g) return false;
            const before = g.scrollTop; g.scrollTop = before + g.clientHeight * 0.8; return g.scrollTop !== before; })()`);
          if (moved) await sleep(150);
        }
        await sleep(100);
      }
      throw new Error(`not on screen: ${typeof spec === 'string' ? spec : JSON.stringify(spec)}`);
    },
    async click(spec, opts = {}) {
      await api.waitFor(spec, opts.wait ?? 4000);
      const p = await js(`window.__v.point(${q(spec)}, false, ${!!opts.dom})`);
      if (p && !p.clicked) {
        wc.sendInputEvent({ type: 'mouseMove', x: p.x, y: p.y });
        const mods = opts.modifiers || [];
        wc.sendInputEvent({ type: 'mouseDown', x: p.x, y: p.y, button: 'left', clickCount: 1, modifiers: mods });
        wc.sendInputEvent({ type: 'mouseUp', x: p.x, y: p.y, button: 'left', clickCount: 1, modifiers: mods });
        if (opts.double) {
          wc.sendInputEvent({ type: 'mouseDown', x: p.x, y: p.y, button: 'left', clickCount: 2 });
          wc.sendInputEvent({ type: 'mouseUp', x: p.x, y: p.y, button: 'left', clickCount: 2 });
        }
      }
      await api.settle(opts.after ?? 100);
    },
    async hover(spec) {
      await api.waitFor(spec);
      const p = await js(`window.__v.point(${q(spec)})`);
      if (p && !p.clicked) wc.sendInputEvent({ type: 'mouseMove', x: p.x, y: p.y });
      await sleep(150);
    },
    /** Drag an element sideways by dx pixels with the mouse (the sidebar's divider). */
    async drag(spec, dx) {
      await api.waitFor(spec);
      const p = await js(`window.__v.point(${q(spec)}, true)`);
      wc.sendInputEvent({ type: 'mouseMove', x: p.x, y: p.y });
      wc.sendInputEvent({ type: 'mouseDown', x: p.x, y: p.y, button: 'left', clickCount: 1 });
      for (let i = 1; i <= 5; i++) {
        wc.sendInputEvent({ type: 'mouseMove', x: Math.round(p.x + (dx * i) / 5), y: p.y, button: 'left' });
        await sleep(30);
      }
      wc.sendInputEvent({ type: 'mouseUp', x: p.x + dx, y: p.y, button: 'left', clickCount: 1 });
      await api.settle();
    },
    /** Turn the mouse wheel over an element (up: zoom in on a map), steps notches. */
    async wheel(spec, steps = 1, up = true) {
      await api.waitFor(spec);
      const p = await js(`window.__v.point(${q(spec)}, true)`);
      for (let i = 0; i < steps; i++) {
        wc.sendInputEvent({ type: 'mouseWheel', x: p.x, y: p.y, deltaX: 0, deltaY: up ? 240 : -240, canScroll: true });
        await sleep(60);
      }
      await api.settle(400);
    },
    /**
     * An old menu path (Import, Review, Albums, Settings, Help › item), reached at its new home:
     * the app has no menus now (operator, 2026-12-17), only the top bar's tabs (Photos, Albums,
     * Import, Utilities, the Settings gear, Help), the sidebar, the filter bar and the keys.
     */
    async menu(name, item) {
      const tab = (label) => api.click({ selector: '.top-tab', name: label });
      const side = (label) => api.click({ selector: '.sidebar button', name: label });
      const openSide = async (section, label) => {
        if (!(await api.has({ selector: '.sidebar button', name: label }))) await side(section);
        await side(label);
      };
      const key = `${name} › ${item}`;
      if (key === 'Import › Import…') return tab('Import');
      if (key === 'Import › Waiting for approval' || key === 'Import › Import history') {
        await tab('Import');
        return api.click({ selector: '.iw-nav-item', name: item });
      }
      if (key === 'Import › Utilities…') return tab('Utilities');
      if (key === 'Albums › Album editor…') return tab('Albums');
      if (key === 'Albums › Save as album…') return api.click({ selector: '.filter-bar button', name: 'Save as smart album' });
      if (name === 'Settings') {
        await api.click({ selector: '.top-icon', name: 'Settings' });
        return api.click({ selector: '.st-nav-item', name: item });
      }
      if (name === 'Help') {
        await api.click({ selector: '.top-icon', name: 'Help' });
        if (item === 'Help') return undefined;
        await api.click({ selector: '.hp-topic', name: 'Importing' });
        return api.click({ selector: '.hp-page-link', name: item });
      }
      if (key === 'Review › Map') return api.click({ selector: '.sidebar .box-toggle', name: 'Map' });
      if (key === 'Review › Delete vault') return openSide('Trash', 'Delete vault');
      if (key === 'Review › Saved filters…') return tab('Albums');   // saved searches are smart albums (D-44)
      if (key === 'Review › Duplicate rules…') {
        await side('Duplicates');
        return api.click({ selector: 'button', name: 'Rules' });
      }
      if (key === 'Review › Delete marked photos…') return api.key('Delete', ['control']);
      if (name === 'Review') return side(item);
      throw new Error(`No new home for the old menu item ${key}`);
    },
    /** One key: 'd', 'Delete', 'Escape', 'Space'... with modifiers ['control', 'shift']. */
    async key(key, modifiers = []) {
      const keyCode = key === ' ' ? 'Space' : key;
      wc.sendInputEvent({ type: 'keyDown', keyCode, modifiers });
      if (key.length === 1) wc.sendInputEvent({ type: 'char', keyCode: key, modifiers });
      wc.sendInputEvent({ type: 'keyUp', keyCode, modifiers });
      await api.settle();
    },
    /** Fill a field the way the browser does after typing (date and time fields, where typed keys do
     * not reach an offscreen window's picker): its value, then input and change events. */
    async fill(spec, value) {
      await api.waitFor(spec);
      await js(`(() => { const el = window.__v.find(${q(spec)}); el.focus();
        const set = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el), 'value').set;
        set.call(el, ${q(value)});
        el.dispatchEvent(new Event('input', { bubbles: true }));
        el.dispatchEvent(new Event('change', { bubbles: true })); })()`);
      await api.settle();
    },
    async type(text) {
      await wc.insertText(text);
      await api.settle();
    },
    async focus(spec) {
      await api.waitFor(spec);
      await js(`window.__v.focus(${q(spec)})`);
    },
    /** Click the n-th photo in the grid (0 is the first); shift/ctrl for ranges and adding. */
    async photo(n, modifiers = []) {
      await api.click({ selector: '[role=gridcell]', nth: n }, { modifiers });
    },
    /** Call the engine as the page does (a scene's clean-up after its shot): returns the result. */
    async post(fn, params) {
      return js(`fetch('/api/v1/' + ${q(fn)}, { method: 'POST', credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', Accept: 'application/json' }, body: JSON.stringify(${q(params)}) })
        .then((r) => r.json())`);
    },
    /** Run code in the page (after the helpers are installed) and return its value. */
    async eval(code) {
      return js(code);
    },
    /** One raw mouse event at (x, y): 'mouseDown', 'mouseMove' (with the button held) or 'mouseUp';
     * button 'left' (the default), 'middle' or 'right'. */
    mouse(type, x, y, button = 'left') {
      const held = type === 'mouseMove' && button !== 'left' ? { modifiers: [`${button}ButtonDown`] } : {};
      wc.sendInputEvent({ type, x: Math.round(x), y: Math.round(y), button, clickCount: 1, ...held });
    },
    /** A key pressed and held (keyDown only), and let go (keyUp): Space held while dragging. */
    keyDown(key, modifiers = []) {
      wc.sendInputEvent({ type: 'keyDown', keyCode: key === ' ' ? 'Space' : key, modifiers });
    },
    keyUp(key, modifiers = []) {
      wc.sendInputEvent({ type: 'keyUp', keyCode: key === ' ' ? 'Space' : key, modifiers });
    },
    sleep,
    async scroll(selector, top) {
      await js(`(() => { const e = document.querySelector(${q(selector)}); if (e) e.scrollTop = ${top}; })()`);
      await api.settle();
    },
  };
  return api;
}

async function shoot(win, board, origin) {
  const notes = [];
  const wc = win.webContents;
  await wc.executeJavaScript(`localStorage.clear(); localStorage.setItem('pyphoto.theme', ${JSON.stringify(board.theme)}); true`);
  await wc.executeJavaScript(RESET_TABS);
  await wc.loadURL(`${origin}/`);
  const u = ui(win, notes);
  let failed = null;
  let cleanup = null;   // a script may return a function that undoes what it changed, run after the shot
  try {
    await u.waitFor({ selector: cfg.ready || '[role=gridcell]' }, 15000);
    await u.settle();
    const script = BOARDS[board.base];
    if (!script) notes.push('state not reachable: no script for this board');
    else cleanup = await script(u);
  } catch (e) {
    failed = String(e && e.message || e);
    notes.push(`state not reachable: ${failed}`);
  }
  await u.settle(400);
  wc.invalidate();
  await sleep(100);
  const image = await wc.capturePage({ x: 0, y: 0, width: W, height: H });
  fs.writeFileSync(path.join(cfg.out, `${board.file}.png`), image.toPNG());
  if (typeof cleanup === 'function') {
    try { await cleanup(); } catch (e) { notes.push(`clean-up after the shot failed: ${e.message}`); }
  }
  return { name: board.name, file: `${board.file}.png`, theme: board.theme, notes };
}

async function main() {
  engine = await startEngine({
    python: cfg.python, engineDir: cfg.v2, dbPath: cfg.db, screensDir: cfg.screens, dbSource: cfg.db_source || null,
    onLog: (line) => log.write(line + '\n'),
  });
  const { origin, launchUrl } = engine.ready;
  // The folder picker answers with the scene's folder (a scene's second card), or nothing chosen.
  ipcMain.handle('pyphoto:pick-folder', () => cfg.pick_folder || null);
  const win = new BrowserWindow({
    width: W, height: H, useContentSize: true, show: false, paintWhenInitiallyHidden: true,
    webPreferences: { offscreen: true, contextIsolation: true, nodeIntegration: false, sandbox: true,
                      preload: path.join(cfg.v2, 'desktop', 'src', 'preload.js') },
  });
  win.webContents.setFrameRate(30);
  const ses = win.webContents.session;
  const done = (d) => { inflight.delete(d.id); };
  ses.webRequest.onBeforeRequest((d, cb) => { inflight.set(d.id, d.url); cb({}); });
  ses.webRequest.onCompleted(done);
  ses.webRequest.onErrorOccurred(done);
  await win.loadURL(launchUrl);
  const results = [];
  for (const board of cfg.boards) {
    const t = Date.now();
    const r = await shoot(win, board, origin);
    r.seconds = (Date.now() - t) / 1000;
    results.push(r);
    process.stdout.write(`${board.file}: ${r.notes.length ? r.notes.join('; ') : 'ok'} (${r.seconds.toFixed(1)} s)\n`);
  }
  fs.writeFileSync(path.join(cfg.out, 'results.json'), JSON.stringify(results, null, 1));
}

let code = 0;
app.whenReady()
  .then(main)
  .catch((e) => {
    code = 1;
    process.stderr.write(`board shooter failed: ${e && e.stack || e}\n${e && e.engineOutput || ''}\n`);
  })
  .finally(async () => {
    if (engine) await engine.stop();
    log.end();
    app.exit(code);
  });
app.on('window-all-closed', () => {});
