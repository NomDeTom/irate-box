// SPDX-License-Identifier: MIT
// SPDX-FileCopyrightText: 2026 NomDeTom
// The Notepad and paste bin settings on /admin in jsdom: the tile choice is a chip group
// (Notepad | Paste bin), not a dropdown, saved through the form's Draft/Save; Clear all pastes
// asks on the page first, posts to the admin route, and says how many it removed.
// Usage: [JSDOM=…/jsdom] node dom-pastebin-admin.cjs
const { JSDOM, VirtualConsole } = require(process.env.JSDOM || 'jsdom');
const path = require('path');
const fs = require('fs');
const WEB = path.resolve(__dirname, '../../web');
const html = fs.readFileSync(`${WEB}/admin.html`, 'utf8');
const js = ['el.js', 'admin-widgets.js', 'admin-layout.js', 'admin.js'].map((f) => fs.readFileSync(`${WEB}/${f}`, 'utf8')).join(';\n');
let fails = 0;
const check = (name, cond, info = '') => { console.log(`${cond ? 'PASS' : 'FAIL'} ${name}${cond ? '' : `  ${info}`}`); fails += !cond; };
const wait = (ms = 30) => new Promise((r) => setTimeout(r, ms));
const dom = new JSDOM(html, { url: 'http://box.local/admin/#saved', runScripts: 'outside-only', virtualConsole: new VirtualConsole(), pretendToBeVisual: true });
const w = dom.window, d = w.document;
const settings = { notepad_tile: 'notepad', paste_ttl_hours: 24 };
const posts = [];
let removed = 2;
let holdClear = false;
let releaseClear = null;
w.fetch = async (url, opts = {}) => {
  const u = String(url), method = opts.method || 'GET';
  if (method === 'POST') {
    const body = JSON.parse(opts.body || '{}');
    posts.push({ url: u, body });
    if (u === '/admin/pastebin/clear') {
      const n = removed;
      removed = 0;
      const response = () => new Response(JSON.stringify({ removed: n }), { status: 200 });
      if (holdClear) {
        return new Promise((resolve) => { releaseClear = () => resolve(response()); });
      }
      return response();
    }
    return new Response('{}', { status: 200 });
  }
  if (u === '/admin/settings') return new Response(JSON.stringify(settings), { status: 200 });
  if (u === '/admin/store') {
    return new Response(JSON.stringify({
      now: 1,
      saves: [],
      usage: { max_total: 1024, total: 10, namespaces: { pastebin: { files: removed, bytes: 10 } } },
      drop: null,
      pastes: removed,
    }), { status: 200 });
  }
  return new Response('{}', { status: 404 });
};
w.eval(js);
const t = (n) => n.textContent.replace(/\s+/g, ' ').trim();
(async () => {
  await wait(150);
  const form = d.getElementById('notepad-settings');
  const group = d.getElementById('notepad-tile-chips');
  const chips = () => [...group.querySelectorAll('.chip')];
  check('the tile choice is a chip group with a radio role, not a dropdown', !!group
    && group.classList.contains('chip-group') && group.getAttribute('role') === 'radiogroup'
    && !form.querySelector('select[name="notepad_tile"]')
    && chips().length === 2 && chips().every((c) => c.getAttribute('role') === 'radio'));
  check('  settings read: the Notepad chip is selected and enabled', chips().length === 2
    && chips().find((c) => c.textContent.trim() === 'Notepad').classList.contains('selected')
    && chips().find((c) => c.textContent.trim() === 'Notepad').getAttribute('aria-checked') === 'true'
    && chips().every((c) => !c.disabled && !c.classList.contains('selected') === (c.textContent.trim() === 'Paste bin')));
  const pasteChip = () => chips().find((c) => c.textContent.trim() === 'Paste bin');
  pasteChip().click();
  check('  clicking Paste bin selects it and marks the section unsaved',
    pasteChip().classList.contains('selected') && pasteChip().getAttribute('aria-checked') === 'true'
    && !form.querySelector('.aw-save').disabled);
  form.querySelector('.aw-discard').click();
  check('  Discard puts the Notepad chip back', chips().find((c) => c.textContent.trim() === 'Notepad').classList.contains('selected')
    && form.querySelector('.aw-save').disabled);

  const clear = d.getElementById('paste-clear-btn');
  const line = d.getElementById('made-pastes-line');
  check('Clear all pastes is in User data, in its Pastes line, showing the live count', !!clear && !!line
    && clear.closest('#made-list') === d.getElementById('made-list') && line.closest('#made') === d.getElementById('made')
    && /Pastes/.test(t(line)) && /2 live pastes/.test(t(d.getElementById('made-pastes')))
    && !form.contains(clear),
  { line: t(line), list: !!clear.closest('#made-list') });
  clear.click();
  await wait();
  const ask = d.querySelector('.aw-ask');
  check('  it asks first, saying the notepad is not changed', !!ask && /cannot be undone/.test(ask.textContent)
    && /Notepad is not changed/.test(ask.textContent), ask && ask.textContent);
  [...ask.querySelectorAll('button')].find((b) => b.textContent === 'Cancel').click();
  await wait();
  check('  Cancel sends nothing', !posts.some((p) => p.url === '/admin/pastebin/clear'));
  holdClear = true;
  clear.click();
  await wait();
  const ask2 = d.querySelector('.aw-ask');
  [...ask2.querySelectorAll('button')].find((b) => b.textContent === 'Clear all pastes').click();
  await wait();
  check('  the Clear all pastes button is busy while the request is in flight',
    clear.classList.contains('is-busy') && clear.getAttribute('aria-busy') === 'true',
    { cls: clear.className, busy: clear.getAttribute('aria-busy'), release: !!releaseClear });
  releaseClear();
  holdClear = false;
  await wait(60);
  const note = d.getElementById('made-pastes-note');
  check('  Confirm posts the clear action and says how many were removed',
    posts.some((p) => p.url === '/admin/pastebin/clear') && /Removed 2 pastes/.test(t(note)) && !note.hidden
    && /No live pastes/.test(t(d.getElementById('made-pastes'))) && !clear.classList.contains('is-busy'),
    { posts, note: t(note), hidden: note.hidden, count: t(d.getElementById('made-pastes')) });
  console.log(`failures: ${fails}`);
  process.exit(fails ? 1 : 0);
})();
