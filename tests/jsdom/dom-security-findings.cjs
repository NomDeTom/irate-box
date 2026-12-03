// SPDX-License-Identifier: MIT
// SPDX-FileCopyrightText: 2026 NomDeTom
// The Security page draws findings in the shared shape (irate_box/finding.py) in jsdom: findings made by security.py
// itself (python3 runs it), sent as messages ({id, en, args}) and said on the page in English, each part in its
// place: what was found, why it matters, the notes, the evidence as data, the recommended action, the commands to
// copy; plurals and lists said whole; no message drawn as an object. Static: no hub needed.
// Usage: [JSDOM=…/jsdom] node dom-security-findings.cjs
const { JSDOM, VirtualConsole } = require(process.env.JSDOM || 'jsdom');
const path = require('path');
const fs = require('fs');
const { execFileSync } = require('child_process');
const REPO = path.resolve(__dirname, '../..');
const WEB = `${REPO}/web`;
const html = fs.readFileSync(`${WEB}/admin.html`, 'utf8');
const js = ['el.js', 'admin-widgets.js', 'admin-layout.js', 'admin.js'].map((f) => fs.readFileSync(`${WEB}/${f}`, 'utf8')).join(';\n');
const py = `
import json, sys
sys.path.insert(0, ${JSON.stringify(REPO)})
from irate_box.root import security as s
from irate_box.finding import finding
from irate_box.msg import M
fs = s.ssh_findings({"permitrootlogin": "no", "passwordauthentication": "yes"}, ["lyra", "pi"], {})
fs += s.listener_findings([{"proto": "tcp", "port": 9090, "addr": "0.0.0.0", "unit": "cockpit.socket", "pid": 1, "name": s.named("Cockpit")}], {})
fs += s.cockpit_findings([{"proto": "tcp", "port": 9090, "addr": "0.0.0.0", "unit": "cockpit.socket", "pid": 1, "name": s.named("Cockpit")}], {})
fs += [s.security_updates_finding(["openssl", "libc6"], 3.2)]
fs[-1].update({"lists_age_days": 3.2, "waiting": 2, "fetched": 0, "packages": ["openssl", "libc6"]})  # as the scan adds them
fs += [finding("firewall", M("firewall.title", "Hotspot firewall"), "problem",
               M("firewall.not-loaded", "The hotspot firewall is enabled, but its rules are not loaded."),
               commands=["nft list table inet irate_box"])]
# Guest internet access shared, two of its four protections off (each a row of On and Off).
from irate_box.root import share, firewall
st = dict(share.load()); st["contain"] = {k: i % 2 == 0 for i, k in enumerate(share.CONTAIN)}
share.load = lambda: st; share.on = lambda _st: True; firewall.loaded = lambda: True
fs += s.share_findings()
# Root and sudo: a passwordless rule and an account in the docker group, two settings of one card.
s._nopasswd_rules = lambda: [("90-lyra", "lyra ALL=(ALL) NOPASSWD: ALL", "lyra")]
fs += s.sudo_findings({}, {"passwordauthentication": "no"})
s._group_members = lambda: {"docker": {"lyra"}}
s._login_accounts = lambda: {"lyra"}
fs += s.group_findings({})
print(json.dumps({"at": 1790000000, "listeners": [{"proto": "tcp", "port": 9090, "addr": "0.0.0.0", "unit": "cockpit.socket", "name": s.named("Cockpit")}],
                  "findings": fs}))
`;
const scan = JSON.parse(execFileSync('python3', ['-c', py], { encoding: 'utf8' }));
scan.at = Math.floor(Date.now() / 1000);   // fresh: the page does not ask for a scan of its own
const sec = { hub: [], accepted: {}, scan, log: [], pending: 0, results: [], deep: {}, imports: {}, audit: null };
const errors = [];
const vc = new VirtualConsole();
vc.on('jsdomError', (e) => { if (!/scrollTo|Not implemented/.test(e.message)) errors.push('jsdom: ' + e.message); });
vc.on('error', (...a) => { if (!/Error: HTTP 404$/.test(a.join(' '))) errors.push('console: ' + a.join(' ')); });
const dom = new JSDOM(html, { url: 'http://box.local/admin/#security', runScripts: 'outside-only', virtualConsole: vc, pretendToBeVisual: true });
const w = dom.window;
const posted = [];
w.fetch = async (u, opts) => {
  if (u !== '/admin/security') return new Response('{}', { status: 404 });
  if (opts && opts.method === 'POST') {
    posted.push(JSON.parse(opts.body));
    return new Response(JSON.stringify({ id: `job-${posted.length}` }), { status: 200 });
  }
  return new Response(JSON.stringify(sec), { status: 200 });
};
w.eval(js);
let fails = 0;
const check = (name, cond, info = '') => { console.log(`${cond ? 'PASS' : 'FAIL'} ${name}${cond ? '' : `  ${info}`}`); fails += !cond; };
const wait = (ms = 80) => new Promise((r) => setTimeout(r, ms));
(async () => {
  await wait();
  w.eval('loadSecurity')();
  await wait();
  const d = w.document;
  const t = (n) => (n ? n.textContent.replace(/\s+/g, ' ').trim() : '');
  const card = (id) => d.getElementById(`sec-${id}`);

  const pw = card('ssh-password');
  const lines = (n) => [...n.querySelectorAll('.setting-desc')].map(t);
  check('SSH password sign-in: a row of the SSH card, then its notes; why it matters is the Security doctor\'s',
    pw && !!pw.closest('#security-card-ssh') && JSON.stringify(lines(pw)) === JSON.stringify(['These accounts have a key for SSH on the box: lyra and pi.'])
    && !/guess a password/.test(t(pw)), pw && lines(pw));
  check('  the note, its list of accounts said whole', /These accounts have a key for SSH on the box: lyra and pi\./.test(t(pw)), t(pw));
  check('  a setting, not a card to act on: both values as options, the one in effect marked; no recommended action',
    [...pw.querySelectorAll('.chip')].map((b) => `${t(b)}${b.classList.contains('selected') ? '*' : ''}`).join('|') === 'A password or a key*|A key only'
    && !/Recommended action/.test(t(pw)), t(pw));

  const ck = card('cockpit');
  check('Cockpit: its evidence (port, address, unit) as data, one item each',
    ck && JSON.stringify([...ck.querySelectorAll('.fevidence li')].map(t)) === JSON.stringify(['TCP 9090', '0.0.0.0', 'cockpit.socket']), ck && t(ck));
  const row = d.querySelector('#security-listeners tbody tr');
  check('Cockpit: one setting with its three values, the one in effect marked',
    ck && [...ck.querySelectorAll('.chip')].map((b) => `${t(b)}${b.classList.contains('selected') ? '*' : ''}`).join('|') === 'On the network*|On loopback only|Off', ck && t(ck));
  check('the listening table: Cockpit\'s port links to its setting, no port and address said again (the columns say them)',
    row && !!row.querySelector('a[href="#sec-cockpit"]') && !/TCP 9090 on/.test(t(row)), row && t(row));

  const fw = card('firewall');
  check('a command: in a box to copy, exactly as typed, no full stop added',
    fw && [...fw.querySelectorAll('.fdo-cmd code')].map(t).join('|') === 'nft list table inet irate_box', fw && t(fw));

  // The Updates card draws the state, not the finding: the count, the lists' age, the packages in a fold.
  const upd = d.getElementById('updates-security');
  check('Updates: the plural said whole, the age of the lists, the packages in a fold',
    upd && /2 security updates are waiting\./.test(t(upd)) && /Checked 3 days ago\./.test(t(upd)) && !/null/.test(t(upd)), upd && t(upd));
  // Last on the card, as a package card's builds kept.
  const waitingFold = d.querySelector('#debian-packages details');
  check('  the packages waiting in a fold of their own, last on the card, one item each',
    waitingFold && t(waitingFold.querySelector('summary')) === '2 packages waiting'
    && [...waitingFold.querySelectorAll('li')].map(t).join('|') === 'openssl|libc6'
    && !!(d.getElementById('debian-auto-fold').compareDocumentPosition(waitingFold) & w.Node.DOCUMENT_POSITION_FOLLOWING),
    waitingFold && t(waitingFold));

  // Guest internet access: two rows turned back on at once, both shown as chosen, both sent at one Save.
  const guest = card('guest-net');
  const offRows = guest ? [...guest.querySelectorAll('.aw-field')].filter((f) => /Off\*/.test(
    [...f.querySelectorAll('.chip')].map((b) => `${t(b)}${b.classList.contains('selected') ? '*' : ''}`).join('|'))) : [];
  const byRow = guest ? [...guest.querySelectorAll('.aw-field')].at(-1) : null;
  check('Guest internet access: three protections as On and Off, two of them off', offRows.length === 2, guest && t(guest));
  check('  how the box identifies a guest: the last row, by hardware address or IP address',
    byRow && /How the box identifies a guest/.test(t(byRow))
    && [...byRow.querySelectorAll('.chip')].map((b) => `${t(b)}${b.classList.contains('selected') ? '*' : ''}`).join('|')
      === 'By hardware address*|By IP address', byRow && t(byRow));
  const onChip = (f) => [...f.querySelectorAll('.chip')].find((b) => t(b) === 'On');
  offRows.forEach((f) => onChip(f).click());
  await wait();
  const rowsNow = [...card('guest-net').querySelectorAll('.aw-field')].filter((f) => f.querySelector('.chip.pending'));
  check('  both rows turned on stay chosen until Save (the second does not undo the first)',
    rowsNow.length === 2 && rowsNow.every((f) => t(f.querySelector('.chip.selected')) === 'On'), t(card('guest-net')));
  card('guest-net').querySelector('.aw-save').click();
  await wait(300);
  const sent = posted.filter((b) => b.action === 'fix').map((b) => b.choice);
  check('  Save sends each row\'s choice, one request each',
    sent.length === 2 && new Set(sent).size === 2 && sent.every((c) => /^share-contain-[a-z_]+-on$/.test(c)), JSON.stringify(posted));

  // Root and sudo: one card, a row for each setting; changes to two of them go at one Save.
  // The helper's answer to guest access's two requests: the page is no longer waiting.
  sec.results = posted.map((b, i) => ({ id: `job-${i + 1}`, ok: true, message: 'Done.' }));
  w.eval('loadSecurity')();
  await wait(200);
  const rootCard = d.getElementById('security-card-root');
  const chipIn = (sel, word) => [...rootCard.querySelectorAll(`${sel} .chip`)].find((b) => t(b) === word);
  check('Root and sudo: passwordless sudo and the docker group as rows of one card, one Save',
    rootCard && /Passwordless sudo \(90-lyra\)/.test(t(rootCard)) && /The docker group: lyra/.test(t(rootCard))
    && rootCard.querySelectorAll('.aw-foot').length === 1, rootCard && t(rootCard));
  posted.length = 0;
  chipIn('#sec-sudo-nopasswd', 'Off').click();
  await wait();
  chipIn('#sec-group-docker', 'Not in the group').click();
  await wait();
  d.getElementById('security-card-root').querySelector('.aw-save').click();
  await wait(300);
  const sentRoot = posted.filter((b) => b.action === 'fix').map((b) => b.choice).sort().join(' ');
  check('  both sent at one Save', sentRoot === 'group-drop:lyra@docker sudo-drop:90-lyra', JSON.stringify(posted));

  // A Security action button keeps its wait across the poll that redraws the card.
  sec.results = posted.map((b, i) => ({ id: `job-${i + 1}`, ok: true, message: 'Done.' }));
  w.eval('loadSecurity')();
  await wait(200);
  posted.length = 0;
  sec.results = [];
  const action = [...d.querySelectorAll('#debian-buttons button[data-update]')].find((b) => !b.disabled);
  const key = action && action.dataset.wait;
  action.click();
  await wait(150);
  const fresh = () => [...d.querySelectorAll('[data-wait]')].find((node) => node.dataset.wait === key);
  check('a Security action: its button waits while the helper has it', key && fresh() && fresh().classList.contains('is-busy')
    && fresh().getAttribute('aria-busy') === 'true', key);
  const id = `job-${posted.length}`;
  sec.results = [{ id, ok: true, message: 'Done.' }];
  w.eval('loadSecurity')();
  await wait(100);
  check('  and the wait ends with the answer, on the redrawn button', fresh() && !fresh().classList.contains('is-busy') && !fresh().hasAttribute('aria-busy'));

  const waitKeys = [...d.querySelectorAll('[data-wait]')].map((n) => n.dataset.wait);
  check('no two connected buttons share a wait key', new Set(waitKeys).size === waitKeys.length,
    waitKeys.filter((k, i) => waitKeys.indexOf(k) !== i));
  // The helper busy with a scan: actions stay greyed with the pane's sentence and no ring.
  sec.pending = 1;
  d.documentElement.dataset.helperBusy = 'true';
  d.documentElement.dataset.helperStuck = 'false';
  d.documentElement.dataset.helperDoing = 'a security scan';
  w.eval('loadSecurity')();
  await wait(150);
  const held = d.querySelector('#debian-buttons button[data-update]');
  const line = d.querySelector('#security > .helper-status');
  check('a Security action held by the busy helper: greyed, no ring, no aria-busy', held && held.disabled
    && !held.classList.contains('is-busy') && !held.hasAttribute('aria-busy'), held && held.className);
  check('  and the pane says what the helper is doing', line && !line.hidden
    && t(line) === 'The root helper is busy with a security scan. Other actions wait until it finishes.', t(line));
  const ckChip = [...card('cockpit').querySelectorAll('.chip')].find((chip) => t(chip) === 'Off');
  const css = fs.readFileSync(`${WEB}/style.css`, 'utf8');
  check('  a pending scan disables the choices, with the reason in the tooltip',
    ckChip && ckChip.disabled && ckChip.title === 'The root helper is busy. This choice waits until it finishes.',
    ckChip && [ckChip.disabled, ckChip.title]);
  check('  a disabled chip looks disabled, and still reads as chosen when it is',
    /\.chip\.chip:disabled\s*\{[^}]*color:\s*var\(--muted\)[^}]*cursor:\s*not-allowed/s.test(css)
    && /\.chip\.chip:not\(:disabled\):hover/.test(css) && /\.chip\.chip\.selected:disabled\s*\{[^}]*color:\s*var\(--accent-ink\)/s.test(css));
  sec.pending = 0;
  d.documentElement.dataset.helperBusy = 'false';
  w.eval('loadSecurity')();
  await wait(100);
  const ckFree = [...card('cockpit').querySelectorAll('.chip')].find((chip) => t(chip) === 'Off');
  check('  the queue empty: the choices come back', ckFree && !ckFree.disabled && ckFree.title === '',
    ckFree && [ckFree.disabled, ckFree.title]);

  // A question asked beside a finding action in the Security doctor survives the poll's redraw, follows the
  // action's data-wait key, acts when answered, and is cancelled with a word when the finding is gone.
  sec.scan.findings.push({ id: 'test-action', title: 'A test action', status: 'problem', summary: 'Something to do.',
    actions: [{ choice: 'test-choice', label: 'Do the thing' }] });
  w.eval('loadSecurity')();
  await wait(100);
  w.answerAsks = false;
  const actionButton = () => d.querySelector('#sec-test-action button.action-btn');
  const box = () => d.querySelector('.aw-ask');
  let answered = null;
  w.eval("window.__answer = null; AW.confirmHere('Do the thing?', { anchor: document.querySelector('#sec-test-action button.action-btn') }).then((yes) => { window.__answer = yes; })");
  await wait();
  const questionKey = actionButton() && actionButton().dataset.wait;
  check('a Security doctor question is drawn beside the finding action', !!box() && questionKey && box().previousElementSibling
    && box().previousElementSibling.contains(actionButton()), box() && box().textContent);
  for (const n of [1, 2]) {
    w.eval('loadSecurity')();
    await wait();
    const fresh = [...d.querySelectorAll('[data-wait]')].find((node) => node.dataset.wait === questionKey);
    check(`  after poll ${n} it stays, beside the action drawn again`, !!box() && !!fresh && box().previousElementSibling
      && box().previousElementSibling.contains(fresh), card('test-action') && t(card('test-action')));
  }
  box().querySelector('button.primary').click();
  await wait();
  check('  answering it acts', w.__answer === true, w.__answer);
  w.eval("window.__answer = null; AW.confirmHere('Do the thing?', { anchor: document.querySelector('#sec-test-action button.action-btn') }).then((yes) => { window.__answer = yes; })");
  await wait();
  check('a Security doctor question is open again', !!box());
  sec.scan.findings = sec.scan.findings.filter((finding) => finding.id !== 'test-action');
  w.eval('loadSecurity')();
  await wait();
  const gone = d.querySelector('.aw-ask-gone');
  check('a finding gone while its question is open: the question cancelled, with a word',
    !box() && gone && /question was cancelled/.test(gone.textContent), gone && gone.textContent);
  check('  and the answer it never got did not act', w.__answer === false, w.__answer);

  const all = d.body.textContent;
  check('no message drawn as an object, no placeholder left unfilled', !/\[object Object\]|\{[a-z_]+\}/.test(all),
    (all.match(/.{40}(\[object Object\]|\{[a-z_]+\}).{40}/) || [''])[0]);
  check('no errors', !errors.length, errors.join(' | '));
  console.log(fails ? `${fails} failure(s)` : 'ok');
  process.exit(fails ? 1 : 0);
})();
