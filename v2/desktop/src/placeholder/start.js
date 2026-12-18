'use strict';
// The start window (desktop src/startup.js): shown, with no engine running, when the library's database
// is not where the app expects it. Every button is always clickable; a click while busy waits its turn.
(function () {
  const $ = (id) => document.getElementById(id);
  const bridge = window.pyphotoDesktop;
  let busy = false;

  function show(section) {
    for (const id of ['ask', 'confirm', 'opening']) $(id).hidden = id !== section;
  }
  function say(text) { $('message').textContent = text || ''; }
  function fill(view) {
    if (!view) return;
    const missing = view.kind === 'missing';
    $('title').textContent = missing ? "We can't find your photo library" : "We don't know where your photo library is";
    $('missing').hidden = !missing;
    $('unreadable').hidden = missing;
    $('path').textContent = view.path || '';
    $('moved').hidden = !view.moveFrom;
    $('moveFrom').textContent = view.moveFrom || '';
    $('problem').textContent = view.problem || '';
    $('pointerFile').textContent = view.pointerFile || '';
    $('saysRow').hidden = view.pointerText === null || view.pointerText === undefined;
    $('pointerText').textContent = view.pointerText || '(nothing)';
    $('keptRow').hidden = !view.keptCopy;
    $('keptCopy').textContent = view.keptCopy || '';
    const keeps = view.freshKeeps;
    $('keepsNone').hidden = !!keeps;
    $('keepsSome').hidden = !keeps;
    $('keepsName').textContent = keeps ? keeps.name : '';
    $('keepsFolder').textContent = keeps ? keeps.folder : '';
  }
  async function choose(action, waiting) {
    if (busy) return;
    busy = true;
    if (waiting) say(waiting);
    try {
      const r = await bridge.startChoice(action);
      if (!r) return;
      if (r.starting) { show('opening'); say(''); return; }
      fill(r.view);
      show('ask');
      say(r.message || '');
    } catch (e) {
      say('Something went wrong: ' + (e && e.message ? e.message : e));
    } finally {
      busy = false;
    }
  }

  $('tryAgain').addEventListener('click', () => choose('try-again', 'Looking again…'));
  $('find').addEventListener('click', () => choose('find', ''));
  // The confirm names the file a new library would set aside, as it is now.
  $('startNew').addEventListener('click', async () => {
    if (busy) return;
    await choose('details', '');
    say('');
    show('confirm');
  });
  $('noBack').addEventListener('click', () => { say(''); show('ask'); });
  $('yesNew').addEventListener('click', () => choose('start-new', 'Starting a new library…'));
  $('quit').addEventListener('click', () => choose('quit', ''));
  choose('details', '');
})();
