// SPDX-License-Identifier: MIT
// SPDX-FileCopyrightText: 2026 NomDeTom
// The Notepad page's Paste bin mode (web/pastebin.js), in jsdom: the toggle, creating a link,
// the read-only view with its expiry and Copy button, an expired link saying so, and no
// writing over a paste. Static: no hub needed.
// Usage: [JSDOM=…/jsdom] node dom-pastebin.cjs
const { JSDOM } = require(process.env.JSDOM || 'jsdom');
const path = require('path');
const fs = require('fs');
const WEB = path.resolve(__dirname, '../../web');
const html = fs.readFileSync(`${WEB}/notepad.html`, 'utf8');
const js = ['shared-text.js', 'pastebin.js'].map((f) => fs.readFileSync(`${WEB}/${f}`, 'utf8')).join(';\n');
let fails = 0;
const check = (name, cond, info = '') => { console.log(`${cond ? 'PASS' : 'FAIL'} ${name}${cond ? '' : `  ${info}`}`); fails += !cond; };
const wait = (ms = 30) => new Promise((r) => setTimeout(r, ms));
const dom = new JSDOM(html, { url: 'http://box.local/notepad.html', runScripts: 'outside-only', pretendToBeVisual: true });
const w = dom.window, d = w.document;
const calls = [];
const pastes = {};
const expired = new Set();
let copied = '';
Object.defineProperty(w.navigator, 'clipboard', {
  configurable: true,
  value: { writeText: async (text) => { copied += text; } },
});
w.fetch = async (url, opts = {}) => {
  const method = opts.method || 'GET';
  calls.push({ url, method, body: opts.body });
  if (url === '/api/v2/notepad/text') {
    return { ok: false, status: 404, json: async () => ({}), headers: { get: () => '' } };
  }
  if (method === 'POST' && url === '/api/v2/pastebin/') {
    const id = 'a'.repeat(32);
    pastes[id] = { id, text: JSON.parse(opts.body).text, ttl: 24 * 3600, expires_in: 24 * 3600 };
    return { ok: true, status: 201, json: async () => ({ id, path: `/notepad.html#paste=${id}`, ttl: 24 * 3600, expires_in: 24 * 3600 }) };
  }
  const m = url.match(/^\/api\/v2\/pastebin\/([^/]+)$/);
  if (m && method === 'GET') {
    const id = decodeURIComponent(m[1]);
    if (expired.has(id)) {
      return { ok: false, status: 410, json: async () => ({ error: 'This paste has expired.' }) };
    }
    if (pastes[id]) return { ok: true, status: 200, json: async () => pastes[id] };
    return { ok: false, status: 404, json: async () => ({ error: 'Paste not found. It may have expired or been removed.' }) };
  }
  return { ok: false, status: 405, json: async () => ({ error: 'Not here.' }) };
};
w.eval(js);
const t = (n) => n.textContent.replace(/\s+/g, ' ').trim();
const hidden = (id) => d.getElementById(id).hidden;
(async () => {
  await wait();
  const modeGroup = d.querySelector('.mode-toggle');
  const modeChips = modeGroup ? [...modeGroup.querySelectorAll('.chip')] : [];
  check('starts in Notepad mode with the shared text and no paste bin', !hidden('notepad-mode') && hidden('pastebin-mode')
    && d.getElementById('mode-notepad').getAttribute('aria-checked') === 'true' && /Notepad/.test(t(d.getElementById('page-heading'))));
  check('  the Notepad | Paste bin switch is a chip group, as on /admin', !!modeGroup
    && modeGroup.classList.contains('chip-group') && modeGroup.getAttribute('role') === 'radiogroup'
    && modeChips.length === 2 && modeChips.every((c) => c.classList.contains('chip') && c.getAttribute('role') === 'radio'));

  d.getElementById('mode-pastebin').click();
  await wait();
  check('the toggle switches the page to Paste bin mode', hidden('notepad-mode') && !hidden('pastebin-mode')
    && w.location.hash === '#paste' && d.getElementById('mode-pastebin').getAttribute('aria-checked') === 'true'
    && d.getElementById('mode-notepad').getAttribute('aria-checked') === 'false'
    && /Paste bin/.test(t(d.getElementById('page-heading'))) && !hidden('paste-create') && hidden('paste-read'));

  const area = d.getElementById('paste-text');
  const createButton = d.getElementById('paste-create-btn');
  const postsBefore = () => calls.filter((c) => c.method === 'POST' && c.url === '/api/v2/pastebin/').length;
  check('an empty paste: Create link is off with a message, and sends nothing', createButton.disabled
    && /Type some text/.test(t(d.getElementById('paste-state'))), t(d.getElementById('paste-state')));
  area.value = '   \n\t  ';
  area.dispatchEvent(new w.Event('input', { bubbles: true }));
  createButton.click();
  await wait();
  check('  whitespace-only is refused too', createButton.disabled && /Type some text/.test(t(d.getElementById('paste-state')))
    && postsBefore() === 0, t(d.getElementById('paste-state')));
  area.value = 'hostname = box\nport = 1883';
  area.dispatchEvent(new w.Event('input', { bubbles: true }));
  check('  typing real text offers Create link', !createButton.disabled);
  createButton.click();
  await wait(60);
  const id = 'a'.repeat(32);
  check('Create link posts the paste and opens its link', calls.some((c) => c.method === 'POST' && c.url === '/api/v2/pastebin/'
    && JSON.parse(c.body).text === 'hostname = box\nport = 1883') && w.location.hash === `#paste=${id}`);
  check('  the paste is shown read-only, in fixed-width text, with its expiry and link', !hidden('paste-read') && hidden('paste-create')
    && d.getElementById('paste-body').textContent === 'hostname = box\nport = 1883'
    && d.getElementById('paste-body').className.includes('paste-body')
    && /Expires in 24 h of box uptime/.test(t(d.getElementById('paste-meta')))
    && /24 hours of powered-on time/.test(t(d.getElementById('paste-meta')))
    && d.querySelector('#paste-url a').getAttribute('href') === `/notepad.html#paste=${id}`);
  check('  there is no way to save over it', !calls.some((c) => c.method === 'PUT' || c.method === 'PATCH' || c.method === 'DELETE'));

  d.getElementById('paste-copy').click();
  await wait();
  check('Copy puts the paste on the clipboard', copied === 'hostname = box\nport = 1883', copied);
  copied = '';
  d.getElementById('paste-copy-link').click();
  await wait();
  check('Copy link puts its link on the clipboard', copied === `http://box.local/notepad.html#paste=${id}`, copied);

  // Plain HTTP: navigator.clipboard is absent or refuses, and execCommand("copy") takes the selected text.
  Object.defineProperty(w.navigator, 'clipboard', {
    configurable: true,
    value: { writeText: async () => { throw new Error('clipboard needs HTTPS'); } },
  });
  let selected = '';
  d.execCommand = (command) => { selected = w.getSelection().toString(); return command === 'copy'; };
  copied = '';
  d.getElementById('paste-copy').click();
  await wait();
  check('Copy falls back to execCommand over plain HTTP', selected === 'hostname = box\nport = 1883'
    && /^Copied\.$/.test(t(d.getElementById('paste-copy-state'))), { selected, said: t(d.getElementById('paste-copy-state')) });
  selected = '';
  d.getElementById('paste-copy-link').click();
  await wait();
  check('Copy link falls back too', selected === `http://box.local/notepad.html#paste=${id}`
    && /^Link copied\.$/.test(t(d.getElementById('paste-copy-state'))), { selected, said: t(d.getElementById('paste-copy-state')) });
  d.execCommand = () => false;
  d.getElementById('paste-copy').click();
  await wait();
  check('  If both fail it says it could not copy', /Could not copy/.test(t(d.getElementById('paste-copy-state'))),
    t(d.getElementById('paste-copy-state')));

  expired.add('b'.repeat(32));
  w.location.hash = `paste=${'b'.repeat(32)}`;
  await wait(60);
  check('an expired paste link says it has expired', hidden('paste-read') && /expired/i.test(t(d.getElementById('paste-message'))),
    t(d.getElementById('paste-message')));

  d.getElementById('mode-notepad').click();
  await wait();
  check('the toggle returns to the shared Notepad', !hidden('notepad-mode') && hidden('pastebin-mode')
    && d.getElementById('mode-notepad').getAttribute('aria-checked') === 'true'
    && d.getElementById('mode-pastebin').getAttribute('aria-checked') === 'false'
    && /Notepad/.test(t(d.getElementById('page-heading'))));
  console.log(`failures: ${fails}`);
  process.exit(fails ? 1 : 0);
})();
