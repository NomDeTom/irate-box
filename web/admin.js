// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 NomDeTom
// Every /admin change carries X-Irate-Admin, which the hub requires (server.py _forged): a page
// elsewhere cannot send it with the owner's cached login.
const ADMIN_HEADERS = {
  "Content-Type": "application/json",
  "X-Irate-Admin": "1",
};
// Admin options. The gate is the web server's basic auth on /admin/* -- by the time this page
// loads, the operator has already authenticated. Each toggle saves on change; there is
// no Save button to forget to press.

// --- the menu --------------------------------------------------------------------------
// Built by admin-layout.js (AL) from its table and the apps' manifests : pages
// holding the sections below, the address naming a section. Everything keeps loading in the
// background, so the sidebar's badges stay current whichever page is open.
// A word beside a section's sidebar entry: "new", "working", ... or nothing.
const badge = AL.badge;
// Is this section on the page that's showing? (The loaders that wait to be seen.)
const paneShown = AL.shown;

// Each pane's data is asked for when the page opens; on a small board two dozen answers at once are slow,
// the shown pane's among them. So GETs go out a few at a time, the shown pane's first, then those no pane
// owns (the page's own settings), then the rest; the others go straight out. PANE_OF: an address's panes.
const PANE_OF = {
  "/admin/network": ["network"],
  "/admin/hotspot": ["network"],
  "/admin/health": ["health", "clock"],
  "/admin/update": ["updates", "updoctor"],
  "/admin/packages": ["updates"],
  "/admin/security": ["security", "secdoctor"],
  "/admin/tls": ["security"],
  "/admin/library": ["books", "sources"],
  "/admin/books": ["books"],
  "/admin/moderation": ["moderation", "shoutbox-mod", "board-mod", "drop-mod"],
  "/admin/store": ["saved", "made"],
  "/admin/kit": ["backup"],
  "/admin/backup/plan": ["backup"],
  "/admin/kits": ["toolkits"],
  "/admin/tiles": ["tile-order"],
  "/admin/access": ["apps"],
  "/admin/addons": ["addons"],
  "/admin/local-addons": ["addons"],
  "/admin/usb": ["books", "toolkits", "backup"],
  "/admin/git": ["git"],
  "/admin/ci": ["git"],
  "/admin/firmware": ["firmware", "factory"],
  "/admin/appstore": ["appstore"],
  "/admin/folders": ["mirrors"],
  "/admin/status-tiles": ["status-tiles"],
  "/admin/tailscale": ["access"],
  "/admin/mesh": ["mesh"],
  "/admin/accounts": ["accounts"],
};
const GETS_AT_ONCE = 3;
(() => {
  const send = window.fetch.bind(window);
  const queue = [];
  let out = 0;
  const rank = (url) => {
    const panes = PANE_OF[String(url).split("?")[0]];
    return !panes
      ? 1
      : panes.some((pane) => document.getElementById(pane) && paneShown(pane))
        ? 0
        : 2;
  };
  const next = () => {
    while (out < GETS_AT_ONCE && queue.length) {
      queue.sort((left, right) => rank(left.url) - rank(right.url) || left.n - right.n); // ranked as they leave: the pane shown then
      const job = queue.shift();
      out += 1;
      send(job.url, job.opts)
        .then(job.resolve, job.reject)
        .finally(() => {
          out -= 1;
          next();
        });
    }
  };
  let n = 0;
  window.fetch = (url, opts = {}) => {
    if (
      (opts.method || "GET").toUpperCase() !== "GET" ||
      !String(url).startsWith("/admin/")
    )
      return send(url, opts);
    // Sent after the script that asked has run on: the page's opening burst is all queued, and ranked, first.
    return new Promise((resolve, reject) => {
      queue.push({ url, opts, resolve, reject, n: n++ });
      queueMicrotask(next);
    });
  };
})();

// Every answer goes in the note right under the control that asked for it.
const noteEl = (id) => document.getElementById(id);
function say(text, ok, at) {
  at.textContent = text;
  at.classList.toggle("bad", !ok);
  at.hidden = !text;
}

// The switches in a .settings group (delete at boot, the factory tile, visitor counts): a section per group, held until
// Save; each group names the note its answers go in (data-note). The delete-at-boot ones say when they apply.
const settingGroups = [...document.querySelectorAll(".settings")]
  .filter((g) => g.querySelector('input[type="checkbox"]'))
  .map((g) => {
    const boxes = [...g.querySelectorAll('input[type="checkbox"]')];
    const sec = AW.section({
      id: `switches-${boxes.map((b) => b.id).join("-")}`,
      label: boxes
        .map((b) => {
          const n = b.parentElement.querySelector(".setting-name");
          return n ? n.textContent.trim() : b.id;
        })
        .join(", "),
      saved: null,
      save: async (c) => {
        const data = await postJSON("/admin/settings", c);
        // What the hub stored, not what was sent: they differ if it rejected the value.
        setTimeout(() =>
          sec.update(
            Object.fromEntries(
              boxes
                .filter((b) => typeof data[b.id] === "boolean")
                .map((b) => [b.id, data[b.id]]),
            ),
          ),
        );
        return g.dataset.atBoot !== undefined
          ? "Saved. It takes effect at the next boot."
          : "Saved.";
      },
      onChange: () =>
        boxes.forEach((b) => {
          b.checked = !!sec.get(b.id);
          b.disabled = sec.disabled();
        }),
    });
    boxes.forEach((b) => {
      b.disabled = true;
      b.addEventListener("change", () => sec.set(b.id, b.checked, true));
    });
    g.after(sec.foot, sec.reason);
    return { boxes, sec };
  });
const settingNote = (box) => noteEl(box.closest(".settings").dataset.note);
// The yes/no settings written in the page as checkboxes, drawn as On and Off chips (AW.onOff): each checkbox holds
// its value, so the code that reads and saves it is unchanged. A checkbox that picks from a list, an option of a
// one-off form, or a consent stays a checkbox.
[
  "#shout_reset_on_boot",
  '#shout-posting input[name="shout_marks"]',
  "#board_reset_on_boot",
  'input[name="board_marks"]',
  "#factory_tile",
  "#visitor_counts",
  '#fw-form input[name="enabled"]',
  '#fw-form input[name="configs"]',
  "#up-ignore-roams",
  "#hs-wpa2",
  '#git-mirror-add input[name="submodules"]',
].forEach((sel) => {
  const box = document.querySelector(sel);
  const names = {
    "#hs-wpa2": "Older WPA2 devices",
    '#git-mirror-add input[name="submodules"]': "Mirror its submodules too",
  };
  if (box) AW.onOff(box, names[sel]);
});

async function load() {
  try {
    const response = await fetch("/admin/settings");
    if (!response.ok) throw new Error(response.status);
    const data = await response.json();
    for (const { boxes, sec } of settingGroups)
      sec.update(
        Object.fromEntries(
          boxes
            .filter((b) => typeof data[b.id] === "boolean")
            .map((b) => [b.id, data[b.id]]),
        ),
      );
    applySetup(data.setup_done === true);
  } catch (_) {
    if (settingGroups.length)
      say(
        "Could not read the current settings.",
        false,
        settingNote(settingGroups[0].boxes[0]),
      );
  }
}
load();

// --- remote access --------------------------------------------------------------
// The hub only records the choice; a root path unit acts on it a moment later, so the
// state line is re-read a few times after each change rather than assumed.
const remote = document.getElementById("remote-section");
const radios = remote.querySelectorAll('input[name="remote"]');
const hours = document.getElementById("remote-hours");
const remoteState = document.getElementById("remote-state");
const remoteNote = noteEl("remote-note");
const STATE_TEXT = {
  running: "Tailscale is running.",
  stopped: "Tailscale is stopped.",
};
// Running is not the same as reachable: what Tailscale itself says while it runs.
function remoteText(data) {
  const b = data.backend;
  if (data.state !== "running" || !b) return STATE_TEXT[data.state] || "";
  if (b.state === "connected")
    return `Tailscale is running and connected. This box is ${b.name || "on your Tailscale network"}${b.tailnet ? ` on ${b.tailnet}` : ""}${b.ip ? ` (${b.ip})` : ""}.`;
  if (b.state === "needs-login")
    return (
      "Tailscale is running, but this box is not signed in to a Tailscale network. Nothing can reach it " +
      "through Tailscale. To sign in, run sudo tailscale up in Terminal. Open the URL shown by the command. " +
      "Sign in to your Tailscale account. Or disable remote access here."
    );
  return `Tailscale is running. Connection status: ${b.state}.`;
}

function showRemote(data) {
  remote.hidden = data.state === "missing";
  // The setup tour's Tailscale step shows only where the box has it.
  if (window.TOUR) TOUR.has("tailscale", !remote.hidden);
  if (remote.hidden) return;
  radios.forEach((radio) => {
    radio.checked = radio.value === data.want.mode;
  });
  if (data.want.mode === "timed") hours.value = data.want.hours;
  hours.max = data.max_hours;
  remoteState.textContent = remoteText(data);
}

async function loadRemote() {
  try {
    const response = await fetch("/admin/tailscale");
    if (!response.ok) throw new Error(response.status);
    showRemote(await response.json());
  } catch (_) {
    remote.hidden = true;
  }
}

async function saveRemote() {
  const mode = [...radios].find((radio) => radio.checked)?.value;
  if (!mode) return;
  const body = { mode };
  if (mode === "timed") body.hours = Number(hours.value);
  try {
    const response = await fetch("/admin/tailscale", {
      method: "POST",
      headers: ADMIN_HEADERS,
      body: JSON.stringify(body),
    });
    if (!response.ok) throw new Error(response.status);
    showRemote(await response.json());
    say("Saved. Tailscale changes within a few seconds.", true, remoteNote);
    [2000, 5000, 10000].forEach((ms) => setTimeout(loadRemote, ms));
  } catch (_) {
    say("Could not change remote access.", false, remoteNote);
    loadRemote();
  }
}

radios.forEach((radio) => radio.addEventListener("change", saveRemote));
hours.addEventListener("change", () => {
  const timed = [...radios].find((radio) => radio.value === "timed");
  timed.checked = true;
  saveRemote();
});
loadRemote();

// --- library ---------------------------------------------------------------------
// The librarian (librarian.py) does the work; this page shows its snapshot and posts
// actions. Checks and downloads run in the background on the hub, so while one is going
// the page re-reads the snapshot every few seconds.
const lib = {
  states: document.querySelectorAll(".library-state"),
  bars: document.querySelectorAll(".library-bar"),
  allNote: document.getElementById("library-all-note"),
  sources: document.getElementById("library-sources"),
  add: document.getElementById("library-add"),
  addNote: document.getElementById("library-add-note"),
  policy: document.getElementById("library-policy"),
  token: document.getElementById("library-token"),
  tokenState: document.getElementById("library-token-state"),
  typeHelp: document.getElementById("library-type-help"),
};
const TYPE_HELP = {
  release:
    "The newest release that has a matching asset. No token is needed. Use this when the project publishes its own ZIM file.",
  actions:
    "The artifact of the newest successful run. A GitHub token is required to download Actions artifacts. Artifacts expire after a period set in the repository. The workflow must run more often than that period.",
  "nightly-link":
    "The same artifacts, downloaded through the third-party nightly.link service. No token is needed.",
  url: "A direct link to a .zim file, or to a .zip file that holds one. The book updates when its ETag or Last-Modified header changes.",
};
const PRESETS = {
  release: {
    type: "release",
    name: "project-docs",
    repo: "owner/project",
    pattern: "*.zim",
  },
  actions: {
    type: "actions",
    name: "mermaid-docs",
    repo: "NomDeTom/mermaid",
    workflow: "docs-zim.yml",
    pattern: "mermaid-docs-*",
  },
  "nightly-link": {
    type: "nightly-link",
    name: "meshtastic-docs",
    repo: "NomDeTom/meshtasticDocs",
    workflow: "docs-zim.yml",
    pattern: "meshtastic-docs-*",
  },
};
let libPoll = null;

const el = AW.el;
// A label holding a yes/no checkbox, drawn as On and Off chips at its end (AW.onOff): el()'s arguments.
const onOffLine = (tag, props, ...kids) => {
  const line = el(tag, props, ...kids);
  const box = line.querySelector('input[type="checkbox"]');
  if (box) AW.onOff(box);
  return line;
};
const mb = (bytes) => (bytes ? `${Math.round(bytes / 2 ** 20)} MB` : "");
// A terse schedule value for a card: the long sentence belongs in the drawer.
const scheduleShort = (hours) => {
  const h = Number(hours) || 0;
  return h === 24 ? "daily" : h === 168 ? "weekly" : h === 6 ? "every 6 h" : h ? `${h} h` : "manual";
};
// A terse moment for a card ("04 Nov, 03:09"); the long line is in the drawer.
const whenShort = (value) => {
  if (!value) return "";
  const ms = typeof value === "number" ? value * 1000 : Date.parse(value);
  if (Number.isNaN(ms)) return String(value).replace("T", " ").replace("Z", " UTC");
  return new Date(ms).toLocaleString([], { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
};
const where = (source) =>
  source.type === "kiwix"
    ? `Kiwix's catalogue, ${source.kiwix_name}${source.flavour ? ` (${source.flavour})` : ""}`
    : source.type === "url"
      ? source.url
      : `${source.repo}${source.workflow ? ` · ${source.workflow}` : ""}${source.branch ? ` @ ${source.branch}` : ""} · ${source.pattern}`;

// A refusal from the hub as an Error: error is its English; message, when the hub sends one, the same refusal
// as a message (irate_box/hub/refused.py), said in the reader's language.
function hubError(data, status) {
  const m =
    data && data.message && typeof data.message === "object"
      ? data.message
      : null;
  return Object.assign(
    new Error(m ? AW.say(m) : (data && data.error) || `HTTP ${status}`),
    { status },
  );
}

// A result of the root helper in the reader's language: its message (msg.py), or its messages, where it has
// them, else its English.
function resultSaid(result) {
  if (Array.isArray(result.msg)) return result.msg.map((m) => AW.say(m)).join(" ");
  return result.msg ? AW.say(result.msg) : result.message;
}
// A progress step's label: a message from the root helper, said; text as it is.
const said = (v) => (v && typeof v === "object" ? AW.say(v) : v || "");
// A status's failure: error_message, where the hub sends one, said; else error, its English.
const errorSaid = (st) =>
  st.error_message ? AW.say(st.error_message) : st.error;

async function libPost(body) {
  const response = await fetch("/admin/library", {
    method: "POST",
    headers: ADMIN_HEADERS,
    body: JSON.stringify(body),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw hubError(data, response.status);
  return data;
}

// What a library button's action answered goes right under that button, not in the banner
// at the top. "Already running" (409) stays until the librarian is free, then goes.
let libNote = null; // { key, text, busy }

async function libAct(key, body, button) {
  const waitKey = waitKeyOf(button);
  if (button) AW.setBusy(button, true);
  libNote = null;
  try {
    renderLibrary(await libPost(body));
    clearWait({ button, waitKey });
  } catch (error) {
    clearWait({ button, waitKey });
    libNote =
      error.status === 409
        ? {
            key,
            busy: true,
            text: "The librarian is already running. The buttons return when it is free. Try again then.",
          }
        : { key, busy: false, text: error.message };
    loadLibrary();
  }
}

function noteFor(key) {
  if (!libNote || libNote.key !== key) return null;
  return el("span", {
    className: `setting-desc action-note ${libNote.busy ? "busy" : "bad"}`,
    role: "status",
    textContent: libNote.text,
  });
}

// One book, one card or one short-list line: the same source card as the Git repositories. A book with no
// source says so on its card.
function bookParts(b) {
  const st = b.status || {}, src = b.source;
  const pol = (lastLibrary && lastLibrary.policy) || {};
  const budget = Number(pol.books_budget_mb) || 0;
  const checked = st.last_check ? whenShort(st.last_check) : "";
  const newer = b.state === "newer";
  const body = [
    !src && b.description ? el("p", { className: "setting-desc", textContent: b.description }) : null,
    src && st.current && st.current.version ? el("p", { className: "setting-desc", textContent: `Installed: ${st.current.label || st.current.version} (${mb(st.current.size)}, ${st.current.installed})` }) : null,
    src && newer && st.latest && st.latest.version ? el("p", { className: "setting-desc", textContent: `Available: ${st.latest.label || st.latest.version} (${mb(st.latest.size)})` }) : null,
    src && (st.archive || []).length ? el("p", { className: "setting-desc", textContent: `Retained versions: ${st.archive.join(", ")}` }) : null,
    src && st.error ? el("a", { className: "setting-desc bad", href: "#updoctor", textContent: `${errorSaid(st)} See the Updates doctor.` }) : null,
  ];
  if (src) {
    body.push(
      (st.archive || []).length
        ? el("p", { className: "library-buttons" },
            actionButton("Roll back", () => libAct(`book:${src.name}`, { action: "rollback", name: src.name }), { className: "small" }))
        : null,
      el("p", { className: "library-buttons source-danger" },
        actionButton("Stop tracking", () => libAct(`book:${src.name}`, { action: "remove", name: src.name }), { className: "small" })));
  }
  return {
    title: b.title,
    source: src ? where(src) : `${b.name}.zim · by hand or USB`,
    pill: src ? AW.updatePill(st.last_check, newer, !!st.error) : null,
    state: src ? (checked ? `Checked ${checked} · ${STATE_WORDS[b.state] || b.state}` : "Not checked yet") : "Managed updates: none",
    facts: src
      ? ["Access: Guests", `Updates: ${src.type}`, `${b.size ? size(b.size) : "0 MB"} of ${budget ? `${budget} MB` : "free"}`]
      : ["Access: Guests", "Managed updates: none", b.size ? size(b.size) : "0 MB"],
    actions: src ? [
      actionButton("Check now", () => libAct(`book:${src.name}`, { action: "check", names: [src.name] }), { className: "small" }),
      actionButton("Update", () => libAct(`book:${src.name}`, { action: "update", names: [src.name] }), { className: "small" }),
    ] : [],
    body,
  };
}
function bookCard(b) {
  const parts = bookParts(b);
  return AW.sourceCard({ id: `book-${b.name}`, ...parts });
}

// The add-a-source mini-card lives in the Other sources tab: the source templates are chips at its top.
function bookAddCard() {
  const form = lib.add;
  if (!form) return null;
  const templates = [
    ["release", "A project's releases"],
    ["actions", "A fork's Actions builds"],
    ["nightly-link", "Actions builds via nightly.link"],
  ];
  let chosen = "release";
  const chips = el("div", { className: "chip-group", role: "radiogroup", "aria-label": "Source template" });
  const drawChips = () => chips.replaceChildren(...templates.map(([value, label]) => {
    const chip = el("button", {
      type: "button",
      className: `chip${chosen === value ? " selected" : ""}`,
      role: "radio",
      "aria-checked": String(chosen === value),
      textContent: label,
    });
    chip.addEventListener("click", () => { chosen = value; applySourcePreset(value); drawChips(); });
    return chip;
  }));
  drawChips();
  return AW.sourceCard({
    id: "book-add",
    add: true,
    title: "Add a book source",
    source: "a project's releases, Actions builds, or a URL",
    state: "Template, name and source",
    facts: ["Access: Guests", "Schedule: shared"],
    body: [chips, form, lib.addNote],
    actions: [AW.enterButton()],
  });
}
function renderBookAddCard() {
  const at = document.getElementById("book-add-card");
  if (!at) return;
  AW.redrawIfChanged(at, "book-add", () => {
    const card = bookAddCard();
    return card ? [card] : [];
  });
}

let lastLibrary = null; // drawn again when the menu is rebuilt, for the apps' own pages
AL.onBuild(() => {
  if (lastLibrary) renderApps(lastLibrary, lastLibrary.running);
});
function renderApps(snap, busy) {
  const apps = snap.apps || {};
  const sources = Object.fromEntries(
    snap.sources.filter((source) => source.kind === "app").map((source) => [source.name, source]),
  );
  const post = (key, body) => (event) => libAct(key, body, event.currentTarget);
  const row = (name, app, withAccess) => {
    const inst = app.installed;
    const src = sources[name];
    const st = snap.status[name] || {};
    const res = st.install_result;
    // A pinned app (librarian.py, "Latest and pinned") installs the build its source follows.
    const follow = app.pin
      ? (src && src.follow) || st.follow || "pinned"
      : "latest";
    const target = follow === "pinned" ? st.pinned : st.latest;
    const newer =
      !!(target && st.current) && target.version !== st.current.version;
    const fetched =
      newer && st.fetched && st.fetched.version === target.version
        ? st.fetched
        : null;
    const lines = [
      inst === null
        ? "Not installed."
        : inst.commit
          ? `Installed: ${inst.commit.slice(0, 7)} from ${inst.repository} (${inst.ref}), built ${String(inst.built).slice(0, 10)}.`
          : "Installed by hand, with no bundle record. The first update replaces it.",
      src
        ? src.type === "git"
          ? `Source: git, ${src.repo} @ ${src.branch}, adapted for the hub.`
          : `Source: ${src.type}, ${src.repo} · ${src.workflow}${src.branch ? ` @ ${src.branch}` : ""}.`
        : "No update source is set for this app.",
      app.pin
        ? `Pinned version (last known good): ${app.pin.slice(0, 7)}. Newest: ${st.latest ? st.latest.label : "not checked yet"}. ` +
          (follow === "pinned"
            ? "Updates use the pinned version."
            : "Updates use the newest version. If it fails, the app keeps the installed version or the pinned version.")
        : null,
      st.latest_failed && follow === "latest"
        ? `The newest (${st.latest_failed.label}) failed: ${st.latest_failed.error}`
        : null,
      st.last_check ? `Checked ${st.last_check}: ${st.outcome || ""}` : null,
      fetched
        ? `Downloaded: ${fetched.commit} (${fetched.label}), ready to install.`
        : null,
      res
        ? `${res.ok ? "Installed" : "Install failed"}: ${resultSaid(res)}`
        : null,
      st.error ? errorSaid(st) : null,
    ];
    return el(
      "div",
      { className: "setting library-source" },
      el(
        "span",
        {},
        // Only an app with a source is checked for updates; one with none is said so below.
        el(
          "span",
          { className: "setting-name" },
          app.title,
          src ? " " : null,
          src ? AW.updatePill(st.last_check, newer, !!st.error) : null,
        ),
        withAccess ? accessSlot(name) : null,
        ...lines.filter(Boolean).map((t) =>
          el("span", {
            className: `setting-desc${t === (st.error && errorSaid(st)) || (res && !res.ok && t.startsWith("Install failed")) ? " bad" : ""}`,
            textContent: t,
          }),
        ),
        src
          ? el(
              "span",
              { className: "library-buttons" },
              el("button", {
                type: "button",
                className: "action-btn",
                textContent: "Check now",
                disabled: busy,
                onclick: post(`app:${name}`, {
                  action: "check",
                  names: [name],
                }),
              }),
              el("button", {
                type: "button",
                className: "action-btn",
                textContent: "Download",
                disabled: busy || !newer || !!fetched,
                title: !newer
                  ? "Select Check now first. No newer version is known."
                  : fetched
                    ? "Already downloaded"
                    : "",
                onclick: post(`app:${name}`, {
                  action: "fetch",
                  names: [name],
                }),
              }),
              el("button", {
                type: "button",
                className: "action-btn",
                textContent: "Install",
                disabled: busy,
                onclick: post(`app:${name}`, {
                  action: "update",
                  names: [name],
                }),
              }),
              inst && inst.has_previous
                ? el("button", {
                    type: "button",
                    className: "action-btn",
                    textContent: "Roll back",
                    disabled: busy,
                    title: `Restores the previous ${app.title} build.`,
                    onclick: post(`app:${name}`, { action: "rollback", name }),
                  })
                : null,
              app.pin
                ? el("button", {
                    type: "button",
                    className: "action-btn",
                    textContent:
                      follow === "pinned"
                        ? "Use latest version"
                        : "Use pinned version",
                    disabled: busy,
                    title:
                      follow === "pinned"
                        ? `Future ${app.title} updates will use the latest build instead of the reviewed pinned commit. Nobody may have reviewed the latest build.`
                        : "",
                    onclick: post(`app:${name}`, {
                      action: "add",
                      source: {
                        ...src,
                        follow: follow === "pinned" ? "latest" : "pinned",
                      },
                    }),
                  })
                : null,
            )
          : el(
              "span",
              { className: "library-buttons" },
              el("button", {
                type: "button",
                className: "action-btn",
                textContent: "Track app updates",
                disabled: busy,
                title: `Track the published builds of ${app.title}. Then Check now, Download and Install work for it.`,
                onclick: post(`app:${name}`, {
                  action: "add-apps",
                  names: [name],
                }),
              }),
            ),
        noteFor(`app:${name}`),
      ),
    );
  };
  // Each app's row is on its own page; All apps keeps only one that has no page to hold it.
  const paged = new Set(
    [...document.querySelectorAll(".updates-block[data-app]")].map(
      (b) => b.dataset.app,
    ),
  );
  document.getElementById("apps-list").replaceChildren(
    ...Object.entries(apps)
      .filter(([name]) => !paged.has(name))
      .map(([name, app]) => row(name, app, true)),
  );
  // Each app's own page has its row too, its access being at the top of that page already.
  document.querySelectorAll(".updates-block[data-app]").forEach((b) => {
    const app = apps[b.dataset.app];
    b.replaceChildren(
      app
        ? row(b.dataset.app, app, false)
        : el("p", {
            className: "setting-desc",
            textContent: "The librarian has no data about this app yet.",
          }),
    );
  });
  lastLibrary = snap;
  if (bookData) renderBooks(bookData);
  renderInventory();
}

// The other update policies the librarian runs, as saved, each with a link to the one place it is changed.
function drawLibraryOthers(pol) {
  const box = document.getElementById("library-others");
  if (!box) return;
  const hh = (h) => `${String(h).padStart(2, "0")}:00`;
  const fetchOnly = (often, act, what) =>
    Number(often)
      ? `${AW.patternSays(often, 0).replace(/\. .*$/, "")}. ${Number(act) ? `Downloads ${what}` : "Flags newer versions"}.`
      : AW.patternSays(0);
  const rows = [
    [
      "This hub",
      AW.patternSays(pol.hub_check_every_hours, pol.hub_auto).replace(
        /\.$/,
        "",
      ) +
        (Number(pol.hub_check_every_hours) && Number(pol.hub_auto) === 2
          ? `, between ${hh(pol.hub_window_start)} and ${hh(pol.hub_window_end)}.`
          : "."),
      "update-hub-card",
      "Updates",
    ],
    [
      "Git mirrors",
      fetchOnly(
        pol.mirrors_every_hours,
        pol.mirrors_auto,
        "what is newer (downloading is the update)",
      ),
      "mirrors",
      "Mirrors",
    ],
    [
      "Firmware mirror",
      fetchOnly(pol.firmware_every_hours, pol.firmware_auto, "new releases"),
      "firmware",
      "Firmware",
    ],
    [
      "App store",
      fetchOnly(pol.holders_every_hours, pol.holders_auto, "the kept files"),
      "appstore",
      "App store",
    ],
    [
      "Toolkits' cache",
      Number(pol.kits_every_hours)
        ? `${AW.patternSays(pol.kits_every_hours, 0).replace(/; .*$/, "")}; refreshes the cache (installs nothing).`
        : AW.patternSays(0),
      "toolkits",
      "Toolkits",
    ],
    [
      "Debian's security updates",
      "Set with the box's scan.",
      "updates-debian",
      "Updates",
    ],
  ];
  const key = JSON.stringify(rows);
  if (box.dataset.key === key) return;
  box.dataset.key = key;
  box.replaceChildren(
    ...rows.flatMap(([k, v, to, where]) => [
      el("dt", { textContent: k }),
      el(
        "dd",
        {},
        `${v} `,
        el("a", { href: `#${to}`, textContent: `Change on ${where} →` }),
      ),
    ]),
  );
}

// Adapting to GitHub's allowance: attached once, so one press is one request however often the page redraws.
document.getElementById("library-adapt").addEventListener("click", async () => {
  const at = noteEl("library-token-note");
  try {
    renderLibrary(await libPost({ action: "adapt-rate" }));
    say("Adapted. GitHub reported its request limit.", true, at);
  } catch (err) {
    say(err.message, false, at);
  }
});
document
  .getElementById("library-adapt-off")
  .addEventListener("click", async () => {
    const at = noteEl("library-token-note");
    try {
      renderLibrary(await libPost({ action: "adapt-rate-off" }));
      say("No longer adapting.", true, at);
    } catch (err) {
      say(err.message, false, at);
    }
  });

function renderLibrary(snap) {
  const busy = snap.running;
  drawSuggested(snap.sources);
  if (libNote && libNote.busy && !busy) libNote = null;
  renderApps(snap, busy);
  const job = snap.job || {};
  const kind = job.kind || "all";
  const KIND_WORDS = {
    books: "books",
    apps: "apps",
    holders: "the App store",
    firmware: "firmware",
    mirrors: "mirrors",
    "rk-images": "board images",
    podcasts: "podcasts",
    all: "apps and books",
  };
  const kindWord = KIND_WORDS[kind] || kind;
  const progress = snap.progress;
  let busyText = "";
  if (busy && progress) {
    const rate = progress.seconds > 0 ? progress.done / progress.seconds : 0;
    const left =
      rate && progress.total > progress.done ? Math.round((progress.total - progress.done) / rate) : null;
    busyText =
      `Downloading ${progress.name} for ${kindWord}: ${mb(progress.done) || "0 MB"}${progress.total ? ` of ${mb(progress.total)} (${Math.round((100 * progress.done) / progress.total)}%)` : ""}` +
      (rate ? `, ${Math.round(rate / 1024)} KB/s` : "") +
      (left !== null
        ? `, about ${left < 90 ? `${left} s` : `${Math.round(left / 60)} min`} left`
        : "") +
      ".";
  } else if (busy) busyText = `Working on ${kindWord} (${job.action || "scheduled check"})…`;
  const parts = [];
  if (!busy) {
    // When the librarian last looked (its sources' newest check), and when it looks next by the schedule.
    const looked = Object.values(snap.status || {})
      .map((status) => Date.parse(status && status.last_check))
      .filter((n) => !Number.isNaN(n));
    const every = Number((snap.policy || {}).check_every_hours) || 0;
    if (looked.length) {
      const last = Math.max(...looked),
        at = (ms) =>
          new Date(ms).toLocaleString([], {
            weekday: "short",
            hour: "2-digit",
            minute: "2-digit",
          });
      parts.push(
        `Idle. Last checked ${at(last)}.${every ? ` Next check about ${at(Math.max(last + every * 3600e3, Date.now()))}.` : " It checks only when you ask."}`,
      );
    } else
      parts.push(
        every ? "Idle. Not checked yet." : "Idle. It checks only when you ask.",
      );
  }
  if (!busy && snap.free_mb !== null && snap.free_mb !== undefined)
    parts.push(`${snap.free_mb} MB free on the card.`);
  if (!busy && job.result && job.result.error)
    parts.push(`Last action failed: ${hubError(job.result).message}`);
  const idleText = parts.join(" ");
  // Each page's own line and bar: Now shows whatever runs (and says which); the others only their
  // own kind. A kind that is not running says nothing of another's job, and no bar.
  lib.states.forEach((n) => {
    const want = n.dataset.jobKind;
    // Books has its own data (/admin/books): its idle line is set there, from the same checks as
    // its cards, but a run in progress still shows on it.
    if (want === "books") {
      if (busy && (kind === "books" || kind === "all")) n.textContent = busyText;
      return;
    }
    if (want === "now") n.textContent = busy ? busyText : idleText;
    else if (want === "holders" && !busy) n.textContent = "";
    else
      n.textContent = busy
        ? want === kind || (kind === "all" && (want === "books" || want === "apps"))
          ? busyText
          : ""
        : idleText;
  });
  lib.bars.forEach((bar) => {
    const want = bar.dataset.jobKind;
    const mine = !busy ? false : want === "now" || want === kind || (kind === "all" && (want === "books" || want === "apps"));
    bar.hidden = !mine;
    if (mine && progress && progress.total) {
      bar.max = progress.total;
      bar.value = Math.min(progress.done, progress.total);
    } else bar.removeAttribute("value");
  });
  badge("apps", busy && (kind === "apps" || kind === "all") ? "working" : "");
  badge("books", busy && (kind === "books" || kind === "all") ? "working" : "");

  // The books themselves are a page at a time (loadBooks): reread when the librarian finishes.
  if (libWasBusy && !busy) loadBooks();
  libWasBusy = busy;
  libBusy = busy;
  document.querySelectorAll("[data-all], [data-mirrors-all]").forEach((b) => {
    b.disabled = busy;
  });
  document.querySelectorAll("[data-bulk]").forEach((b) => {
    b.disabled = busy;
  });
  const allNote = noteFor("all");
  lib.allNote.hidden = !allNote;
  if (allNote) {
    lib.allNote.textContent = allNote.textContent;
    lib.allNote.className = allNote.className;
  }

  libPolicy.fill(snap.policy);
  fillSurfaces(snap.policy);
  // GitHub's hourly allowance, as the last check saw it (librarian.py: rate): low, the scheduled
  // checks wait for the next hour rather than fail.
  const gh = snap.github || {};
  const resets = gh.reset
    ? new Date(gh.reset * 1000).toLocaleTimeString([], {
        hour: "2-digit",
        minute: "2-digit",
      })
    : "";
  lib.tokenState.textContent =
    (snap.token_set ? "A token is set." : "No token is set.") +
    (gh.limit && gh.reset * 1000 > Date.now()
      ? ` GitHub: ${gh.remaining} of ${gh.limit} requests left this hour, until ${resets}.` +
        (gh.remaining < 10
          ? " Scheduled checks resume at the next hourly cycle."
          : "")
      : "");

  const pc = snap.pace || {};
  const paceEl = document.getElementById("library-pace-state");
  if (paceEl) {
    if (pc.budget)
      paceEl.textContent = `Adapting. The budget is ${pc.budget} requests an hour (the GitHub limit is ${pc.limit}). ${pc.left} requests are left this hour.${pc.backed_off ? " The librarian has slowed down after GitHub refused requests." : ""}`;
    else if (pc.off)
      paceEl.textContent = "Not adapting. The librarian sends requests at its own rate. It stops only when GitHub reports that the limit is nearly reached.";
    else
      paceEl.textContent = "Adapting from the first check. GitHub reports the requests left in each answer, and the librarian keeps its checks to a budget just under that shared allowance, stretching them out as it runs low.";
  }
  document.getElementById("library-adapt-off").hidden = !!pc.off;
  const access = document.getElementById("library-access-says");
  if (access)
    access.textContent = `(${snap.token_set ? "a token is set" : "no token"}, ${pc.off ? "not adapting" : "adapting"})`;
  drawLibraryOthers(snap.policy || {});

  clearTimeout(libPoll);
  // Also while an app the librarian fetched is still with the root helper.
  const installing = Object.values(snap.status).some(
    (state) => state.pending && !state.install_result,
  );
  if (busy || installing) libPoll = setTimeout(loadLibrary, 3000);
}

async function loadLibrary() {
  try {
    const response = await fetch("/admin/library?books=0");
    if (!response.ok) throw new Error(response.status);
    renderLibrary(await response.json());
  } catch (_) {
    lib.states.forEach((n) => {
      n.textContent = "Could not read the library settings.";
    });
  }
}

function showTypeFields() {
  const type = lib.add.elements.type.value;
  lib.add.querySelectorAll("[data-for]").forEach((label) => {
    label.hidden = !label.dataset.for.split(" ").includes(type);
  });
  lib.typeHelp.textContent = TYPE_HELP[type];
}

lib.add.elements.type.addEventListener("change", showTypeFields);
function applySourcePreset(name) {
  lib.add.reset();
  for (const [k, v] of Object.entries(PRESETS[name] || {})) lib.add.elements[k].value = v;
  showTypeFields();
}
lib.add.addEventListener("submit", async (event) => {
  event.preventDefault();
  const fields = lib.add.elements;
  const source = {
    name: fields.name.value.trim(),
    type: fields.type.value,
    prerelease: fields.prerelease.checked,
  };
  for (const k of ["repo", "workflow", "branch", "pattern", "url"]) {
    if (!fields[k].closest("label").hidden && fields[k].value.trim())
      source[k] = fields[k].value.trim();
  }
  try {
    renderLibrary(await libPost({ action: "add", source }));
    say(
      `Added ${source.name}. Use Check now, then Download or Install.`,
      true,
      noteEl("library-add-note"),
    );
    lib.add.reset();
    showTypeFields();
  } catch (err) {
    say(
      `Could not add the source: ${err.message}`,
      false,
      noteEl("library-add-note"),
    );
  }
});
// The librarian's policy, and the mirrors', the firmware mirror's and the toolkits' cache's own pair in it: each
// a section (AW.form). The poll gives the saved policy; a Save sends the changes.
const libPolicySave = async (changes) => {
  const body = { action: "policy" };
  for (const [k, v] of Object.entries(changes)) body[k] = Number(v);
  renderLibrary(await libPost(body));
};
const libPolicy = AW.form(lib.policy, {
  label: "Library policy",
  save: async (c) => {
    await libPolicySave(c);
    return "Saved.";
  },
});
const surfaceForms = [...document.querySelectorAll("form.surface-policy")].map(
  (form) =>
    AW.form(form, {
      label: "Update policy",
      save: async (c) => {
        await libPolicySave(c);
        return "Saved. The librarian applies it at the next hourly cycle.";
      },
    }),
);
function fillSurfaces(policy) {
  for (const sec of surfaceForms) {
    const names = [
      ...sec.foot.closest("form").querySelectorAll("select[name]"),
    ].map((x) => x.name);
    sec.fill(
      Object.fromEntries(
        names.filter((n) => policy[n] != null).map((n) => [n, policy[n]]),
      ),
    );
  }
}
document
  .querySelectorAll("[data-mirrors-all]")
  .forEach((b) =>
    b.addEventListener("click", (event) =>
      libAct("all", { action: b.dataset.mirrorsAll, names: ["mirrors"] }, event.currentTarget),
    ),
  );
// The token is never read back: its field starts empty, and empties again once saved.
const libToken = AW.form(lib.token, {
  label: "GitHub token",
  save: async (c) => {
    renderLibrary(await libPost({ action: "token", value: c.value.trim() }));
    setTimeout(() => libToken.fill({ value: "" }));
    return "Token saved.";
  },
});
libToken.fill({ value: "" });
document
  .getElementById("library-token-clear")
  .addEventListener("click", async (event) => {
    const button = event.currentTarget;
    const at = noteEl("library-token-note");
    AW.setBusy(button, true);
    try {
      renderLibrary(await libPost({ action: "token", value: "" }));
      say("Token cleared.", true, at);
    } catch (err) {
      say(err.message, false, at);
    } finally {
      AW.setBusy(button, false);
    }
  });
document
  .querySelectorAll("[data-all]")
  .forEach((b) =>
    b.addEventListener("click", (event) => libAct("all", { action: b.dataset.all }, event.currentTarget)),
  );

// --- the books, a page at a time (/admin/books) -------------------------------------------------
let libWasBusy = false;
let libBusy = false;
const bk = {
  cards: document.getElementById("books-cards"),
  summary: document.getElementById("books-summary"),
  page: document.getElementById("books-page"),
  prev: document.getElementById("books-prev"),
  next: document.getElementById("books-next"),
};
let bookPage = 1;
let bookData = null;
const bookSel = new Set();
const STATE_WORDS = {
  ok: "up to date",
  newer: "newer available",
  failed: "check failed",
  "not installed": "not installed yet",
  unreadable: "Kiwix cannot read it",
};
let bookSort = "title";
const bookQuery = (extra = {}) =>
  new URLSearchParams({ page: String(bookPage), ...extra }).toString();
function sortBooks(books) {
  return [...books].sort((a, b) =>
    bookSort === "size" ? b.size - a.size : bookSort === "date" ? String(b.date).localeCompare(String(a.date)) : a.title.localeCompare(b.title));
}
function bookSortControl() {
  const sel = el("select", { "aria-label": "Sort books" },
    el("option", { value: "title", textContent: "Title", selected: bookSort === "title" }),
    el("option", { value: "size", textContent: "Largest", selected: bookSort === "size" }),
    el("option", { value: "date", textContent: "Newest", selected: bookSort === "date" }));
  sel.addEventListener("change", () => { bookSort = sel.value; renderBooks(bookData); });
  return sel;
}

async function loadBooks() {
  try {
    renderBooks(await getJSON(`/admin/books?${bookQuery()}`));
  } catch (_) {
    bk.summary.textContent = "Could not read the books.";
  }
}

// More than nine: Mock controls' short list, with a tick in the line and the bulk actions for that view only.
function bookTick(b) {
  const input = el("input", {
    type: "checkbox",
    checked: bookSel.has(b.name),
    ariaLabel: `Select ${b.title}`,
    onchange: (event) => {
      if (event.target.checked) bookSel.add(b.name);
      else bookSel.delete(b.name);
      paintBookBulk();
    },
  });
  return el("label", { className: "source-tick", title: `Select ${b.title}` }, input);
}
function paintBookBulk() {
  const bar = document.querySelector("#books-cards .books-bulk");
  if (!bar) return;
  bar.querySelector(".books-bulk-count").textContent = bookSel.size ? `${bookSel.size} selected` : "No books selected";
  bar.querySelectorAll("[data-book-bulk]").forEach((b) => { b.hidden = !bookSel.size; });
}
function renderBooksList(data) {
  const items = sortBooks(data.books).map((b) => {
    const parts = bookParts(b);
    return {
      id: `book-${b.name}`,
      title: parts.title,
      summary: parts.source,
      pill: parts.pill,
      badges: [b.source ? (STATE_WORDS[b.state] || b.state) : "Managed updates: none", b.language || "no language", b.kept ? "managed" : "by hand"],
      tick: bookTick(b),
      actions: parts.actions,
      body: parts.body,
    };
  });
  const bar = el("div", { className: "books-bulk source-bulk" },
    el("span", { className: "books-bulk-count" }),
    actionButton("Check", () => libAct("all", { action: "check", names: [...bookSel] }), { className: "small", dataset: { bookBulk: "check" } }),
    actionButton("Update", () => libAct("all", { action: "update", names: [...bookSel] }), { className: "small", dataset: { bookBulk: "update" } }),
    actionButton("Stop tracking", async () => {
      for (const name of [...bookSel]) {
        try { await libPost({ action: "remove", name }); } catch (_) { /* not tracked */ }
      }
      bookSel.clear();
      loadLibrary();
      loadBooks();
    }, { className: "small", dataset: { bookBulk: "untrack" } }));
  AW.redrawIfChanged(bk.cards, JSON.stringify([data.books, bookSort]), () => {
    bk.cards.className = "books-list-view";
    return [bar, AW.sourceList(items, { id: "books-source-list", sort: bookSortControl() })];
  });
  paintBookBulk();
}

function renderBooks(data) {
  bookData = data;
  bookPage = data.page;
  const sm = data.summary;
  // The Books top line reads the same checks as the cards, not the app-only snapshot.
  const looked = data.books
    .map((b) => Date.parse((b.status || {}).last_check))
    .filter((n) => !Number.isNaN(n));
  const top = document.querySelector('.library-state[data-job-kind="books"]');
  if (top && !libBusy) {
    const last = looked.length ? new Date(Math.max(...looked)).toLocaleString([], { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }) : "";
    top.textContent = libBusy ? top.textContent : last ? `Idle. Last checked ${last}.` : "Idle. Not checked yet.";
  }
  setupStep(
    "books",
    sm.kept
      ? `${sm.kept} kept current by the librarian.`
      : "No books are tracked yet. Kiwix serves only books that were copied in by hand.",
    sm.kept ? "ok" : "warn",
  );
  const st = sm.states;
  bk.summary.textContent =
    `${sm.count} book${sm.count === 1 ? "" : "s"}, ${size(sm.bytes)}` +
    (sm.budget_mb
      ? ` of a ${size(sm.budget_mb * 2 ** 20)} budget (${Math.round((100 * sm.bytes) / (sm.budget_mb * 2 ** 20))} %)`
      : "") +
    `. ${sm.kept} kept current.` +
    ["newer", "failed", "unreadable", "not installed"]
      .filter((k) => st[k])
      .map((k) => ` ${st[k]} ${STATE_WORDS[k]}.`)
      .join("");
  renderBookAddCard();
  if (data.matching > 9) {
    renderBooksList(data);
  } else {
    const cards = sortBooks(data.books).map(bookCard);
    AW.redrawIfChanged(bk.cards, JSON.stringify([data.books, bookSort]), () => {
      bk.cards.className = "card-grid source-grid";
      return cards.length
        ? cards
        : [el("p", { className: "setting-desc", textContent: sm.count ? "No book matches." : "No books yet." })];
    });
  }
  bk.page.textContent = `Page ${data.page} of ${data.pages} (${data.matching} matching)`;
  bk.prev.disabled = data.page <= 1;
  bk.next.disabled = data.page >= data.pages;
}

bk.prev.addEventListener("click", () => {
  bookPage -= 1;
  loadBooks();
});
bk.next.addEventListener("click", () => {
  bookPage += 1;
  loadBooks();
});

// --- Kiwix's catalogue (/admin/catalogue), online only ------------------------------------------
const cat = {
  form: document.getElementById("catalogue-form"),
  results: document.getElementById("catalogue-results"),
  note: noteEl("catalogue-note"),
  pager: document.getElementById("catalogue-pager"),
  more: document.getElementById("catalogue-more"),
};
let catStart = 0;
async function searchCatalogue(more) {
  const fields = cat.form.elements;
  catStart = more ? catStart + 20 : 0;
  say("Asking Kiwix's catalogue…", true, cat.note);
  try {
    const response = await fetch(
      `/admin/catalogue?${new URLSearchParams({ q: fields.q.value.trim(), language: fields.language.value.trim(), start: String(catStart) })}`,
    );
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw hubError(data, response.status);
    say(
      `${data.total} book${data.total === 1 ? "" : "s"} in the catalogue match.`,
      true,
      cat.note,
    );
    const rows = data.entries.map((book) => {
      const name = book.name.replace(/[^A-Za-z0-9_.-]/g, "_").slice(0, 64);
      return el(
        "div",
        { className: "admin-item" },
        el("span", { className: "setting-name", textContent: book.title }),
        el("span", {
          className: "setting-desc",
          textContent: ` ${book.language}, ${size(book.size)}, ${book.updated}${book.flavour ? `, ${book.flavour}` : ""}, ${book.articles} articles. ${book.summary}`,
        }),
        el(
          "span",
          { className: "library-buttons" },
          actionButton("Track releases", async (event) => {
            const button = event.currentTarget;
            AW.setBusy(button, true);
            try {
              await libPost({
                action: "add",
                source: {
                  name: book.flavour ? `${name}_${book.flavour}`.slice(0, 64) : name,
                  type: "kiwix",
                  kiwix_name: book.name,
                  flavour: book.flavour,
                },
              });
              say(
                `Added ${book.title} (${size(book.size)}). Select Install in the table above to download and install it.`,
                true,
                cat.note,
              );
              loadBooks();
            } catch (err) {
              say(err.message, false, cat.note);
            } finally {
              AW.setBusy(button, false);
            }
          }),
        ),
      );
    });
    if (more) cat.results.append(...rows);
    else cat.results.replaceChildren(...rows);
    cat.pager.hidden = catStart + 20 >= data.total;
  } catch (err) {
    say(err.message, false, cat.note);
  }
}
// A short list of books worth having offline (from Kiwix's catalogue: name, flavour; sizes as it gave them, 2026-10).
const SUGGESTED_BOOKS = [
  {
    name: "mdwiki_en_all",
    flavour: "maxi",
    title: "MDWiki medical encyclopedia",
    mb: 2200,
    why: "medicine and first aid, written for readers",
  },
  {
    name: "wikivoyage_en_all",
    flavour: "nopic",
    title: "Wikivoyage",
    mb: 260,
    why: "travel guides: places, getting around, staying safe",
  },
  {
    name: "ifixit_en_all",
    flavour: "",
    title: "iFixit repair guides",
    mb: 3400,
    why: "step-by-step repairs of phones, radios, tools",
  },
  {
    name: "ham.stackexchange.com_en_all",
    flavour: "",
    title: "Amateur Radio Q&A",
    mb: 72,
    why: "questions and answers on radio, antennas, licensing",
  },
  {
    name: "electronics.stackexchange.com_en_all",
    flavour: "",
    title: "Electronics Q&A",
    mb: 4000,
    why: "circuits, components, debugging",
  },
  {
    name: "wikibooks_en_all",
    flavour: "nopic",
    title: "Wikibooks",
    mb: 3300,
    why: "open textbooks and how-tos",
  },
];
function drawSuggested(sources) {
  const box = document.getElementById("suggested-books");
  if (!box) return;
  const kept = new Set(
    (sources || [])
      .filter((source) => source.type === "kiwix")
      .map((source) => `${source.kiwix_name}|${source.flavour || ""}`),
  );
  box.replaceChildren(
    ...SUGGESTED_BOOKS.map((b) => {
      const have = kept.has(`${b.name}|${b.flavour}`);
      const name = (b.flavour ? `${b.name}_${b.flavour}` : b.name)
        .replace(/[^A-Za-z0-9_.-]/g, "_")
        .slice(0, 64);
      return el(
        "div",
        { className: "admin-item" },
        el("span", { className: "setting-name", textContent: b.title }),
        el("span", {
          className: "setting-desc",
          textContent: ` About ${size(b.mb * 2 ** 20)}${b.flavour === "nopic" ? ", without pictures" : ""}: ${b.why}.`,
        }),
        el(
          "span",
          { className: "library-buttons" },
          have
            ? el("span", {
                className: "setting-desc",
                textContent: "Already tracked.",
              })
            : actionButton("Track releases", async (event) => {
                const button = event.currentTarget;
                AW.setBusy(button, true);
                try {
                  await libPost({
                    action: "add",
                    source: {
                      name,
                      type: "kiwix",
                      kiwix_name: b.name,
                      flavour: b.flavour,
                    },
                  });
                  say(
                    `Added ${b.title} (about ${size(b.mb * 2 ** 20)}). Select Install in the table above to download and install it.`,
                    true,
                    cat.note,
                  );
                  loadLibrary();
                  loadBooks();
                } catch (err) {
                  say(err.message, false, cat.note);
                } finally {
                  AW.setBusy(button, false);
                }
              }),
        ),
      );
    }),
  );
}
cat.form.addEventListener("submit", (event) => {
  event.preventDefault();
  searchCatalogue(false);
});
cat.more.addEventListener("click", () => searchCatalogue(true));

showTypeFields();
loadLibrary();

// --- packages from their makers (root/pkgwatch.py: meshtasticd on its channel) ------------------------
// On mPWRD-OS the channel is the one mpwrd-menu keeps, and choosing one here sets it there.
let pkgWaiting = null;
// Each package's last answer, on its own card (kept through redraws); one with no package (Check now with none yet) in
// the list's note. Asked is not done: the root helper takes jobs one at a time.
const pkgAnswer = {};
function pkgSay(id, text, ok) {
  if (!id) {
    say(text, ok, noteEl("pkg-note"));
    return;
  }
  pkgAnswer[id] = { text, ok };
  const card = [...document.querySelectorAll("#pkg-list [data-pkg]")].find(
    (c) => c.dataset.pkg === id,
  );
  const at = card && card.querySelector(".pkg-answer");
  if (at) say(text, ok, at);
}
async function loadPackages() {
  const box = document.getElementById("pkg-list");
  if (!box) return;
  let data;
  try {
    data = await getJSON("/admin/packages");
  } catch (_) {
    box.replaceChildren(
      el("p", {
        className: "setting-desc",
        textContent: "Could not read the watched packages.",
      }),
    );
    return;
  }
  if (pkgWaiting) {
    const done = (data.results || []).find((result) => result.id === pkgWaiting.id);
    if (done) {
      pkgSay(
        pkgWaiting.pkg,
        done.ok || done.msg ? resultSaid(done) : done.error || done.message,
        done.ok,
      );
      clearWait(pkgWaiting);
      pkgWaiting = null;
    } else if (Date.now() - pkgWaiting.at < 600000)
      setTimeout(loadPackages, 3000);
  }
  const pkgs = Object.entries(data.packages || {});
  // A redraw keeps an open policy fold open, and one with changes not saved keeps them (its fold carried over).
  const before = new Map(
    [...box.querySelectorAll("[data-pkg]")].map((c) => [
      c.dataset.pkg,
      c.querySelector(".pkg-policy"),
    ]),
  );
  const carry = (card) => {
    const old = before.get(card.dataset.pkg),
      now = card.querySelector(".pkg-policy");
    if (!old || !now) return card;
    if (old.querySelector(".aw-foot .action-btn.primary:not([disabled])"))
      now.replaceWith(old);
    else now.open = old.open;
    return card;
  };
  AW.redrawIfChanged(box, JSON.stringify([data.packages, pkgWaiting && pkgWaiting.id]), () => [
    ...(pkgs.length
      ? pkgs.map(([id, pkg]) => carry(pkgCard(id, pkg)))
      : [
          el("p", {
            className: "setting-desc",
            textContent:
              "No watched packages yet. meshtasticd appears here after it is installed. Select Check now to look again.",
          }),
          el(
            "p",
            { className: "library-buttons" },
            actionButton("Check now", (event) =>
              pkgAct({ action: "check", package: "" }, event.currentTarget),
            { dataset: { wait: "pkg:check:" } }),
          ),
        ]),
  ]);
  showWait(pkgWaiting);
}
// True once the root helper has the request; false when cancelled or refused (said under the package).
async function pkgAct(body, button) {
  const target = button && button.nodeType === 1 ? button : null;
  const waitKey = waitKeyOf(target);
  if (target) AW.setBusy(target, true);
  try {
    pkgWaiting = {
      id: (await postJSON("/admin/packages", body)).id,
      at: Date.now(),
      pkg: body.package || "",
      button: target,
      waitKey,
    };
    pkgSay(
      body.package,
      "Queued with the root helper. It runs after the earlier jobs are done.",
      true,
    );
    setTimeout(loadPackages, 2000);
    return true;
  } catch (err) {
    clearWait({ button: target, waitKey });
    pkgSay(body.package, err.message, false);
    return false;
  }
}
function pkgCard(id, pkg) {
  const pkgSettings = pkg.settings,
    label = (ch) => (pkg.labels || {})[ch] || ch;
  const builds = pkg.builds || [];
  const onChannel = builds.filter((b) => b.channel === pkgSettings.channel);
  const kept = onChannel.length ? onChannel[onChannel.length - 1] : null;
  // A flagged build (mode Flag) is known but not downloaded; it is the newest when there is one.
  const flag =
    pkg.flagged && pkg.flagged.version !== (kept || {}).version
      ? { ...pkg.flagged, channel: pkgSettings.channel, flagged: true }
      : null;
  const newest = flag || kept;
  const ageOf = (b) => ago(Date.now() / 1000 - b.first_seen);
  const looking = pkgSettings.mode === "flag" || pkgSettings.mode === "watch";
  const lines = [
    pkg.installed ? `Installed: ${pkg.installed}.` : "Not installed.",
    pkg.image
      ? pkg.image.channels.length === 1
        ? `${pkg.image.name} lists ${label(pkg.image.channels[0])}.`
        : pkg.image.channels.length
          ? `${pkg.image.name} lists ${pkg.image.channels.map(label).join(" and ")}. apt selects the newest package from either channel. Saving a channel here changes that configuration.`
          : `${pkg.image.name} lists no channel. Saving a channel here sets it there too.`
      : null,
    newest
      ? `Newest detected on ${label(newest.channel)}: ${newest.version}, first detected ${ageOf(newest)}` +
        (newest.flagged
          ? ". It is not downloaded yet. Download keeps it here. Install downloads it first."
          : ".")
      : "Not checked yet.",
    pkg.due
      ? `Due: ${pkg.due}` +
        (looking
          ? ". Nothing installs by itself. Select Install to install it."
          : ". It installs at the next check.")
      : newest && pkg.installed && newest.version !== pkg.installed
        ? `The installed version is newer than the newest version on ${label(pkgSettings.channel)}.` +
          (looking
            ? ""
            : " Nothing installs by itself until that channel passes it.") +
          " Install installs the channel's newest version anyway."
        : null,
    pkgSettings.mode === "aged"
      ? `While it waits, apt upgrade does not change it (${pkg.held ? "held" : "not held yet"}).`
      : null,
    pkg.checked ? `Checked ${ago(Date.now() / 1000 - pkg.checked)}.` : null,
  ];
  const keptList = builds.length
    ? el(
        "details",
        { className: "field-help" },
        el("summary", {
          textContent: `${builds.length} build${builds.length === 1 ? "" : "s"} kept`,
        }),
        el(
          "ul",
          {},
          ...builds
            .slice()
            .reverse()
            .map((b) =>
              el("li", {
                textContent: `${b.version} (${label(b.channel)}), first detected ${ageOf(b)}${b.version === pkg.installed ? ": installed" : ""}`,
              }),
            ),
        ),
      )
    : null;
  // The update pattern's three steps: Flag (mode flag), Download (mode watch: each build kept when first seen),
  // Install at once (auto) or after a wait (aged).
  const act = { flag: 0, watch: 1 }[pkgSettings.mode] ?? 2,
    wait = pkgSettings.mode === "aged" ? pkgSettings.days : 0;
  const pat = (list) => list.map(([v, t]) => [Number(v), t]);
  const settings = AW.settings(
    [
      {
        key: "channel",
        label: "Release channel",
        kind: "choice",
        value: pkgSettings.channel,
        options: pkg.channels.map((c) => [c, label(c)]),
      },
      {
        key: "every",
        label: "How often to look",
        kind: "choice",
        value: pkgSettings.every ?? 24,
        options: AW.UPDATE_OFTEN.map(([v, t]) => [Number(v), t]),
      },
      {
        key: "act",
        label: "When something newer is found",
        kind: "choice",
        value: act,
        options: pat(AW.UPDATE_ACT),
        note: "Flag shows the new version and downloads nothing. Download downloads and keeps each new build, so Roll back works offline. Install also installs the build.",
      },
      {
        key: "wait",
        label: "Install",
        kind: "choice",
        value: wait,
        options: [[0, "at once"]].concat(
          (pkg.days || [1, 3, 7, 14, 30]).map((n) => [
            n,
            `after ${n} day${n === 1 ? "" : "s"}`,
          ]),
        ),
        note: "With Install, a build waits until this long after the box first detected it. The box counts from detection, not from publication. Alpha and nightly builds are less stable than other channels.",
      },
    ],
    {
      id: `pkg-${id}`,
      save: (v) => {
        const all = {
          channel: pkgSettings.channel,
          every: pkgSettings.every ?? 24,
          act,
          wait,
          ...v,
        };
        const mode =
            all.act === 0
              ? "flag"
              : all.act === 1
                ? "watch"
                : all.wait
                  ? "aged"
                  : "auto",
          days = all.wait || pkgSettings.days;
        return pkgAct(
          {
            action: "settings",
            package: id,
            channel: all.channel,
            mode,
            days,
            every: all.every,
          },
        );
      },
    },
  );
  const answer = el("p", {
    className: "setting-desc action-note pkg-answer",
    role: "status",
  });
  if (pkgAnswer[id]) say(pkgAnswer[id].text, pkgAnswer[id].ok, answer);
  else answer.hidden = true;
  // What it does by itself, as saved: the fold's title; the editor inside it.
  const says = `${label(pkgSettings.channel)}: ${AW.patternSays(pkgSettings.every ?? 24, act).replace(/installs it\.$/, wait ? `installs it after ${wait} day${wait === 1 ? "" : "s"}.` : "installs it.")}`;
  const policy = el(
    "details",
    { className: "field-help update-auto pkg-policy" },
    el(
      "summary",
      {},
      "Release channel and automatic updates: ",
      el("span", { className: "pkg-policy-says", textContent: says }),
    ),
    settings,
  );
  return el(
    "div",
    { className: "setting library-source update-card", dataset: { pkg: id } },
    el(
      "span",
      { className: "update-card-body" },
      el(
        "span",
        { className: "setting-name" },
        pkg.title,
        pkg.installed ? " " : null,
        pkg.installed ? AW.updatePill(pkg.checked, !!(pkg.newer || pkg.due)) : null,
      ),
      ...lines
        .filter(Boolean)
        .map((t) => el("span", { className: "setting-desc", textContent: t })),
      el(
        "span",
        { className: "library-buttons" },
        actionButton("Check now", (event) =>
          pkgAct({ action: "check", package: id }, event.currentTarget),
        { dataset: { wait: `pkg:check:${id}` } }),
        flag
          ? actionButton(`Download ${flag.version}`, (event) =>
              pkgAct({ action: "fetch", package: id }, event.currentTarget),
            { dataset: { wait: `pkg:fetch:${id}` } })
          : null,
        newest && newest.version !== pkg.installed
          ? actionButton(
              `Install ${newest.version}`,
              (event) =>
                pkgAct(
                  {
                    action: "install",
                    package: id,
                    version: newest.version,
                  },
                  event.currentTarget,
                ),
              { className: "primary", dataset: { wait: `pkg:install:${id}` } },
            )
          : null,
        pkg.previous
          ? actionButton(
              `Roll back to ${pkg.previous}`,
              (event) => pkgAct({ action: "rollback", package: id }, event.currentTarget),
              { title: `This downgrades ${pkg.title} to version ${pkg.previous}.`, dataset: { wait: `pkg:rollback:${id}` } },
            )
          : null,
      ),
      answer,
      policy,
      keptList,
    ),
  );
}
loadPackages();
loadBooks();

// --- shared helpers for the sections below --------------------------------------
const size = (bytes) => {
  if (Number.isNaN(bytes)) return "size unknown";
  if (!bytes) return "0 MB";
  const gb = bytes / 2 ** 30;
  return gb >= 1
    ? `${gb.toFixed(1)} GB`
    : `${Math.max(0.1, bytes / 2 ** 20).toFixed(1)} MB`;
};
// Ages come from the hub's powered-on clock (seconds), never this browser's.
const minutes = (seconds) => (seconds < 90 ? `${seconds} s` : `${Math.round(seconds / 60)} min`);
const ago = (secs) => {
  if (secs < 90) return "just now";
  const m = Math.round(secs / 60);
  if (m < 90) return `${m} min ago`;
  const h = Math.round(m / 60);
  return h < 48 ? `${h} h ago` : `${Math.round(h / 24)} days ago`;
};
async function getJSON(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}
async function postJSON(url, body) {
  const response = await fetch(url, {
    method: "POST",
    headers: ADMIN_HEADERS,
    body: JSON.stringify(body),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw hubError(data, response.status);
  return data;
}
const actionButton = (label, onclick, extra = {}) =>
  el("button", {
    type: "button",
    textContent: label,
    onclick,
    ...extra,
    className: `action-btn${extra.className ? " " + extra.className : ""}`,
  });
// A button the page draws again at every poll (a finding's action) outlives no node: its wait follows a stable
// key in data-wait, and is put back on the copy drawn after the answer's poll. A static button needs only itself.
const waitKeyOf = (button) => (button && button.dataset && button.dataset.wait) || "";
function waitNode(key) {
  return key
    ? [...document.querySelectorAll("[data-wait]")].find((node) => node.dataset.wait === key) || null
    : null;
}
function showWait(waiting) {
  if (!waiting) return;
  if (waiting.button && waiting.button.isConnected) AW.setBusy(waiting.button, true);
  const node = waitNode(waiting.waitKey);
  if (node && node !== waiting.button) AW.setBusy(node, true);
}
function clearWait(waiting) {
  if (!waiting) return;
  if (waiting.button) AW.setBusy(waiting.button, false);
  const node = waitNode(waiting.waitKey);
  if (node) AW.setBusy(node, false);
}
// A button held by the root helper, rather than by its own click: only when the pane is busy, the helper
// is known busy, and it is not stuck. Buttons that say so carry data-helper-wait. Held buttons stay disabled
// and greyed, with the pane's one sentence and their titles saying why; they are not busy, so no ring.
const helperHeld = (busy) =>
  !!busy &&
  document.documentElement.dataset.helperBusy === "true" &&
  document.documentElement.dataset.helperStuck !== "true";
function markHelperWait(root, busy) {
  if (!root) return;
  const held = helperHeld(busy);
  AW.helperStatus(root, held, document.documentElement.dataset.helperDoing || "");
}

// --- box and services ------------------------------------------------------------
const STATE_LABEL = {
  running: "Running",
  stopped: "Not running",
  missing: "Not installed",
};
const OP_LABEL = {
  start: "Start",
  stop: "Stop",
  restart: "Restart",
  enable: "Enable",
  disable: "Disable",
};
const OP_TITLE = { enable: "Start at boot", disable: "Do not start at boot" };
let boxPoll = null;
let waitingFor = null; // { id, at }: a control request, and the note its answer goes in
const controlNote = noteEl("control-note");

function tile(label, value, detail) {
  const lines = Array.isArray(detail) ? detail : detail ? [detail] : [];
  return el(
    "div",
    { className: "admin-tile" },
    el("span", { className: "setting-desc", textContent: label }),
    el("span", { className: "setting-name", textContent: value }),
    ...lines.map((line) =>
      el("span", { className: "setting-desc", textContent: line }),
    ),
  );
}

// The services' uptime: in each service's own row, a thin strip of the last 72 hours by
// hour and one of 72 days by day (githubstatus.com's format), from the hub's five-minute samples
// (svchistory.py); a dot where it started (a reboot starts them all). Under the table: the legend
// and each service's week in words.
function serviceStrips(service, uptime, pages) {
  // A page the web server serves itself has no unit: its use instead (pagehistory.py), the hours it was loaded.
  if (!service.unit && pages && service.path && (pages.pages || {})[service.path]) {
    uptime = { ...pages, units: { [service.path]: pages.pages[service.path] } };
    service = { ...service, unit: service.path };
  }
  const rec = uptime && service.unit && (uptime.units || {})[service.unit];
  if (!rec) return el("span", { className: "setting-desc", textContent: "—" });
  const dayLabel = (back) => uptime.month_days[71 - back].label;
  return el(
    "div",
    { className: "svc-strips" },
    Heatmap.grid({
      bare: true,
      caption: `${service.name}, the last 72 hours by hour`,
      cols: uptime.hour_cols,
      rows: [
        {
          label: service.name,
          cells: rec.hours,
          where: (i) => `${service.name}, ${uptime.hour_full[i]}`,
        },
      ],
    }),
    Heatmap.grid({
      bare: true,
      caption: `${service.name}, the last 72 days by day`,
      cols: rec.month,
      rows: [
        {
          label: service.name,
          cells: rec.month,
          where: (i) => `${service.name}, ${dayLabel(71 - i)}`,
        },
      ],
    }),
  );
}
function renderServiceUptime(services, uptime, pages) {
  const body = document.getElementById("svc-uptime-body");
  const units = (uptime && uptime.units) || {};
  const mine = services.filter((service) => service.unit && units[service.unit]);
  const used = services.filter(
    (service) => !service.unit && service.path && pages && (pages.pages || {})[service.path],
  );
  if (!mine.length) {
    body.replaceChildren(
      el("p", {
        className: "setting-desc",
        textContent:
          "Uptime: nothing recorded yet. The box checks every service every five minutes after its clock is known to be correct. " +
          "Use network time, or set the clock on Clock. The box keeps 72 days of records.",
      }),
    );
    return;
  }
  // One line: what was not up all the time over the last 72 hours, and what is switched off now (said as off, not as
  // a past uptime); the restarts are the strips' dots. The colours' key and the web pages' strips folded below it.
  const off = (service) => service.state === "stopped" && service.enabled === false;
  const worse = mine.filter(
    (service) =>
      !off(service) &&
      units[service.unit].summary.up != null &&
      units[service.unit].summary.up < 0.995,
  );
  const offNow = services.filter((service) => service.unit && off(service));
  const quiet = mine.filter((service) => units[service.unit].summary.up == null && !off(service));
  const parts = [
    ...worse.map(
      (service) => `${service.name} up ${Heatmap.percent(units[service.unit].summary.up)}`,
    ),
    ...quiet.map((service) => `${service.name} not recorded lately`),
  ];
  const line = el(
    "p",
    { className: "setting-desc" },
    parts.length
      ? `Over the last 72 hours, all up but: ${parts.join(", ")}.`
      : "All up over the last 72 hours.",
  );
  for (const service of offNow) {
    line.append(` ${service.name} is switched off.`);
    if (service.unit === "tailscaled.service")
      line.append(
        " ",
        goLink({
          section: "access",
          where: "System → Access",
          mark: "remote-section",
        }),
      );
  }
  const usedSaid = (service) => {
    const sm = pages.pages[service.path].summary;
    return `${service.name}: ${sm.uses ? `loaded ${sm.uses} time${sm.uses === 1 ? "" : "s"}${sm.errors ? `, ${sm.errors} failed` : ""}` : "not used"} in the last 72 hours`;
  };
  body.replaceChildren(
    line,
    el(
      "details",
      { className: "svc-key" },
      el("summary", { textContent: "What the colours mean" }),
      Heatmap.legend(),
      el("p", {
        className: "setting-desc",
        textContent:
          "A dot marks an hour or a day in which the service started: restarted, or the box rebooted.",
      }),
      ...(used.length
        ? [
            el("p", {
              className: "setting-desc",
              textContent:
                "The pages the web server serves itself have no service to watch: " +
                "their strips show use instead. Blank means not used. Green means every load answered. Red means a load failed. " +
                used.map(usedSaid).join(", ") +
                ".",
            }),
          ]
        : []),
    ),
  );
}

// The network on the Overview: each link's last 72 hours by hour, the box's link to the network
// first, with its summary in words; the days and the details on Network.
function renderOverviewNet(uptime) {
  const box = document.getElementById("overview-net");
  if (!box) return;
  const ifaces = Object.keys(uptime || {});
  if (!ifaces.length) {
    box.replaceChildren();
    return;
  }
  const first = uptime[ifaces[0]],
    sm = first.summary;
  const said =
    sm.up == null
      ? `${ifaces[0]}: no data lately.`
      : `${ifaces[0]}: up ${Heatmap.percent(sm.up)} over the last 72 hours` +
        (sm.drops
          ? `, ${sm.drops} drop${sm.drops === 1 ? "" : "s"}`
          : ", no drops") +
        (sm.longest
          ? `. The longest outage was ${sm.longest.minutes} min.`
          : ".");
  box.replaceChildren(
    el("h3", { textContent: "Network, the last 72 hours" }),
    Heatmap.grid({
      caption: "The network links, the last 72 hours by hour",
      cols: first.hour_cols,
      rows: ifaces.map((i) => ({
        label: i,
        cells: uptime[i].hours,
        where: (k) => `${i}, ${uptime[i].hour_full[k]}`,
      })),
    }),
    Heatmap.legend(),
    el(
      "p",
      { className: "setting-desc" },
      said + " ",
      el("a", {
        href: "#network",
        textContent: "The links, by day too, on Network",
      }),
    ),
  );
}

// meshtasticd on the Overview, where it is installed: its last 72 hours by hour (the hub samples it
// with the services) and its state in words, for its trends: restarts, and a crash loop ended by
// systemd's start limit.
function meshWords(m, sm) {
  const ran = m.restarts
    ? `, and systemd restarted it ${m.restarts} time${m.restarts === 1 ? "" : "s"} since the box started`
    : "";
  const now =
    m.active === "active"
      ? `running${ran}.`
      : m.active === "failed" && m.result === "start-limit-hit"
        ? `stopped. It kept failing. The systemd limit of ${m.burst} starts within ${m.interval} ended the restart loop. It stays stopped until someone starts it again.`
        : m.active === "failed"
          ? `failed (${m.result || "no reason given"})${ran}.`
          : m.active === "activating"
            ? `starting${ran}.`
            : `not running${ran}.`;
  const week =
    sm && sm.up != null
      ? ` Over the last 72 hours: up ${Heatmap.percent(sm.up)}${sm.restarts ? `, started ${sm.restarts} time${sm.restarts === 1 ? "" : "s"}` : ""}.`
      : "";
  return `meshtasticd is ${now}${week}`;
}
function renderOverviewMesh(m, uptime) {
  const box = document.getElementById("overview-mesh");
  if (!box) return;
  if (!m) {
    box.replaceChildren();
    return;
  }
  const rec = uptime && (uptime.units || {})["meshtasticd.service"];
  box.replaceChildren(
    el("h3", { textContent: "Meshtastic (meshtasticd), the last 72 hours" }),
    rec
      ? Heatmap.grid({
          caption: "meshtasticd, the last 72 hours by hour",
          cols: uptime.hour_cols,
          rows: [
            {
              label: "meshtasticd",
              cells: rec.hours,
              where: (k) => `meshtasticd, ${uptime.hour_full[k]}`,
            },
          ],
        })
      : el("p", {
          className: "setting-desc",
          textContent:
            "Not recorded yet. The box checks it every five minutes after its clock is known to be correct.",
        }),
    el("p", {
      className: "setting-desc",
      textContent: meshWords(m, rec && rec.summary),
    }),
  );
}

let memoryHours = 24,
  memoryHistory = null,
  memorySystem = {};
function renderMemoryHistory(history, system = {}) {
  memoryHistory = history || {
    now: Date.now() / 1000,
    every: 300,
    samples: [],
  };
  memorySystem = system;
  const fold = document.getElementById("memory-history");
  if (!fold || !fold.open) return;
  const box = document.getElementById("memory-graph");
  const now = memoryHistory.now,
    start = now - memoryHours * 3600;
  const samples = (memoryHistory.samples || []).filter(
    (sample) =>
      Number.isFinite(sample.at) &&
      sample.at >= start &&
      sample.at <= now &&
      Number.isFinite(sample.total) &&
      sample.total > 0 &&
      Number.isFinite(sample.available),
  );
  const used = (sample) =>
    Math.max(
      0,
      Math.min(100, ((sample.total - sample.available) / sample.total) * 100),
    );
  const swap = (sample) =>
    sample.swap_total > 0
      ? Math.max(
          0,
          Math.min(
            100,
            ((sample.swap_total - sample.swap_free) / sample.swap_total) * 100,
          ),
        )
      : 0;
  // The disk, where a sample has it (older ones do not): its own size each time, so a card swapped or grown is not one line.
  const hasDisk = (sample) =>
    Number.isFinite(sample.disk_total) &&
    sample.disk_total > 0 &&
    Number.isFinite(sample.disk_free);
  const disk = (sample) =>
    Math.max(
      0,
      Math.min(
        100,
        ((sample.disk_total - sample.disk_free) / sample.disk_total) * 100,
      ),
    );
  const hasState = (sample) =>
    Number.isFinite(sample.state_total) &&
    sample.state_total > 0 &&
    Number.isFinite(sample.state_free);
  const stateUsed = (sample) =>
    Math.max(
      0,
      Math.min(
        100,
        ((sample.state_total - sample.state_free) / sample.state_total) * 100,
      ),
    );
  const latest = samples.at(-1);
  document.getElementById("memory-current").replaceChildren(
    el("span", {
      className: "memory-used-key",
      textContent: system.mem_total
        ? `Memory used: ${Math.round(((system.mem_total - system.mem_available) / system.mem_total) * 100)}%`
        : "Memory used",
    }),
    el("span", {
      className: "memory-swap-key",
      textContent: system.swap_total
        ? `Swap used: ${size(system.swap_total - system.swap_free)} of ${size(system.swap_total)}`
        : "No swap configured",
    }),
    el("span", {
      className: "memory-disk-key",
      textContent: system.disk_total
        ? `Disk used: ${size(system.disk_total - system.disk_free)} of ${size(system.disk_total)}`
        : "Disk data unavailable",
    }),
    system.state_total
      ? el("span", {
          className: "memory-state-key",
          textContent: `${system.state_kind === "flash" ? "Flash" : "State"} used: ${size(system.state_total - system.state_free)} of ${size(system.state_total)}`,
        })
      : null,
  );
  document.querySelectorAll("[data-memory-hours]").forEach((button) => {
    const active = Number(button.dataset.memoryHours) === memoryHours;
    button.classList.toggle("active", active);
    button.setAttribute("aria-pressed", String(active));
  });
  const note = !latest
    ? "No samples in this range. Recording starts when the box clock is trusted."
    : `${samples.length} samples. Peak memory use ${Math.round(Math.max(...samples.map(used)))}%.` +
      (samples.some(hasDisk)
        ? ` Disk ${Math.round(disk(samples.filter(hasDisk).at(-1)))}% used at the last sample.`
        : " No disk samples yet.") +
      (samples.some(hasState)
        ? ` ${system.state_kind === "flash" ? "Flash" : "State"} ${Math.round(stateUsed(samples.filter(hasState).at(-1)))}% used at the last sample.`
        : "") +
      (now - latest.at > (memoryHistory.every || 300) * 2
        ? " No recent sample."
        : "");
  document.getElementById("memory-history-note").textContent = note;
  const width = Math.max(280, box.clientWidth || 800),
    height = 240;
  const left = 42,
    right = width - 12,
    top = 14,
    bottom = height - 34;
  const svgNode = (name, attrs, text) => {
    const node = document.createElementNS("http://www.w3.org/2000/svg", name);
    Object.entries(attrs).forEach(([key, value]) =>
      node.setAttribute(key, value),
    );
    if (text != null) node.textContent = text;
    return node;
  };
  const svg = svgNode("svg", {
    viewBox: `0 0 ${width} ${height}`,
    class: "memory-plot",
    role: "img",
    tabindex: "0",
    "aria-label": `Memory, swap and disk use, last ${memoryHours === 24 ? "24 hours" : "7 days"}. ${note}`,
  });
  const x = (at) => left + ((at - start) / (now - start)) * (right - left);
  const y = (value) => bottom - (value / 100) * (bottom - top);
  for (const value of [0, 50, 100]) {
    svg.append(
      svgNode("line", {
        x1: left,
        x2: right,
        y1: y(value),
        y2: y(value),
        class: "memory-grid",
      }),
      svgNode(
        "text",
        {
          x: left - 8,
          y: y(value) + 4,
          "text-anchor": "end",
          class: "memory-axis",
        },
        `${value}%`,
      ),
    );
  }
  for (const [at, label, anchor] of [
    [start, memoryHours === 24 ? "24 h ago" : "7 d ago", "start"],
    [
      start + (now - start) / 2,
      memoryHours === 24 ? "12 h ago" : "3.5 d ago",
      "middle",
    ],
    [now, "Now", "end"],
  ]) {
    svg.append(
      svgNode(
        "text",
        {
          x: x(at),
          y: height - 8,
          "text-anchor": anchor,
          class: "memory-axis",
        },
        label,
      ),
    );
  }
  const gap = (memoryHistory.every || 300) * 2;
  for (const [getValue, className] of [
    [used, "memory-used-line"],
    [swap, "memory-swap-line"],
    [disk, "memory-disk-line"],
    [stateUsed, "memory-state-line"],
  ]) {
    const visible =
      className === "memory-swap-line"
        ? samples.filter((sample) => sample.swap_total > 0)
        : className === "memory-disk-line"
          ? samples.filter(hasDisk)
          : className === "memory-state-line"
            ? samples.filter(hasState)
            : samples;
    // A new stroke after a gap in the samples, and for a storage series where its size changed.
    const joins = (sample, prev) =>
      sample.at - prev.at <= gap &&
      (className === "memory-disk-line"
        ? sample.disk_total === prev.disk_total
        : className === "memory-state-line"
          ? sample.state_total === prev.state_total
          : true);
    const path = visible
      .map(
        (sample, index) =>
          `${index && joins(sample, visible[index - 1]) ? "L" : "M"}${x(sample.at).toFixed(2)},${y(getValue(sample)).toFixed(2)}`,
      )
      .join(" ");
    if (path) {
      svg.append(svgNode("path", { d: path, class: className }));
      const last = visible.at(-1);
      svg.append(
        svgNode("circle", {
          cx: x(last.at),
          cy: y(getValue(last)),
          r: 3,
          class: className,
        }),
      );
    }
  }
  const readout = document.getElementById("memory-readout");
  const cursor = svgNode("line", {
    x1: right,
    x2: right,
    y1: top,
    y2: bottom,
    class: "memory-cursor",
    visibility: "hidden",
  });
  svg.append(cursor);
  let selected = samples.length - 1;
  const showSample = (index) => {
    if (!samples.length) {
      readout.textContent = "No recorded samples.";
      return;
    }
    selected = Math.max(0, Math.min(samples.length - 1, index));
    const sample = samples[selected];
    cursor.setAttribute("x1", x(sample.at));
    cursor.setAttribute("x2", x(sample.at));
    cursor.setAttribute("visibility", "visible");
    readout.textContent =
      `${new Date(sample.at * 1000).toLocaleString()}: ${Math.round(used(sample))}% memory used, ${size(sample.available)} available` +
      (sample.swap_total
        ? `, ${Math.round(swap(sample))}% swap used`
        : ", no swap") +
      (hasDisk(sample)
        ? `, disk ${Math.round(disk(sample))}% used, ${size(sample.disk_free)} free.`
        : ", disk not recorded.") +
      (hasState(sample)
        ? ` ${system.state_kind === "flash" ? "Flash" : "State"} ${Math.round(stateUsed(sample))}% used, ${size(sample.state_free)} free.`
        : "");
  };
  svg.addEventListener("pointermove", (event) => {
    if (!samples.length) return;
    const rect = svg.getBoundingClientRect();
    if (!rect.width) return;
    const at =
      start +
      ((((event.clientX - rect.left) / rect.width) * width - left) /
        (right - left)) *
        (now - start);
    const index = samples.reduce(
      (best, sample, candidate) =>
        Math.abs(sample.at - at) < Math.abs(samples[best].at - at)
          ? candidate
          : best,
      0,
    );
    showSample(index);
  });
  svg.addEventListener("focus", () => showSample(selected));
  svg.addEventListener("keydown", (event) => {
    if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
    event.preventDefault();
    showSample(
      event.key === "Home"
        ? 0
        : event.key === "End"
          ? samples.length - 1
          : selected + (event.key === "ArrowRight" ? 1 : -1),
    );
  });
  const focused = box.contains(document.activeElement);
  box.replaceChildren(svg);
  showSample(selected);
  if (focused) svg.focus();
  const processes = memoryHistory.processes || [];
  document.getElementById("memory-processes").hidden = !processes.length;
  document.getElementById("memory-processes-at").textContent =
    memoryHistory.processes_at
      ? new Date(memoryHistory.processes_at * 1000).toLocaleString()
      : "";
  document
    .getElementById("memory-processes-body")
    .replaceChildren(
      ...processes.map((process) =>
        el(
          "tr",
          {},
          el("td", { textContent: process.name }),
          el("td", { textContent: String(process.pid) }),
          el("td", { textContent: size(process.resident) }),
        ),
      ),
    );
}
document.querySelectorAll("[data-memory-hours]").forEach((button) =>
  button.addEventListener("click", () => {
    memoryHours = Number(button.dataset.memoryHours);
    renderMemoryHistory(memoryHistory, memorySystem);
  }),
);
document
  .getElementById("memory-history")
  .addEventListener("toggle", () =>
    renderMemoryHistory(memoryHistory, memorySystem),
  );
window.addEventListener("resize", () => {
  if (memoryHistory) renderMemoryHistory(memoryHistory, memorySystem);
});

let lastBox = null; // /admin/box: the services, for each app page's header
let helperBusy = false, helperStuck = false; // the root helper, as /admin/box last said
function renderBox(data) {
  lastBox = data;
  const helper = data.helper || {};
  helperBusy = !!(helper.working ?? helper.busy);
  helperStuck = !!helper.stuck;
  document.documentElement.dataset.helperBusy = String(helperBusy);
  document.documentElement.dataset.helperStuck = String(helperStuck);
  document.documentElement.dataset.helperDoing = helper.doing || "";
  if (data.hub_port) {
    const changed = !hubPorts || hubPorts.plain !== data.hub_port || hubPorts.tls !== data.hub_tls_port;
    hubPorts = { plain: data.hub_port, tls: data.hub_tls_port };
    if (changed) drawConnectionStep();
  }
  const rate = cardRate(data.system);
  const rateEl = document.getElementById("card-writes-rate");
  if (rateEl)
    rateEl.textContent = rate
      ? `Written to the card: ${rate}`
      : "Card write data is unavailable on this system.";
  if (typeof fillHeadBlocks === "function") fillHeadBlocks();
  const sys = data.system || {};
  const h = Math.floor((data.uptime || 0) / 3600);
  const bootMinutes = Math.floor((sys.boot_uptime || 0) / 60);
  const bootTime =
    sys.boot_uptime == null
      ? "Not available"
      : `${Math.floor(bootMinutes / 1440)} d ${Math.floor(bootMinutes / 60) % 24} h ${bootMinutes % 60} min`;
  const identity = data.identity || {};
  const addresses = (identity.addresses || []).map((entry) => `${entry.address} (${entry.iface})`);
  const boxTiles = [
    tile("Name", identity.host || "Not known"),
    tile("Addresses", addresses.length ? addresses[0] : "—", addresses.slice(1)),
    tile(
      "Memory",
      sys.mem_total
        ? `${size(sys.mem_available)} free of ${size(sys.mem_total)}`
        : "—",
    ),
    tile(
      "Card",
      sys.disk_total
        ? `${size(sys.disk_free)} free of ${size(sys.disk_total)}`
        : "—",
      Array.isArray(sys.drives) && sys.drives.length
        ? sys.drives.map((drive) => {
            const kind =
              drive.kind === "flash"
                ? "NAND"
                : drive.kind === "usb"
                  ? "USB"
                  : drive.kind === "card"
                    ? "Card"
                    : "Disk";
            const device = String(drive.device || "").replace(/^\/dev\//, "");
            const named = drive.kind === "flash" ? "" : device ? ` (${device})` : "";
            return `${kind}${named}: ${size(drive.free)} free of ${size(drive.total)}`;
          })
        : sys.state_total
          ? `${sys.state_kind === "flash" ? "NAND" : "State"}: ${size(sys.state_free)} free of ${size(sys.state_total)}`
          : null,
    ),
    tile("Since boot", bootTime),
      tile(
        "Total recorded powered-on time",
        `${Math.floor(h / 24)} d ${h % 24} h across boots`,
      ),
    tile(
      "Guests",
      `${data.online} hub sessions${data.joined !== null && data.joined !== undefined ? `, ${data.joined} on the WiFi` : ""}`,
    ),
  ].filter(Boolean);
  document.getElementById("box-tiles").replaceChildren(...boxTiles);
  renderMemoryHistory(data.memory_history, sys);
  renderOverviewNet(data.net_uptime);
  document.getElementById("first-use").hidden = !data.first_use;
  renderOverviewMesh(data.meshtasticd, data.service_uptime);
  document.getElementById("hub-version").textContent = data.version;

  const rows = data.services.map((service) => {
    // What the buttons offer follows the state shown, not the unit's own enabled flag: a service that
    // answers is Running, so it is stopped and restarted, never started, and only a running one is
    // restarted. Enable and Disable are the separate "at boot" choice.
    const running = service.state === "running";
    const key = service.unit || service.path || service.name;
    const ops =
      service.state === "missing"
        ? []
        : service.ops.filter((op) =>
            op === "start"
              ? !running
              : op === "stop" || op === "restart"
                ? running
                : op === "enable"
                  ? !service.enabled
                  : op === "disable"
                    ? service.enabled
                    : true,
          );
    return el(
      "tr",
      {},
      el(
        "td",
        { className: "svc-name" },
        el("span", { className: "setting-name", textContent: service.name }),
        el("span", {
          className: "setting-desc",
          textContent: service.unit || service.note || service.path || "",
        }),
        service.why
          ? el("span", { className: "setting-desc bad", textContent: service.why })
          : null,
      ),
      el(
        "td",
        {},
        el("span", {
          className: `state state-${service.state}`,
          textContent: STATE_LABEL[service.state] || service.state,
        }),
      ),
      el("td", {
        textContent:
          service.unit && service.state !== "missing" ? (service.enabled ? "yes" : "no") : "—",
      }),
      el("td", {}, serviceStrips(service, data.service_uptime, data.page_use)),
      el(
        "td",
        {},
        el(
          "span",
          { className: "library-buttons" },
          ...ops.map((op) =>
            actionButton(
              OP_LABEL[op],
              (event) => control(service, op, event.currentTarget.closest("tr")?.querySelector(".btn-wait")),
              {
                ...(OP_TITLE[op] ? { title: OP_TITLE[op] } : {}),
                className: "no-wait",
                dataset: { wait: `svc:${key}:${op}` },
              },
            ),
          ),
          el("span", { className: "btn-wait", dataset: { wait: `svc:${key}` }, "aria-hidden": "true" }),
        ),
      ),
    );
  });
  document.querySelector("#service-table tbody").replaceChildren(...rows);
  renderServiceUptime(data.services, data.service_uptime, data.page_use);

  const results = data.results || [];
  document.getElementById("control-results").replaceChildren(
    ...results.slice(0, 4).map((result) =>
      el("p", {
        className: `setting-desc${result.ok ? "" : " bad"}`,
        textContent: resultSaid(result),
      }),
    ),
  );
  if (waitingFor) {
    const done = results.find((result) => result.id === waitingFor.id);
    if (done) {
      // A service's answer is already at the top of the list above; the password's is not.
      if (waitingFor.at === controlNote) say("", true, controlNote);
      else say(resultSaid(done), done.ok, waitingFor.at);
      clearWait(waitingFor);
      waitingFor = null;
    }
  }
  showWait(waitingFor);
  clearTimeout(boxPoll);
  boxPoll = setTimeout(loadBox, data.pending || waitingFor ? 1500 : 15000);
}

async function loadBox() {
  try {
    renderBox(await getJSON("/admin/box"));
  } catch (_) {
    clearTimeout(boxPoll);
    boxPoll = setTimeout(loadBox, 5000); // the hub may be restarting
  }
}

async function control(service, op, slot) {
  const waitKey = waitKeyOf(slot);
  if (slot) AW.setBusy(slot, true);
  try {
    waitingFor = {
      id: (await postJSON("/admin/control", { unit: service.unit, op })).id,
      at: controlNote,
      button: slot,
      waitKey,
    };
    say(`${OP_LABEL[op]}: ${service.name}…`, true, controlNote);
    loadBox();
  } catch (err) {
    clearWait({ button: slot, waitKey });
    say(err.message, false, controlNote);
  }
}

// --- moderation ------------------------------------------------------------------
function renderModeration(data) {
  const now = data.now;
  const del = (body, what) => async (event) => {
    if (!await AW.confirmHere(`Delete ${what}?`, { anchor: event.currentTarget })) return;
    try {
      renderModeration(await postJSON("/admin/moderation", body));
    } catch (err) {
      say(err.message, false, noteEl("mod-note"));
    }
  };
  renderReports(data, del);
  // What was reported, marked where the content is listed too, so it is all in one place.
  const reportedN = new Map((data.queue || []).map((report) => [report.key, report.count]));
  const flag = (key) =>
    reportedN.has(key)
      ? AW.pill(`reported ×${reportedN.get(key)}`, "bad")
      : null;
  document.getElementById("mod-messages").replaceChildren(
    ...(data.messages.length
      ? data.messages.map((m) =>
          el(
            "div",
            { className: "admin-item" },
            el(
              "span",
              {},
              el("strong", { textContent: m.name }),
              ` · ${ago(now - m.created)} `,
              flag(`shoutbox:${m.created}:${String(m.name).slice(0, 40)}`),
            ),
            el("span", { className: "admin-text", textContent: m.text }),
            actionButton(
              "Delete message",
              del(
                {
                  action: "delete_message",
                  created: m.created,
                  name: m.name,
                },
                `the message from ${m.name}`,
              ),
              { className: "small" },
            ),
          ),
        )
      : [el("p", { className: "setting-desc", textContent: "No messages." })]),
  );

  document.getElementById("mod-drops").replaceChildren(
    ...((data.drops || []).length
      ? data.drops.map((drop) =>
          el(
            "div",
            { className: "admin-item" },
            el(
              "span",
              {},
              drop.locked
                ? el("span", {
                    title:
                      "Locked by a guest's device. Only that device, or an administrator here, can remove it.",
                    textContent: "🔒 ",
                  })
                : null,
              el("a", {
                href: `/api/drop/${encodeURIComponent(drop.id)}`,
                textContent: drop.name,
              }),
              ` · ${size(drop.size)}${drop.by ? ` · ${drop.by}` : ""} · ${ago(drop.age)}${drop.locked ? " · locked" : ""}`,
            ),
            actionButton(
              "Delete file",
              del({ action: "delete_drop", id: drop.id }, `"${drop.name}"`),
              { className: "small" },
            ),
          ),
        )
      : [el("p", { className: "setting-desc", textContent: "No files." })]),
  );

  const threads = data.board.threads;
  document
    .getElementById("mod-threads")
    .replaceChildren(
      ...(threads.length
        ? threads.map((t) =>
            el(
              "details",
              { className: "admin-item" },
              el(
                "summary",
                {},
                el("strong", { textContent: t.title }),
                ` · ${t.posts.length} post${t.posts.length === 1 ? "" : "s"} · active ${ago(now - t.active)} `,
                t.posts.some((post) => reportedN.has(`board:${t.id}:${post.created}`))
                  ? AW.pill("has reported posts", "bad")
                  : null,
              ),
              ...t.posts.map((post, i) =>
                el(
                  "div",
                  { className: "admin-subitem" },
                  el(
                    "span",
                    {},
                    el("strong", { textContent: post.author }),
                    ` · ${ago(now - post.created)}${i === 0 ? " · opening post" : ""} `,
                    flag(`board:${t.id}:${post.created}`),
                  ),
                  el("span", { className: "admin-text", textContent: post.text }),
                  actionButton(
                    i === 0 ? "Delete thread" : "Delete post",
                    del(
                      i === 0
                        ? { action: "delete_thread", id: t.id }
                        : { action: "delete_post", id: t.id, index: i },
                      i === 0 ? `the whole thread "${t.title}"` : "this post",
                    ),
                    { className: "small" },
                  ),
                ),
              ),
            ),
          )
        : [el("p", { className: "setting-desc", textContent: "No threads." })]),
    );
}

// The queue across the apps: what was reported enough to count, worst first; Keep or Delete.
let lastReports = null;
AL.onBuild(() => {
  if (lastReports) renderReports(...lastReports);
});
function renderReports(data, del) {
  const queue = data.queue || [],
    rs = data.reports;
  badge("moderation", queue.length ? String(queue.length) : "");
  const q = document.getElementById("mod-queue");
  if (q)
    q.replaceChildren(
      queue.length
        ? AW.shortList(
            queue.map((report) => ({
              id: report.key,
              title: report.text.slice(0, 80) || "(empty)",
              summary: `${report.where}${report.by ? ` · by ${report.by}` : ""} · ${report.count} report${report.count === 1 ? "" : "s"}`,
              badges: Object.keys(report.reasons || {}),
              detail: () => [
                AW.h("p", { class: "admin-text", text: report.text }),
                AW.dl(
                  Object.fromEntries(
                    Object.entries(report.reasons || {}).map(([k, n]) => [
                      k,
                      `${n}`,
                    ]),
                  ),
                ),
                AW.btn("Keep content", {
                  onclick: async () => {
                    try {
                      renderModeration(
                        await postJSON("/admin/moderation", {
                          action: "keep",
                          key: report.key,
                        }),
                      );
                    } catch (err) {
                      say(err.message, false, noteEl("mod-note"));
                    }
                  },
                }),
                " ",
                // A notes page is changed or deleted in Notes itself; the rest from here.
                report.link
                  ? AW.h(
                      "a",
                      {
                        href: report.link,
                        class: "action-btn",
                        target: "_blank",
                        rel: "noopener",
                      },
                      "Open notebook",
                    )
                  : AW.btn(
                      report.key.startsWith("shoutbox:")
                        ? "Delete message"
                        : report.drop
                          ? "Delete file"
                          : report.index === 0
                            ? "Delete thread"
                            : "Delete post",
                      {
                        onclick: report.key.startsWith("shoutbox:")
                          ? del(
                              {
                                action: "delete_message",
                                created: Number(report.key.split(":")[1]),
                                name: report.by,
                              },
                              "this message",
                            )
                          : report.drop
                            ? del(
                                { action: "delete_drop", id: report.drop },
                                "this file",
                              )
                            : del(
                                report.index === 0
                                  ? { action: "delete_thread", id: report.thread }
                                  : {
                                      action: "delete_post",
                                      id: report.thread,
                                      index: report.index,
                                    },
                                report.index === 0
                                  ? "the whole thread"
                                  : "this post",
                              ),
                      },
                    ),
              ],
            })),
            { id: "mod-queue-list" },
          )
        : AW.h("p", { class: "setting-desc", text: "No reports." }),
    );
  // Each app's slice of it, on its own page: the same lines, its posts only.
  lastReports = [data, del];
  document.querySelectorAll(".flagged-block[data-app]").forEach((b) => {
    const mine = queue.filter((report) => report.key.startsWith(b.dataset.app + ":"));
    b.replaceChildren(
      mine.length
        ? AW.shortList(
            mine.map((report) => ({
              id: "own-" + report.key,
              title: report.text.slice(0, 80) || "(empty)",
              summary: `${report.where}${report.by ? ` · by ${report.by}` : ""} · ${report.count} report${report.count === 1 ? "" : "s"}`,
              badges: Object.keys(report.reasons || {}),
              detail: () => [
                AW.h("p", { class: "admin-text", text: report.text }),
                AW.h(
                  "a",
                  { href: "#moderation", class: "action-btn" },
                  "Keep or delete content under Moderation →",
                ),
              ],
            })),
            { id: "mod-queue-" + b.dataset.app },
          )
        : AW.h("p", { class: "setting-desc", text: "No reports here." }),
    );
  });
  const box = document.getElementById("report-settings");
  if (!box || !rs) return;
  // The reasons offered (any of them), how many reports count, and whether to hide meanwhile: one section.
  const chosen = new Set(rs.reasons);
  box.replaceChildren(
    AW.settings(
      [
        {
          key: "report_reasons",
          label: "Reasons offered",
          kind: "multi",
          value: rs.all_reasons.filter((reason) => chosen.has(reason)),
          options: rs.all_reasons,
        },
        {
          key: "report_threshold",
          label: "Reports required for queue",
          kind: "choice",
          value: rs.threshold,
          options: [
            [1, "1 report"],
            [2, "2"],
            [3, "3"],
            [5, "5"],
          ],
        },
        {
          key: "report_hide",
          label: "Hide reported content pending review",
          kind: "toggle",
          value: rs.hide,
          note: "Disabled: reported content stays visible while it waits for review. Enabled: content is hidden when it reaches the report limit, and shown again if you keep it.",
        },
      ],
      {
        id: "moderation",
        why: (c, v) =>
          v.report_reasons && !v.report_reasons.length
            ? "Offer at least one reason."
            : null,
        save: async (changed) => {
          const reply = await postJSON("/admin/settings", changed);
          loadModeration();
          return reply;
        },
      },
    ),
  );
}

async function loadModeration() {
  try {
    renderModeration(await getJSON("/admin/moderation"));
  } catch (_) {
    document.getElementById("mod-messages").textContent =
      "Could not read the hub shoutbox and hub board.";
  }
}

// --- saved work -------------------------------------------------------------------
const NS_LABEL = {
  scenes: "shared drawings",
  rooms: "collaboration rooms",
  files: "pasted images",
  saves: "gallery",
  pastebin: "paste bin links",
};

function thumbFor(id) {
  const img = el("img", { className: "admin-thumb", alt: "" });
  // Thumbnails are served as opaque downloads, so they are fetched and re-typed.
  fetch(`/api/saves/${id}/thumb`)
    .then((response) => (response.ok ? response.blob() : null))
    .then((b) => {
      if (b)
        img.src = URL.createObjectURL(new Blob([b], { type: "image/png" }));
    })
    .catch(() => {});
  return img;
}

function renderStore(data) {
  const usage = data.usage;
  const pct = Math.min(100, Math.round((100 * usage.total) / usage.max_total));
  document.getElementById("store-usage").textContent =
    `${size(usage.total)} of ${size(usage.max_total)} used (${pct}%): ` +
    Object.entries(usage.namespaces)
      .map(
        ([ns, v]) =>
          `${v.files} ${NS_LABEL[ns] || ns} file${v.files === 1 ? "" : "s"} (${size(v.bytes)})`,
      )
      .join(", ") +
    ".";
  document.getElementById("store-meter").style.width = `${pct}%`;
  const dr = data.drop;
  if (dr) {
    document.getElementById("drop-usage").textContent =
      `${dr.files} file${dr.files === 1 ? "" : "s"}, ` +
      `${size(dr.bytes)} of ${size(dr.max_total)}. Maximum file size: ${size(dr.max_file)}` +
      (dr.ttl
        ? `. Each file stays ${Math.round(dr.ttl / 3600)} hours of powered-on time.`
        : ". Files stay until the storage limit is reached.");
  }
  const pastes = Number(data.pastes) || 0;
  const madePastes = document.getElementById("made-pastes");
  // TODO(i18n): the live-paste count set from script needs catalogue IDs for its forms.
  if (madePastes) {
    madePastes.textContent = pastes ? `${pastes} live paste${pastes === 1 ? "" : "s"}.` : "No live pastes.";
  }
  document.getElementById("store-clear").replaceChildren(
    ...["scenes", "rooms", "files"].map((ns) =>
      actionButton(
        `Clear ${NS_LABEL[ns]}`,
        async (event) => {
          if (
            !await AW.confirmHere(
              `Delete all ${NS_LABEL[ns]}? This cannot be undone. Links to them stop working.`, { anchor: event.currentTarget })
          )
            return;
          try {
            renderStore(
              await postJSON("/admin/store", {
                action: "clear",
                namespace: ns,
              }),
            );
          } catch (err) {
            say(err.message, false, noteEl("store-note"));
          }
        },
        { disabled: !usage.namespaces[ns].files, className: "small" },
      ),
    ),
  );

  const act = (body) => async () => {
    try {
      renderStore(await postJSON("/admin/store", body));
    } catch (err) {
      say(err.message, false, noteEl("store-note"));
    }
  };
  // Rename: the name becomes a text field in place, with Rename and Cancel (Enter renames, Escape cancels).
  const rename = (saved, title, opener) => {
    const field = el("input", {
      value: saved.name,
      maxLength: 64,
      "aria-label": "New name",
    });
    const done = () => {
      form.replaceWith(title);
      opener.hidden = false;
    };
    const save = () => {
      const name = field.value.trim();
      if (!name || name === saved.name) return done();
      act({ action: "rename", id: saved.id, name })();
    };
    const form = el(
      "span",
      { className: "library-buttons store-rename" },
      field,
      actionButton("Rename", save, { className: "small primary" }),
      actionButton("Cancel", done, { className: "small" }),
    );
    field.addEventListener("keydown", (event) => {
      if (event.key === "Enter") save();
      else if (event.key === "Escape") done();
    });
    title.replaceWith(form);
    opener.hidden = true;
    field.focus();
    field.select();
  };
  document.getElementById("store-saves").replaceChildren(
    ...(data.saves.length
      ? data.saves.map((save) => {
          const title = el("strong", {
            textContent: `${save.locked ? "🔒 " : ""}${save.name}`,
          });
          return el(
            "div",
            { className: "admin-item admin-save" },
            save.thumb ? thumbFor(save.id) : el("span", { className: "admin-thumb" }),
            el(
              "span",
              {},
              title,
              el("span", {
                className: "setting-desc",
                textContent:
                  `${save.kind} · ${size(save.size)} · ${ago(data.now - save.created)}` +
                  (save.locked
                    ? " · locked by a guest's device. Only that device can change it. You can still rename or delete it here."
                    : ""),
              }),
            ),
            el(
              "span",
              { className: "library-buttons" },
              actionButton("Rename", (event) => rename(save, title, event.currentTarget), {
                className: "small",
              }),
              actionButton(
                "Delete",
                async (event) => {
                  if (await AW.confirmHere(`Delete "${save.name}"?`, { anchor: event.currentTarget }))
                    act({ action: "delete", id: save.id })();
                },
                { className: "small" },
              ),
            ),
          );
        })
      : [
          el("p", {
            className: "setting-desc",
            textContent: "Nothing saved to the gallery yet.",
          }),
        ]),
  );
}

async function loadStore() {
  try {
    renderStore(await getJSON("/admin/store"));
  } catch (_) {
    document.getElementById("store-usage").textContent =
      "Could not read the store.";
  }
}

// --- settings: the store's cap, expiry, and the Notepad/paste bin tile --------
const storeForm = document.getElementById("store-settings");
const notepadForm = document.getElementById("notepad-settings");
let notepadSec = null;
const notepadTileChips = [...document.querySelectorAll("#notepad-tile-chips .chip")];
function drawNotepadTileChips() {
  const value = notepadSec ? notepadSec.get("notepad_tile") : "notepad";
  const off = !notepadSec || !notepadSec.loaded() || notepadSec.saving();
  notepadTileChips.forEach((chip) => {
    const on = chip.dataset.tile === value;
    chip.classList.toggle("selected", on);
    chip.setAttribute("aria-checked", String(on));
    chip.disabled = off;
  });
}
notepadTileChips.forEach((chip) => {
  chip.addEventListener("click", () => {
    if (!notepadSec || chip.disabled || notepadSec.get("notepad_tile") === chip.dataset.tile) return;
    notepadSec.set("notepad_tile", chip.dataset.tile);
  });
});
async function loadStoreSettings() {
  try {
    const reply = await getJSON("/admin/settings");
    storeSec.fill({
      store_max_total_mb: reply.store_max_total_mb,
      store_save_ttl_hours: reply.store_save_ttl_hours,
      drop_max_total_mb: reply.drop_max_total_mb,
      drop_ttl_hours: reply.drop_ttl_hours,
    });
    notepadSec.fill({
      notepad_tile: reply.notepad_tile,
      paste_ttl_hours: reply.paste_ttl_hours,
    });
  } catch (_) {
    /* the landing-page block already reports a failed read */
  }
}
const storeSec = AW.form(storeForm, {
  label: "Storage limits",
  save: async (c) => {
    await postJSON(
      "/admin/settings",
      Object.fromEntries(Object.entries(c).map(([k, v]) => [k, Number(v)])),
    );
    loadStore();
    return "Saved. The new storage limit applies when the box next writes data.";
  },
});
notepadSec = AW.form(notepadForm, {
  label: "Notepad and paste bin",
  extra: { notepad_tile: { set: () => drawNotepadTileChips() } },
  save: async (c) => {
    await postJSON("/admin/settings", {
      notepad_tile: c.notepad_tile,
      paste_ttl_hours: Number(c.paste_ttl_hours),
    });
    // TODO(i18n): this save confirmation set from script needs a catalogue ID.
    return "Saved. The tile and the new paste retention apply from now on.";
  },
});
const pasteClearButton = document.getElementById("paste-clear-btn");
pasteClearButton.addEventListener("click", async (event) => {
  const button = event.currentTarget;
  // TODO(i18n): the clear confirmation and its button label set from script need catalogue IDs.
  if (
    !await AW.confirmHere(
      "Delete every paste? This cannot be undone. Links to existing pastes stop working. Notepad is not changed.",
      { anchor: button, label: "Clear all pastes" },
    )
  )
    return;
  AW.setBusy(button, true);
  try {
    const reply = await postJSON("/admin/pastebin/clear", {});
    const removed = Number(reply.removed) || 0;
    // TODO(i18n): the removed-count message set from script needs catalogue IDs and plural rules.
    say(`Removed ${removed} paste${removed === 1 ? "" : "s"}.`, true, noteEl("made-pastes-note"));
    const madePastes = document.getElementById("made-pastes");
    // TODO(i18n): this no-pastes message set from script needs the same catalogue ID as the count above.
    if (madePastes) madePastes.textContent = "No live pastes.";
    loadStore();
  } catch (err) {
    say(err.message, false, noteEl("made-pastes-note"));
  } finally {
    AW.setBusy(button, false);
  }
});

// --- password -----------------------------------------------------------------------
const pwForm = document.getElementById("password-form");
const pwNote = noteEl("password-note");
pwForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const pw = pwForm.elements.password.value;
  if (pw !== pwForm.elements.confirm.value) {
    say("The two passwords differ.", false, pwNote);
    return;
  }
  const button = event.submitter;
  const waitKey = waitKeyOf(button);
  if (button) AW.setBusy(button, true);
  try {
    waitingFor = {
      id: (await postJSON("/admin/password", { password: pw })).id,
      at: pwNote,
      button,
      waitKey,
    };
    pwForm.reset();
    say(
      "Changing the password. Your browser will ask for the new password.",
      true,
      pwNote,
    );
    loadBox();
  } catch (err) {
    clearWait({ button, waitKey });
    say(err.message, false, pwNote);
  }
});

loadBox();
loadModeration();
loadStore();
loadStoreSettings();

// --- updates ---------------------------------------------------------------------------
// The root helper does all three steps (check into a root-owned cache; fetch: verify it and
// cache its downloads; install: rerun install.sh); this only asks, and shows what it
// reports, with a bar for the step it is on. The hub restarts during an install, so a
// failed read while one is running means "keep waiting", not "broken".
const upd = {
  summary: document.getElementById("update-summary"),
  pill: document.getElementById("update-pill"),
  check: document.getElementById("update-check"),
  fetch: document.getElementById("update-fetch"),
  install: document.getElementById("update-install"),
  progress: document.getElementById("update-progress"),
  bar: document.getElementById("update-bar"),
  step: document.getElementById("update-step"),
  note: document.getElementById("update-note"),
  changes: document.getElementById("update-changes"),
  checks: document.getElementById("update-checks"),
  output: document.getElementById("update-output"),
  log: document.getElementById("update-log"),
  doctor: document.getElementById("update-doctor"),
  clear: document.getElementById("update-clear"),
  doctorNote: document.getElementById("doctor-note"),
  clearNote: document.getElementById("update-clear-note"),
  sourceRepo: document.getElementById("update-source-repo"),
  sourceBranch: document.getElementById("update-source-branch"),
  sourcePoll: document.getElementById("update-source-poll"),
  sourceChoices: document.getElementById("update-source-choices"),
  sourceList: document.getElementById("update-source-branches"),
  sourceWarn: document.getElementById("update-source-warn"),
  sourceNote: document.getElementById("update-source-note"),
  doctorWhen: document.getElementById("doctor-when"),
  findings: document.getElementById("doctor-findings"),
  udSummary: document.getElementById("updoctor-summary"),
  udEmpty: document.getElementById("updoctor-empty"),
  udFineFold: document.getElementById("updoctor-fine-fold"),
  udFineCount: document.getElementById("updoctor-fine-count"),
  udFine: document.getElementById("updoctor-fine"),
};
const MARK = { ok: "✅", note: "•", warn: "⚠️", problem: "❌" };
// evidence: what a check saw (an error line, a file), as data; note: what the check does not show.
const checkItem = (status, title, detail, fix, evidence = [], note = "", go = null) =>
  el(
    "li",
    { className: `check check-${status}` },
    el("span", { textContent: `${MARK[status]} ` }),
    el("strong", { textContent: title }),
    detail ? el("span", { textContent: ` — ${detail}` }) : null,
    fix ? el("span", { className: "setting-desc", textContent: fix }) : null,
    note ? el("span", { className: "setting-desc", textContent: note }) : null,
    evidenceList(evidence),
    go ? el("div", { className: "library-buttons" }, goLink(go)) : null,
  );
const UPD_DOING = {
  check: "Checking for updates",
  fetch: "Downloading update",
  install: "Installing the update",
  addon: "Changing an add-on",
  repair: "Running the installer again",
};
let updWaiting = null; // { id, action }
let updPoll = null;
let updCandidate = null;

// Each answer goes under the buttons that asked: a finding's and the doctor's under the doctor, the cache's in its recovery actions.
function updSay(action, text, ok, extra, fromFinding = false) {
  const node = fromFinding
    ? upd.doctorNote
    : action === "set-source" || action === "poll-source"
        ? upd.sourceNote
        : action === "clear-cache"
          ? upd.clearNote
          : action === "doctor" || action === "poll-target"
            ? upd.doctorNote
            : upd.note;
  node.replaceChildren(text || "", ...(extra ? [" ", extra] : []));
  node.classList.toggle("bad", !ok);
  node.hidden = !text;
}

function renderUpdateProgress(progress) {
  upd.progress.hidden = !progress;
  if (!progress) return;
  const steps = Math.max(progress.steps, progress.step, 1);
  const part = progress.total ? Math.min(progress.done / progress.total, 1) : 0;
  upd.bar.value = Math.min((Math.max(progress.step - 1, 0) + part) / steps, 1);
  const bytes = progress.total
    ? `: ${size(progress.done)} of ${size(progress.total)} (${Math.round(100 * part)}%)`
    : progress.done
      ? `: ${size(progress.done)}`
      : "";
  upd.step.textContent =
    `${UPD_DOING[progress.action] || "Working"}, step ${Math.max(progress.step, 1)} of ${progress.estimate ? "about " : ""}${steps}` +
    (progress.label ? ` — ${said(progress.label)}${bytes}` : "") +
    ".";
}

// The update doctor, in the other doctors' shape: the counters (which double as the filter), one row per
// finding with what to do (a command to copy, the place it is changed), and what was fine folded away.
let udShow = "all";
function renderUpdoctor(report, stale) {
  const all = report
    ? [...report.findings].sort((left, right) => RANK[left.status] - RANK[right.status])
    : [];
  const counts = {
    problem: all.filter((finding) => finding.status === "problem").length,
    warn: all.filter((finding) => finding.status === "warn").length,
  };
  upd.doctorWhen.textContent = report
    ? `Last checked ${new Date(report.at * 1000).toLocaleString()}.` +
      (stale
        ? " Out of date: a check for updates or a change of source came after it. Run the doctor again."
        : "")
    : "Not run yet. It runs when you select the button. It also runs when a check for updates fails.";
  upd.doctorWhen.classList.toggle("warn", !!stale);
  upd.udSummary.replaceChildren(
    ...(!report
      ? []
      : [
          [
            "all",
            counts.problem + counts.warn,
            "all",
            counts.problem ? "problem" : counts.warn ? "warn" : "ok",
          ],
          [
            "problem",
            counts.problem,
            "to fix",
            counts.problem ? "problem" : "ok",
          ],
          ["warn", counts.warn, "to review", counts.warn ? "warn" : "ok"],
        ].map(([key, n, word, st]) => {
          const b = el(
            "button",
            {
              type: "button",
              className: `sec-count sec-count-${st}${udShow === key ? " active" : ""}`,
              onclick: () => {
                udShow = key;
                renderUpdoctor(report);
              },
            },
            el("strong", { textContent: String(n) }),
            ` ${word}`,
          );
          b.setAttribute("aria-pressed", String(udShow === key));
          return b;
        })),
  );
  // Each row named by its check, not its place in the list, so a link to it survives a new report.
  const slug = (finding) =>
    `ud-${String(finding.id)
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-|-$/g, "")}`;
  // A finding (finding.py) brings its parts, its commands and its place to go.
  // The doctor's own buttons ask the update helper (requestUpdate), not the box doctor's repairs (hlFix).
  const item = (finding) => {
    const x = healthDo({ ...finding, actions: [] }, false);
    const own = finding.status === "ok" ? [] : (finding.actions || []).map((action) =>
      el("button", {
        type: "button",
        className: "action-btn",
        dataset: { wait: `upd:doctor:${action.choice || action.label}` },
        textContent: action.label,
        onclick: async (event) => {
          if (
            action.confirm &&
            !(await AW.confirmHere(said(action.confirm), {
              anchor: event.currentTarget,
              label: said(action.label),
            }))
          )
            return;
          requestUpdate(action.choice, null, {}, true, event.currentTarget);
        },
      }),
    );
    return findingRow({
      id: slug(finding),
      state: finding.status,
      title: finding.title,
      ...findingParts(finding),
      how: x.how,
      commands: finding.status === "ok" ? [] : x.commands || [],
      controls: [...x.controls, ...own],
    });
  };
  const open = all.filter(
    (finding) => finding.status !== "ok" && (udShow === "all" || finding.status === udShow),
  );
  upd.findings.replaceChildren(...open.map(item));
  upd.udEmpty.hidden = !report || open.length > 0;
  upd.udEmpty.textContent =
    counts.problem + counts.warn
      ? "Nothing of that kind."
      : "Nothing to fix or review. Updates have what they need.";
  const fine = all.filter((finding) => finding.status === "ok");
  upd.udFineFold.hidden = !fine.length;
  upd.udFineCount.textContent = `(${fine.length})`;
  upd.udFine.replaceChildren(...fine.map(item));
}
// On a metered network (a phone's hotspot, say): scheduled updates and downloads wait; one started
// by hand begins at once, as the note above the buttons says.
let meteredNow = null;
function renderUpdate(data) {
  drawSigning(data.signing, data.results);
  drawSecurity(data.security, data.results);
  const m = data.metered || {};
  meteredNow = m.now || null;
  const mEl = document.getElementById("update-metered");
  const w = m.waiting;
  mEl.hidden = !(meteredNow && meteredNow.metered) && !w;
  mEl.textContent = w
    ? `Scheduled updates and downloads have waited since ${new Date(w.since * 1000).toLocaleString()}. The box is on a metered network ` +
      `(${w.connection || w.iface}, ${w.how}). They continue on another network. A download that you start here begins at once and can use a lot of data. To change this, mark the network as not metered in its settings (Network → WiFi).`
    : meteredNow && meteredNow.metered
      ? `The box is on a metered network (${meteredNow.connection || meteredNow.iface}, ${meteredNow.how}). Scheduled updates and downloads wait for another network. A download that you start here begins at once and can use a lot of data.`
      : "";
  const state = AW.localise(data.state); // the checks' and the doctor's messages said once, in the reader's language
  const progress = data.progress;
  const busy = data.pending > 0 || !!updWaiting || !!progress;
  const found = !!state && !state.up_to_date; // a check found a newer version
  const fetched = found && !!(state.checks && state.checks.length);
  const ready = found && state.verified === state.available;
  if (!state) {
    upd.pill.replaceChildren(AW.updatePill(null, false));
    upd.summary.textContent = "The hub has not looked for a newer version yet.";
  } else {
    const when = new Date(state.fetched * 1000).toLocaleString();
    upd.pill.replaceChildren(AW.updatePill(state.fetched, found));
    upd.summary.replaceChildren(
      state.up_to_date
        ? `Up to date with ${state.branch} (${state.available}, ${state.available_date}). Checked ${when}.`
        : `Available: ${state.available} (${state.available_date}) on ${state.branch}` +
            (state.changes_known
              ? `, ${state.changes.length} new commit${state.changes.length === 1 ? "" : "s"}`
              : "") +
            `. Checked ${when}. ` +
            (ready
              ? "Downloaded and verified. Its downloads are cached. Ready to install."
              : fetched
                ? "It did not pass verification (below). It cannot be installed. The update doctor says whether Install anyway can skip the failed checks."
                : "Download it to verify it and download what it needs."),
    );
  }
  const checks = (fetched && state.checks) || [];
  const failedChecks = ready ? [] : checks.filter((c) => !c.ok && !c.warn);
  upd.checks.hidden = !checks.length;
  upd.checks.replaceChildren(
    ...checks.map((c) =>
      checkItem(
        c.ok ? "ok" : c.warn ? "warn" : "problem",
        c.name,
        c.detail,
        c.ok ? "" : c.fix,
        c.ok ? [] : c.evidence || [],
        c.note,
        c.ok ? null : c.go,
      ),
    ),
  );
  const doctor = AW.localise(data.doctor);
  renderUpdoctor(doctor, data.doctor_stale);
  drawSource(data);
  const doctorProblems = doctor
    ? doctor.findings.filter((finding) => finding.status === "problem").length
    : 0;
  badge(
    "updoctor",
    doctorProblems ? String(doctorProblems) : failedChecks.length ? "!" : "",
  );
  upd.changes.replaceChildren(
    ...((found && state.changes) || [])
      .slice(0, 20)
      .map((c) => el("li", { textContent: c })),
  );
  renderAuto(data.auto);
  upd.output.hidden = !data.log.length || (!busy && state && state.up_to_date);
  if (progress && progress.action === "install") upd.output.open = true;
  upd.log.textContent = data.log.join("\n");
  upd.log.scrollTop = upd.log.scrollHeight;
  renderUpdateProgress(progress);
  badge(
    "updates",
    progress ? "working" : ready ? "ready" : found && !fetched ? "new" : "",
  );

  if (updWaiting) {
    const done = (data.results || []).find((result) => result.id === updWaiting.id);
    if (done) {
      const failed =
        !done.ok ||
        (done.msg
          ? done.msg.id === "update.fetch.failed"
          : /did not pass verification/.test(resultSaid(done)));
      // A failure says itself, with the way to its diagnosis beside it.
      updSay(
        updWaiting.action,
        resultSaid(done),
        !failed,
        failed && !["doctor", "poll-target", "poll-source", "set-source"].includes(
          updWaiting.action,
        )
          ? el("a", {
              className: "action-btn go-btn",
              href: "#updoctor",
              textContent: "Show reason: Updates doctor →",
            })
          : null,
        updWaiting.finding,
      );
      if (updWaiting.job) updWaiting.job.done(!failed, resultSaid(done));
      clearWait(updWaiting);
      updWaiting = null;
      renderUpdate(data);
      return;
    }
  }
  updCandidate = found ? state.available_sha || null : null;
  upd.check.textContent = "Check for updates";
  upd.fetch.textContent = found ? "Download" : "Check for updates and download";
  upd.install.textContent = fetched ? "Install" : found ? "Download and install" : "Check for updates, download and install";
  // Check stays open with an update found or downloaded: the branch can move on after it (a newer commit is then
  // offered to download; the one downloaded is not installed in its place).
  upd.check.disabled = busy;
  upd.doctor.disabled = upd.clear.disabled = busy;
  upd.fetch.disabled = busy || fetched;
  upd.install.disabled = busy || (fetched && !ready);
  showWait(updWaiting);
  markHelperWait(document.getElementById("updoctor"), busy);
  clearTimeout(updPoll);
  if (busy) updPoll = setTimeout(loadUpdate, progress ? 1000 : 2000);
}

async function loadUpdate() {
  try {
    renderUpdate(await getJSON("/admin/update"));
  } catch (_) {
    clearTimeout(updPoll);
    // Only an install restarts the hub: during one, an unanswered status is that restart; otherwise it is said as
    // not answering, and what was asked keeps its own words.
    if (updWaiting) {
      const installing = /install/.test(updWaiting.action);
      upd.summary.textContent = installing
        ? "Installing. The hub server is restarting."
        : "The hub server is not answering. Reconnecting to check the action status.";
      updPoll = setTimeout(loadUpdate, 3000);
    }
  }
}

// fromFinding: a doctor finding's own button, which asked its question already (Install anyway names the checks it skips) and is answered beside it.
// Install anyway is only a finding's button: the doctor offers it by the same rule the helper installs by.
async function requestUpdate(action, endpoint = null, extra = {}, fromFinding = false, button = null) {
  const waitKey = waitKeyOf(button);
  if (button) AW.setBusy(button, true);
  try {
    updWaiting = {
      id: (await postJSON("/admin/update", { action, endpoint, candidate: updCandidate, ...extra })).id,
      action: endpoint === "install" ? "install" : action,
      finding: fromFinding,
      button,
      waitKey,
    };
    upd.check.disabled =
      upd.fetch.disabled =
      upd.install.disabled =
        true;
    updSay(
      action,
      {
        check: "Checking for updates…",
        fetch:
          "Downloading the update. The box verifies it and caches its downloads…",
        install: "Installing the update…",
        "force-install": "Installing the downloaded version anyway…",
        "approve-install": "Approving the security changes and installing the update…",
        doctor: "Running the update doctor. It can take up to two minutes…",
        "poll-target": "Asking the repository for its branches…",
        "poll-source": "Asking the repository for its branches…",
        "set-source": "Changing where updates come from…",
        "clear-cache": "Clearing the update cache…",
        reach: endpoint === "install" ? "Preparing and installing the update…" : "Checking and downloading the update…",
      }[action],
      true,
      null,
      fromFinding,
    );
    loadUpdate();
  } catch (err) {
    clearWait({ button, waitKey });
    updSay(action, err.message, false, null, fromFinding);
  }
}

upd.check.addEventListener("click", (event) =>
  requestUpdate("check", null, {}, false, event.currentTarget),
);
upd.fetch.addEventListener("click", (event) => {
  requestUpdate("reach", "download", {}, false, event.currentTarget);
});
upd.doctor.addEventListener("click", (event) =>
  requestUpdate("doctor", null, {}, false, event.currentTarget),
);
upd.clear.addEventListener("click", (event) => {
  requestUpdate("clear-cache", null, {}, false, event.currentTarget);
});
upd.install.addEventListener("click", (event) => {
  requestUpdate("reach", "install", {}, false, event.currentTarget);
});
// Where updates come from (a fork, say): a section, filled with the recorded source. The repository is asked for its
// branches (the default first, offered as choices) and how the branch this box follows stands against the installed
// version; a change is saved after one question that names it. The root helper checks the address and the branch
// again, and refuses it when policy is console-only.
let updLast = null;
// Whose a repository is, as root/signing.py's owner_of says it: host and first path part, or the folder of a path.
function repoOwner(repo) {
  const text = String(repo || "").trim();
  const m =
    text.match(/^[a-z][a-z0-9+.-]*:\/\/(?:[^@/]*@)?([^/:]+)(?::\d+)?\/+([^/]+)/i) ||
    text.match(/^[^@/\s]+@([^:/]+):\/*([^/]+)/);
  if (m) return `${m[1]}/${m[2]}`.toLowerCase();
  return text ? text.replace(/\/[^/]*\/?$/, "").toLowerCase() || "/" : "";
}
// At "merged on GitHub", a source of another owner's: the box would trust that owner's commits instead.
function otherOwner(repo) {
  const sig = (updLast && updLast.signing) || {};
  const owner = repoOwner(repo);
  return sig.level === "github" && sig.owner && owner !== sig.owner
    ? { owner, trusted: sig.owner }
    : null;
}
const srcSec = AW.section({
  id: "update-source",
  label: "Update source",
  saved: null,
  why: (c, v) =>
    !v.repo.trim() || !v.branch.trim()
      ? "Give a repository and a branch."
      : null,
  warn: (c, v) => {
    const moved = otherOwner(v.repo);
    return moved
      ? `This repository is ${moved.owner}'s. Saving makes the box trust ${moved.owner}'s commits instead of ${moved.trusted}'s, and run them as root. Make sure you trust ${moved.owner}.`
      : 'The box runs the code from this branch as root. "Merged on GitHub" accepts commits GitHub signed in the trusted owner\'s repository only. To trust one person\'s key, select "Signed releases only" and add it.';
  },
  save: async (c, v) => {
    const j = AW.job();
    updWaiting = {
      id: (
        await postJSON("/admin/update", {
          action: "set-source",
          repo: v.repo.trim(),
          branch: v.branch.trim(),
          confirmed: true,
          trust_owner: !!otherOwner(v.repo),
        })
      ).id,
      action: "set-source",
      job: j,
    };
    loadUpdate();
    return j;
  },
  onChange: () => updLast && drawSource(updLast),
});
document
  .getElementById("update-source-foot")
  .append(srcSec.foot, srcSec.reason);
for (const [input, key] of [
  [upd.sourceRepo, "repo"],
  [upd.sourceBranch, "branch"],
])
  // Drawn again as typed (the fields themselves are kept): the branches offered follow the repository.
  input.addEventListener("input", () => srcSec.set(key, input.value));
const STANDING_SAYS = {
  gone: (b) => `The repository no longer has the branch ${b.branch}. The box finds no updates.`,
  behind: (b) =>
    `The branch ${b.branch} is behind the installed version ${b.installed}. The box finds no updates on it, and installing from it would go back.`,
  elsewhere: (b) =>
    `The branch ${b.branch} does not contain the installed version ${b.installed}; ${b.default} does. Every update from ${b.branch} would fail the check that it continues from the installed version.`,
  merged: (b) => `The branch ${b.branch} is already merged into ${b.default}.`,
};
function drawSource(data) {
  updLast = data;
  const src = data.source;
  if (
    src &&
    src.repo &&
    !srcSec.saving() &&
    (!srcSec.loaded() ||
      srcSec.savedValue("repo") !== src.repo ||
      srcSec.savedValue("branch") !== src.branch)
  )
    return srcSec.update({ repo: src.repo, branch: src.branch });
  if (!srcSec.loaded()) return;
  const v = srcSec.values();
  if (upd.sourceRepo.value !== v.repo) upd.sourceRepo.value = v.repo;
  if (upd.sourceBranch.value !== v.branch) upd.sourceBranch.value = v.branch;
  upd.sourceRepo.disabled = upd.sourceBranch.disabled = srcSec.disabled();
  // What the repository said, when it is the one in the form: its branches to pick from, the default first.
  const b = data.branches;
  const known = b && b.repo === v.repo.trim() ? b : null;
  const names = known ? known.branches || [] : [];
  upd.sourceList.replaceChildren(
    ...names.map((n) => el("option", { value: n })),
  );
  upd.sourceChoices.replaceChildren(
    ...(names.length
      ? [
          el(
            "div",
            { className: "chip-group", role: "group" },
            el("span", {
              className: "setting-desc",
              textContent: "Branches: ",
            }),
            ...names.slice(0, 8).map((n) => {
              const chip = el("button", {
                type: "button",
                className: "chip" + (n === v.branch ? " selected" : ""),
                textContent: n === known.default ? `${n} (default)` : n,
                disabled: srcSec.disabled(),
                onclick: () => srcSec.set("branch", n),
              });
              chip.setAttribute("aria-pressed", String(n === v.branch));
              return chip;
            }),
          ),
        ]
      : []),
  );
  // The branch this box follows, as the repository last said it stands: left behind, or fine.
  const says =
    known &&
    known.branch === srcSec.savedValue("branch") &&
    STANDING_SAYS[known.standing];
  upd.sourceWarn.hidden = !says;
  upd.sourceWarn.textContent = says
    ? `${says(known)} Select ${known.default || "main"} and save.`
    : "";
}
upd.sourcePoll.addEventListener("click", (event) =>
  requestUpdate(
    "poll-source",
    null,
    {
      repo:
        upd.sourceRepo.value.trim() === (updLast && updLast.source && updLast.source.repo)
          ? ""
          : upd.sourceRepo.value.trim(),
    },
    false,
    event.currentTarget,
  ),
);

// Automatic updates (the librarian's selfupdate.py): its policy, saved through /admin/library,
// and what its last step did. The form is filled from the hub only while nobody is editing it.
const auto = {
  form: document.getElementById("auto-form"),
  state: document.getElementById("auto-state"),
  note: noteEl("auto-note"),
  window: document.getElementById("auto-window"),
  says: document.getElementById("update-auto-says"),
};
for (const name of ["hub_window_start", "hub_window_end"]) {
  auto.form.elements[name].replaceChildren(
    ...Array.from({ length: 24 }, (_, h) =>
      el("option", {
        value: String(h),
        textContent: `${String(h).padStart(2, "0")}:00`,
      }),
    ),
  );
}
const AUTO_STEP = {
  check: "checked for an update",
  fetch: "downloaded and verified an update",
  install: "installed an update",
};
function renderAuto(settings) {
  if (!settings) return;
  // The section keeps an edit not saved yet through polling; the fold's title says what is saved.
  autoSec.fill({
    hub_check_every_hours: settings.hub_check_every_hours,
    hub_auto: settings.hub_auto,
    hub_window_start: settings.hub_window_start,
    hub_window_end: settings.hub_window_end,
  });
  const hh = (h) => `${String(h).padStart(2, "0")}:00`;
  auto.says.textContent =
    AW.patternSays(settings.hub_check_every_hours, settings.hub_auto).replace(/\.$/, "") +
    (Number(settings.hub_check_every_hours) && Number(settings.hub_auto) === 2
      ? `, between ${hh(settings.hub_window_start)} and ${hh(settings.hub_window_end)}.`
      : ".") +
    (autoSec.dirty() ? " (Changed below, not saved.)" : "");
  auto.window.hidden = auto.form.elements.hub_auto.value !== "2";
  const st = settings.state || {};
  const parts = [];
  if (st.waiting)
    parts.push(
      `Working. The root helper was asked to ${st.waiting.step} at ${new Date(st.waiting.at * 1000).toLocaleTimeString()}.`,
    );
  if (st.last)
    parts.push(
      `Last automatic step, ${new Date(st.last.at * 1000).toLocaleString()}: ${AUTO_STEP[st.last.step] || st.last.step}. ${st.last.message}`,
    );
  if (st.note && !st.waiting) parts.push(st.note + ".");
  auto.state.textContent =
    parts.join(" ") ||
    (Number(settings.hub_check_every_hours)
      ? "No automatic step yet. The librarian runs the first step at the next hourly cycle."
      : "Automatic checks are disabled.");
}
auto.form.elements.hub_auto.addEventListener("change", () => {
  auto.window.hidden = auto.form.elements.hub_auto.value !== "2";
});
const autoSec = AW.form(auto.form, {
  label: "Automatic updates",
  save: async (c, v) => {
    if (v.hub_auto === "2" && v.hub_window_start === v.hub_window_end)
      throw new Error("The start time and the end time must differ.");
    const body = { action: "policy" };
    for (const [k, x] of Object.entries(c)) body[k] = Number(x);
    await libPost(body);
    loadUpdate();
    return "Saved. The librarian applies it at the next hourly cycle.";
  },
});
// What an update may widen (root/secchanges.py, root/secmanifest.py): six kinds, each at flag,
// authorise or console, and one switch that raises approvals to the console. Root keeps them; the
// page shows what root published.
const secEl = {
  form: document.getElementById("security-changes-form"),
  note: noteEl("security-changes-note"),
  says: document.getElementById("security-changes-says"),
};
let secUpdateWaiting = null;
function drawSecurity(sec, results) {
  if (!secEl.form || !sec) return;
  if (secUpdateWaiting) {
    const done = (results || []).find((result) => result.id === secUpdateWaiting.id);
    if (done) {
      say(resultSaid(done), done.ok, secEl.note);
      secUpdateWaiting = null;
    }
  }
  secSec.fill({ ...sec.toggles, console_only: sec.console_only === true });
  if (secEl.says)
    secEl.says.textContent = sec.console_only
      ? "approved at the console"
      : "held at your levels";
}
const secSec = AW.form(secEl.form, {
  label: "Security changes",
  save: async (c, v) => {
    const toggles = {};
    for (const name of ["root_actions", "secrets", "sandboxes", "served", "outbound", "root_code"])
      toggles[name] = v[name];
    const job = await postJSON("/admin/update", {
      action: "security-changes",
      toggles,
      console_only: v.console_only === true,
    });
    secUpdateWaiting = { id: job.id };
    setTimeout(loadUpdate, 1200);
    return job;
  },
});
loadUpdate();

// --- security --------------------------------------------------------------------------
// The hub's own lines (password, plain HTTP, one origin) and the root helper's scan of the
// box (listeners, SSH, security updates). Each offer is a button on its line; its answer goes
// under it. A scan older than 15 minutes is refreshed when the page opens.
const sec = {
  when: document.getElementById("security-when"),
  scan: document.getElementById("security-scan"),
  note: document.getElementById("security-note"),
  counts: document.getElementById("security-counts"),
  listeners: document.querySelector("#security-listeners tbody"),
  output: document.getElementById("security-output"),
  log: document.getElementById("security-log"),
  auditWhen: document.getElementById("audit-when"),
  auditRun: document.getElementById("audit-run"),
  auditSteps: document.getElementById("audit-steps"),
  auditScope: document.getElementById("audit-scope"),
  auditNot: document.getElementById("audit-not-covered"),
  auditNote: document.getElementById("audit-note"),
  auditDeep: document.getElementById("audit-deep"),
  auditDeepWhen: document.getElementById("audit-deep-when"),
};
const RANK = { problem: 0, warn: 1, note: 2, ok: 3 };
let secWaiting = null; // { id, fid }: a request, and the line its answer goes under
let secNote = null; // { fid, text, ok }
let secPoll = null;
let secAsked = false;
let secData = null; // the last /admin/security, for redraws (accepting, filtering)

// Which page a line of the box's scan belongs on (decided in the page: the root helper and its
// allow-list are untouched). A cure has one right answer: the kernel's protections, root's own
// login and password, its first-login script, SSH's root login, LLMNR. Debian's security updates
// are system updates. The rest are the owner's real choices.
const CURE_ID = /^(kernel-|root-password|root-firstrun|ssh-root|llmnr)/;
const CURE_CHOICE = /^(kernel-|root-lock|firstrun-|ssh-root-|llmnr-)/;
function secKind(finding) {
  if (finding.id === "security-updates" || finding.id === "unattended") return "update";
  if (
    CURE_ID.test(finding.id) ||
    (finding.actions || []).some((action) => CURE_CHOICE.test(action.choice))
  )
    return "cure";
  // A port is in the Network listeners table, with its buttons there (Stop and disable, Open to the hotspot):
  // never a card of its own. Cockpit has a setting (cockpit_findings).
  if (finding.id.startsWith("port-")) return "port";
  // Guest internet access's warnings (a protection off, its rules not loaded) are the Security doctor's; its
  // setting (guest-net) is here.
  if (finding.id.startsWith("guest-net-")) return "doctor";
  return "choice";
}
// A line of the box's scan: its buttons, each acting through the root helper (only what its last scan offered).
function scanButtons(finding, busy) {
  if ((finding.actions || []).some((action) => action.group))
    return [
      ...secChipRows(finding, busy),
      ...scanButtons(
        { ...finding, actions: finding.actions.filter((action) => !action.group) },
        busy,
      ),
    ];
  return (finding.actions || []).map((action) => {
    const b = el("button", {
      type: "button",
      className: "action-btn" + (secChosen(finding.id, action) ? " pending" : ""),
      dataset: { wait: `secscan:${finding.id}:${action.choice || action.label}`, helperWait: busy ? "1" : "0" },
      textContent: action.label,
      disabled: busy,
      title: secChosen(finding.id, action)
        ? "Selected. Select Save below to apply this change. Select the button again to cancel the selection."
        : "",
      onclick: (event) => secChoose(finding, action, event.currentTarget),
    });
    b.setAttribute("aria-pressed", String(secChosen(finding.id, action)));
    return b;
  });
}
// The Security page's, the Security doctor's and Updates' choices are settings: each finding's is a section of one
// value (the choices picked, '' for none), saved from the footer under it, its question asked once at Save. A finding
// with several rows of chips (Guest internet access) holds one choice for each row it changes, space-separated. A cure
// (one right answer) and its Undo are actions: they act at once, after their question.
// Settings drawn together in one card (Sign-in and root's) share its section: one Save for every row in it.
const secSecs = new Map(); // finding id, or card-<card>, -> its section
const SEC_CARDS = [
  ["ssh", "SSH", (fid) => fid.startsWith("ssh")],
  ["root", "Root and sudo", (fid) => /^(sudo-|root-|group-)/.test(fid)],
];
const secCardOf = (fid) => SEC_CARDS.find(([, , mine]) => mine(fid));
// A port's choices are its program row's in Network listeners: one Save for the row, whichever port they are for.
const secRowOf = new Map(); // a port finding's id -> its row's section key
const secRowName = new Map(); // a row's section key -> the program's name
const secHome = (fid) => secRowOf.get(fid) || (secCardOf(fid) ? `card-${secCardOf(fid)[0]}` : fid);
// The offer a choice is, in whichever finding has it (a card's choices come from several).
const secOffer = (choice) => {
  for (const finding of (secData && secData.scan && secData.scan.findings) || []) {
    const offer = (finding.actions || []).find((action) => action.choice === choice);
    if (offer) return offer;
  }
  return null;
};
const secPicked = (value) => (value || "").split(" ").filter(Boolean);
function secSection(finding) {
  const key = secHome(finding.id);
  if (secSecs.has(key)) return secSecs.get(key);
  const sec = AW.section({
    id: `sec-${key}`,
    label: secRowName.get(key) || (secCardOf(finding.id) ? secCardOf(finding.id)[1] : finding.title),
    saved: { choice: "" },
    warn: (c) =>
      secPicked(c.choice)
        .map((choice) => secOffer(choice))
        .filter((offer) => offer && offer.confirm)
        .map((offer) => offer.confirm)
        .join(" ") || null,
    save: async (c) => {
      const j = AW.job();
      secRequest(
        secPicked(c.choice).map((choice) => ({ action: "fix", choice })),
        key,
        j.done,
      );
      await j;
      // Done: nothing waits any more (the scan says what is in effect now).
      setTimeout(() => sec.update({ choice: "" }));
    },
    busy: () => !!(secWaiting && secWaiting.fid === key),
    onChange: () => secData && renderSecurity(secData),
  });
  secSecs.set(key, sec);
  return sec;
}
const secChosen = (fid, action) => {
  const sec = secSecs.get(secHome(fid));
  return !!sec && sec.dirty() && secPicked(sec.get("choice")).includes(action.choice);
};
function secChoose(finding, action, button) {
  // A cure acts at once (the one in effect already: nothing to do).
  if (secKind(finding) === "cure") return action.on ? undefined : secFix(finding.id, action, button);
  // A row's chip replaces that row's choice, and leaves the other rows' alone. Chosen again, or the value the
  // row has now: nothing to save for that row.
  const sec = secSection(finding);
  const row = (finding.actions || [])
    .filter((other) => action.group && other.group === action.group)
    .map((other) => other.choice);
  const kept = secPicked(sec.dirty() ? sec.get("choice") : "").filter(
    (choice) => choice !== action.choice && !row.includes(choice),
  );
  sec.set(
    "choice",
    [...kept, ...(secChosen(finding.id, action) || action.on ? [] : [action.choice])].join(" "),
  );
}
// The footer under a finding whose choice is held for Save.
const secFoot = (finding) =>
  secKind(finding) === "cure" || !(finding.actions || []).length
    ? []
    : [secSection(finding).foot, secSection(finding).reason];

// --- one finding, the same shape on every page -------------------------------------------------------
// A status word, not an emoji; the title; what it means; and one thing to do: buttons that do it here, a
// link to where it is chosen, a command to type, or plainly nothing (the hub's own work, a fact).
// A word or two, the counters' own ("to fix", "to review"): a state, never a sentence.
const STATE_WORD = {
  problem: "To fix",
  warn: "To review",
  note: "Note",
  ok: "Passed",
  suggest: "Suggestion",
  info: "Info",
  "not-here": "Not here",
  accepted: "Accepted",
  fixed: "Repaired",
};
function copyBox(cmd) {
  const b = el("button", {
    type: "button",
    className: "action-btn small",
    textContent: "Copy",
  });
  b.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(cmd);
      b.textContent = "Copied";
    } catch (_) {
      b.textContent = "Select it and copy";
    }
    setTimeout(() => {
      b.textContent = "Copy";
    }, 2000);
  });
  return el(
    "span",
    { className: "fdo-cmd" },
    el("code", { textContent: cmd }),
    b,
  );
}
// A finding's parts (irate_box/finding.py: summary, why, notes, evidence, fix, commands).
const findingParts = (finding) => ({
  detail: finding.summary || "",
  why: finding.why || "",
  notes: finding.notes || [],
  evidence: finding.evidence || [],
  commands: finding.commands || [],
});
// What the check saw (names, paths, packages): data, shown as it is.
const evidenceList = (items) =>
  items.length
    ? el(
        "ul",
        { className: "fevidence" },
        ...items.map((item) => el("li", {}, el("code", { textContent: item }))),
      )
    : null;
// A fold drawn again at every poll (a finding's checks and source results, an audit step's lines): one that was
// opened stays open, by its key, until it is closed.
const openFolds = new Set();
function keptFold(key, props, ...kids) {
  const fold = el("details", { ...props, open: openFolds.has(key) }, ...kids);
  fold.addEventListener("toggle", () => (fold.open ? openFolds.add(key) : openFolds.delete(key)));
  return fold;
}
// r: {id, state, title, detail, why, notes[], evidence[], how, commands[], controls[], meta, said[], checks[], accept: {key, title, on} | null, note}
function findingRow(finding) {
  const state = finding.state || "warn";
  // Accept (or take back): the Security doctor's by default; another doctor gives its own words and request. It sits
  // with the card's other actions, before the folds of detail, not after them: the same size as they are, at the
  // right of their row, so it is in the same place on every card.
  const accept = finding.accept
    ? el("button", {
        type: "button",
        className: "action-btn faccept",
        textContent: finding.accept.on ? "Reopen" : finding.accept.label || "Accept risk",
        title: finding.accept.on
          ? "Return this finding to the unresolved list."
          : finding.accept.hint ||
            "Accepting changes the unresolved count. It does not change the security of the box. The finding moves to Accepted.",
        onclick: () =>
          (finding.accept.act || secAccept)(finding.accept.key, finding.accept.title, !finding.accept.on),
      })
    : null;
  const controls = [...(finding.controls || []), accept].filter(Boolean);
  return el(
    "article",
    { className: `finding finding-${state}`, id: finding.id || "" },
    el(
      "div",
      { className: "fhead" },
      // What it is about first, then how it stands (at the right), then when and where from on its own line.
      el("h4", { className: "ftitle", textContent: finding.title }),
      finding.badge || null,
      el("span", {
        className: `fstate fstate-${state}`,
        textContent: STATE_WORD[state] || state,
      }),
      finding.meta ? el("span", { className: "fmeta", textContent: finding.meta }) : null,
    ),
    finding.detail ? el("p", { className: "fdetail", textContent: finding.detail }) : null,
    finding.why ? el("p", { className: "fdetail fwhy", textContent: finding.why }) : null,
    ...(finding.notes || []).map((n) =>
      el("p", { className: "fdetail fnote", textContent: n }),
    ),
    evidenceList(finding.evidence || []),
    finding.how || controls.length || (finding.commands || []).length
      ? el(
          "div",
          { className: "fdo" },
          finding.how
            ? el(
                "p",
                { className: "fhow" },
                el("span", {
                  className: "fdo-label",
                  textContent:
                    state === "ok" || state === "fixed"
                      ? "Undo action: "
                      : "Recommended action: ",
                }),
                finding.how,
              )
            : null,
          (finding.commands || []).length
            ? el("div", { className: "fdo-cmds" }, ...finding.commands.map(copyBox))
            : null,
          controls.length
            ? el("div", { className: "fdo-controls" }, ...controls)
            : null,
        )
      : null,
    finding.note || null,
    // The deep audit's checks one by one (deepaudit.cis_findings): what each wants, what it found, its own fix.
    (finding.checks || []).length
      ? keptFold(
          `${finding.id || finding.title}|checks`,
          { className: "fsaid fchecks" },
          el("summary", {
            textContent: `Each check, with its fix (${finding.checks.length})`,
          }),
          el(
            "ul",
            {},
            ...finding.checks.map((c) =>
              el(
                "li",
                {},
                el("strong", {
                  textContent: (c.check || "")
                    .replace(/^[\d.]+_/, "")
                    .replace(/_/g, " "),
                }),
                c.what ? ` — ${c.what}` : "",
                (c.msgs || []).length
                  ? el("span", {
                      className: "setting-desc",
                      textContent: ` Found: ${c.msgs.join(", ")}.`,
                    })
                  : null,
                c.say
                  ? el("span", {
                      className: "setting-desc",
                      textContent: ` ${c.say}`,
                    })
                  : null,
                c.cmd ? el("div", {}, copyBox(c.cmd)) : null,
              ),
            ),
          ),
        )
      : null,
    (finding.said || []).length
      ? keptFold(
          `${finding.id || finding.title}|said`,
          { className: "fsaid" },
          el("summary", { textContent: `Source results (${finding.said.length})` }),
          el(
            "ul",
            {},
            ...finding.said.map((l) =>
              el(
                "li",
                {},
                el("span", {
                  className: `fstate fstate-${l.status}`,
                  textContent: STATE_WORD[l.status],
                }),
                el("strong", {
                  textContent: ` ${SOURCE_WORDS[l.source] || l.source}: ${l.title}`,
                }),
                l.summary ? ` — ${l.summary}` : "",
                l.fix
                  ? el("span", {
                      className: "setting-desc",
                      textContent: ` Recommended action: ${l.fix}`,
                    })
                  : null,
              ),
            ),
          ),
        )
      : null,
  );
}
const noteUnder = (fid) =>
  secNote && secNote.fid === fid
    ? el("p", {
        className: `setting-desc action-note${secNote.ok ? "" : " bad"}`,
        role: "status",
        textContent: secNote.text,
      })
    : null;
async function secAccept(key, title, yes) {
  try {
    const reply = await postJSON("/admin/security", {
      action: yes ? "accept" : "unaccept",
      key,
      title,
    });
    if (secData) {
      secData.accepted = reply.accepted;
      renderSecurity(secData);
    }
  } catch (err) {
    say(err.message, false, sec.auditNote);
  }
}
let secRepair = null; // { id, label, button }: a repair asked from the Security doctor, answered there
async function healthRepair(choice, label, ask, button) {
  const waitKey = waitKeyOf(button);
  if (button) AW.setBusy(button, true);
  try {
    secRepair = {
      id: (await postJSON("/admin/health", { action: "fix", choice })).id,
      label,
      button,
      waitKey,
    };
    say(`${label}: waiting for the root helper.`, true, sec.auditNote);
    loadHealth();
  } catch (err) {
    clearWait({ button, waitKey });
    say(err.message, false, sec.auditNote);
  }
}
// Told by each health report: the repair's place in the queue, then its answer, where it was asked.
function secRepairFollow(data) {
  if (!secRepair) return;
  const done = (data.results || []).find((result) => result.id === secRepair.id);
  const q = data.queue || {};
  if (done) {
    say(`${secRepair.label}: ${resultSaid(done)}`, done.ok, sec.auditNote);
    clearWait(secRepair);
    secRepair = null;
    return;
  }
  // Still a request file: queued (oldest first); gone but not answered: the helper has it.
  const ahead = (q.waiting || []).findIndex((x) => x.id === secRepair.id);
  say(
    `${secRepair.label}: ${ahead < 0 ? "running" : ahead ? `queued, ${ahead} ahead of it` : "next in the queue"}. The full queue is on the Box doctor.`,
    true,
    sec.auditNote,
  );
}

// A choice on the Security page, as a setting rather than a finding: its name, what it means, its options as
// chips with how it is now selected (actions with a group), and any other buttons. The status words and
// "what to do" are the doctors' (Security doctor), not this page's.
function secChipRows(finding, busy) {
  const groups = new Map();
  (finding.actions || [])
    .filter((action) => action.group)
    .forEach((action) => groups.set(action.group, [...(groups.get(action.group) || []), action]));
  return [...groups].map(([label, choices]) =>
    el(
      "div",
      { className: "aw-field" },
      el("span", { className: "aw-label", textContent: label }),
      el(
        "div",
        { className: "chip-group", role: "group", "aria-label": label },
        ...choices.map((choice) => {
          const sec = secSecs.get(secHome(finding.id));
          // Pending only in the group it was chosen in: the finding's other groups show how they are.
          const picked = sec && sec.dirty() ? secPicked(sec.get("choice")) : [];
          const pend = choices.some((c) => picked.includes(c.choice))
            ? { a: { choice: picked.find((p) => choices.some((c) => c.choice === p)) } }
            : null;
          const sel = pend ? pend.a.choice === choice.choice : !!choice.on;
          const b = el("button", {
            type: "button",
            className:
              "chip" +
              (sel ? " selected" : "") +
              (pend && sel ? " pending" : ""),
            textContent: choice.label,
            disabled: busy,
            title: busy ? "The root helper is busy. This choice waits until it finishes." : "",
            onclick: (event) => secChoose(finding, choice, event.currentTarget),
          });
          b.setAttribute("aria-pressed", String(sel));
          return b;
        }),
      ),
    ),
  );
}
// The Security page's tabs: where each of the box's choices lives.
const SEC_SUBJECTS = [
  ["guest-access", "Guest access"],
  ["sign-in", "Sign-in"],
  ["process-safety", "Process safety"],
  ["secrets", "Secrets"],
  ["connections", "Connections"],
];
function secSubject(finding) {
  const id = finding.id;
  if (/^(guest-net|firewall)/.test(id)) return "guest-access";
  if (/^(ssh|sudo|root-|group-|armbian-setup)/.test(id)) return "sign-in";
  if (/^(port-|listen-|cockpit|llmnr|share)/.test(id)) return "connections";
  if (/^(secret|cmdline)/.test(id)) return "secrets";
  if (/^(proc-|kernel-|unit-|logs-|apt-)/.test(id)) return "process-safety";
  return "process-safety";
}
// One of the box's settings, not a finding: what it is now, its values with the one in effect marked, and
// Save and Discard. It stays in its place whatever it is set to. What the doctor makes of it is the
// Security doctor's, which links here; this says only that there is one.
function secChoiceCard(finding, busy, note) {
  const rows = secChipRows(finding, busy);
  const rest = { ...finding, actions: (finding.actions || []).filter((action) => !action.group) };
  const buttons = rest.actions.length
    ? el("div", { className: "library-buttons" }, ...scanButtons(rest, busy))
    : null;
  const parts = findingParts(finding);
  return el(
    "div",
    { className: "setting sec-choice", id: `sec-${finding.id}` },
    // A setting: what it is and how it stands. What the doctor makes of it (why it matters) is the Security
    // doctor's, beside its finding.
    el("span", { className: "setting-name", textContent: finding.title }),
    el("span", { className: "setting-desc", textContent: parts.detail }),
    ...rows,
    buttons,
    // With nothing to choose here (no key for SSH yet, say), what would make a choice possible.
    !rows.length && !buttons && finding.status !== "ok" && finding.fix
      ? el("span", { className: "setting-desc", textContent: finding.fix })
      : null,
    ...parts.notes.map((n) =>
      el("span", { className: "setting-desc", textContent: n }),
    ),
    evidenceList(parts.evidence),
    // Where a part of it is set elsewhere (guest access's level, above on Guest access): a link there.
    finding.go ? el("div", { className: "library-buttons" }, goLink(finding.go)) : null,
    // What to type where the page cannot put it in effect itself (the firewall's rules not loaded, say).
    finding.status !== "ok" && parts.commands.length
      ? el("div", { className: "fdo-cmds" }, ...parts.commands.map(copyBox))
      : null,
    ...secFoot(finding),
    note,
  );
}
// Sign-in and root as two cards (SEC_CARDS: SSH, Root and sudo): each setting its rows of chips, a label and its
// values; one with nothing to choose here, its state on a row of its own. Each setting's place keeps its id
// (#sec-ssh-password), for the tour and the doctor's links; one Save for the card.
function secCards(findings, busy) {
  return SEC_CARDS.map(([key, title, mine]) => {
    const own = findings.filter((finding) => mine(finding.id));
    if (!own.length) return null;
    const changeable = own.find((finding) => (finding.actions || []).length);
    return el(
      "div",
      { className: "setting sec-choice", id: `security-card-${key}` },
      el("span", { className: "setting-name", textContent: title }),
      ...own.map((finding) => {
        const rows = secChipRows(finding, busy);
        const rest = { ...finding, actions: (finding.actions || []).filter((action) => !action.group) };
        const parts = findingParts(finding);
        return el(
          "div",
          { className: "sec-card-part", id: `sec-${finding.id}` },
          ...(rows.length
            ? rows
            : [
                el(
                  "div",
                  { className: "aw-field" },
                  el("span", { className: "aw-label", textContent: finding.title }),
                  el("span", { textContent: parts.detail }),
                ),
              ]),
          rest.actions.length ? el("div", { className: "library-buttons" }, ...scanButtons(rest, busy)) : null,
          ...parts.notes.map((n) => el("span", { className: "setting-desc", textContent: n })),
        );
      }),
      ...(changeable ? secFoot(changeable) : []),
      noteUnder(`card-${key}`),
    );
  }).filter(Boolean);
}
// The Network listeners table's filter (AW.filterBar): a chip for each exposure in it, and words to look for; the
// chips and words kept when the table is drawn again (every poll).
const listenerFilter = { active: new Set(), needle: "" };
function drawListenerFilter(rows) {
  const box = document.getElementById("security-listeners-filter");
  const bar = AW.filterBar(
    sec.listeners,
    "tr",
    rows.map((row) => ({ badges: [row.dataset.tags] })),
  );
  const search = bar.querySelector('input[type="search"]');
  search.value = listenerFilter.needle;
  search.addEventListener("input", () => {
    listenerFilter.needle = search.value;
  });
  bar.querySelectorAll(".filter-chip").forEach((chip) => {
    if (listenerFilter.active.has(chip.textContent)) chip.click();
    chip.addEventListener("click", () => {
      if (chip.classList.contains("active")) listenerFilter.active.add(chip.textContent);
      else listenerFilter.active.delete(chip.textContent);
    });
  });
  bar.apply();
  box.replaceChildren(...(rows.length ? [bar] : []));
}
// A choice waiting for Save that the newest scan no longer offers (in effect now, or its finding gone): dropped,
// never sent.
function secPrune(scan) {
  if (!scan) return;
  for (const sec of secSecs.values()) {
    if (!sec.dirty() || sec.saving()) continue;
    const picked = secPicked(sec.get("choice"));
    if (!picked.length || picked.some((choice) => {
      const offer = secOffer(choice);
      return !offer || offer.on;
    }))
      sec.discard();
  }
}
// A program's ports, by protocol, runs of ports as a range: "TCP 443, 8080, 8090–8098".
function portRanges(ls) {
  const by = {};
  for (const l of ls) (by[l.proto] = by[l.proto] || new Set()).add(l.port);
  return Object.keys(by)
    .sort()
    .map((proto) => {
      const ps = [...by[proto]].sort((left, right) => left - right);
      const runs = [];
      for (const port of ps) {
        const run = runs[runs.length - 1];
        if (run && port === run[1] + 1) run[1] = port;
        else runs.push([port, port]);
      }
      return `${proto.toUpperCase()} ${runs.map(([run, b]) => (run === b ? `${run}` : b === run + 1 ? `${run}, ${b}` : `${run}–${b}`)).join(", ")}`;
    })
    .join("; ");
}
function renderSecurity(data) {
  secData = data;
  const scan = data.scan;
  // The setup tour's Cockpit step shows only where the box has it: the page's Cockpit setting.
  if (scan && window.TOUR)
    TOUR.has(
      "cockpit",
      (scan.findings || []).some((finding) => finding.id === "cockpit"),
    );
  const busy = data.pending > 0 || !!secWaiting;
  secPrune(scan);
  if (secWaiting) {
    const done = (data.results || []).find((result) => result.id === secWaiting.id);
    if (done) {
      const all = (secWaiting.ids || [secWaiting.id])
        .map((id) => (data.results || []).find((result) => result.id === id))
        .filter(Boolean);
      secNote = {
        fid: secWaiting.fid,
        text: [
          all.map(resultSaid).join(" "),
          secWaiting.keepNote ? secWaiting.keepNote.text : "",
        ]
          .filter(Boolean)
          .join(" "),
        ok: all.every((result) => result.ok) && !secWaiting.keepNote,
      };
      if (secWaiting.onDone)
        secWaiting.onDone(
          all.every((result) => result.ok),
          all
            .filter((result) => !result.ok)
            .map(resultSaid)
            .join(" "),
        );
      clearWait(secWaiting);
      secWaiting = null;
      return renderSecurity(data);
    }
  }
  const lines = scan ? scan.findings : [];
  // A card's answer is said under its card: its key is one of the page's places too.
  const shown = new Set([...lines.map((finding) => finding.id), ...lines.map((finding) => secHome(finding.id))]);
  const by = (k) =>
    lines
      .filter((finding) => secKind(finding) === k)
      .sort((left, right) => RANK[left.status] - RANK[right.status]);
  // The real choices, by subject and in the scan's own order: each stays in its place whether it waits for a
  // choice or is set, so a setting can always be found and changed back.
  const choices = lines.filter((finding) => secKind(finding) === "choice");
  const waiting = choices.filter((finding) => finding.status !== "ok");
  const card = (finding) => secChoiceCard(finding, busy, noteUnder(finding.id));
  for (const [key] of SEC_SUBJECTS) {
    const box = document.getElementById(`security-findings-${key}`);
    if (!box) continue;
    const mine = choices.filter((finding) => secSubject(finding) === key);
    box.replaceChildren(
      ...(!scan
        ? [
            el("p", {
              className: "setting-desc",
              textContent: "Not scanned yet.",
            }),
          ]
        : mine.length
          ? [
              el(
                "div",
                { className: "sec-subject", id: `security-${key}` },
                el(
                  "div",
                  { className: "sec-settings" },
                  ...(key === "sign-in" ? secCards(mine, busy) : mine.map(card)),
                ),
              ),
            ]
          : []),
    );
  }
  drawDebianState(lines, scan);
  drawDebianPattern(lines, busy);
  drawUpdateKinds((data.kinds && data.kinds.findings) || [], busy);
  // An answer whose line went away with the fix (Cockpit closed, say) shows under Scan again.
  const loose =
    secNote &&
    (secNote.fid === "scan" || !shown.has(secNote.fid)) &&
    secNote.fid !== "audit"
      ? secNote
      : null;
  say(loose ? loose.text : "", loose ? loose.ok : true, sec.note);
  // The security doctor is its own pane (Health), with its answer under its buttons.
  const auditSaid = secNote && secNote.fid === "audit" ? secNote : null;
  say(
    auditSaid ? auditSaid.text : "",
    auditSaid ? auditSaid.ok : true,
    sec.auditNote,
  );

  // Scanning only while a scan asked from here is out; anything else the helper has is said as such.
  const doing =
    secWaiting && secWaiting.fid === "scan" && !secWaiting.ids
      ? "Scanning…"
      : secWaiting
        ? "Saving. Waiting for the root helper…"
        : busy
          ? "The root helper is busy with other work. This report is from before that work."
          : "";
  sec.when.textContent =
    (scan
      ? `Last scanned ${new Date(scan.at * 1000).toLocaleString()}.`
      : "Not scanned yet.") + (doing ? ` ${doing}` : "");
  sec.scan.disabled = busy;
  sec.auditRun.disabled = busy;
  sec.auditDeep.disabled = busy;
  const deep = data.deep || {};
  sec.auditDeepWhen.textContent = deep.progress
    ? `Deep audit running: ${deep.progress.step} (${deep.progress.n} of ${deep.progress.total})…`
    : (deep.at
        ? `Last deep audit ${new Date(deep.at * 1000).toLocaleString()}, ${Math.round((deep.took || 0) / 60)} min. `
        : "No deep audit yet. ") +
      "It runs the CIS benchmark checks from debian-cis and Lynis. This takes about 8 minutes on a small board. It runs weekly while the Security kit is kept current.";
  renderAudit(data.audit, busy, data);
  renderImports(data.imports);
  // Network listeners: one row per program (its unit, else its process), not per port and protocol: its
  // ports, where it listens, what it belongs to, and the scan's word on how far it is exposed, with its
  // buttons. A UDP port in the kernel's range for outgoing sockets (32768 up) is a reply socket of a
  // program that has others (Avahi's queries, Syncthing's connections): not listed.
  const portLine = new Map(
    lines.filter((finding) => finding.id.startsWith("port-")).map((finding) => [finding.id, finding]),
  );
  const lineOf = (l) =>
    portLine.get(`port-${l.proto}-${l.port}`) ||
    portLine.get(`port-${l.proto === "tcp" ? "udp" : "tcp"}-${l.port}`);
  const progs = new Map();
  for (const l of (scan && scan.listeners) || []) {
    const key = l.unit || l.process || `${l.proto}/${l.port}`;
    progs.set(key, [...(progs.get(key) || []), l]);
  }
  sec.listeners.replaceChildren(
    ...[...progs.values()].map((all) => {
      const shown = all.some((l) => !(l.proto === "udp" && l.port >= 32768))
        ? all.filter(
            (l) =>
              !(l.proto === "udp" && l.port >= 32768) ||
              (lineOf(l) && lineOf(l).status !== "ok"),
          )
        : all;
      const fs = [...new Set(shown.map(lineOf).filter(Boolean))].sort(
        (left, right) => RANK[left.status] - RANK[right.status],
      );
      const worst = fs[0];
      const l0 = shown[0];
      const ssh = !worst && shown.some((l) => l.proto === "tcp" && l.port === 22);
      const cockpit = !worst && shown.some((l) => l.port === 9090 && (l.unit || "").startsWith("cockpit"));
      const said = [...new Set(fs.filter((finding) => finding.status === worst.status || fs.length === 1)
        .flatMap((finding) => [finding.summary, finding.why]).filter(Boolean))];
      // A program's own buttons once (Stop and disable), under the first of its ports that offers them: a port
      // whose buttons are all drawn already has nothing of its own, so no name, no Save and Discard.
      const acts = fs
        .map((finding) => ({
          ...finding,
          actions: (finding.actions || []).filter(
            (action) =>
              finding === fs.find((g) => (g.actions || []).some((b) => b.choice === action.choice)),
          ),
        }))
        .filter((finding) => finding.actions.length);
      const owner = l0.owner || {};
      // The row's section: every port's choice in it waits for the row's one Save.
      const rowKey = `row-${l0.unit || l0.process || `${l0.proto}-${l0.port}`}`;
      fs.forEach((finding) => secRowOf.set(finding.id, rowKey));
      secRowName.set(rowKey, worst ? worst.title : l0.name);
      // For the filter: the row's words, and its exposure as the chip that shows it.
      const tag = worst && worst.status !== "ok" ? STATE_WORD[worst.status] : "Expected";
      return el(
        "tr",
        {
          dataset: {
            text: [worst ? worst.title : l0.name, l0.unit || l0.process || "", portRanges(shown), owner.name || ""]
              .join(" ")
              .toLowerCase(),
            tags: tag,
          },
        },
        el(
          "td",
          {},
          // The doctor's links go to a port's line: each port's anchor is in its program's row.
          ...fs.filter((finding) => secKind(finding) === "port").map((finding) => el("span", { id: `sec-${finding.id}` })),
          el("span", {
            className: "setting-name",
            textContent: worst ? worst.title : l0.name,
          }),
          el("span", { className: "setting-desc", textContent: l0.unit || l0.process || "" }),
        ),
        el("td", { textContent: portRanges(shown) }),
        el("td", { textContent: [...new Set(shown.flatMap((l) => l.addr.split(", ")))].join(", ") }),
        el("td", {
          className: owner.kind === "unknown" ? "bad" : "",
          textContent:
            owner.kind === "app"
              ? `${owner.name} (an app or add-on)`
              : owner.kind === "hub"
                ? "irate-box"
                : owner.kind === "package"
                  ? `Debian package ${owner.name}`
                  : owner.kind === "unknown"
                    ? `Not known. No package owns ${owner.name || "this program"}. If nothing needs it, stop it.`
                    : "",
        }),
        el(
          "td",
          {},
          // Every row's state as a pill, the filter's chip of the same words.
          AW.pill(tag, worst && worst.status === "problem" ? "bad" : worst && worst.status !== "ok" ? "warn" : "ok"),
          " ",
          said.length ? el("span", { className: "setting-desc", textContent: ` ${said.join(" ")}` }) : null,
          ssh
            ? el("a", { href: "#sec-ssh-password", textContent: "Who can sign in, and how: SSH settings" })
            : null,
          cockpit ? el("a", { href: "#sec-cockpit", textContent: "Cockpit setting" }) : null,
          // The program's buttons (Stop and disable), then each port's row of chips (open or closed to the hotspot).
          ...(acts.some((finding) => finding.actions.some((action) => !action.group))
            ? [
                el(
                  "span",
                  { className: "library-buttons" },
                  ...acts.flatMap((finding) =>
                    scanButtons({ ...finding, actions: finding.actions.filter((action) => !action.group) }, busy),
                  ),
                ),
              ]
            : []),
          ...acts.flatMap((finding) => secChipRows(finding, busy)),
          ...(acts.length ? secFoot(acts[0]) : []),
          noteUnder(rowKey),
        ),
      );
    }),
  );
  sec.output.hidden = !data.log.length;
  sec.log.textContent = data.log.join("\n");
  const problems = waiting.filter((finding) => finding.status === "problem").length;
  const ports = lines.filter(
    (finding) => finding.id.startsWith("port-") && finding.status !== "ok",
  ).length;
  const rows = [...sec.listeners.children];
  sec.counts.textContent = scan
    ? `${rows.length} program${rows.length === 1 ? "" : "s"} listening. ${ports} port${ports === 1 ? "" : "s"} to review.`
    : "";
  drawListenerFilter(rows);
  badge("security", problems ? String(problems) : "");
  const updProblems = by("update").filter((finding) => finding.status === "problem").length;
  badge("updates-security", updProblems ? String(updProblems) : ""); // Needs attention words it
  if (scan)
    setupStep(
      "security",
      problems
        ? `${problems} item${problems === 1 ? "" : "s"} to fix or accept.`
        : "Nothing to fix.",
      problems ? "problem" : "ok",
    );

  const stale = !scan || Date.now() / 1000 - scan.at > 15 * 60;
  if (stale && !busy && !secAsked) {
    secAsked = true;
    secRequest({ action: "scan" }, "scan");
    return;
  }
  showWait(secWaiting);
  markHelperWait(document.getElementById("security"), busy);
  clearTimeout(secPoll);
  if (busy) secPoll = setTimeout(loadSecurity, 2000);
}

// --- the joint report (secdoctor.joint): what several sources say about one thing, once ------------
const SOURCE_WORDS = {
  doctor: "the doctor",
  "security-page": "the Security page",
  debsecan: "debsecan",
  "debian-cis": "debian-cis",
  lynis: "Lynis",
  openvas: "OpenVAS",
  nmap: "nmap",
};
// How old each source may be before the strip warns (days): the deep audit runs weekly, debsecan's
// tracker data is fetched daily, the Security page scans when opened, imported scans are by hand.
const STALE_DAYS = {
  doctor: 1,
  "security-page": 1,
  debsecan: 3,
  "debian-cis": 8,
  lynis: 8,
  openvas: 30,
  nmap: 30,
};
const srcWords = (list) => list.map((x) => SOURCE_WORDS[x] || x).join(", ");
let jointShow = "all"; // the counters double as the list's filter: all, problem, warn
const jointSearch = document.getElementById("joint-search");
jointSearch.addEventListener(
  "input",
  () => secData && renderJoint(secData.audit && secData.audit.joint, secData),
);

// What to do about one item: the Security page's buttons for its lines (from its scan now), the box
// doctor's repair, the deep audit, a link to where it is chosen, a command; and the words for it.
function jointDo(i, data, busy) {
  const scanBy = new Map(
    ((data.scan || {}).findings || []).map((finding) => [finding.id, finding]),
  );
  const page = (i.page || []).map((id) => scanBy.get(id)).filter(Boolean);
  const seen = new Set(),
    controls = [];
  for (const finding of page) {
    // A repair with one right answer is done here; an ongoing choice is the Security page's (or Updates'),
    // where it can be seen and changed back: the doctor links to it rather than changing it itself.
    if (secKind(finding) !== "cure") {
      if ((finding.actions || []).length || finding.status !== "ok") {
        const [to, where] =
          secKind(finding) === "update"
            ? ["updates-security", "Updates"]
            : [`sec-${finding.id}`, "Security"];
        if (!seen.has(to)) {
          seen.add(to);
          controls.push(
            el("a", {
              className: "action-btn go-btn",
              href: `#${to}`,
              textContent: `Go to ${where} →`,
            }),
          );
        }
      }
      continue;
    }
    for (const action of finding.actions || []) {
      if (seen.has(action.choice)) continue;
      seen.add(action.choice);
      controls.push(
        el("button", {
          type: "button",
          className: "action-btn",
          dataset: { wait: `secjoint:${finding.id}:${action.choice || action.label}`, helperWait: busy ? "1" : "0" },
          textContent: action.label,
          disabled: busy,
          onclick: (event) => secFix(finding.id, action, event.currentTarget),
        }),
      );
    }
  }
  const todo = i.do || {};
  if (todo.repair === "rerun-install") {
    controls.push(
      el("button", {
        type: "button",
        className: "action-btn",
        dataset: { wait: "health:repair:rerun-install", helperWait: busy ? "1" : "0" },
        textContent: "Run the installer again",
        disabled: busy,
        onclick: (event) =>
          healthRepair(
            "rerun-install",
            "Running the installer again",
            "Run the installer with this box's recorded options? The installer can repair, upgrade and restart services.",
            event.currentTarget,
          ),
      }),
    );
  }
  // A Box doctor action that puts it right (secdoctor_xref: its choice and words), as a button here.
  if (todo.health) {
    controls.push(
      el("button", {
        type: "button",
        className: "action-btn",
        dataset: { wait: `health:repair:${todo.health.choice}`, helperWait: busy ? "1" : "0" },
        textContent: todo.health.label,
        disabled: busy,
        onclick: (event) =>
          healthRepair(
            todo.health.choice,
            todo.health.label,
            `${todo.health.label}? ${todo.say || ""}`.trim(),
            event.currentTarget,
          ),
      }),
    );
  }
  if (todo.act === "deep")
    controls.push(
      el("button", {
        type: "button",
        className: "action-btn",
        textContent: "Run the deep audit",
        disabled: busy,
        onclick: () => sec.auditDeep.click(),
      }),
    );
  if (todo.go)
    controls.push(
      el("a", {
        className: "action-btn go-btn",
        href: `#${todo.go}`,
        textContent: `Go to ${todo.where} →`,
      }),
    );
  const cmd = todo.cmd || i.cmd;
  if (cmd && !(i.commands || []).includes(cmd)) controls.push(copyBox(cmd));
  // The words: the hub's own work said as such; else the Security page's (it goes with its buttons); else the item's.
  const pageFix = page.map((finding) => finding.fix).find(Boolean);
  const how =
    todo.hub ||
    todo.say ||
    (page.length && page.some((finding) => (finding.actions || []).length)
      ? pageFix || ""
      : "") ||
    i.fix ||
    (controls.length ? "" : "Information only.");
  // Put right since the doctor ran: every Security page line in it is fine now.
  const fixed =
    page.length > 0 &&
    page.length === (i.page || []).length &&
    page.every((finding) => finding.status === "ok");
  return { controls, how, fixed, page };
}

function jointRow(i, data, busy, accepted) {
  const { controls, how, fixed } = jointDo(i, data, busy);
  const isNew = ((data.audit || {}).new || []).some((id) =>
    i.lines.some((l) => l.id === id),
  );
  const meta = [
    i.area,
    i.sources.length > 1
      ? `${i.sources.length} sources agree`
      : `from ${srcWords(i.sources)}`,
    i.alone ? `${srcWords(i.could_see)} could have seen it and did not` : "",
    isNew ? "new since the last run" : "",
  ]
    .filter(Boolean)
    .join(" · ");
  const said =
    i.lines.length > 1 || (i.lines[0] && i.lines[0].summary !== i.summary)
      ? i.lines
      : [];
  // Information only (secdoctor_xref.INFO): said as that, with why, in place of an action there is none of.
  const infoHow =
    i.tier === "info"
      ? `Information only: nothing you can change on this box fixes this. ${i.info || ""}`.trim()
      : "";
  return findingRow({
    id: `find-${i.key.replace(/[^A-Za-z0-9_-]/g, "-")}`,
    state: accepted ? "accepted" : fixed ? "fixed" : i.tier || i.status,
    title: i.title,
    ...findingParts(i),
    how: fixed
      ? "Repaired here since the doctor last ran. It leaves the list at the next run."
      : infoHow || how,
    controls,
    meta,
    said,
    checks: i.checks,
    note: (i.page || []).map(noteUnder).find(Boolean) || null,
    accept: { key: i.key, title: i.title, on: !!accepted },
  });
}

function renderJoint(j, data) {
  const box = (id) => document.getElementById(id);
  const busy = data.pending > 0 || !!secWaiting;
  markHelperWait(document.getElementById("secdoctor"), busy);
  const accepted = data.accepted || {};
  const all = j ? j.items || [] : [];
  const ok = (i) => !accepted[i.key];
  const fixedNow = (i) => jointDo(i, data, busy).fixed;
  const real = all.filter((i) => !i.tier && ok(i));
  const counts = {
    problem: real.filter((i) => i.status === "problem" && !fixedNow(i)).length,
    warn: real.filter((i) => i.status === "warn" && !fixedNow(i)).length,
  };
  const needle = jointSearch.value.trim().toLowerCase();
  const words = (finding) => [
    finding.title,
    finding.summary,
    finding.why,
    ...(finding.notes || []),
    ...(finding.evidence || []),
    finding.fix,
  ];
  const match = (i) =>
    !needle ||
    [...words(i), i.area, ...i.lines.flatMap(words)]
      .filter(Boolean)
      .join(" ")
      .toLowerCase()
      .includes(needle);
  const pick = (i) =>
    match(i) &&
    (jointShow === "all" || (i.status === jointShow && !fixedNow(i)));
  box("joint-summary").replaceChildren(
    ...(!j
      ? [
          el("p", {
            className: "setting-desc",
            textContent: "Run the doctor to see it.",
          }),
        ]
      : [
          [
            "all",
            `${counts.problem + counts.warn}`,
            "all",
            counts.problem ? "problem" : counts.warn ? "warn" : "ok",
          ],
          [
            "problem",
            `${counts.problem}`,
            "to fix",
            counts.problem ? "problem" : "ok",
          ],
          ["warn", `${counts.warn}`, "to review", counts.warn ? "warn" : "ok"],
        ].map(([key, n, word, st]) => {
          const b = el(
            "button",
            {
              type: "button",
              className: `sec-count sec-count-${st}${jointShow === key ? " active" : ""}`,
              onclick: () => {
                jointShow = key;
                renderJoint(j, data);
              },
            },
            el("strong", { textContent: n }),
            ` ${word}`,
          );
          b.setAttribute("aria-pressed", String(jointShow === key));
          return b;
        })),
  );
  const list = real.filter(pick);
  box("joint-items").replaceChildren(
    ...list.map((i) => jointRow(i, data, busy, null)),
  );
  box("joint-empty").hidden = !j || list.length > 0;
  box("joint-empty").textContent = real.length
    ? "Nothing matches."
    : "Nothing to fix or review.";
  const fold = (id, items, row) => {
    box(`${id}-fold`).hidden = !items.length;
    box(`${id}-count`).textContent = `(${items.length})`;
    box(id).replaceChildren(...items.map(row));
  };
  fold(
    "joint-suggest",
    all.filter((i) => i.tier === "suggest" && ok(i) && match(i)),
    (i) => jointRow(i, data, busy, null),
  );
  fold(
    "joint-info",
    all.filter((i) => i.tier === "info" && ok(i) && match(i)),
    (i) => jointRow(i, data, busy, null),
  );
  fold(
    "joint-nothere",
    all.filter((i) => i.tier === "not-here" && ok(i) && match(i)),
    (i) => jointRow(i, data, busy, null),
  );
  fold(
    "joint-accepted",
    all.filter((i) => !ok(i)),
    (i) => jointRow(i, data, busy, accepted[i.key]),
  );
  // What the box's own scan has put right with a cure (one right answer), each with its Undo.
  const cured = ((data.scan || {}).findings || []).filter(
    (finding) =>
      secKind(finding) === "cure" && finding.status === "ok" && (finding.actions || []).length,
  );
  fold("joint-cured", cured, (finding) =>
    findingRow({
      id: `sec-cure-${finding.id}`,
      state: "ok",
      title: finding.title,
      ...findingParts(finding),
      how: "Done from here. Use the button to restore the previous setting.",
      controls: scanButtons(finding, busy),
      note: noteUnder(finding.id),
    }),
  );
  // One strip at the top: each source, its age, and a warning once it is older than it
  // should be; what it covers and what it said in the pill's title.
  const fresh = (j && j.freshness) || {};
  const now = Date.now() / 1000;
  // Said as a line of text (a badge is for a state, not a sentence); a source too old is marked as a warning.
  const srcs = Object.keys((j && j.sources) || {});
  box("joint-fresh").replaceChildren(
    ...(srcs.length ? ["Sources: "] : []),
    ...srcs.flatMap((src, i) => {
      const c = j.sources[src],
        at = fresh[src],
        old = !at || now - at > (STALE_DAYS[src] || 30) * 86400;
      return [
        i ? ", " : "",
        el("span", {
          className: old ? "fresh-src warn" : "fresh-src",
          title:
            `${(j.coverage || {})[src] || ""} To fix: ${c.problem || 0}. To review: ${c.warn || 0}.`.trim(),
          textContent: `${SOURCE_WORDS[src] || src} ${at ? ago(now - at) : "never"}${old ? " (out of date)" : ""}`,
        }),
      ];
    }),
    ...(srcs.length ? ["."] : []),
  );
  return counts;
}

// Scan reports, read here in the browser: only what they found goes to the box (secimports.py).
function xmlDoc(text) {
  const doc = new DOMParser().parseFromString(text, "application/xml");
  if (doc.getElementsByTagName("parsererror").length)
    throw new Error(
      "Unsupported XML report. This page cannot read this file as XML.",
    );
  return doc;
}
const kid = (node, name) => {
  const n = node && [...node.children].find((c) => c.tagName === name);
  return n ? n.textContent.trim() : "";
};
function parseNmapXml(text) {
  const doc = xmlDoc(text);
  if (doc.documentElement.tagName !== "nmaprun")
    throw new Error(
      "Unsupported XML report. Select an nmap XML report created with -oX.",
    );
  const results = [];
  for (const host of doc.getElementsByTagName("host")) {
    const addr = (
      host.getElementsByTagName("address")[0] || { getAttribute: () => "" }
    ).getAttribute("addr");
    for (const portEl of host.getElementsByTagName("port")) {
      const st = portEl.getElementsByTagName("state")[0];
      const sv = portEl.getElementsByTagName("service")[0];
      results.push({
        port: Number(portEl.getAttribute("portid")),
        proto: portEl.getAttribute("protocol"),
        host: addr,
        state: st ? st.getAttribute("state") : "",
        service: sv
          ? [
              sv.getAttribute("name"),
              sv.getAttribute("product"),
              sv.getAttribute("version"),
            ]
              .filter(Boolean)
              .join(" ")
          : "",
      });
    }
  }
  const start = Number(doc.documentElement.getAttribute("start")) || null;
  return {
    kind: "nmap",
    ran: start,
    results: results.filter(
      (result) => result.state === "open" || result.state === "open|filtered",
    ),
  };
}
function splitPort(text) {
  const [port, proto] = String(text || "").split("/");
  return {
    port: /^\d+$/.test(port) ? Number(port) : "general",
    proto: (proto || "tcp").toLowerCase() === "udp" ? "udp" : "tcp",
  };
}
function parseOpenvasXml(text) {
  const doc = xmlDoc(text);
  const results = [];
  for (const result of doc.getElementsByTagName("result")) {
    const nvt = [...result.children].find((c) => c.tagName === "nvt");
    if (!nvt) continue;
    const tags = kid(nvt, "tags");
    const tag = (name) =>
      (
        (tags.match(new RegExp(`(?:^|\\|)${name}=([^|]*)`)) || [])[1] || ""
      ).trim();
    const cvss = parseFloat(kid(result, "severity") || kid(nvt, "cvss_base")) || 0;
    if (cvss <= 0) continue;
    const cves = [...nvt.getElementsByTagName("ref")]
      .filter((x) => x.getAttribute("type") === "cve")
      .map((x) => x.getAttribute("id"))
      .concat(kid(nvt, "cve").match(/CVE-\d{4}-\d{4,7}/g) || []);
    results.push({
      ...splitPort(kid(result, "port")),
      host:
        (
          result.getElementsByTagName("host")[0] || { firstChild: null }
        ).firstChild?.textContent?.trim() || "",
      cvss,
      name: kid(nvt, "name"),
      summary: tag("summary") || kid(result, "description").slice(0, 600),
      solution: kid(nvt, "solution") || tag("solution"),
      cves: [...new Set(cves)].slice(0, 50),
    });
  }
  const start = Date.parse(
    (doc.getElementsByTagName("scan_start")[0] || {}).textContent || "",
  );
  return {
    kind: "openvas",
    ran: Number.isFinite(start) ? start / 1000 : null,
    results: results.slice(0, 1000),
  };
}
function csvRows(text) {
  const rows = [];
  let row = [],
    field = "",
    q = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (q) {
      if (c === '"') {
        if (text[i + 1] === '"') {
          field += '"';
          i++;
        } else q = false;
      } else field += c;
    } else if (c === '"') q = true;
    else if (c === ",") {
      row.push(field);
      field = "";
    } else if (c === "\n" || c === "\r") {
      if (c === "\r" && text[i + 1] === "\n") i++;
      row.push(field);
      rows.push(row);
      row = [];
      field = "";
    } else field += c;
  }
  if (field || row.length) {
    row.push(field);
    rows.push(row);
  }
  return rows.filter((cells) => cells.some((x) => x.trim()));
}
function parseOpenvasCsv(text) {
  const [head, ...rows] = csvRows(text);
  const ix = (name) => head.findIndex((h) => h.trim().toLowerCase() === name);
  const col = {
    ip: ix("ip"),
    port: ix("port"),
    proto: ix("port protocol"),
    cvss: ix("cvss"),
    name: ix("nvt name"),
    summary: ix("summary"),
    solution: ix("solution"),
    cves: ix("cves"),
    time: ix("timestamp"),
  };
  if (col.cvss < 0 || col.name < 0)
    throw new Error("OpenVAS CSV must include CVSS and NVT Name columns.");
  const results = rows
    .map((row) => ({
      port: /^\d+$/.test(row[col.port] || "") ? Number(row[col.port]) : "general",
      proto: (row[col.proto] || "tcp").toLowerCase() === "udp" ? "udp" : "tcp",
      host: row[col.ip] || "",
      cvss: parseFloat(row[col.cvss]) || 0,
      name: row[col.name] || "",
      summary: row[col.summary] || "",
      solution: col.solution >= 0 ? row[col.solution] : "",
      cves: (
        (col.cves >= 0 ? row[col.cves] : "").match(/CVE-\d{4}-\d{4,7}/g) || []
      ).slice(0, 50),
    }))
    .filter((port) => port.cvss > 0);
  const t = col.time >= 0 && rows[0] ? Date.parse(rows[0][col.time]) : NaN;
  return {
    kind: "openvas",
    ran: Number.isFinite(t) ? t / 1000 : null,
    results: results.slice(0, 1000),
  };
}
function parseScanReport(text, name) {
  const t = text.replace(/^\uFEFF/, "").trimStart();
  const report = !t.startsWith("<")
    ? parseOpenvasCsv(t)
    : /<nmaprun[\s>]/.test(t.slice(0, 4000))
      ? parseNmapXml(t)
      : parseOpenvasXml(t);
  return { ...report, name: name || "" };
}

function renderAudit(audit, busy, data) {
  // The badge counts what is to fix after merging, less what is accepted or put right since.
  const counts = renderJoint(audit && audit.joint, data);
  badge(
    "secdoctor",
    audit
      ? String((audit.joint ? counts.problem : audit.counts.problem) || "")
      : "",
  );
  if (!audit) {
    sec.auditWhen.textContent = busy ? "Running…" : "Not run yet.";
    sec.auditSteps.replaceChildren();
    sec.auditScope.hidden = true;
    return;
  }
  sec.auditWhen.textContent =
    `Last run ${new Date(audit.at * 1000).toLocaleString()}` +
    ((audit.new || []).length
      ? `, ${audit.new.length} new since ${new Date(audit.previous_at * 1000).toLocaleDateString()}`
      : "") +
    (audit.root
      ? "."
      : ". Not run as root: some checks could not read what they need.") +
    (busy ? " Running…" : "");
  // The raw report: every step's checks as the doctor wrote them, the fine ones too, all folded.
  sec.auditSteps.replaceChildren(
    ...audit.steps.map((st) => {
      const worst = st.findings.some((finding) => finding.status === "problem")
        ? "problem"
        : st.findings.some((finding) => finding.status === "warn")
          ? "warn"
          : "ok";
      const lines = [...st.findings].sort(
        (left, right) => RANK[left.status] - RANK[right.status],
      );
      return keptFold(
        `audit|${st.id}`,
        { className: "admin-output" },
        el(
          "summary",
          {},
          el("span", {
            className: `fstate fstate-${worst}`,
            textContent: STATE_WORD[worst],
          }),
          ` ${st.title}`,
        ),
        el(
          "ul",
          { className: "raw-lines" },
          ...lines.map((finding) =>
            el(
              "li",
              {},
              el("span", {
                className: `fstate fstate-${finding.status}`,
                textContent: STATE_WORD[finding.status],
              }),
              " ",
              el("strong", { textContent: finding.title }),
              (audit.new || []).includes(finding.id)
                ? el("span", {
                    className: "badge-push bad",
                    textContent: "new",
                  })
                : null,
              el("span", {
                textContent: ` — ${[finding.summary, finding.why, ...(finding.notes || [])].filter(Boolean).join(" ")}`,
              }),
              (finding.evidence || []).length
                ? el("span", {
                    className: "setting-desc",
                    textContent: ` (${finding.evidence.join(", ")})`,
                  })
                : null,
              finding.fix
                ? el("span", {
                    className: "setting-desc",
                    textContent: ` Recommended action: ${finding.fix}`,
                  })
                : null,
              ...(finding.status !== "ok" ? (finding.commands || []).map(copyBox) : []),
              ...(finding.status !== "ok"
                ? (finding.actions || []).map((action) =>
                    el("button", {
                      type: "button",
                      className: "action-btn",
                      dataset: { wait: `secscan:${finding.id}:${action.choice || action.label}` },
                      textContent: action.label,
                      disabled: busy,
                      onclick: async (event) => {
                        const button = event.currentTarget;
                        if (
                          action.confirm &&
                          !(await AW.confirmHere(said(action.confirm), {
                            anchor: button,
                            label: said(action.label),
                          }))
                        )
                          return;
                        secFix(finding.id, action, button);
                      },
                    }),
                  )
                : []),
            ),
          ),
        ),
      );
    }),
  );
  sec.auditScope.hidden = !(audit.not_covered || []).length;
  sec.auditNot.replaceChildren(
    ...(audit.not_covered || []).map((t) => el("li", { textContent: t })),
  );
}

async function loadSecurity() {
  try {
    renderSecurity(AW.localise(await getJSON("/admin/security")));
  } catch (err) {
    console.error("security pane:", err);
    sec.when.textContent =
      "Could not read the security report. Reload the page to try again.";
  }
}

// onDone(ok, why): told whether the root helper did it (a draft cleared only then), or false when the hub refused it.
// One request, or several in turn (a card's rows changed at one Save): the helper runs them in order, so the last
// one's answer means all have one.
async function secRequest(body, fid, onDone, button) {
  const waitKey = waitKeyOf(button);
  if (button) AW.setBusy(button, true);
  try {
    const ids = [];
    for (const one of [].concat(body)) ids.push((await postJSON("/admin/security", one)).id);
    secWaiting = {
      id: ids[ids.length - 1],
      ids: ids.length > 1 ? ids : undefined,
      fid,
      onDone,
      button,
      waitKey,
    };
    secNote = null;
    loadSecurity();
  } catch (err) {
    clearWait({ button, waitKey });
    secNote = { fid, text: err.message, ok: false };
    if (onDone) onDone(false, err.message);
    loadSecurity();
  }
}

// Debian's security updates as the update pattern: how often apt looks, what it does with what
// it finds (apt's periodic work, unattended-upgrades to install), and Check now / Download / Install by hand.
const deb = {
  form: document.getElementById("debian-pattern"),
  note: noteEl("debian-pattern-note"),
  box: document.getElementById("debian-buttons"),
  says: document.getElementById("debian-auto-says"),
  pill: document.getElementById("debian-pill"),
};
// The hub card's buttons, by how far Debian's update has got: nothing known (each button checks first), updates
// waiting (download, or download and install), downloaded (install). The labels follow in drawDebianPattern.
const DEB_INSTALL_ASK =
  "Install the waiting security updates now? It can take several minutes on this board.";
deb.buttons = AW.updateButtons({
  check: {
    label: "Check for updates",
    wait: "sec:deb:check",
    onclick: (event) =>
      secFix("security-updates", { choice: "security-check" }, event.currentTarget),
  },
  fetch: {
    label: "Check for updates and download",
    wait: "sec:deb:fetch",
    onclick: (event) =>
      secFix(
        "security-updates",
        { choice: deb.waiting ? "security-fetch" : "security-reach-fetch" },
        event.currentTarget,
      ),
  },
  install: {
    label: "Check for updates, download and install",
    wait: "sec:deb:install",
    onclick: (event) =>
      secFix(
        "security-updates",
        {
          choice: deb.waiting ? "security-updates" : "security-reach-install",
          confirm: DEB_INSTALL_ASK,
        },
        event.currentTarget,
      ),
  },
});
deb.box.replaceChildren(deb.buttons);

// Debian's other updates and the board's own packages: the same shape as the security card, each with the
// helper's own choices (os-*, board-*), so a kind is downloaded and installed without touching the others.
const osUpd = {
  box: document.getElementById("os-buttons"),
  pill: document.getElementById("os-pill"),
  chips: document.getElementById("os-chips"),
  lines: document.getElementById("updates-os-lines"),
  packages: document.getElementById("os-packages"),
};
osUpd.buttons = AW.updateButtons({
  check: {
    wait: "sec:os:check",
    onclick: (event) => secFix("os-updates", { choice: "os-check" }, event.currentTarget),
  },
  fetch: {
    wait: "sec:os:fetch",
    onclick: (event) => secFix("os-updates", { choice: "os-fetch" }, event.currentTarget),
  },
  install: {
    wait: "sec:os:install",
    onclick: (event) =>
      secFix(
        "os-updates",
        {
          choice: "os-updates",
          confirm: "Install the waiting Debian updates now? This can take several minutes on this board.",
        },
        event.currentTarget,
      ),
  },
});
osUpd.box.replaceChildren(osUpd.buttons);
const boardUpd = {
  box: document.getElementById("board-buttons"),
  pill: document.getElementById("board-pill"),
  chips: document.getElementById("board-chips"),
  lines: document.getElementById("updates-board-lines"),
  packages: document.getElementById("board-packages"),
};
boardUpd.buttons = AW.updateButtons({
  check: {
    wait: "sec:board:check",
    onclick: (event) => secFix("board-updates", { choice: "board-check" }, event.currentTarget),
  },
  fetch: {
    wait: "sec:board:fetch",
    onclick: (event) => secFix("board-updates", { choice: "board-fetch" }, event.currentTarget),
  },
  install: {
    wait: "sec:board:install",
    onclick: (event) =>
      secFix(
        "board-updates",
        {
          choice: "board-updates",
          confirm:
            "Install the board's waiting packages? The hold is lifted for this upgrade and put back after. One kernel and no fallback: a kernel that does not boot needs the card rewritten.",
        },
        event.currentTarget,
      ),
  },
});
boardUpd.box.replaceChildren(boardUpd.buttons);

// One kind's card: its badge, what waits and what is downloaded, and the packages by name.
function drawKindState(kind, lines, busy) {
  const card = kind === "os" ? osUpd : boardUpd;
  const fid = kind === "os" ? "os-updates" : "board-updates";
  const w = lines.find((finding) => finding.id === fid);
  const waiting = w ? w.waiting || 0 : 0;
  const fetched = w ? w.fetched || 0 : 0;
  const down = waiting > 0 && fetched >= waiting;
  card.pill.replaceChildren(AW.updatePill(null, waiting > 0));
  const line = (text) => el("span", { className: "setting-desc", textContent: text });
  const held = (w && w.held) || [];
  // What waits, what is downloaded and the board's hold are states, not choices: info pills, never chip buttons.
  // Before the first report says so: no "None waiting" that would read as a check.
  card.chips.replaceChildren(
    ...(!w
      ? [AW.pill("Not checked yet", "info")]
      : [
          AW.pill(waiting ? `${waiting} waiting` : "None waiting", waiting ? "warn" : "info"),
          AW.pill(fetched ? `${fetched} downloaded` : "None downloaded", "info"),
          ...(kind === "board"
            ? [AW.pill(held.length ? `${held.length} held` : "Not held", "info")]
            : []),
        ]),
  );
  card.lines.replaceChildren(
    ...[
      ...(!w
        ? [
            line("Not checked yet. Select Check now."),
            ...(kind === "board" ? [line("Holds: not known yet.")] : []),
          ]
        : [
            line(
              waiting
                ? `${waiting} update${waiting === 1 ? " is" : "s are"} waiting${fetched ? `, ${fetched} downloaded` : ""}.`
                : "No updates are waiting.",
            ),
            ...(kind === "board"
              ? [
                  line(
                    held.length
                      ? `Held: ${held.join(", ")}.`
                      : "The board's packages are not held yet.",
                  ),
                ]
              : []),
            noteUnder(fid),
          ]),
    ].filter(Boolean),
  );
  const packages = (w && w.packages) || [];
  const wasOpen = !!card.packages.querySelector("details")?.open;
  card.packages.replaceChildren(
    ...(packages.length
      ? [
          el(
            "details",
            { className: "field-help", open: wasOpen },
            el("summary", {
              textContent: `${packages.length} package${packages.length === 1 ? "" : "s"} waiting`,
            }),
            el("ul", { translate: "no" }, ...packages.map((name) => el("li", { textContent: name }))),
          ),
        ]
      : []),
  );
  card.buttons.update({
    check: {
      disabled: busy,
      why: busy ? "the root helper is busy with other work." : "",
    },
    fetch: {
      label: fetched ? "Downloaded" : "Download",
      disabled: busy || waiting === 0 || down,
      why: busy
        ? "the root helper is busy with other work."
        : waiting === 0
          ? "nothing is waiting."
          : down
            ? "already downloaded."
            : "",
    },
    install: {
      disabled: busy || waiting === 0,
      why: busy
        ? "the root helper is busy with other work."
        : waiting === 0
          ? "nothing is waiting."
          : "",
    },
  });
}
function drawUpdateKinds(lines, busy) {
  drawKindState("os", lines, busy);
  drawKindState("board", lines, busy);
}
// The card's state, as on the other update cards: the badge beside the title, then what is waiting, how fresh
// apt's lists are and when the automatic step last ran. What the doctors make of it is theirs (Updates doctor,
// Security doctor), not this card's.
function drawDebianState(lines, scan) {
  const w = lines.find((finding) => finding.id === "security-updates"),
    unattended = lines.find((finding) => finding.id === "unattended");
  const waiting = w ? w.waiting || 0 : 0,
    downloaded = w ? w.fetched || 0 : 0,
    age = w ? w.lists_age_days : null;
  deb.pill.replaceChildren(
    AW.updatePill(w && age != null ? Date.now() / 1000 - age * 86400 : null, waiting > 0),
  );
  const line = (text) => el("span", { className: "setting-desc", textContent: text });
  const packages = (w && w.packages) || [];
  document.getElementById("updates-security").replaceChildren(
    ...[
      ...(!w
        ? [line(scan ? "The box could not read apt's state." : "Not checked yet. The box checks when the Security page scans.")]
        : [
            line(
              waiting
                ? `${waiting} security update${waiting === 1 ? " is" : "s are"} waiting${downloaded ? `, ${downloaded} downloaded` : ""}.`
                : "No security updates are waiting.",
            ),
            // As the package cards say it: when apt's lists were last fetched.
            line(age == null ? "When apt last checked is not known." : `Checked ${ago(age * 86400)}.`),
            unattended
              ? line(
                  unattended.last_at
                    ? `Automatic updates last ran ${new Date(unattended.last_at * 1000).toLocaleString()}.`
                    : "Automatic updates have not run yet.",
                )
              : null,
          ]),
      // The root helper's answer to the card's buttons and its setting.
      noteUnder("security-updates"),
      noteUnder("unattended"),
    ].filter(Boolean),
  );  // Last, as a package card's builds kept: the packages waiting.
  const debPkgs = document.getElementById("debian-packages");
  const wasOpen = !!debPkgs.querySelector("details")?.open;
  debPkgs.replaceChildren(
    ...(packages.length
      ? [
          el(
            "details",
            { className: "field-help", open: wasOpen },
            el("summary", {
              textContent: `${packages.length} package${packages.length === 1 ? "" : "s"} waiting`,
            }),
            el("ul", { translate: false }, ...packages.map((name) => el("li", { textContent: name }))),
          ),
        ]
      : []),
  );
}
function drawDebianPattern(lines, busy) {
  const unattended = lines.find((finding) => finding.id === "unattended"),
    w = lines.find((finding) => finding.id === "security-updates");
  const pat = unattended && unattended.pattern;
  if (pat) debSec.fill({ often: pat.often, act: pat.act });
  deb.says.textContent = pat
    ? AW.patternSays(pat.often, pat.act) +
      (debSec.dirty() ? " (Changed below, not saved.)" : "")
    : "Not known until the box is scanned.";
  const waiting = w ? w.waiting || 0 : 0,
    fetched = w ? w.fetched || 0 : 0;
  deb.waiting = waiting;
  const down = waiting > 0 && fetched >= waiting;
  deb.buttons.update({
    check: {
      label: "Check for updates",
      disabled: busy || waiting > 0,
      why: busy ? "the root helper is busy with other work." : waiting > 0 ? "updates are already waiting." : "",
    },
    fetch: {
      label: waiting ? "Download" : "Check for updates and download",
      disabled: busy || down,
      why: busy ? "the root helper is busy with other work." : down ? "already downloaded." : "",
    },
    install: {
      label: down
        ? "Install"
        : waiting
          ? "Download and install"
          : "Check for updates, download and install",
      disabled: busy,
      why: busy ? "the root helper is busy with other work." : "",
    },
  });
}
// Saved once the root helper has done it: until then "Saving…", and a refusal or a failure keeps the choice.
const debSec = AW.form(deb.form, {
  label: "Debian's security updates",
  save: (c, v) => {
    const j = AW.job();
    secRequest(
      { action: "fix", choice: `autoupdate-set:${v.often}-${v.act}` },
      "unattended",
      j.done,
    );
    return j;
  },
});

function secFix(fid, action, button) {
  secRequest({ action: "fix", choice: action.choice }, fid, null, button);
}

sec.scan.addEventListener("click", (event) =>
  secRequest({ action: "scan" }, "scan", null, event.currentTarget),
);
sec.auditRun.addEventListener("click", (event) =>
  secRequest({ action: "audit" }, "audit", null, event.currentTarget),
);
sec.auditDeep.addEventListener("click", (event) =>
  secRequest({ action: "deep" }, "audit", null, event.currentTarget),
);
const importNote = document.getElementById("import-note");
document.getElementById("import-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const file = event.target.elements.file.files[0];
  if (!file) return;
  const button =
    event.submitter && event.submitter.classList.contains("action-btn")
      ? event.submitter
      : null;
  if (button) AW.setBusy(button, true);
  try {
    if (file.size > 64 * 2 ** 20)
      throw new Error(
        "The file is larger than the maximum report size of 64 MB. Export fewer results.",
      );
    const text = file.text
      ? await file.text()
      : await new Promise((ok, no) => {
          const reader = new FileReader();
          reader.onload = () => ok(reader.result);
          reader.onerror = () => no(reader.error);
          reader.readAsText(file);
        });
    const report = parseScanReport(text, file.name);
    const reply = await postJSON("/admin/security", { action: "import", report });
    say(
      `${report.kind === "nmap" ? "nmap" : "OpenVAS"}: ${report.results.length} results read. ${resultSaid(reply) || ""}`,
      true,
      importNote,
    );
    secWaiting = { id: reply.id, fid: "audit", button, waitKey: waitKeyOf(button) };
    loadSecurity();
  } catch (err) {
    if (button) AW.setBusy(button, false);
    say(err.message, false, importNote);
  }
});
function renderImports(imports) {
  document.getElementById("import-list").replaceChildren(
    ...Object.entries(imports || {}).map(([kind, i]) =>
      el(
        "li",
        { className: "admin-item" },
        el(
          "span",
          {},
          el("strong", { textContent: kind === "nmap" ? "nmap" : "OpenVAS" }),
          el("span", {
            className: "setting-desc",
            textContent: ` ${i.name || ""}: ${i.results} results. Scan time: ${i.ran ? new Date(i.ran * 1000).toISOString().slice(0, 10) : "?"}. Import time: ${new Date(i.imported * 1000).toISOString().slice(0, 10)}.`,
          }),
        ),
        actionButton(
          "Remove",
          async (event) => {
            const button = event.currentTarget;
            const waitKey = waitKeyOf(button);
            AW.setBusy(button, true);
            try {
              const reply = await postJSON("/admin/security", {
                action: "import-remove",
                kind,
              });
              secWaiting = { id: reply.id, fid: "audit", button, waitKey };
              loadSecurity();
            } catch (err) {
              clearWait({ button, waitKey });
              say(err.message, false, importNote);
            }
          },
          { className: "small", dataset: { wait: `sec:import-remove:${kind}` } },
        ),
      ),
    ),
  );
}
loadSecurity();

// A "Go to …" link (the doctor's, the Security page's) names the very line or section: open the folds
// around it, bring it into view and mark it as the setup tour does, so the owner lands on the thing to
// change. A doctor's link may name a setting inside the section that is drawn only once the page's data
// has come (a connection's tick): it is waited for, a few seconds, and marked instead.
let landMark = null;
function landOn() {
  const section =
    location.hash.length > 1 && document.getElementById(location.hash.slice(1));
  const mark = landMark;
  landMark = null;
  if (
    !section ||
    ((section.classList.contains("admin-pane") ||
      section.classList.contains("admin-page")) &&
      !mark)
  )
    return;
  const open = (t) => {
    for (
      let details = t.closest("details");
      details;
      details = details.parentElement && details.parentElement.closest("details")
    )
      details.open = true;
    if (t.tagName === "DETAILS") t.open = true;
  };
  open(section);
  let tries = 0;
  const go = () => {
    const target = (mark && document.getElementById(mark)) || null;
    if (mark && !target && tries++ < 50) {
      setTimeout(go, 100);
      return;
    }
    const t = target && !target.closest("[hidden]") ? target : section;
    open(t);
    if (t.scrollIntoView) t.scrollIntoView({ block: "center" });
    t.classList.add("landed");
    const off = () => {
      t.classList.remove("landed");
      t.removeEventListener("change", off, true);
    };
    t.addEventListener("change", off, true);
    setTimeout(off, 6000);
  };
  setTimeout(go, 50);
}
window.addEventListener("hashchange", landOn);
// A link to a section, marking one setting inside it once there.
function goLink(go) {
  return el("a", {
    className: "action-btn go-btn",
    href: `#${go.section}`,
    textContent: `Go to ${go.where} →`,
    onclick: () => {
      landMark = go.mark || null;
      if (location.hash === `#${go.section}`) setTimeout(landOn, 0);
    },
  });
}

// --- health ----------------------------------------------------------------------------
// The box doctor (health.py, through the root helper): findings with what to do and the safe
// repairs as buttons; the last install's record and output, which the hub reads itself. Polled
// on every pane, slowly, for one more thing the hub can tell on its own: whether the root
// helper is answering at all. If not, a banner on every pane gives the commands to type, since
// no button that needs root (the doctor's included) can do anything until it is back.
const hl = {
  when: document.getElementById("health-when"),
  scan: document.getElementById("health-scan"),
  note: document.getElementById("health-note"),
  progress: document.getElementById("health-progress"),
  bar: document.getElementById("health-bar"),
  step: document.getElementById("health-step"),
  findings: document.getElementById("health-findings"),
  summary: document.getElementById("health-summary"),
  search: document.getElementById("health-search"),
  empty: document.getElementById("health-empty"),
  fine: document.getElementById("health-fine"),
  glance: document.getElementById("health-glance"),
  setGroups: document.getElementById("health-settings-groups"),
  setFoot: document.getElementById("health-settings-foot"),
  setNote: document.getElementById("health-settings-note"),
  fineFold: document.getElementById("health-fine-fold"),
  fineCount: document.getElementById("health-fine-count"),
  noteFold: document.getElementById("health-note-fold"),
  noteCount: document.getElementById("health-note-count"),
  notes: document.getElementById("health-notes"),
  install: document.getElementById("health-install"),
  output: document.getElementById("health-output"),
  log: document.getElementById("health-log"),
  clockWhen: document.getElementById("clock-when"),
  clockScan: document.getElementById("clock-scan"),
  clockNote: document.getElementById("clock-note"),
  banner: document.getElementById("helper-banner"),
  bannerDetail: document.getElementById("helper-banner-detail"),
  bannerCmds: document.getElementById("helper-banner-cmds"),
  busyLine: document.getElementById("helper-busy"),
  busyLog: document.getElementById("helper-busy-log"),
};
let hlWaiting = null; // { id, fid }
let hlNote = null; // { fid, text, ok }
let hlPoll = null;
let hlAsked = false;
// A report's age in words once it is an hour old ("Looked …, 4 hours ago"): what it says may be out of date.
function agoText(at) {
  const h = Math.floor((Date.now() / 1000 - at) / 3600);
  return h < 1
    ? ""
    : h < 48
      ? `, ${h} hour${h === 1 ? "" : "s"} ago`
      : `, ${Math.floor(h / 24)} days ago`;
}

function installText(st) {
  if (!st)
    return "No record yet. Older installations kept none. The next run of the installer keeps one.";
  const when = new Date(st.started * 1000).toLocaleString();
  const n = (st.problems || []).length;
  if (st.running)
    return `Started ${when}${st.step ? `, at "${st.step}"` : ""}. If nothing is installing now, the installation was interrupted there. The doctor also reports this.`;
  if (st.aborted)
    return `Started ${when}. Stopped during "${st.step}"${st.failed_command ? `: ${st.failed_command} failed (exit ${st.exit})` : ""}. The steps after it were not done.`;
  return `Started ${when} (${st.args || "no options"}). Finished${n ? ` with ${n} problem${n === 1 ? "" : "s"}: ${st.problems.join(", ")}` : " with no problems"}.`;
}

// What to do about a finding of the box doctor (and the update doctor): its repair buttons, its setting's choices, the
// place to go and the commands it names, and its words. A fine finding says nothing more.
// A setting's choices (actions with a group): one row of chips each, the current one selected, shown
// whatever the finding's state, since a setting is worth seeing when all is well too.
function healthChips(finding, busy) {
  const groups = new Map();
  (finding.actions || [])
    .filter((action) => action.group)
    .forEach((action) => groups.set(action.group, [...(groups.get(action.group) || []), action]));
  return [...groups].map(([label, choices]) =>
    el(
      "div",
      { className: "aw-field" },
      el("span", { className: "aw-label", textContent: label }),
      el(
        "div",
        { className: "chip-group", role: "group", "aria-label": label },
        ...choices.map((choice) => {
          const b = el("button", {
            type: "button",
            className: "chip" + (choice.on ? " selected" : ""),
            textContent: choice.label,
            disabled: busy,
            onclick: () => {
              if (!choice.on) hlFix(finding.id, choice);
            },
          });
          b.setAttribute("aria-pressed", String(!!choice.on));
          return b;
        }),
      ),
    ),
  );
}
function healthDo(finding, busy) {
  const chips = healthChips(finding, busy);
  if (finding.status === "ok") return { how: "", controls: chips };
  const controls = [
    ...chips,
    ...(finding.actions || [])
      .filter((action) => !action.group)
      .map((action) =>
        el("button", {
          type: "button",
          className: "action-btn",
          dataset: { wait: `health:${finding.id}:${action.choice || action.label}`, helperWait: busy ? "1" : "0" },
          textContent: action.label,
          disabled: busy,
          onclick: (event) => hlFix(finding.id, action, event.currentTarget),
        }),
      ),
  ];
  // Commands of their own, the place to go named: nothing is found in the words.
  let how = finding.fix || "";
  if (finding.go) controls.push(goLink(finding.go));
  if (!how && !controls.length && !(finding.commands || []).length)
    how = "Information only.";
  return { how, controls, commands: finding.commands || [] };
}
let hlShow = "all"; // the counters double as the list's filter: all, problem, warn
let hlDrawn = ""; // what the findings were last drawn from: the same again leaves them (and a selection in them) alone

// The box at a glance, at the top: the findings' counts, the link and the radio, the last start of the box and why,
// the watchdog's last repair, and what crash watch keeps and what restarts a frozen box.
function renderGlance(data, rep) {
  const find = (id) => rep && rep.findings.find((finding) => finding.id === id);
  const first = (text) => String(text || "").split(/(?<=\.)\s/)[0];
  // A finding in a few words: its own glance (health.py), else the first sentence of what it found.
  const brief = (finding) => finding.glance || first(finding.summary);
  // Why the box last started: the reason only ("Unclean shutdown"), the explanation stays in the findings below.
  const why = (t) => {
    const reason = String(t || "")
      .replace(/^Started: /, "")
      .split(/[:.]/)[0]
      .trim();
    return reason ? reason[0].toUpperCase() + reason.slice(1) : "Started";
  };
  const w = data.watchers || {};
  const st = rep && rep.settings;
  const acc = data.accepted || {};
  const counts = rep
    ? ["problem", "warn"].map(
        (k) =>
          rep.findings.filter(
            (finding) => finding.status === k && !(k === "warn" && acc[finding.id]),
          ).length,
      )
    : null;
  const ago = (at) => {
    const seconds = Date.now() / 1000 - at;
    return seconds < 3600
      ? `${Math.max(1, Math.round(seconds / 60))} min ago`
      : seconds < 172800
        ? `${Math.round(seconds / 3600)} h ago`
        : `${Math.round(seconds / 86400)} days ago`;
  };
  const rows = [
    [
      "Health",
      !rep
        ? "Not checked yet."
        : counts[0] + counts[1]
          ? `${counts[0]} to fix, ${counts[1]} to review (below).`
          : "Nothing to fix or review.",
    ],
    [
      "Network recovery",
      find("uplink-report")
        ? brief(find("uplink-report")) +
          (w.link && w.link.cause ? ` Cause: ${w.link.cause}.` : "")
        : "The watchdog has not reported.",
    ],
    [
      "The WiFi radio",
      find("crash-radio") ? brief(find("crash-radio")) : "No radio watched.",
    ],
    [
      "Last boot",
      w.last_boot
        ? `${ago(w.last_boot.at)}: ${why(w.last_boot.text)}.`
        : "Not recorded yet.",
    ],
    [
      "Last repair",
      w.last_repair
        ? `${ago(w.last_repair.at)}: ${w.last_repair.text}`
        : "None recorded.",
    ],
    [
      "Frozen-system recovery",
      !st
        ? "Not known yet."
        : st.panic || st.watchdog
          ? `Restarts by itself (${[st.panic && "kernel panic", st.watchdog && "watchdog"].filter(Boolean).join(", ")}).`
          : "Stays stopped until someone restarts it.",
    ],
    [
      "Snapshot interval",
      !st ? "Not known yet." : st.snapshots ? "Every 30 s." : "Disabled.",
    ],
    ["Status light", find("led") ? brief(find("led")) : "Not checked yet."],
    [
      "SD card writes",
      (lastBox && cardRate(lastBox.system)) || "Not known yet.",
    ],
  ];
  const key = JSON.stringify(rows);
  if (hl.glance.dataset.key === key) return; // the same again: left alone, a selection in it too
  hl.glance.dataset.key = key;
  hl.glance.replaceChildren(
    ...rows.flatMap(([k, v]) => [
      el("dt", { textContent: k }),
      el("dd", { textContent: v }),
    ]),
  );
}

// Settings the root helper applies, as a section: each a row of choices; Save sends the changes to the root helper
// one after another, says what waits, then what was done, and looks again so the page shows them as they are. A
// question an option carries is asked once, at Save, with any other. Two of them: the Box doctor's own settings
// (Automatic recovery) and the system's write settings (SD card writes), each from its groups in the report.
function doctorSection({ id, label, prefix, groupsEl, footEl, noteEl, groupsOf, empty }) {
  let hsGroups = [],
    hsFrom = "",
    hsSaving = null;
  const docSec = AW.section({
    id,
    label,
    saved: null,
    warn: (c) => {
      const asks = Object.entries(c)
        .map(([k, v]) => {
          const g = hsGroups.find((x) => x.key === k);
          const o = g && g.options.find((x) => x.value === v);
          return o && o.confirm;
        })
        .filter(Boolean);
      return asks.length ? asks.join(" ") : null;
    },
    save: (c) => doctorSave(c),
    onChange: () => drawDoctorGroups(),
  });
  footEl.append(docSec.foot, docSec.reason);
  function drawDoctorGroups() {
    if (!hsGroups.length) {
      groupsEl.replaceChildren(
        el("p", {
          className: "setting-desc",
          textContent: empty,
        }),
      );
      return;
    }
    groupsEl.replaceChildren(
      ...hsGroups.map((g) => {
        const box = el("div", { id: `${prefix}-${g.key}` });
        AW.choices(
          box,
          `${prefix}-${g.key}`,
          g.options.map((o) => ({ value: o.value, title: o.label })),
          {
            value: docSec.get(g.key),
            onChange: (v) => docSec.set(g.key, v, true),
          },
        );
        box.setAttribute("aria-label", g.label);
        return el(
          "div",
          { className: "up-group" },
          el("span", { className: "setting-name", textContent: g.label }),
          el("p", { className: "setting-desc", textContent: g.desc }),
          box,
        );
      }),
    );
  }
  // Sent one after another; one the hub refuses stops the rest, and those already sent are still waited for and said.
  async function doctorSave(changes) {
    const ids = [];
    let failed = null;
    for (const [k, v] of Object.entries(changes)) {
      const g = hsGroups.find((x) => x.key === k);
      const o = g.options.find((x) => x.value === v);
      try {
        ids.push(
          (await postJSON("/admin/health", { action: "fix", choice: o.choice }))
            .id,
        );
      } catch (err) {
        failed = err.message;
        break;
      }
    }
    if (!ids.length) throw new Error(failed);
    const j = AW.job();
    hsSaving = { ids, failed, of: Object.keys(changes).length, job: j };
    say("Saving. Sent to the root helper.", true, noteEl);
    loadHealth();
    return j;
  }
  function renderDoctorSettings(data, rep) {
    const st = rep && rep.settings;
    hsGroups = (st && groupsOf(st)) || [];
    if (hsSaving) {
      const done = hsSaving.ids.map((id) =>
        (data.results || []).find((result) => result.id === id),
      );
      if (done.every(Boolean)) {
        const bad = done.filter((result) => !result.ok);
        const left = hsSaving.of - done.length;
        const ok = !bad.length && !hsSaving.failed;
        const text =
          (bad.length
            ? bad.map(resultSaid).join(" ")
            : `Saved: ${done.map(resultSaid).join(" ")}`) +
          (hsSaving.failed
            ? ` ${done.length} of ${hsSaving.of} changes were sent. The next change failed: ${hsSaving.failed.replace(/\.?$/, ".")} ${left} change${left === 1 ? " is" : "s are"} still selected and not saved.`
            : "");
        const j = hsSaving.job;
        hsSaving = null;
        hsFrom = "";
        say(text, ok, noteEl);
        j.done(ok, ok ? "" : text);
        hlRequest({ action: "scan" }, "scan");
      } else {
        const ahead = ((data.queue && data.queue.waiting) || []).length;
        say(
          `Saving: ${done.filter(Boolean).length} of ${done.length} done. Waiting for the root helper` +
            (data.queue && data.queue.running
              ? ` (busy with ${data.queue.running.action}${ahead ? `, ${ahead} waiting` : ""})`
              : "") +
            ".",
          true,
          noteEl,
        );
      }
    }
    // A new report: the settings as they are now; a change in progress kept over them.
    const from = JSON.stringify(hsGroups.map((g) => [g.key, g.current]));
    if (from !== hsFrom && !docSec.saving()) {
      hsFrom = from;
      docSec.update(Object.fromEntries(hsGroups.map((g) => [g.key, g.current])));
      if (!hsGroups.length) drawDoctorGroups();
    }
  }
  // The section and what is being saved, for the page tests.
  return { render: renderDoctorSettings, section: docSec, saving: () => hsSaving };
}
const doctorOwn = doctorSection({
  id: "doctor-settings",
  label: "The Box doctor's settings",
  prefix: "hs",
  groupsEl: hl.setGroups,
  footEl: hl.setFoot,
  noteEl: hl.setNote,
  groupsOf: (st) => st.groups,
  empty: "Shown after the next check.",
});
const cardSystem = doctorSection({
  id: "card-system-settings",
  label: "SD card writes: system settings",
  prefix: "cs",
  groupsEl: document.getElementById("card-sys-groups"),
  footEl: document.getElementById("card-sys-foot"),
  noteEl: document.getElementById("card-sys-note"),
  groupsOf: (st) => st.card_groups,
  empty: "Shown after the Box doctor's next check.",
});
const hardeningSettings = doctorSection({
  id: "hardening-settings",
  label: "Hardening",
  prefix: "harden",
  groupsEl: document.getElementById("hardening-groups"),
  footEl: document.getElementById("hardening-foot"),
  noteEl: document.getElementById("hardening-note"),
  groupsOf: (st) => st.hardening_groups,
  empty: "Shown after the Box doctor's next check.",
});
// USB, from the hardware status the root helper publishes: the gadget, its drive and the drive's writes,
// without waiting for a Box doctor scan. The same choices go back through the hardware action gate.
function usbHardwareGroups(hw) {
  const usb = hw && hw.usb_gadget;
  if (!usb || !usb.supported) return [];
  const onOff = (key, label, desc, current, base) => ({
    key,
    label,
    desc,
    current,
    options: [
      { value: "on", label: "On", choice: `${base}:on` },
      { value: "off", label: "Off", choice: `${base}:off` },
    ],
  });
  const groups = [
    onOff(
      "usb-gadget",
      "USB networking",
      `The box offers a network link and a serial console over its USB port: the hub at ${usb.address}. On by default on a Lyra, as a way in when the WiFi is down. Changing it makes the host disconnect and reconnect the USB device.`,
      usb.on ? "on" : "off",
      "usb-gadget",
    ),
    onOff(
      "usb-gadget-drive",
      "USB drive",
      "A USB drive made from the file drop. Read-only unless writes are on. Files added to a writable drive are copied into the file drop when it stops. A change makes the host disconnect and reconnect the drive.",
      usb.drive ? "on" : "off",
      "usb-gadget-drive",
    ),
  ];
  if (usb.drive) {
    groups.push(
      onOff(
        "usb-gadget-drive-write",
        "USB drive writes",
        "Off: the computer can read the drive but not change it. On: it can add files, which are copied into the file drop when the drive stops. Changes to existing files stay on the drive.",
        usb.drive_write ? "on" : "off",
        "usb-gadget-drive-write",
      ),
    );
  }
  return groups;
}

const usbHardware = AW.section({
  id: "usb-hardware-settings",
  label: "USB",
  saved: null,
  save: (changes) => usbHardwareSave(changes),
  onChange: () => drawUsbHardware(),
});
const usbGroupsEl = document.getElementById("usb-gadget-groups");
const usbNoteEl = document.getElementById("usb-gadget-note");
document.getElementById("usb-gadget-foot").append(usbHardware.foot, usbHardware.reason);
const usbHw = { groups: [], saving: null, from: "", seen: false };
function drawUsbHardware() {
  if (!usbHw.groups.length) {
    usbGroupsEl.replaceChildren(
      el("p", {
        className: "setting-desc",
        textContent: usbHw.seen
          ? "This box's USB port is not a device port."
          : "The hardware status is not ready yet.",
      }),
    );
    return;
  }
  usbGroupsEl.replaceChildren(
    ...usbHw.groups.map((g) => {
      const box = el("div", { id: `usb-${g.key}` });
      AW.choices(
        box,
        `usb-${g.key}`,
        g.options.map((o) => ({ value: o.value, title: o.label })),
        {
          value: usbHardware.get(g.key),
          onChange: (v) => usbHardware.set(g.key, v, true),
        },
      );
      box.setAttribute("aria-label", g.label);
      return el(
        "div",
        { className: "up-group" },
        el("span", { className: "setting-name", textContent: g.label }),
        el("p", { className: "setting-desc", textContent: g.desc }),
        box,
      );
    }),
  );
}
function renderUsbHardware(hw) {
  usbHw.seen = Boolean(hw && hw.usb_gadget);
  usbHw.groups = usbHardwareGroups(hw);
  const from = JSON.stringify(usbHw.groups.map((g) => [g.key, g.current]));
  if (from !== usbHw.from && !usbHardware.saving()) {
    usbHw.from = from;
    usbHardware.update(Object.fromEntries(usbHw.groups.map((g) => [g.key, g.current])));
    drawUsbHardware();
  }
}
if (typeof window !== "undefined") window.rkRenderUsbHardware = renderUsbHardware;
async function loadHardware() {
  try {
    renderUsbHardware(await getJSON("/admin/hardware"));
  } catch (err) {
    console.error("hardware status:", err);
    if (!usbHw.groups.length) {
      usbGroupsEl.replaceChildren(
        el("p", { className: "setting-desc", textContent: "The hardware status could not be read." }),
      );
    }
  }
}
async function usbHardwareSave(changes) {
  const ids = [];
  for (const [k, v] of Object.entries(changes)) {
    const g = usbHw.groups.find((x) => x.key === k);
    const o = g.options.find((x) => x.value === v);
    ids.push((await postJSON("/admin/hardware", { action: "set", choice: o.choice })).id);
  }
  const job = AW.job();
  usbHw.saving = { ids, job };
  say("Saving. Sent to the root helper.", true, usbNoteEl);
  waitUsbHardware();
  return job;
}
async function waitUsbHardware() {
  const saving = usbHw.saving;
  if (!saving) return;
  for (let i = 0; i < 40; i++) {
    await new Promise((resolve) => setTimeout(resolve, 500));
    let data;
    try {
      data = await getJSON("/admin/health");
    } catch (_) {
      continue;
    }
    const done = saving.ids.map((id) => (data.results || []).find((result) => result.id === id));
    if (!done.every(Boolean)) continue;
    const bad = done.filter((result) => !result.ok);
    const text = bad.length ? bad.map(resultSaid).join(" ") : `Saved: ${done.map(resultSaid).join(" ")}`;
    usbHw.saving = null;
    say(text, !bad.length, usbNoteEl);
    saving.job.done(!bad.length, bad.length ? text : "");
    loadHardware();
    return;
  }
  const text = "The USB change was not confirmed in time.";
  usbHw.saving = null;
  say(text, false, usbNoteEl);
  saving.job.done(false, text);
}
document
  .getElementById("health-search")
  .addEventListener("input", () => hlLast && renderHealth(hlLast));

let hlLast = null;
// The root helper's queue in words: its action names, as the pages that ask for them call them.
const HELPER_WORDS = {
  "health-scan": "Box doctor: refresh checks",
  "health-fix": "Box doctor",
  "kit-fetch": "Toolkit: download",
  "kit-install": "Toolkit: install",
  "kit-remove": "Toolkit: remove",
  "kit-rollback": "Toolkit: roll back",
  "kit-drop-previous": "Toolkit: remove older set",
  "kit-drop-all-previous": "Clear old rollback cache",
  "kit-status": "Refresh toolkit cache",
  "kit-keep": "Toolkit: extend installation period",
  "kit-expire": "Toolkits: remove expired installations",
  "kit-define": "Toolkit: save",
  "kit-undefine": "Toolkit: delete",
  "kit-extra": "Toolkit: extras",
  "update-check": "Updates: check",
  "update-fetch": "Updates: download",
  "update-install": "Updates: install",
  "update-force-install": "Updates: install anyway",
  "update-doctor": "Updates: run doctor",
  "update-clear-cache": "Updates: delete the cache",
  "update-poll-target": "Updates: ask for the default branch",
  "update-set-source": "Updates: change the source",
  "update-signing": "Updates: signing",
  "pkg-check": "Packages: check",
  "pkg-fetch": "Packages: download",
  "pkg-install": "Packages: install",
  "pkg-rollback": "Packages: roll back",
  "pkg-settings": "Packages: settings",
  addon: "Add-on",
  "app-install": "Apps: install",
  "app-rollback": "Apps: roll back",
  "security-scan": "Security: scan",
  "security-fix": "Security",
  "security-audit": "Security doctor",
  "security-deep-audit": "Security doctor: deep audit",
  "net-scan": "Network: scan",
  "uplink-set": "Apply watchdog settings",
  "uplink-do": "Network: manual recovery step",
  "uplink-hold": "Network: pause recovery",
  "uplink-profile": "Network: profile",
  "wifi-join": "Network: join",
  "wifi-forget": "Network: remove saved network",
  "ap-on": "Hotspot: enable",
  "ap-off": "Hotspot: disable",
  "ap-try": "Hotspot: trial",
  "ap-confirm": "Hotspot: keep settings",
  "share-set": "Guests' internet",
  "share-allow": "Guests' internet",
  service: "A service",
  password: "The password",
  access: "Who can open an app",
  "admin-gate": "The administrator sign-in",
  "admin-login": "The administrator sign-in",
  "tls-switch": "HTTPS",
  "tls-make": "HTTPS: a certificate",
  "tls-renew": "HTTPS: renew",
  "tls-import": "HTTPS: import",
  "tls-box": "HTTPS",
  "tls-admin-only": "HTTPS",
  "usb-scan": "USB drive: scan",
  "usb-import": "USB drive: import",
  "usb-export": "USB drive: export",
  "usb-export-many": "USB drive: export",
  "usb-kit-import": "Import toolkit from USB drive",
  "usb-kit-export": "Export toolkit to USB drive",
  "offline-kit": "Backup: an offline kit",
  "content-export": "Backup: content export",
  "backup-image": "Backup: image",
};
const helperWords = (result) =>
  `${HELPER_WORDS[result.action] || result.action.replace(/-/g, " ")}${result.detail ? ` (${result.detail})` : ""}`;
const spanOf = (secs) =>
  ago(secs).replace(/ ago$/, "").replace("just now", "under a minute");
function renderHelperQueue(q) {
  const run = document.getElementById("hq-running"),
    wait = document.getElementById("hq-waiting");
  const doneFold = document.getElementById("hq-done-fold"),
    done = document.getElementById("hq-done");
  if (!run || !q) return;
  run.textContent = q.running
    ? `Running: ${helperWords(q.running)}${q.running.for != null ? `, for ${spanOf(q.running.for)}` : ""}.`
    : (q.waiting || []).length
      ? "Starting the next job."
      : "Nothing running.";
  wait.hidden = !(q.waiting || []).length;
  wait.replaceChildren(
    ...(q.waiting || []).map((w) =>
      el("li", {
        textContent: `${helperWords(w)}: waiting ${spanOf(w.waited || 0)}`,
      }),
    ),
  );
  doneFold.hidden = !(q.done || []).length;
  done.replaceChildren(
    ...(q.done || []).map((result) =>
      el("li", {
        className: result.ok ? "" : "bad",
        textContent: `${result.ok ? "✓" : "✗"} ${result.ago != null ? ago(result.ago) : ""}: ${resultSaid(result)}`,
      }),
    ),
  );
}
// SD card writes (cardhistory.py): the rate and what it means for the card, writes per day, by service, and
// before and after each change of a write setting.
const CARD_SETTING_NAMES = { card_writes: "Card write level" };
function cardSettingText(key, value) {
  const stop = key === "card_writes" && CARD_STOPS.find((c) => c[0] === value);
  return stop ? stop[1] : String(value);
}
function cardBar(share) {
  const bar = el("span");
  bar.style.width = `${Math.round(share * 100)}%`; // set as a property: the page's policy allows no style attribute
  return bar;
}
function renderCardHistory(ch) {
  const rateEl = document.getElementById("health-card-rate");
  if (!rateEl) return;
  ch = ch || { days: [], week_units: [], changes: [] };
  const days = ch.days || [];
  const perDay =
    ch.last_day != null && ch.last_day_hours >= 20
      ? ch.last_day
      : days.length > 1
        ? days.slice(0, -1).reduce((a, d) => a + d.card, 0) / (days.length - 1)
        : null;
  if (perDay == null) {
    rateEl.textContent =
      "The box records its card writes once an hour. The first figures show after a day.";
  } else {
    const yearly = ch.card_size ? (perDay * 365) / ch.card_size : null;
    rateEl.textContent =
      `About ${size(perDay)} a day is written to the SD card.` +
      (yearly
        ? ` At this rate, a year writes the whole card about ${yearly < 10 ? yearly.toFixed(1) : Math.round(yearly)} times.`
        : "");
  }
  const most = Math.max(1, ...days.map((d) => d.card));
  document.getElementById("health-card-days").replaceChildren(
    ...days
      .slice(-30)
      .reverse()
      .map((d) =>
        el(
          "tr",
          {},
          el("td", { textContent: d.day }),
          el("td", { textContent: size(d.card) }),
          el("td", { className: "card-day-bar" }, cardBar(d.card / most)),
          el("td", {
            className: "setting-desc",
            textContent:
              d.mem_min != null ? `Memory available, lowest: ${size(d.mem_min)}` : "",
          }),
        ),
      ),
  );
  const note = document.getElementById("health-card-units-note");
  note.hidden = !!ch.accounting;
  note.textContent = ch.accounting
    ? ""
    : "Writes by service need per-service I/O accounting. The Box doctor offers to switch it on.";
  document
    .getElementById("health-card-units")
    .replaceChildren(
      ...(ch.week_units || []).map(([unit, bytes]) =>
        el("tr", {}, el("td", { textContent: unit }), el("td", { textContent: size(bytes) })),
      ),
    );
  const changes = ch.changes || [];
  document.getElementById("health-card-changes").replaceChildren(
    ...(changes.length
      ? changes
          .slice()
          .reverse()
          .map((c) => {
            const what = Object.keys(c.to)
              .filter((k) => c.to[k] !== c.from[k])
              .map(
                (k) =>
                  `${CARD_SETTING_NAMES[k] || k}: ${cardSettingText(k, c.from[k])} → ${cardSettingText(k, c.to[k])}`,
              )
              .join("; ");
            const effect =
              c.before != null && c.after != null
                ? `${size(c.before)} a day before, ${size(c.after)} after (${c.after <= c.before ? "−" : "+"}${Math.round((Math.abs(c.after - c.before) / Math.max(1, c.before)) * 100)} %).`
                : "Measuring: the effect shows once 24 hours before and after are recorded.";
            return el("li", { textContent: `${new Date(c.at * 1000).toLocaleString()}: ${what}. ${effect}` });
          })
      : [el("li", { className: "setting-desc", textContent: "No setting has changed in the last 30 days." })]),
  );
}

function renderHealth(data) {
  data = AW.localise(data); // the report's messages said once, in the reader's language
  hlLast = data;
  renderHelperQueue(data.queue);
  secRepairFollow(data);
  const h = data.helper || {};
  // The watchdog's escalations (ladder-chart.js), drawn again only when the record changed.
  const lad = document.getElementById("health-ladder");
  const ladKey =
    JSON.stringify((data.ladder || []).slice(-1)) +
    (data.ladder || []).length +
    JSON.stringify(data.ladder_gaps || []);
  if (lad && typeof LadderChart !== "undefined" && lad.dataset.key !== ladKey) {
    lad.dataset.key = ladKey;
    LadderChart.render(lad, data.ladder || [], { gaps: data.ladder_gaps });
  }
  renderCardHistory(data.card_history);
  hl.banner.hidden = !h.stuck;
  if (h.stuck) {
    hl.bannerDetail.textContent = `${h.waiting} request${h.waiting === 1 ? " is" : "s are"} waiting, the oldest for ${minutes(h.oldest)}.`;
    hl.bannerCmds.textContent = h.commands.join("\n");
  }
  // The busy spells of the last week, so that patterns in false alarms show.
  const bl = h.busy_log;
  hl.busyLog.hidden = !bl;
  if (bl) {
    hl.busyLog.textContent =
      `The root helper kept requests waiting ${bl.count} time${bl.count === 1 ? "" : "s"} this week while busy ` +
      `(longest wait: ${minutes(bl.longest_wait)}). Most often it was busy running ${bl.commonest} (${bl.commonest_n}×). ` +
      `The log is helper-busy.json in the state folder of the hub server.`;
  }
  // Busy, not stuck: an earlier job (a toolkit's download, an update) is still running; the rest wait their turn.
  hl.busyLine.hidden = !h.busy || !h.waiting;
  if (h.busy && h.waiting) {
    hl.busyLine.textContent =
      `The root helper is busy with an earlier job (for ${minutes(h.busy)}). ` +
      `${h.waiting} request${h.waiting === 1 ? " waits" : "s wait"} behind it. The helper runs them in turn.`;
  }
  const progress =
    data.progress && data.progress.action === "repair" ? data.progress : null;
  const busy = data.pending > 0 || !!hlWaiting || !!progress;
  if (hlWaiting) {
    const done = (data.results || []).find((result) => result.id === hlWaiting.id);
    if (done) {
      hlNote = { fid: hlWaiting.fid, text: resultSaid(done), ok: done.ok };
      if (hlWaiting.onDone) hlWaiting.onDone(done.ok, resultSaid(done));
      clearWait(hlWaiting);
      hlWaiting = null;
      return renderHealth(data);
    }
  }
  const rep = data.report;
  renderClockSources(rep && rep.clock, busy || h.stuck);
  // A review finding the owner accepted (data.accepted, by id) leaves the counts and the open list; one that has
  // become a problem shows again whatever was accepted.
  const acc = data.accepted || {};
  const accepted = (finding) => finding.status === "warn" && !!acc[finding.id];
  renderGlance(data, rep);
  doctorOwn.render(data, rep);
  cardSystem.render(data, rep);
  hardeningSettings.render(data, rep);
  const all = rep
    ? [...rep.findings].sort((left, right) => RANK[left.status] - RANK[right.status])
    : [];
  const shown = new Set(all.map((finding) => finding.id));
  const noteUnder = (fid) =>
    hlNote && hlNote.fid === fid
      ? el("span", {
          className: `setting-desc action-note${hlNote.ok ? "" : " bad"}`,
          role: "status",
          textContent: hlNote.text,
        })
      : null;
  // One shape for every finding, as the security doctor's: a status word,
  // what it is, and one thing to do (its repair buttons, the place it is changed, a command to copy).
  const item = (finding) => {
    const remedy = healthDo(finding, busy || h.stuck);
    const on = accepted(finding);
    return findingRow({
      id: `hl-${finding.id}`,
      state: on ? "accepted" : finding.status,
      title: finding.title,
      ...findingParts(finding),
      how: remedy.how,
      commands: finding.status === "ok" ? [] : remedy.commands,
      controls: remedy.controls,
      note: noteUnder(finding.id),
      accept:
        finding.status === "warn"
          ? {
              key: finding.id,
              title: finding.title,
              on,
              act: hlAccept,
              label: "Accept",
              hint: "Accepting leaves it as it is and takes it out of the review count. It moves to Accepted. The doctor shows it again if it becomes a problem.",
            }
          : null,
    });
  };
  const needle = hl.search.value.trim().toLowerCase();
  const match = (finding) =>
    !needle ||
    [
      finding.title,
      finding.summary,
      finding.why,
      ...(finding.notes || []),
      ...(finding.evidence || []),
      finding.fix,
    ]
      .filter(Boolean)
      .join(" ")
      .toLowerCase()
      .includes(needle);
  const services = all;
  const counts = {
    problem: services.filter((service) => service.status === "problem").length,
    warn: services.filter((service) => service.status === "warn" && !accepted(service)).length,
  };
  hl.summary.replaceChildren(
    ...(!rep
      ? []
      : [
          [
            "all",
            counts.problem + counts.warn,
            "all",
            counts.problem ? "problem" : counts.warn ? "warn" : "ok",
          ],
          [
            "problem",
            counts.problem,
            "to fix",
            counts.problem ? "problem" : "ok",
          ],
          ["warn", counts.warn, "to review", counts.warn ? "warn" : "ok"],
        ].map(([key, n, word, st]) => {
          const b = el(
            "button",
            {
              type: "button",
              className: `sec-count sec-count-${st}${hlShow === key ? " active" : ""}`,
              onclick: () => {
                hlShow = key;
                renderHealth(data);
              },
            },
            el("strong", { textContent: String(n) }),
            ` ${word}`,
          );
          b.setAttribute("aria-pressed", String(hlShow === key));
          return b;
        })),
  );
  const open = services.filter(
    (service) =>
      service.status !== "ok" &&
      service.status !== "note" &&
      !accepted(service) &&
      match(service) &&
      (hlShow === "all" || service.status === hlShow),
  );
  // Redrawn only when what they show has changed: a poll that brings the same leaves a selection in them alone.
  const drawn = JSON.stringify([
    rep && rep.at,
    all,
    busy,
    h.stuck,
    hlNote,
    hlShow,
    needle,
    acc,
  ]);
  const redraw = drawn !== hlDrawn;
  hlDrawn = drawn;
  if (redraw) hl.findings.replaceChildren(...open.map(item));
  hl.empty.hidden = !rep || open.length > 0;
  hl.empty.textContent =
    counts.problem + counts.warn
      ? "Nothing matches."
      : "Nothing to fix or review.";
  // Accepted first, then what passed: both folded under one heading.
  const fine = [
    ...services.filter((service) => accepted(service) && match(service)),
    ...services.filter((service) => service.status === "ok" && match(service)),
  ];
  hl.fineFold.hidden = !fine.length;
  hl.fineCount.textContent = `(${fine.length})`;
  if (redraw) hl.fine.replaceChildren(...fine.map(item));
  const notes = services.filter((service) => service.status === "note" && match(service));
  hl.noteFold.hidden = !notes.length;
  hl.noteCount.textContent = `(${notes.length})`;
  if (redraw) hl.notes.replaceChildren(...notes.map(item));
  const loose =
    hlNote &&
    (hlNote.fid === "scan" ||
      hlNote.fid === "clock-scan" ||
      !shown.has(hlNote.fid))
      ? hlNote
      : null;
  const inClock =
    loose &&
    (loose.fid === "clock-scan" ||
      (!shown.has(loose.fid) && /^(rtc|clock)/.test(loose.fid)));
  say(loose && !inClock ? loose.text : "", loose ? loose.ok : true, hl.note);
  say(inClock ? loose.text : "", loose ? loose.ok : true, hl.clockNote);
  hl.when.textContent = rep
    ? `Last checked ${new Date(rep.at * 1000).toLocaleString()}${agoText(rep.at)}.` +
      (busy ? " Working…" : "")
    : busy
      ? "Checking…"
      : "Not checked yet.";
  hl.clockWhen.textContent = hl.when.textContent;
  hl.scan.disabled = hl.clockScan.disabled = busy || h.stuck;
  hl.progress.hidden = !progress;
  if (progress) {
    const steps = Math.max(progress.steps, progress.step, 1);
    hl.bar.value = Math.min(Math.max(progress.step - 1, 0) / steps, 1);
    hl.step.textContent = `Running the installer again, step ${Math.max(progress.step, 1)} of ${progress.estimate ? "about " : ""}${steps}${progress.label ? ` — ${said(progress.label)}` : ""}.`;
  }
  hl.install.textContent = installText(data.install);
  // A cut-off or troubled install is no history to fold away: shown open.
  const inst = data.install;
  if (inst && (inst.running || inst.aborted || (inst.problems || []).length))
    document.getElementById("health-install-fold").open = true;
  hl.log.textContent = (data.log || []).join("\n");
  hl.output.hidden = !(data.log || []).length;
  const problems = all.filter((finding) => finding.status === "problem").length;
  badge("health", h.stuck ? "!" : problems ? String(problems) : "");
  showWait(hlWaiting);
  showWait(secRepair);
  markHelperWait(document.getElementById("health"), busy || h.stuck);

  const stale = !rep || Date.now() / 1000 - rep.at > 15 * 60;
  const here = paneShown("health") || paneShown("clock");
  if (stale && !busy && !hlAsked && !h.stuck && here) {
    hlAsked = true;
    hlRequest({ action: "scan" }, paneShown("clock") ? "clock-scan" : "scan");
    return;
  }
  clearTimeout(hlPoll);
  hlPoll = setTimeout(loadHealth, busy ? 2000 : here ? 15000 : 30000);
}

// Accept a review finding (or take it back): the hub keeps the list; the page draws it again at once.
async function hlAccept(key, title, yes) {
  try {
    const reply = await postJSON("/admin/health", {
      action: yes ? "accept" : "unaccept",
      key,
      title,
    });
    hlNote = {
      fid: key,
      text: yes
        ? "Accepted. It is under Passed and accepted, below."
        : "Reopened. It is in the review list again.",
      ok: true,
    };
    if (hlLast) renderHealth({ ...hlLast, accepted: reply.accepted || {} });
  } catch (error) {
    hlNote = { fid: key, text: error.message, ok: false };
    if (hlLast) renderHealth(hlLast);
  }
}

async function loadHealth() {
  try {
    renderHealth(await getJSON("/admin/health"));
  } catch (err) {
    console.error("health pane:", err);
    hl.when.textContent = "Could not read the health report.";
    clearTimeout(hlPoll);
    hlPoll = setTimeout(loadHealth, 30000);
  }
}

// What each time source is doing now, as a short statement (clock.py's mark: chronyc's * + - x ~ ?, or timesyncd's
// one server in use), and its pill. A source chosen but not seen at all says why, by kind.
const CLOCK_MARK = {
  selected: ["ok", "Sets the time"],
  combined: ["ok", "Helps set the time"],
  spare: ["ok", "Standing by"],
  standby: ["ok", "Standing by"],
  disagrees: ["warn", "Disagrees with the others"],
  unsteady: ["warn", "Too unsteady to use"],
  silent: ["problem", "No answer"],
};
const CLOCK_MISSING = {
  gps: "No receiver",
  module: "Not running",
  local: "Never heard",
  pool: "Never heard",
};
const CLOCK_NAMES = {
  gps: "GPS",
  local: "A server on the local network",
  pool: "The internet's pool",
  module: "The hardware clock",
};
// A source's offset and when it was last heard, in a few words ("1.2 ms out, heard 12 s ago").
function clockDetail(source) {
  if (!source || source.ago == null) return "";
  const off = Math.abs(source.offset || 0);
  const out =
    off < 0.001
      ? `${Math.round(off * 1e6)} µs out`
      : off < 1
        ? `${(off * 1000).toFixed(1)} ms out`
        : `${off.toFixed(1)} s out`;
  const ago =
    source.ago < 120
      ? `${source.ago} s`
      : source.ago < 7200
        ? `${Math.round(source.ago / 60)} min`
        : `${Math.round(source.ago / 3600)} h`;
  return `${out}, heard ${ago} ago`;
}
// What the hotspot is given now, and from where (chrony's tracking): a guest's device, or another box, can tell a
// good time from a weak one by its stratum. The hardware clock alone is served as stratum 11 (clock.py), and a box
// that is not synchronised serves nothing a device accepts.
function servedNow(c) {
  const tr = c.tracking;
  if (!tr.synced)
    return "Served now: nothing a device accepts. The box's own time is not synchronised, and it says so.";
  const from =
    tr.ref === "GPS" || tr.ref === "PPS"
      ? "GPS"
      : tr.ref === "RTC"
        ? hardwareName(c.hardware) || "the hardware clock"
        : tr.ref === c.local
          ? `the server ${c.local}`
          : `a time server (${tr.ref})`;
  return tr.ref === "RTC"
    ? `Served now: the time from ${from} alone, as stratum ${tr.stratum}. That marks it as a weak source: devices and other boxes rank it below any network or GPS time.`
    : `Served now: the time from ${from}, as stratum ${tr.stratum}.`;
}
// The hardware clock: what keeps the time while the box is off, named for what it is.
function hardwareName(hw) {
  if (!hw || hw.kind === "none") return "";
  return hw.kind === "module"
    ? `the external ${hw.chip} on I2C bus ${hw.bus}, at ${hw.addr}`
    : `the inbuilt clock${hw.name ? ` (${hw.name})` : ""}`;
}
function renderClockHw(c) {
  const box = document.getElementById("clock-hw");
  if (!box || !c) return;
  const hw = c.hardware || { kind: "none" };
  const name = hardwareName(hw);
  const words =
    hw.kind === "module"
      ? `It keeps the time while the box is off, and sets the box's clock at boot. ${hw.by === "found" ? "The box found it and set it up by itself." : ""}`
      : hw.kind === "board"
        ? "It keeps the time while the box is off, and sets the box's clock at boot."
        : "None: the box keeps no time while it is off. An external clock on I2C (a DS3231, an RV-8803, an RX8130) keeps it. The box looks for one now and then, and sets up one that it finds.";
  box.replaceChildren(
    el(
      "div",
      { className: "aw-field" },
      el("span", { className: "aw-label", textContent: "Hardware clock" }),
      el("span", {
        className: "output-value",
        textContent: name ? name[0].toUpperCase() + name.slice(1) : "None",
      }),
      el("small", { className: "setting-desc", textContent: words.trim() }),
    ),
  );
}
// The clock's sources as a section: its value the choice (service, the sources on or off, the local server, serving
// the hotspot, and the order). The page's polls redraw the states, and a draft is kept over a saved choice that changes.
let clkLast = null;
const CLOCK_ORDER = ["gps", "local", "pool", "module"];
const clkSec = AW.section({
  id: "clock-sources",
  label: "Time sources",
  saved: null,
  why: (c, v) =>
    v.local_on && !v.local
      ? "Type the local server's address, or switch it off."
      : !v.pool && !v.gps && !v.module && !(v.local_on && v.local)
        ? "Select at least one source: with none, nothing sets the clock."
        : null,
  warn: (c, v) => clockWarn(v, clkLast.c),
  save: (c, v) => {
    const j = AW.job();
    hlRequest(
      {
        action: "fix",
        choice: `clock-sources:${v.service}:${v.pool ? 1 : 0}:${v.gps ? 1 : 0}:${v.module ? 1 : 0}:${v.serve ? 1 : 0}:${(v.local_on && v.local) || "-"}:${v.order.join(",")}`,
      },
      "clock-sources",
      j.done,
    );
    return j;
  },
  onChange: () => clkLast && renderClockSources(clkLast.c, clkLast.busy, true),
});
function renderClockSources(c, busy, own) {
  const box = document.getElementById("clock-sources");
  if (!box) return;
  renderClockHw(c);
  if (!c) {
    box.replaceChildren(
      el("p", { className: "setting-desc", textContent: "Not checked yet." }),
    );
    return;
  }
  clkLast = { c, busy };
  if (
    !own &&
    clkSec.dirty() &&
    box.contains(document.activeElement) &&
    document.activeElement.tagName === "INPUT"
  )
    return; // typing: left alone
  // What is saved: the choice made here, else the system's default service as it runs (its servers its own).
  const saved = {
    service: c.service || (c.daemon === "chrony" ? "chrony" : "image"),
    pool: c.service ? !!c.pool : true,
    gps: !!c.gps,
    module: !!c.module,
    serve: !!c.serve,
    local_on: !!c.local,
    local: c.local || "",
    order: (c.order && c.order.length ? c.order : CLOCK_ORDER).slice(),
  };
  // The saved choice, when it changes: the section draws this again (onChange) with a draft kept over it.
  if (
    !clkSec.saving() &&
    (!clkSec.loaded() ||
      JSON.stringify(saved) !==
        JSON.stringify(
          Object.fromEntries(
            Object.keys(saved).map((k) => [k, clkSec.savedValue(k)]),
          ),
        ))
  )
    return clkSec.update(saved);
  const values = clkSec.values();
  const chrony = values.service === "chrony";
  const set = (k, v) => {
    if (k === "service" && v === "image") {
      clkSec.set("gps", false, true);
      clkSec.set("module", false, true);
      clkSec.set("serve", false, true);
    }
    clkSec.set(k, v);
  };
  const states = Object.fromEntries((c.sources || []).map((s) => [s.source, s]));
  // Why a source can't be chosen here, or null.
  const why = {
    gps: chrony ? null : "Only with chrony.",
    module: !chrony
      ? "With the system's default service, the hardware clock sets the time at boot only."
      : !c.module_ready
        ? c.hardware && c.hardware.kind === "board"
          ? "chrony cannot read the inbuilt clock. It sets the time at boot."
          : "No external clock is set up."
        : null,
    local: null,
    pool: null,
  };
  // What each source is, under its name.
  const what = {
    gps: chrony
      ? `${c.gps_device ? "A receiver is connected." : "No receiver is connected now: connect one on USB or the UART."} Selecting GPS installs the GPS time toolkit (gpsd).`
      : "",
    module: c.module_ready
      ? `${hardwareName(c.hardware)[0].toUpperCase()}${hardwareName(c.hardware).slice(1)}, read every 4 s. It counts whole seconds.`
      : "",
    local: "A router or another box on the same network that serves the time.",
    pool: "Public time servers (pool.ntp.org). Needs the internet.",
  };
  const move = (key, step) => {
    const order = values.order.slice();
    const i = order.indexOf(key);
    const j = i + step;
    if (j < 0 || j >= order.length) return;
    [order[i], order[j]] = [order[j], order[i]];
    clkSec.set("order", order);
  };
  const on = (key) => (key === "local" ? !!values.local_on : !!values[key]);
  const row = (key, i) => {
    const off = busy || clkSec.disabled();
    const up = el("button", {
      type: "button",
      className: "action-btn small",
      textContent: "↑",
      disabled: off || i === 0,
      onclick: () => move(key, -1),
    });
    up.setAttribute("aria-label", `Move ${CLOCK_NAMES[key]} up`);
    const down = el("button", {
      type: "button",
      className: "action-btn small",
      textContent: "↓",
      disabled: off || i === values.order.length - 1,
      onclick: () => move(key, 1),
    });
    down.setAttribute("aria-label", `Move ${CLOCK_NAMES[key]} down`);
    const control =
      key === "local"
        ? AW.onOffChips(CLOCK_NAMES[key], !!values.local_on, off, (v) => set("local_on", v))
        : AW.onOffChips(CLOCK_NAMES[key], !!values[key], off || !!why[key], (v) => set(key, v));
    // The local server's address, under its switch while it is On.
    let address = null;
    if (key === "local" && values.local_on) {
      address = el("input", {
        type: "text",
        value: values.local,
        placeholder: "e.g. 192.168.1.1",
        size: 24,
        disabled: off,
        "aria-label": "The local time server's address",
      });
      address.addEventListener("input", () =>
        clkSec.set("local", address.value.trim(), true),
      );
    }
    // Its state now, only for a source chosen and saved as chosen (a draft's has none yet).
    const st = on(key) && states[key];
    const [pill, word] = st
      ? st.mark
        ? CLOCK_MARK[st.mark] || ["ok", st.mark]
        : ["warn", CLOCK_MISSING[key]]
      : [null, null];
    return el(
      "div",
      { className: "aw-field clock-source" },
      el(
        "span",
        { className: "clock-name" },
        el("span", { className: "clock-move" }, up, down),
        el("span", { className: "aw-label", textContent: `${i + 1}. ${CLOCK_NAMES[key]}` }),
      ),
      control,
      pill
        ? el(
            "span",
            { className: "clock-now" },
            el("span", { className: `fstate fstate-${pill}`, textContent: word }),
            clockDetail(st)
              ? el("small", { className: "setting-desc", textContent: ` ${clockDetail(st)}` })
              : null,
          )
        : null,
      address ? el("span", { className: "clock-address" }, address) : null,
      el("small", {
        className: "setting-desc clock-what",
        textContent: why[key] || what[key],
      }),
    );
  };
  const imageName =
    c.daemon === "chrony" && !c.service ? "chrony" : "systemd-timesyncd";
  // Restore: an action, at once.
  const footBox = el(
    "div",
    { className: "library-buttons" },
    ...(c.changed
      ? [
          actionButton(
            "Restore the system's defaults",
            () => {
              clkSec.discard();
              hlRequest({ action: "fix", choice: "clock-undo" }, "clock-sources");
            },
            { disabled: busy },
          ),
        ]
      : []),
  );
  const serve = el(
    "div",
    { className: "aw-field" },
    el("span", { className: "aw-label", textContent: "Serve the time to the hotspot" }),
    AW.onOffChips("Serve the time to the hotspot", !!values.serve, busy || clkSec.disabled() || !chrony, (v) => set("serve", v)),
    el("small", {
      className: "setting-desc",
      textContent: chrony
        ? "Guests' devices can ask the box for the time (NTP). The hotspot firewall opens UDP port 123 to guests while this is on."
        : "Only with chrony.",
    }),
    chrony && c.serve && c.tracking
      ? el("small", { className: "setting-desc clock-served", textContent: servedNow(c) })
      : null,
  );
  box.replaceChildren(
    chipRow(
      "Time service",
      [
        ["chrony", "chrony (recommended)"],
        ["image", `The system's default (${imageName})`],
      ],
      values.service,
      (v) => set("service", v),
      () => busy,
    ),
    el("p", {
      className: "setting-desc",
      textContent: chrony
        ? "chrony asks every source selected, prefers the first one while it answers well, and falls back on the others. Selecting it installs chrony and removes systemd-timesyncd. Restore puts them back."
        : "The time service the system came with. It asks the servers in this order, one at a time, and cannot use GPS or the hardware clock as a source.",
    }),
    el("p", { className: "setting-desc clock-order-head", textContent: "Sources, the most trusted first:" }),
    ...values.order.map(row),
    serve,
    clkSec.foot,
    clkSec.reason,
    footBox,
  );
}
// The one question at Save: what the choice installs, removes or opens.
// What a change of the clock's sources does, beside Save: what is installed or removed, and what opens.
function clockWarn(cur, c) {
  const words = [];
  if (cur.service === "chrony" && !c.chrony_installed)
    words.push("chrony is installed and systemd-timesyncd removed");
  if (cur.service === "image" && c.service === "chrony")
    words.push(
      "chrony is removed if this page installed it, and systemd-timesyncd installed again",
    );
  if (cur.gps && !c.gps) words.push("the GPS time toolkit (gpsd) is installed");
  if (cur.serve && !c.serve)
    words.push(
      "the box answers time requests from the hotspot, and its firewall opens UDP port 123 to guests",
    );
  if (!cur.serve && c.serve)
    words.push("the hotspot firewall closes UDP port 123 again");
  const what = [
    cur.gps ? "GPS" : "",
    cur.module ? "the hardware clock" : "",
    cur.local_on && cur.local ? `the server ${cur.local}` : "",
    cur.pool ? "the internet's pool" : "",
  ]
    .filter(Boolean)
    .join(", ");
  return (
    `${cur.service === "chrony" ? "chrony" : "The system's default time service"} asks ${what || "nothing"}.` +
    `${words.length ? ` On Save, ${words.join(". ")}.` : ""} Restore puts everything back as the system had it.`
  );
}

// onDone(ok, why): told whether the root helper did it, or false when the hub refused it.
// button: the action button that asked, so it can show its own wait until the answer is in.
async function hlRequest(body, fid, onDone, button) {
  const waitKey = waitKeyOf(button);
  if (button) AW.setBusy(button, true);
  try {
    hlWaiting = { id: (await postJSON("/admin/health", body)).id, fid, onDone, button, waitKey };
    hlNote = null;
  } catch (err) {
    clearWait({ button, waitKey });
    hlNote = { fid, text: err.message, ok: false };
    if (onDone) onDone(false, err.message);
  }
  loadHealth();
}

// A repair acts at once; only setting the clock from this device asks, as only the administrator can
// tell whether this device's clock is right.
async function hlFix(fid, action, button) {
  let choice = action.choice;
  let ask = null;
  if (choice === "clock-set") {
    // This device's clock, read at the moment of the click: the box has none it can trust.
    const now = new Date();
    choice = `clock-set:${Math.round(now.getTime() / 1000)}`;
    ask = `Set the box clock to ${now.toLocaleString()} (the time of this device)? Do this only if the clock of this device is correct.`;
  }
  if (ask && !(await AW.confirmHere(ask, { anchor: button, label: "Set the clock" }))) return;
  hlRequest({ action: "fix", choice }, fid, null, button);
}

hl.scan.addEventListener("click", (event) =>
  hlRequest({ action: "scan" }, "scan", null, event.currentTarget),
);
hl.clockScan.addEventListener("click", (event) =>
  hlRequest({ action: "fix", choice: "rtc-look" }, "clock-scan", null, event.currentTarget),
);
window.addEventListener("hashchange", () => {
  if (paneShown("health") || paneShown("clock")) loadHealth();
  if (paneShown("usb")) loadHardware();
});
loadHealth();
loadHardware();

// --- network ---------------------------------------------------------------------------
// The root helper's inventory of the box's networking (netinv.py), and the uplink watchdog
// (uplink.py): its report, its two levels and any custom values. Answers go under the button
// that asked. The form is filled from the watchdog's report only while nobody is editing it.
const net = {
  when: document.getElementById("net-when"),
  scan: document.getElementById("net-scan"),
  scanNote: document.getElementById("net-scan-note"),
  devices: document.getElementById("net-devices"),
  hazards: document.getElementById("net-hazards"),
  status: document.getElementById("up-status"),
  pace: document.getElementById("up-pace"),
  reach: document.getElementById("up-reach"),
  guests: document.getElementById("up-guests"),
  wedge: document.getElementById("up-wedge"),
  retry: document.getElementById("up-retry"),
  giveUp: document.getElementById("up-giveup"),
  sens: document.getElementById("up-sens"),
  roaming: document.getElementById("up-roaming"),
  lockAps: document.getElementById("up-lock-aps"),
  ignoreRoams: document.getElementById("up-ignore-roams"),
  sensSays: document.getElementById("up-sens-says"),
  will: document.getElementById("up-will"),
  watchRows: document.getElementById("up-watch-rows"),
  watchNew: document.getElementById("up-watchnew"),
  boxSteps: document.getElementById("up-boxsteps"),
  rebootKind: document.getElementById("up-rebootkind"),
  cable: document.getElementById("up-cable"),
  cableReach: document.getElementById("up-cablereach"),
  custom: document.getElementById("up-custom"),
  fields: document.getElementById("up-fields"),
  hold: document.getElementById("up-hold"),
  stall: document.getElementById("up-stall"),
  unhold: document.getElementById("up-unhold"),
  note: document.getElementById("up-note"),
  profile: document.getElementById("up-profile"),
  handover: document.getElementById("net-handover"),
  defaults: document.getElementById("net-defaults"),
  defaultsNote: document.getElementById("net-defaults-note"),
  events: document.getElementById("up-events"),
};
const UP_FIELDS = [
  ["check", "Check interval (s)"],
  ["window", "Failure-count window (s)"],
  ["steps.reconnect", "Reconnect after (s)"],
  ["steps.restart", "Restart network service after (s)"],
  ["steps.radio", "Reset radio after (s)"],
  ["steps.reboot", "Reboot after (s)"],
  ["repeat", "Reconnect again every (s)"],
  ["backoff", "Retry backoff multiplier"],
  ["max_repeat", "Maximum retry interval (s)"],
  ["relapse", "Outage grouping window (s)"],
  ["reboots_per_day", "Maximum reboots per day"],
  ["reboot_gap", "Minimum reboot interval (s)"],
];
const UP_WORDS = {};
let netData = null;
let netWaiting = null; // { id, where: 'scan' | 'up' }
let netNotes = {};
let netPoll = null;
// Network recovery as a section: its one value is the settings object readUpForm() makes from the page (the picks,
// the fields, the steps and the links watched); the page draws it, and draws the saved one again on Discard. Its
// saved value is the hub's, read back through the page the same way, so the two compare like for like.
let upChosenKey = "";
const upSec = AW.section({
  id: "net-recovery",
  label: "Network recovery",
  saved: null,
  warn: (c, v) => upWarn(v.all),
  save: () => upSave(),
  onChange: () => upShow(upSec.get("all")),
});
document.getElementById("up-foot").append(upSec.foot, upSec.reason);
// A pick or a field changed: the draft follows the page; a number that is not one says why under Save.
function upTouched() {
  try {
    upSec.set("all", readUpForm(), true);
    upSec.fail("");
  } catch (err) {
    upSec.fail(err.message);
  }
}
function upShow(all) {
  if (!netData || !all) return;
  fillUpForm(all, netData.levels);
  drawUpScope(netData.inventory);
  renderUpSteps(netData.inventory, all);
  renderUpWatch(netData.inventory, netData.uplink);
}
// The hub's saved settings, as the page reads them; the draft, if any, drawn again over them after.
function upRebase(chosen) {
  const draft = upSec.dirty() ? upSec.get("all") : null;
  upSaved = chosen;
  upChosenKey = JSON.stringify(chosen) + "|" + upScope;
  upShow(chosen);
  let norm = null;
  try {
    norm = readUpForm();
  } catch (_) {
    /* a saved value the page cannot show: left as it is */
  }
  if (draft) upShow(draft);
  if (norm) upSec.update({ all: norm });
}
// What is chosen on the page (each as radio cards), before Save: two dials, pace and reach, guests,
// a wedged driver, and the sensitivity, a number of missed checks within the pace's window.
const upPick = {
  pace: "steady",
  reach: "reboot",
  guests: "protect",
  on_wedge: "ladder",
  reboot_kind: "hardware",
  retry: "steady",
  give_up: "never",
  sensitivity: 3,
  roaming: "roam",
  lock_bssid: null,
  ignore_roams: false,
  watch_new: "all",
  box_steps: "nothing-works",
  cable_out: "wait",
  cable_reach: "reconnect",
};
const UP_GROUPS = [
  ["pace", "pace"],
  ["reach", "reach"],
  ["guests", "guests"],
  ["wedge", "on_wedge"],
  ["rebootKind", "reboot_kind"],
  ["retry", "retry"],
  ["giveUp", "give_up"],
  ["roaming", "roaming"],
  ["watchNew", "watch_new"],
  ["boxSteps", "box_steps"],
  ["cable", "cable_out"],
  ["cableReach", "cable_reach"],
];
// Each link the owner set: watched (true) or not (false); one not set follows watch_new (uplink.py watch).
let upWatch = {};
const WATCHNEW_WORDS = {
  uplink: [
    "Monitor default-route interface",
    "The watchdog monitors the interface that carries the default route of the box. It also monitors an interface that has a problem.",
  ],
  look: [
    "Report all interfaces",
    "The watchdog monitors the default-route interface. It reports problems on every other interface and takes no action on them.",
  ],
  all: [
    "Monitor all interfaces",
    "The watchdog monitors every interface except the hotspot and the USB device cable. Each interface has its own watchdog.",
  ],
  none: [
    "Do not monitor",
    "The watchdog monitors only the interfaces that you set above.",
  ],
};
const BOXSTEPS_WORDS = {
  "nothing-works": [
    "Only when no path is left",
    "Only when no link reaches the network. If the WiFi fails and the cable works, the box reconnects and resets the WiFi. It does not reboot.",
  ],
  uplink: [
    "For the default-route interface",
    "For the interface that carries the default route of the box, even when another interface works.",
  ],
  any: [
    "For any monitored interface",
    "For any monitored interface, up to the maximum action, even when another interface works.",
  ],
};
const CABLE_WORDS = {
  wait: [
    "Wait and report",
    "The box cannot repair a missing cable. It waits for the cable and reports this.",
  ],
  reconnect: [
    "Reconnect periodically",
    "The box reconnects at the pace that you set, in case the port is stuck.",
  ],
  ladder: [
    "All recovery steps",
    "Every step up to the maximum action, as for any other failure.",
  ],
};
let netAsked = false;
// Which connection the card shows: '' every connection, else one with its own pace, reach,
// sensitivity, guests and wedge choice (uplink.py per_iface); the rest is the same for all.
let upScope = "";
let upSaved = null;
const UP_PER_IFACE = [
  "pace",
  "reach",
  "sensitivity",
  "guests",
  "on_wedge",
  "retry",
  "give_up",
];
const upScopeBox = document.getElementById("up-scope");
const upScopeSays = document.getElementById("up-scope-says");
function drawUpScope(inv) {
  const links = inv
    ? [
        ...inv.radios
          .filter((radio) => radio.type === "managed")
          .map((radio) => [radio.iface, "WiFi"]),
        ...inv.wired.map((w) => [w.iface, "wired"]),
      ]
    : [];
  for (const name of Object.keys((upSaved && upSaved.per_iface) || {}))
    if (!links.some(([i]) => i === name)) links.push([name, "not here now"]);
  const key = JSON.stringify(links);
  if (upScopeBox.dataset.links !== key) {
    upScopeBox.dataset.links = key;
    upScopeBox.replaceChildren(
      el("option", { value: "", textContent: "Every connection" }),
      ...links.map(([i, kind]) =>
        el("option", { value: i, textContent: `${i} (${kind}) only` }),
      ),
    );
  }
  upScopeBox.value = upScope;
  for (const g of document.querySelectorAll("#net-watchdog-card .up-box-only"))
    g.hidden = !!upScope;
  const own = upScope && ((upSaved && upSaved.per_iface) || {})[upScope];
  upScopeSays.replaceChildren(
    ...(upScope
      ? [
          own
            ? `${upScope} has its own ${Object.keys(own).join(", ")}. The other settings follow every connection. `
            : `${upScope} follows the settings for every connection. A choice here becomes its own setting. `,
          own
            ? actionButton("Use default connection settings", (event) => {
                const per = { ...upSaved.per_iface };
                delete per[upScope];
                upSec.discard();
                netRequest(
                  {
                    action: "settings",
                    settings: { ...upSaved, per_iface: per },
                  },
                  "up",
                  null,
                  event.currentTarget,
                );
              }, { dataset: { wait: "net:scope:default" } })
            : null,
        ]
      : [
          "You can also set pace, maximum action, sensitivity, guest handling and driver-failure handling for one connection.",
        ]),
  );
}
upScopeBox.addEventListener("change", async (event) => {
  if (upSec.dirty() && !await AW.confirmHere("Discard the unsaved selections?", { anchor: event.currentTarget })) {
    upScopeBox.value = upScope;
    return;
  }
  upScope = upScopeBox.value;
  upSec.discard();
  if (netData && upSaved) upRebase(upSaved);
});

// The numbers a choice runs on, as uplink.effective() makes them: the pace's steps up to the reach.
function upPreset(pick, levels) {
  const presets = levels.presets,
    pace = presets.pace[pick.pace];
  const allowed = levels.steps.slice(0, levels.reach.indexOf(pick.reach));
  const eff = {
    ...presets.common,
    check: pace.check,
    window: pace.window,
    repeat: pace.repeat,
    guests: pick.guests,
    sensitivity: pick.sensitivity,
  };
  eff.steps = Object.fromEntries(
    Object.entries(pace.steps).filter(([step]) => allowed.includes(step)),
  );
  if (levels.retry && pick.retry in levels.retry)
    eff.max_repeat = levels.retry[pick.retry];
  eff.on_wedge = pick.on_wedge;
  eff.reboot_kind = pick.reboot_kind;
  eff.give_up = levels.give_up ? levels.give_up[pick.give_up] : null;
  if (!("reconnect" in eff.steps)) eff.repeat = 0;
  return eff;
}
const upGet = (obj, key) =>
  key.split(".").reduce((o, k) => (o == null ? undefined : o[k]), obj);

function buildUpFields() {
  if (net.fields.childElementCount) return;
  for (const [key, label] of UP_FIELDS) {
    let input;
    if (UP_WORDS[key]) {
      input = el(
        "select",
        {},
        el("option", { value: "", textContent: "(use the default)" }),
        ...Object.entries(UP_WORDS[key]).map(([v, t]) =>
          el("option", { value: v, textContent: t }),
        ),
      );
    } else {
      input = el("input", { type: "text", inputMode: "decimal", size: 8 });
    }
    input.dataset.key = key;
    input.addEventListener("input", () => {
      if (netData) showUpPreset(netData.levels);
      upTouched();
    });
    net.fields.append(
      el("label", {}, el("span", { textContent: label }), input),
    );
  }
}

// --- the choices in words ---------------------------------------------------------------
const cap1 = (t) => t[0].toUpperCase() + t.slice(1);
const dur = (sec) =>
  sec < 60
    ? `${sec} s`
    : sec % 3600 === 0
      ? `${sec / 3600} h`
      : `${Math.round(sec / 60)} min`;
const STEP_DOES = {
  reconnect: "reconnects",
  restart: "restarts the network service",
  radio: "resets the radio",
  reboot: "reboots",
};
// The recovery limits' titles (uplink.REACH), never the step's own name ("Radio"). On a cable, the radio step resets
// the network adapter.
const REACH_TITLE = {
  watch: "Watch only",
  reconnect: "Reconnect to the network",
  restart: "Restart the network service",
  radio: "Reset the radio",
  reboot: "Reboot",
};
const reachTitle = (n, wired) =>
  wired && n === "radio" ? "Reset the network adapter" : REACH_TITLE[n] || cap1(n);

// What a set of numbers does once the link counts as down ("What this will do").
function stepsInWords(pace) {
  const st = pace.steps || {};
  if (!Object.keys(st).length) return "only records it";
  const parts = [];
  if ("reconnect" in st) {
    let reconnect = st.reconnect
      ? `reconnects after ${dur(st.reconnect)}`
      : "reconnects at once";
    if (pace.repeat)
      reconnect +=
        `, then again every ${dur(pace.repeat)}` +
        (pace.backoff > 1 && pace.max_repeat
          ? ` (the interval grows ×${pace.backoff}, up to ${dur(pace.max_repeat)})`
          : "");
    parts.push(reconnect);
  }
  if ("restart" in st)
    parts.push(`restarts the network service after ${dur(st.restart)}`);
  if ("radio" in st) parts.push(`resets the radio after ${dur(st.radio)}`);
  parts.push(
    "reboot" in st
      ? `reboots after ${dur(st.reboot)}${pace.reboots_per_day ? ` (at most ${pace.reboots_per_day} a day)` : ""}`
      : "never reboots",
  );
  const heavy = "radio" in st || "reboot" in st || "restart" in st;
  return (
    parts.join(", ") +
    (heavy
      ? pace.guests === "ignore"
        ? ", whether or not guests are connected"
        : " (while guests are on the hotspot, it takes no step that disconnects them)"
      : "")
  );
}

// A pace's own line: when each step comes, as far as any reach goes.
function paceLine(name, levels) {
  const pace = levels.presets.pace[name];
  return (
    `First it reconnects ${pace.steps.reconnect ? `after ${dur(pace.steps.reconnect)}` : "at once"}, then again every ${dur(pace.repeat)}. ` +
    `Then it ${["restart", "radio", "reboot"].map((step) => `${STEP_DOES[step].replace("the network service", "the service")} after ${dur(pace.steps[step])}`).join(", ")}. ` +
    `Each step runs only if the maximum action includes it. It checks every ${dur(pace.check)} and counts failed checks over ${dur(pace.window)}.`
  );
}

// The sensitivity said for the pace chosen: how many checks fit its window, so a number that can
// never be reached by failed checks alone says so.
function sensLine(n, eff) {
  const fit = Math.floor(eff.window / eff.check) + 1;
  return (
    `${n} failed check${n === 1 ? "" : "s"}, or link drops, within ${dur(eff.window)} start recovery. The failures can be together or spread out. ` +
    "A lower number is more sensitive." +
    (n > fit
      ? ` Only ${fit} checks fit that window, so only link drops between the checks can reach this number.`
      : "")
  );
}

const GUEST_WORDS = {
  protect: [
    "Defer",
    "While guests are on the hotspot, the box does not reset the radio or reboot, nor restart the network service when the hotspot shares the radio. It takes the step after the guests leave.",
  ],
  ignore: [
    "Allow",
    "The box takes every step up to the maximum action, whether or not guests are connected. Guests lose the hotspot for a while.",
  ],
};
const WEDGE_WORDS = {
  ladder: [
    "Use the normal recovery steps",
    "The box shows the evidence and a button to reset the radio by hand. The recovery steps follow the pace and the maximum action.",
  ],
  radio: [
    "Reset the radio at once",
    "Reconnecting or restarting cannot repair a failed radio. The box goes straight to the radio reset, if the maximum action includes it and the box is not deferring for guests. If the radio is not back, the box resets it again after 10 minutes, after 30 minutes, and then every hour.",
  ],
  reboot: [
    "Reset the radio, then reboot",
    "The same as the previous option. The box also reboots if the radio does not return 3 minutes after the reset. This applies only if the maximum action includes a reboot. The reboot limits still apply: a maximum per day, and no reboot during a build or an update. For a driver you do not trust: the box also resets the radio, at most once an hour, when the network is in range but the box cannot join it, or the router does not answer, for 10 minutes.",
  ],
};
// How the reboot step restarts the box, where a stuck device can hold an orderly shutdown.
const REBOOT_WORDS = {
  hardware: [
    "Immediate reset",
    "The box syncs its filesystems, then resets at once without an orderly shutdown. A device stuck on the bus cannot hold this reset. Anything not yet written is lost.",
  ],
  soft: [
    "Orderly reboot",
    "The box runs its usual shutdown first. If a stuck device holds the shutdown, the hardware watchdog restarts the box after five minutes where it is armed.",
  ],
};
// The network at fault rather than the radio: reconnecting is all that helps, as often and for as long as chosen.
const RETRY_WORDS = {
  eager: [
    "Eager",
    "The box retries soon. The interval grows to at most 10 minutes. The box returns fastest when the network returns.",
  ],
  steady: ["Steady", "The interval grows to at most 1 hour."],
  sparing: [
    "Sparing",
    "The interval grows to at most 6 hours. This makes the fewest attempts. Use it for a box on a battery.",
  ],
};
const GIVEUP_STOPS = (period) =>
  `After ${period} the box stops retrying and reports it. If the network comes back by itself, the box still reconnects.`;
const GIVEUP_WORDS = {
  hour: ["An hour", GIVEUP_STOPS("an hour")],
  day: ["A day", GIVEUP_STOPS("a day")],
  week: ["A week", GIVEUP_STOPS("a week")],
  never: ["No limit", "The box retries for as long as needed, and reconnects whenever the network returns."],
};

// Roaming: from the least change to the owner's system to the most,
// each with its cost. The last two change the WiFi profile, by consent, and are undone the same way.
const ROAM_WORDS = {
  roam: [
    "Roam normally",
    "The WiFi moves between your access points when it finds a stronger one (NetworkManager background scans). Nothing on the box changes.",
    "Cost: each move briefly disconnects the box from the network. The hotspot moves with it when it shares the radio.",
  ],
  "no-scan": [
    "No background scans while the hotspot shares the radio",
    "The wpa_supplicant background scan is disabled for the network in use, so the box stays where it is. It still reconnects, perhaps to another access point, if the link is lost. This applies only while the hotspot runs on this radio.",
    "Cost: a box that moves around the house stays on a weak access point until the link drops. This changes the running WiFi settings. You can undo it here.",
  ],
  lock: [
    "Lock to one access point",
    "Your WiFi profile is held to the access point that you select below (NetworkManager BSSID). No roaming and no background scans.",
    "Cost: if that access point goes away, the box does not move to another one. The link stays down until the access point returns or you disable the lock. This changes your WiFi profile. You can undo it here.",
  ],
};
const uplinkRadio = () => {
  const inv = netData && netData.inventory;
  const up = inv && inv.uplink;
  return inv && up ? inv.radios.find((radio) => radio.iface === up.iface) : null;
};
function drawLockAps() {
  const box = net.lockAps,
    radio = uplinkRadio(),
    aps = (radio && radio.roaming && radio.roaming.aps) || [];
  box.hidden = upPick.roaming !== "lock";
  if (box.hidden) return;
  if (!upPick.lock_bssid && aps.length) upPick.lock_bssid = aps[0].bssid; // the strongest, preselected
  box.replaceChildren(
    ...(aps.length
      ? aps.map((accessPoint) => {
          const input = el("input", {
            type: "radio",
            name: "up-lock",
            value: accessPoint.bssid,
          });
          input.checked = accessPoint.bssid === upPick.lock_bssid;
          input.addEventListener("change", () =>
            upChoose({ lock_bssid: accessPoint.bssid }, netData.levels),
          );
          return el(
            "label",
            { className: "inline" },
            input,
            ` ${accessPoint.bssid}: channel ${accessPoint.channel}${accessPoint.freq ? ` (${bandOf(accessPoint.freq)})` : ""}, signal ${accessPoint.signal}%` +
              `${radio.link && radio.link.bssid === accessPoint.bssid ? " (in use now)" : ""}`,
          );
        })
      : [
          el("p", {
            className: "setting-desc",
            textContent:
              "No access points were seen for this network in the last scan. Select Refresh on Hardware, then select an access point.",
          }),
        ]),
  );
}

function willText(eff) {
  const suspects = eff.on_wedge === "reboot" && "radio" in (eff.steps || {});
  return (
    `What this will do: it checks the link every ${dur(eff.check)}. When ${eff.sensitivity} checks have failed, or the link has dropped, ` +
    `within ${dur(eff.window)}, recovery starts. It then ${stepsInWords(eff)}. ` +
    (eff.on_wedge === "reboot"
      ? "A link that keeps dropping stays in recovery until it settles, unless it only moves between access points. "
      : "A link that keeps dropping but still reaches the router is only reconnected, once. ") +
    `Outages within ${dur(eff.relapse)} of each other are one episode. A step that did not hold is not repeated while a heavier step remains. ` +
    "A reconnect after the first locks to the strongest access point. " +
    "If it can tell that the network is at fault (gone from the scan, not letting the box join, the gateway silent), it only reconnects" +
    (suspects
      ? ", with one exception: a WiFi network that is in range but does not let the box join, or whose gateway is silent, gets a radio reset after 10 minutes, at most once an hour. In that case it never reboots"
      : ". In that case it never resets the radio or reboots") +
    `${eff.give_up ? `, and it stops after ${dur(eff.give_up)}` : ", and it retries for as long as needed"}. ` +
    (eff.on_wedge === "reboot"
      ? "A failed radio is reset at once, and again until it is back. The box reboots if the radio is not back 3 minutes later."
      : eff.on_wedge === "radio"
        ? "A failed radio is reset at once, and again until it is back."
        : "A failed radio goes through the recovery steps like any outage.") +
    ("reboot" in (eff.steps || {})
      ? eff.reboot_kind === "soft"
        ? " If it reboots, it shuts down in order first; the hardware watchdog restarts it if that shutdown hangs."
        : " If it reboots, it syncs and resets at once, without an orderly shutdown."
      : "")
  );
}

// Every choice the same way: radio cards, each one's description and what it does.
// "compact": a row of chips and one line for the chosen one, where the options' words would repeat each other;
// "slider": the same for an ordered scale, lightest to heaviest, the line under it naming the level.
function rungs(box, group, items, form = "") {
  AW.choices(box, `up-${group}`, items, {
    compact: form === "compact",
    slider: form === "slider",
    onChange: (name) => upChoose({ [group]: name }, netData.levels),
  });
}

function buildUpChoices(levels) {
  if (net.pace.childElementCount) return;
  rungs(
    net.pace,
    "pace",
    // What the chosen pace does, from its own numbers (its description says the same).
    levels.pace.map((n) => ({ value: n, title: cap1(n), says: paceLine(n, levels) })),
    "slider",
  );
  rungs(
    net.reach,
    "reach",
    levels.reach.map((n) => ({ value: n, title: reachTitle(n, false), says: levels.describe[n] || "" })),
    "slider",
  );
  rungs(
    net.guests,
    "guests",
    levels.guests.map((n) => ({
      value: n,
      title: GUEST_WORDS[n][0],
      says: GUEST_WORDS[n][1],
    })),
    "compact",
  );
  rungs(
    net.wedge,
    "on_wedge",
    levels.on_wedge.map((n) => ({
      value: n,
      title: WEDGE_WORDS[n][0],
      desc: WEDGE_WORDS[n][1],
    })),
  );
  rungs(
    net.rebootKind,
    "reboot_kind",
    (levels.reboot_kind || Object.keys(REBOOT_WORDS)).map((n) => ({
      value: n,
      title: REBOOT_WORDS[n][0],
      desc: REBOOT_WORDS[n][1],
    })),
  );
  rungs(
    net.retry,
    "retry",
    // Lightest first, as the other sliders: the longest wait between retries (sparing) to the shortest (eager).
    (levels.retry
      ? Object.keys(levels.retry).sort((a, b) => levels.retry[b] - levels.retry[a])
      : Object.keys(RETRY_WORDS).reverse()
    ).map((n) => ({
      value: n,
      title: RETRY_WORDS[n][0],
      says: RETRY_WORDS[n][1],
    })),
    "slider",
  );
  rungs(
    net.giveUp,
    "give_up",
    // Shortest first, as the other sliders run to their furthest: an hour of retries up to no limit (null) last.
    (levels.give_up
      ? Object.keys(levels.give_up).sort((a, b) => (levels.give_up[a] ?? Infinity) - (levels.give_up[b] ?? Infinity))
      : Object.keys(GIVEUP_WORDS)
    ).map((n) => ({
      value: n,
      title: GIVEUP_WORDS[n][0],
      says: GIVEUP_WORDS[n][1],
    })),
    "slider",
  );
  rungs(
    net.watchNew,
    "watch_new",
    (levels.watch_new || Object.keys(WATCHNEW_WORDS)).map((n) => ({
      value: n,
      title: WATCHNEW_WORDS[n][0],
      desc: WATCHNEW_WORDS[n][1],
    })),
  );
  rungs(
    net.boxSteps,
    "box_steps",
    (levels.box_steps || Object.keys(BOXSTEPS_WORDS)).map((n) => ({
      value: n,
      title: BOXSTEPS_WORDS[n][0],
      desc: BOXSTEPS_WORDS[n][1],
    })),
  );
  rungs(
    net.cable,
    "cable_out",
    (levels.cable_out || Object.keys(CABLE_WORDS)).map((n) => ({
      value: n,
      title: CABLE_WORDS[n][0],
      desc: CABLE_WORDS[n][1],
    })),
  );
  rungs(
    net.cableReach,
    "cable_reach",
    // As the maximum action's: the step in words, then what it does (a cable's radio step resets the adapter).
    levels.reach.map((n) => ({
      value: n,
      title: reachTitle(n, true),
      says:
        n === "radio"
          ? "Switches the network adapter off and on again, as unplugging it would. Its connection is down for up to a minute."
          : levels.describe[n] || "",
    })),
    "slider",
  );

  drawRoamTiles(levels);
  net.ignoreRoams.addEventListener("change", () =>
    upChoose({ ignore_roams: net.ignoreRoams.checked }, netData.levels),
  );
  net.sens.min = levels.sensitivity[0];
  net.sens.max = levels.sensitivity[1];
  net.sens.addEventListener("input", () => {
    const n = Math.round(Number(net.sens.value));
    if (n >= levels.sensitivity[0] && n <= levels.sensitivity[1])
      upChoose({ sensitivity: n }, netData.levels);
  });
}

// The roaming tiles: the ones the hardware scan says can't work here greyed, with why.
function drawRoamTiles(levels) {
  const radio = uplinkRadio(),
    facts = radio && radio.roaming,
    why = (facts && facts.why) || {};
  const key = JSON.stringify(why);
  if (net.roaming.dataset.why === key && net.roaming.childElementCount) return;
  net.roaming.dataset.why = key;
  rungs(
    net.roaming,
    "roaming",
    (levels.roaming || Object.keys(ROAM_WORDS)).map((n) => ({
      value: n,
      title: ROAM_WORDS[n][0],
      desc: ROAM_WORDS[n][1],
      does: ROAM_WORDS[n][2],
      why:
        why[n] ||
        (n === "lock" && facts && !facts.aps.length
          ? "no access point seen for this network yet"
          : ""),
    })),
  );
}

function upChoose(change, levels) {
  Object.assign(upPick, change);
  if (change.roaming && change.roaming !== "lock") upPick.lock_bssid = null;
  showUpPreset(levels);
  upTouched();
}

// The page drawn from a settings object: the saved one, or the draft (upSaved stays the hub's).
function fillUpForm(chosen, levels) {
  buildUpChoices(levels);
  const view = upScope
    ? { ...chosen, ...(chosen.per_iface || {})[upScope] }
    : chosen;
  for (const k of Object.keys(upPick))
    upPick[k] = view[k] || levels.default[k] || null;
  upPick.roaming = chosen.roaming || "roam";
  upPick.ignore_roams = !!chosen.ignore_roams;
  net.ignoreRoams.checked = upPick.ignore_roams;
  for (const k of ["watch_new", "box_steps", "cable_out", "cable_reach"])
    upPick[k] = chosen[k] || levels.default[k];
  upWatch = { ...chosen.watch };
  const over = chosen.overrides || {};
  for (const input of net.fields.querySelectorAll("[data-key]")) {
    const v = upGet(over, input.dataset.key);
    input.value = v === undefined ? "" : v === null ? "off" : String(v);
  }
  if (Object.keys(over).length) net.custom.open = true;
  showUpPreset(levels);
}

function showUpPreset(levels) {
  for (const [boxKey, key] of UP_GROUPS) {
    for (const input of net[boxKey].querySelectorAll("input[type=radio]")) {
      input.checked = input.value === upPick[key];
      input.closest(".choice-tile").classList.toggle("chosen", input.checked);
    }
  }
  drawRoamTiles(levels);
  for (const input of net.roaming.querySelectorAll("input")) {
    input.checked = input.value === upPick.roaming;
    input.closest(".choice-tile").classList.toggle("chosen", input.checked);
  }
  drawLockAps();
  const eff = upPreset(upPick, levels);
  if (document.activeElement !== net.sens)
    net.sens.value = String(upPick.sensitivity);
  net.sensSays.textContent = sensLine(upPick.sensitivity, {
    ...eff,
    ...(() => {
      try {
        return readUpForm().overrides;
      } catch (_) {
        return {};
      }
    })(),
  });
  try {
    const over = readUpForm().overrides;
    const shown = { ...eff, ...over, steps: { ...eff.steps } };
    for (const [k, v] of Object.entries(over.steps || {})) {
      if (v === null) delete shown.steps[k];
      else if (k in eff.steps) shown.steps[k] = v;
    }
    net.will.textContent = willText(shown);
  } catch (_) {
    net.will.textContent = willText(eff);
  }
  for (const input of net.fields.querySelectorAll("input[data-key]")) {
    const v = upGet(eff, input.dataset.key);
    input.placeholder = v === undefined ? "off" : String(v);
  }
}

function readUpForm() {
  const overrides = {};
  for (const input of net.fields.querySelectorAll("[data-key]")) {
    const raw = input.value.trim();
    if (raw === "") continue;
    const key = input.dataset.key;
    let v = raw;
    if (input.tagName === "INPUT") {
      if (key.startsWith("steps.") && raw.toLowerCase() === "off") v = null;
      else if (Number.isNaN(Number(raw)))
        throw new Error(
          `${input.previousSibling.textContent}: enter a number${key.startsWith("steps.") ? " or off" : ""}.`,
        );
      else v = Number(raw);
    }
    if (key.startsWith("steps.")) (overrides.steps ||= {})[key.slice(6)] = v;
    else overrides[key] = v;
  }
  const all = {
    ...upPick,
    hotspot_move: Number((upSaved && upSaved.hotspot_move) || 300),
    lock_bssid: upPick.roaming === "lock" ? upPick.lock_bssid : null,
    iface: "auto",
    watch: { ...upWatch },
    overrides,
    steps_off: readUpSteps(),
  };
  const base = upSaved || {};
  if (!upScope) return { ...all, per_iface: base.per_iface || {} };
  // One connection's own: those five, over what is saved for every connection.
  return {
    ...base,
    steps_off: all.steps_off,
    per_iface: {
      ...base.per_iface,
      [upScope]: Object.fromEntries(UP_PER_IFACE.map((k) => [k, all[k]])),
    },
  };
}

// The steps the watchdog may take, a row of ticks per connection (the box's WiFi and wired links, and any
// connection steps were switched off for before): all ticked unless switched off (uplink.py steps_off).
const UP_STEP_NAMES = {
  reconnect: "Reconnect to the network",
  restart: "Restart the network service",
  radio: "Reset the radio",
  reboot: "Reboot the box",
};
function renderUpSteps(inv, chosen) {
  const box = document.getElementById("up-steps");
  if (!box) return;
  const off = (chosen && chosen.steps_off) || {};
  const links = inv
    ? [
        ...inv.radios
          .filter((radio) => radio.type !== "AP")
          .map((radio) => [radio.iface, "WiFi"]),
        ...inv.wired.map((w) => [w.iface, "wired"]),
      ]
    : [];
  for (const name of Object.keys(off))
    if (!links.some(([i]) => i === name)) links.push([name, "not here now"]);
  if (!links.length) {
    box.replaceChildren(
      el("p", {
        className: "setting-desc",
        textContent: "No connections found yet.",
      }),
    );
    return;
  }
  box.replaceChildren(
    ...links.map(([iface, kind]) => {
      const row = el(
        "fieldset",
        { className: "up-steps-row" },
        el("legend", { textContent: `${iface} (${kind})` }),
        ...Object.entries(UP_STEP_NAMES).map(([step, name]) => {
          // The radio's reset is the adapter's on a wired link (the same step).
          const label = step === "radio" && kind === "wired" ? "Reset the network adapter" : name;
          const input = el("input", {
            type: "checkbox",
            checked: !(off[iface] || []).includes(step),
          });
          input.dataset.step = step;
          input.addEventListener("change", () => {
            upTouched();
          });
          const line = el(
            "label",
            { className: "inline aw-onoff-line", id: `up-step-${iface}-${step}` },
            input,
            ` ${label}`,
          );
          // On and Off, as the page's other yes/no settings; the checkbox holds the value the save reads.
          AW.onOff(input, `${label} on ${iface}`);
          return line;
        }),
      );
      row.dataset.iface = iface;
      return row;
    }),
  );
}
// The links, a row each: watched, not watched, or as any other link (watch_new); and what it is doing now.
const WATCH_SAY = {
  "": "As any other link",
  on: "Monitored",
  off: "Not monitored",
};
function renderUpWatch(inv, uplink) {
  const box = net.watchRows;
  const known = (uplink && uplink.inventory) || {};
  const links = inv
    ? [
        ...inv.radios
          .filter((radio) => radio.type === "managed")
          .map((radio) => [radio.iface, "WiFi"]),
        ...inv.wired.map((w) => [w.iface, "wired"]),
      ]
    : [];
  for (const [name, l] of Object.entries(known))
    if (!links.some(([i]) => i === name))
      links.push([
        name,
        { wifi: "WiFi", ethernet: "wired" }[l.kind] || "other",
      ]);
  for (const name of Object.keys(upWatch))
    if (!links.some(([i]) => i === name)) links.push([name, "not here now"]);
  if (!links.length) {
    box.replaceChildren(
      el("p", {
        className: "setting-desc",
        textContent: "No links found yet.",
      }),
    );
    return;
  }
  const watching = (uplink && uplink.links) || {};
  box.replaceChildren(
    ...links.map(([iface, kind]) => {
      const sel = el(
        "select",
        { id: `up-watch-${iface}` },
        ...Object.entries(WATCH_SAY).map(([v, t]) =>
          el("option", { value: v, textContent: t }),
        ),
      );
      sel.value =
        upWatch[iface] === true ? "on" : upWatch[iface] === false ? "off" : "";
      sel.setAttribute("aria-label", `${iface}: monitored or not`);
      sel.addEventListener("change", () => {
        if (sel.value === "") delete upWatch[iface];
        else upWatch[iface] = sel.value === "on";
        upTouched();
      });
      const now = watching[iface];
      const l = known[iface] || {};
      const said =
        (now && now.watched
          ? `${now.look ? "Reporting only" : "Monitoring"}: ${now.state}`
          : "Not monitored" +
            (l.up === false ? ", and down" : l.up ? ", up" : "")) +
        (l.as
          ? `. Known before as ${l.as} (the same hardware). It follows the setting of ${l.as}`
          : "");
      return el(
        "div",
        { className: "up-watch-row" },
        el("label", {
          className: "setting-name",
          htmlFor: `up-watch-${iface}`,
          textContent: `${iface} (${kind})`,
        }),
        sel,
        el("span", {
          className: "setting-desc",
          textContent:
            said +
            ((l.autoconnect || []).length
              ? `. Autoconnect: ${l.autoconnect.join(", ")}`
              : "") +
            ".",
        }),
      );
    }),
  );
}
function readUpSteps() {
  const out = {};
  for (const row of document.querySelectorAll("#up-steps .up-steps-row")) {
    const off = [...row.querySelectorAll("input[data-step]")]
      .filter((i) => !i.checked)
      .map((i) => i.dataset.step);
    if (off.length) out[row.dataset.iface] = off;
  }
  return out;
}

const when = (t) =>
  new Date(t * 1000).toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit",
  });

function upStatusText(uplink) {
  if (!uplink)
    return "The watchdog has not reported yet. The irate-box-uplink service starts with the box, or when you save here.";
  if (uplink.stale)
    return `The watchdog has not reported since ${new Date(uplink.at * 1000).toLocaleString()}: is irate-box-uplink running?`;
  if (uplink.state === "no-link")
    return uplink.watching
      ? `Monitoring ${uplink.watching}.`
      : "No link to monitor. The box has no route to a network and no WiFi client interface.";
  const others = Object.entries(uplink.links || {}).filter(
    ([i, l]) => i !== uplink.iface && l.watched,
  );
  const one = upLinkText(uplink);
  return others.length
    ? `${one} Also monitoring: ${others.map(([i, l]) => `${i}, ${l.state}${l.state === "stalled" && l.stall ? ` (${l.stall.text})` : ""}`).join(", ")}.`
    : one;
}
function upLinkText(uplink) {
  if (uplink.state === "off")
    return `${uplink.iface} was disconnected manually with nmcli device disconnect. The watchdog does not act on it until it is connected again.`;
  const l = uplink.link || {};
  const on = l.ssid
    ? `${uplink.iface}: ${l.ssid} via ${l.bssid}, channel ${l.channel}, ${l.signal} dBm`
    : uplink.iface;
  const parts = [];
  if (uplink.state === "up") {
    parts.push(`Up on ${on}. The gateway (${uplink.gateway}) answers.`);
  } else if (uplink.unsteady) {
    parts.push(
      `Up on ${on}, but unsteady: ${uplink.misses} drop${uplink.misses === 1 ? "" : "s"} or failed checks within ${dur((uplink.settings || {}).window || 0)}. ` +
        "The gateway answers, so the box does no more than reconnect once. A weak signal or a busy channel can cause this.",
    );
  } else if (uplink.state === "checking") {
    parts.push(
      `Checking ${uplink.iface}: ${uplink.misses} failed check${uplink.misses === 1 ? "" : "s"} within ${dur((uplink.settings || {}).window || 0)}. ` +
        `${(uplink.settings || {}).sensitivity} failed checks start recovery.`,
    );
  } else {
    const o = uplink.outage;
    parts.push(
      o
        ? `Down for ${minutes(Math.round(uplink.at - o.since))} on ${uplink.iface}.`
        : `Down on ${uplink.iface}.`,
    );
    const tried = o ? o.done.filter((step) => !(o.skipped || []).includes(step)) : [];
    if (tried.length) parts.push(`Tried: ${tried.join(", ")}.`);
    if (o && (o.skipped || []).length)
      parts.push(`Not possible here: ${o.skipped.join(", ")}.`);
    if (uplink.next)
      parts.push(
        `Next recovery action: ${uplink.next.label} at ${when(uplink.next.at)}.`,
      );
    if (uplink.state === "stalled" && uplink.stall) parts.push(uplink.stall.text);
    else if (uplink.wedged) parts.push(`Possible driver failure: ${uplink.wedged}.`);
    const ep = uplink.episode;
    if (ep && ep.outages > 1)
      parts.push(
        `Outage ${ep.outages} since ${when(ep.since)}` +
          (ep.failed.length ? `. Did not hold: ${ep.failed.join(", ")}.` : "."),
      );
  }
  if (uplink.pinned)
    parts.push(
      `Locked to ${uplink.pinned.bssid} since ${when(uplink.pinned.at)}, until the next drop.`,
    );
  if (uplink.paused_until && uplink.paused_until > Date.now() / 1000)
    parts.push(`Recovery paused until ${when(uplink.paused_until)}.`);
  if (uplink.drops_in_window)
    parts.push(
      `${uplink.drops_in_window} drop${uplink.drops_in_window === 1 ? "" : "s"} lately.`,
    );
  parts.push(
    `Run by ${uplink.backend}. Possible repairs: ${(uplink.repairs || []).join(", ") || "none (monitoring only)"}.`,
  );
  if (uplink.dry_run)
    parts.push("Dry run: it decides and logs. It runs no repair actions.");
  return parts.join(" ");
}

// --- the devices, in plain words -------------------------------------------------------
const MANAGED_BY = {
  networkmanager:
    "NetworkManager, the system's own network settings. irate-box asks it and does not take over.",
  wpa_supplicant:
    "wpa_supplicant, which joins WiFi networks (with something else giving the address).",
  ifupdown: "ifupdown, from /etc/network/interfaces.",
  networkd: "systemd-networkd.",
  dhcpcd: "dhcpcd.",
  iwd: "iwd. irate-box can watch it, not repair it yet.",
  connman: "connman. irate-box can watch it, not repair it yet.",
  none: "Nothing irate-box recognises.",
};
const BUS_WORDS = {
  usb: "USB",
  sdio: "built-in (SDIO)",
  pci: "built-in (PCI)",
  platform: "built-in",
};
// Experiments the box runs on a radio (root/radiotests.py), each said before it runs.
const RADIO_TEST_SAYS = {
  "own-channel": "The hotspot runs on a channel of its own for a few seconds; guests lose it for a moment.",
  "follows-roam": "Your WiFi moves to another access point for a few seconds; guests lose the hotspot for a moment.",
  "radio-reset": "The box resets the radio; the WiFi and the hotspot stop for up to 1 minute.",
  "driver-reset": "The driver resets the chip; the WiFi and the hotspot stop for a few seconds.",
  csa: "The hotspot switches to another channel for a few seconds and back; guests lose it for a moment.",
};
const TEST_LABEL = {
  "own-channel": "Test own channel",
  "follows-roam": "Test roaming",
  "radio-reset": "Test radio reset",
  "driver-reset": "Test driver timeout recovery",
  csa: "Test channel switch",
};
// A radio test's button, what the test does beside it: it runs at once.
function radioTestButton(iface, exp, label) {
  const busy = !!netWaiting || (netData && netData.pending > 0);
  return el(
    "span",
    { className: "radio-test" },
    actionButton(
      label,
      (event) => netRequest({ action: "radiotest", iface, exp }, "scan", null, event.currentTarget),
      { className: "small", disabled: busy, dataset: { wait: `net:radiotest:${iface}:${exp}`, helperWait: busy ? "1" : "0" } },
    ),
    el("span", { className: "setting-desc", textContent: ` ${RADIO_TEST_SAYS[exp]}` }),
  );
}
// The capability record (root/radiocaps.py) as a terse table: the value, the source and one clause why. A row
// with no answer shows "Not tested" and its button only when the test can run here; a row answered by the chip
// list, a test or what the box saw has no button (not even "Test again").
const CAP_SOURCE = { driver: "driver", known: "chip list", test: "test", learned: "seen here" };
const CAP_PLURAL = { driver: "driver", known: "chip list", test: "tested", learned: "seen here" };
function capText(value) {
  if (value == null) return "Not tested";
  if (value === true) return "Yes";
  if (value === false) return "No";
  if (Array.isArray(value)) return value.join(", ");
  if (typeof value === "string" && /^(yes|no)$/i.test(value))
    return value[0].toUpperCase() + value.slice(1).toLowerCase();
  return String(value);
}
function capBelow(below) {
  if (!below || !below.length) return null;
  return ` (${below.map((b) => `${CAP_PLURAL[b.source] || b.source}: ${capText(b.value)}`).join("; ")})`;
}
function capSource(row) {
  const word = CAP_SOURCE[row.source] || row.source || "";
  return row.detail ? `${word}: ${row.detail}` : word;
}
function radioCapTable(inv, phy, iface, section) {
  const rec = (inv.radio_caps || {})[phy];
  if (!rec || !rec.rows) return null;
  const body = el(
    "tbody",
    {},
    ...Object.values(rec.rows).map((row) =>
      el(
        "tr",
        {},
        el("td", { textContent: row.label }),
        el(
          "td",
          {},
          el("span", { textContent: capText(row.value) }),
          capBelow(row.below) ? el("span", { className: "setting-desc", textContent: capBelow(row.below) }) : null,
          row.testable && !["known", "test", "learned"].includes(row.source) && row.test
            ? radioTestButton(iface, row.test, TEST_LABEL[row.test] || "Run test")
            : null,
        ),
        el("td", { className: "setting-desc", textContent: capSource(row) }),
      ),
    ),
  );
  return section(
    el(
      "table",
      { className: "net-caps" },
      el(
        "thead",
        {},
        el(
          "tr",
          {},
          el("th", { textContent: "Capability" }),
          el("th", { textContent: "Value" }),
          el("th", { textContent: "Source" }),
        ),
      ),
      body,
    ),
  );
}
function radioCard(inv, group) {
  const line = netLine;
  const section = (...parts) => el("div", { className: "net-section" }, ...parts);
  const primary = group.find((r) => r.type === "managed") || group[0];
  const chip = group.map((r) => r.known).find(Boolean);
  const usb = primary.usb || {};
  const title = (chip && chip.chip) || primary.driver || primary.iface;
  const version = primary.driver_version || primary.srcversion;
  const what = [
    BUS_WORDS[primary.bus] || primary.bus || "",
    usb.id ? `USB id ${usb.id}` : null,
    primary.driver ? `driver ${primary.driver}${version ? ` ${version}` : ""}` : null,
    chip && chip.firmware ? `firmware ${chip.firmware}` : null,
  ]
    .filter(Boolean)
    .join(", ");
  // What each interface is doing. The signal and the guest count move at every poll: their spans are marked live,
  // so a poll that brings nothing else keeps the card (and a selection in it) and redraws only those.
  const doing = [];
  group.forEach((r, i) => {
    if (i) doing.push("; ");
    if (r.type === "AP") {
      const guests = r.stations || 0;
      doing.push(`${r.iface} hotspot`, liveAs(el("span", { textContent: `, ${guests} guest${guests === 1 ? "" : "s"}` }), "now"));
      return;
    }
    const l = r.link || {};
    if (l.ssid) {
      doing.push(
        `${r.iface} link on ${l.ssid}, channel ${l.channel}, `,
        liveAs(el("span", { textContent: `signal ${l.signal} dBm` }), "now"),
      );
    } else doing.push(`${r.iface} not connected`);
  });
  doing.push(".");
  const kids = [
    netHead(title, [group.some((r) => r.type === "AP") ? "WiFi + hotspot" : "WiFi"]),
    section(
      line("Radio", what || "—"),
      el(
        "p",
        { className: "net-line" },
        el("span", { className: "net-label", textContent: "Interfaces" }),
        el("span", {}, ...doing),
      ),
    ),
  ];
  if (chip && chip.summary)
    kids.push(el("p", { className: "setting-desc", textContent: chip.summary }));
  const managed = primary.type === "managed" ? primary : group.find((r) => r.type === "managed");
  if (managed && managed.owner)
    kids.push(
      section(
        line(
          "Connection manager",
          (MANAGED_BY[managed.owner] || managed.owner) +
            (managed.manager ? ` With ${managed.manager} for the address.` : ""),
        ),
      ),
    );
  if (managed && (managed.power_save || managed.powersave_from)) kids.push(section(powerSaveLine(managed)));
  const caps = radioCapTable(inv, primary.phy, managed ? managed.iface : primary.iface, section);
  if (caps) kids.push(caps);
  if (chip && chip.evidence && chip.evidence.length)
    kids.push(
      el(
        "details",
        { className: "sec-fold" },
        el("summary", { textContent: "Notes from testing" }),
        el("ul", { className: "net-facts" }, ...chip.evidence.map((note) => el("li", { textContent: note }))),
      ),
    );
  return el("div", { className: "net-device setting" }, ...kids);
}

function signalWords(dbm) {
  if (typeof dbm !== "number") return "";
  return dbm >= -50
    ? "excellent"
    : dbm >= -60
      ? "good"
      : dbm >= -70
        ? "fair"
        : dbm >= -80
          ? "weak"
          : "poor";
}

// A link's uptime on its card: the last 72 hours by hour and 72 days by day (githubstatus.com's
// format), from the watchdog's five-minute record (linkhistory.py), drawn by heatmap.js.
// Always shown, not folded: a folded one closed itself on the pane's redraws.
function uptimeSection(iface, data = netData) {
  const uptime = data && data.uptime && data.uptime[iface];
  const fold = el("div", { className: "net-uptime" });
  const sm = uptime && uptime.summary;
  const time = (t) =>
    new Date(t * 1000).toLocaleString([], {
      weekday: "short",
      hour: "2-digit",
      minute: "2-digit",
    });
  const said =
    !sm || sm.up == null
      ? "Not recorded yet."
      : `Up ${Heatmap.percent(sm.up)} over the last 72 hours (${sm.hours_seen} hours recorded)` +
        (sm.drops
          ? `, ${sm.drops} drop${sm.drops === 1 ? "" : "s"}`
          : ", no drops") +
        (sm.longest
          ? `, longest outage ${sm.longest.minutes} min, ${time(sm.longest.at)}.`
          : ".");
  fold.append(
    el(
      "p",
      { className: "net-line" },
      el("span", { className: "net-label", textContent: "Uptime" }),
      liveAs(el("span", { textContent: said }), "uptime"),
    ),
  );
  if (!uptime) {
    fold.append(
      el("p", {
        className: "setting-desc",
        textContent:
          "The watchdog (irate-box-uplink) records each link in five-minute slots after the box clock is known to be correct. " +
          "Use network time, or set the clock on Clock. It keeps 72 days of records.",
      }),
    );
    return fold;
  }
  fold.append(
    el("p", {
      className: "setting-desc",
      textContent: "The last 72 hours, by hour:",
    }),
    liveAs(
      Heatmap.grid({
        caption: `${iface}, the last 72 hours by hour`,
        cols: uptime.hour_cols,
        rows: [{ label: iface, cells: uptime.hours, where: (i) => uptime.hour_full[i] }],
      }),
      "hours",
    ),
  );
  const day = (iso) =>
    new Date(`${iso}T12:00:00`).toLocaleDateString([], {
      weekday: "short",
      day: "numeric",
      month: "short",
    });
  fold.append(
    el("p", {
      className: "setting-desc",
      textContent: "The last 72 days, by day:",
    }),
    liveAs(
      Heatmap.grid({
        caption: `${iface}, the last 72 days by day`,
        cols: Array.from({ length: 72 }, (_, i) =>
          i % 12 ? "" : day(uptime.month[i].date),
        ),
        rows: [
          {
            label: iface,
            cells: uptime.month.map((c) => (c.n ? c : null)),
            where: (i) => day(uptime.month[i].date),
          },
        ],
      }),
      "days",
    ),
    Heatmap.legend(),
  );
  fold.append(
    el("p", {
      className: "setting-desc",
      textContent:
        uptime.kind === "uplink"
          ? "Up means the link was up and the gateway answered. A drop is the link going down after being up. A link that you disabled is not counted."
          : uptime.kind === "hotspot"
            ? "Up means the hotspot was running: its interface up and serving."
            : "This shows only whether the link was up: a cable in, or joined to a network. The gateway is checked on the link of the box to your network.",
    }),
  );
  return fold;
}

// The inventory's findings (netinv.py) in the reader's language, as the cards draw them: title, detail (summary,
// why, notes and evidence) and fix (with its commands), as finding.english says them. An inventory from before
// netinv wrote findings has only its English hazards.
function netHazards(inv) {
  if (!inv.findings) return inv.hazards || [];
  return AW.localise(inv.findings).map((finding) => ({
    ...finding,
    detail:
      [finding.summary, finding.why, ...(finding.notes || [])].filter(Boolean).join(" ") +
      ((finding.evidence || []).length ? ` (${finding.evidence.join(", ")})` : ""),
    fix: [finding.fix, ...(finding.commands || []).map((c) => `\`${c}\``)]
      .filter(Boolean)
      .join(" "),
  }));
}

// A network card's header, as every card's: what it is about, then what kind of thing it is
// (quiet tags), then how it stands at the right; the heading holds the name alone.
function netHead(title, kinds = [], state = null) {
  return el(
    "div",
    { className: "fhead net-head" },
    el("h4", { className: "ftitle", textContent: title }),
    ...kinds
      .filter(Boolean)
      .map((k) => el("span", { className: "kind-tag", textContent: k })),
    state
      ? el("span", {
          className: `fstate fstate-${state}`,
          textContent: STATE_WORD[state] || state,
        })
      : null,
  );
}
// A WiFi client's power saving as a setting: on or off as the radio reports it (iw), where that is set
// (netinv.powersave_from), and a link to change it there. On is state, not a warning (the radio's tests
// may later set it).
const POWER_SAVE_WORD = { on: "On", off: "Off", 3: "On", 2: "Off" };
function powerSaveLine(device) {
  const pf = device.powersave_from || {};
  const state =
    POWER_SAVE_WORD[device.power_save] || POWER_SAVE_WORD[pf.value] || "Not known";
  const [where, to] =
    pf.where === "network"
      ? [`set in the settings of ${pf.network}`, `net-conn-${pf.uuid}`]
      : pf.where === "default"
        ? ["set in Default connection settings", "net-defaults-card"]
        : pf.where === "driver"
          ? ["left to the driver", "net-defaults-card"]
          : ["", ""];
  return el(
    "p",
    { className: "net-line" },
    el("span", { className: "net-label", textContent: "Power saving" }),
    el(
      "span",
      {},
      where ? `${state}, ${where}. ` : `${state}.`,
      to ? el("a", { href: `#${to}`, textContent: "Change →" }) : null,
    ),
  );
}

function deviceCard(inv, device, wifi, hazards) {
  const line = netLine;
  // Each labelled part a section of its own, a hairline between them, so the parts don't run together.
  const section = (...parts) =>
    el("div", { className: "net-section" }, ...parts);
  const kind = wifi ? "WiFi" : "Wired";
  const usb = device.usb || {};
  const what = [
    wifi
      ? `${BUS_WORDS[device.bus] || device.bus || ""} WiFi adapter`.trim()
      : `${BUS_WORDS[device.bus] || ""} Ethernet port`.trim(),
    device.driver ? `driver ${device.driver}` : null,
    usb.product || null,
    usb.id ? `USB id ${usb.id}` : null,
  ]
    .filter(Boolean)
    .join(", ");
  let now;
  if (wifi) {
    const l = device.link || {};
    if (l.ssid) {
      const band = l.freq
        ? l.freq < 3000
          ? "2.4 GHz"
          : l.freq < 5925
            ? "5 GHz"
            : "6 GHz"
        : "";
      // Under "Current connection": the network's name first, not "Connected to" again.
      now = `${l.ssid}, channel ${l.channel}${band ? ` (${band})` : ""}, signal ${l.signal} dBm (${signalWords(l.signal)}).`;
    } else if (device.type === "AP") now = "Running a hotspot.";
    else now = "Not connected to a network.";
  } else {
    now = device.carrier ? "Cable in." : "No cable.";
  }
  if (inv.uplink && inv.uplink.iface === device.iface)
    now += " This is the box's link to your network.";
  const owner = wifi
    ? device.owner
    : inv.uplink && inv.uplink.iface === device.iface
      ? inv.uplink.backend
      : null;
  const managed = owner
    ? (MANAGED_BY[owner] || owner) +
      (device.manager ? ` With ${device.manager} for the address.` : "")
    : "—";
  const kids = [
    netHead(device.iface, [kind]),
    section(line("Device type", what || "—")),
    section(line("Current connection", now, "now")),
    section(line("Connection manager", managed)),
  ];
  // What irate-box knows of the chip (hub/known_radios.json): its name, where its driver comes from, notes from
  // testing, and who tested it, ours and others' credited.
  const chip = wifi && device.known;
  if (chip)
    kids.splice(
      2,
      0,
      section(
        line(
          "Chip",
          [
            `${chip.chip}.`,
            chip.in_kernel
              ? "Its driver is in the kernel."
              : `Its driver is outside the kernel${chip.source && chip.source.name ? `: ${chip.source.name}` : ""}.`,
            chip.hotspot === false ? "It has no hotspot mode." : null,
            ...(chip.notes || []),
            chip.tested_by && chip.tested_by.length
              ? `Tested by ${chip.tested_by.join(" and ")}.`
              : "Not tested yet.",
          ]
            .filter(Boolean)
            .join(" "),
        ),
      ),
    );
  // What the box knows about this device, in words: what to review first, then what is known.
  const mine = hazards.filter((h) => h.iface === device.iface);
  const look = mine.filter(
      (h) => h.status === "problem" || h.status === "warn",
    ),
    known = mine.filter((h) => h.status === "ok" || h.status === "accepted");
  const fact = (h) =>
    el(
      "li",
      {},
      el("strong", { textContent: h.title }),
      h.detail ? `: ${h.detail}` : "",
      h.fix
        ? el("span", { className: "setting-desc", textContent: ` ${h.fix}` })
        : null,
      hazardControls(h),
    );
  if (look.length)
    kids.push(
      section(
        line("To review", ""),
        el("ul", { className: "net-facts" }, ...look.map(fact)),
      ),
    );
  if (known.length)
    kids.push(
      section(
        line("Known limitations", ""),
        el("ul", { className: "net-facts" }, ...known.map(fact)),
      ),
    );
  return el("div", { className: "net-device setting" }, ...kids);
}

// --- the tabs' own parts: a card per connection on Status and on Connection settings ----------------
const netTabs = {
  overview: document.getElementById("net-overview"),
  statusCards: document.getElementById("net-status-cards"),
  ladder: document.getElementById("net-ladder"),
  wifiNow: document.getElementById("net-wifi-now"),
  saved: document.getElementById("net-saved"),
  wiredNow: document.getElementById("net-wired-now"),
  wiredCard: document.getElementById("net-wired-card"),
  apHealth: document.getElementById("ap-health"),
};
const bandOf = (frequency) =>
  frequency ? (frequency < 3000 ? "2.4 GHz" : frequency < 5925 ? "5 GHz" : "6 GHz") : "";
// live: a value that moves at every poll (a signal), put in place on its own (AW.drawKept).
const netLine = (label, text, live) =>
  el(
    "p",
    { className: "net-line" },
    el("span", { className: "net-label", textContent: label }),
    liveAs(el("span", { textContent: text }), live),
  );
// A node marked as live (AW.drawKept): drawn again in place, not counted in what its card shows.
function liveAs(node, name) {
  if (name) node.setAttribute("data-live", name);
  return node;
}
function linkNow(inv, device) {
  if (device.link && device.link.ssid)
    return `On ${device.link.ssid}, channel ${device.link.channel}${device.link.freq ? ` (${bandOf(device.link.freq)})` : ""}, signal ${device.link.signal} dBm (${signalWords(device.link.signal)}).`;
  if (device.type === "AP") return "Running the hotspot.";
  if ("carrier" in device) return device.carrier ? "Cable in." : "No cable.";
  return "Not connected to a network.";
}
// Roaming: on the WiFi card, the access points sharing the network and how often the box
// moved between them; a lock whose access point has gone, with Unlock. On Hardware, which controls work here.
const ROAM_SHORT = {
  roam: "normal",
  "no-scan": "no background scans while the hotspot shares the radio",
  lock: "locked to one access point",
};
// A list in words: "1, 6 and 11".
const andList = (xs) =>
  xs.length > 1
    ? `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}`
    : String(xs[0] ?? "");
// wpa_supplicant's background scan ("simple:30:-65:300": short interval, signal threshold, long interval) in words.
function bgscanWords(v) {
  if (!v)
    return "off: it looks for a stronger access point only when the link drops.";
  const m = /^simple:(\d+):(-?\d+):(\d+)$/.exec(v);
  if (!m) return v;
  const t = (sec) =>
    sec % 60 === 0 && sec >= 60 ? `${sec / 60} min` : `${sec} s`;
  return `looks for a stronger access point every ${t(+m[1])} while the signal is weaker than ${m[2]} dBm, every ${t(+m[3])} while it is stronger.`;
}
function drawRoaming(inv, uplink, wifi) {
  const box = document.getElementById("net-roaming"),
    caps = document.getElementById("net-roam-caps");
  const radio = wifi.find((x) => x.roaming),
    roaming = radio && radio.roaming;
  if (!roaming) {
    box.replaceChildren();
    caps.replaceChildren();
    return;
  }
  const chosen = (uplink && uplink.chosen) || {};
  const n = roaming.aps.length,
    hour = uplink && !uplink.stale ? uplink.roams_hour || 0 : null;
  const lines = [
    netLine(
      "Roaming",
      n > 1
        ? `Roaming: ${ROAM_SHORT[chosen.roaming || "roam"]}${chosen.ignore_roams ? " (short moves not counted as drops)" : ""}. ` +
            `${n} access points for ${roaming.ssid}, on channel${roaming.channels.length === 1 ? "" : "s"} ${andList(roaming.channels)}. ` +
            (hour == null
              ? ""
              : hour
                ? `The box moved between them ${hour === 1 ? "once" : `${hour} times`} in the last hour.`
                : "The box has not moved between them in the last hour.") +
            (roaming.hotspot_shares && n > 1
              ? " The hotspot shares this radio, so it moves too."
              : "")
        : `One access point for ${roaming.ssid}: nothing to roam between.`,
    ),
  ];
  if (roaming.bgscan != null)
    lines.push(netLine("Background scan", cap1(bgscanWords(roaming.bgscan))));
  const lockGone =
    chosen.roaming === "lock" &&
    uplink &&
    uplink.state !== "up" &&
    !uplink.unsteady &&
    !roaming.aps.some((accessPoint) => accessPoint.bssid === chosen.lock_bssid);
  if (lockGone) {
    lines.push(
      el(
        "p",
        { className: "setting-desc bad" },
        `The locked access point (${chosen.lock_bssid}) is not seen and the link is down. `,
        actionButton(
          "Disable access-point lock",
          (event) => {
            netRequest(
                {
                  action: "settings",
                  settings: { ...chosen, roaming: "roam", lock_bssid: null },
                },
                "up",
                null,
                event.currentTarget,
              );
          },
          { className: "primary", dataset: { wait: "net:lock:off" } },
        ),
      ),
    );
  }
  box.replaceChildren(...lines);
  caps.replaceChildren(
    el(
      "div",
      { className: "net-device setting" },
      el("h4", {}, el("span", { textContent: `${radio.iface}: roaming` })),
      el("p", {
        className: "net-label",
        textContent: `Access points sharing ${roaming.ssid}`,
      }),
      roaming.aps.length
        ? el(
            "ul",
            { className: "net-ap-tiles" },
            ...roaming.aps.map((accessPoint) =>
              el(
                "li",
                {
                  className:
                    "net-ap-tile" +
                    (radio.link && radio.link.bssid === accessPoint.bssid ? " in-use" : ""),
                },
                el("span", { className: "net-ap-bssid", textContent: accessPoint.bssid }),
                el("span", {
                  className: "setting-desc",
                  textContent: `Channel ${accessPoint.channel}${accessPoint.freq ? ` (${bandOf(accessPoint.freq)})` : ""}`,
                }),
                el("meter", {
                  min: 0,
                  max: 100,
                  value: accessPoint.signal,
                  title: `Signal ${accessPoint.signal}%`,
                }),
                el("span", {
                  className: "setting-desc",
                  textContent: `${accessPoint.signal}%${radio.link && radio.link.bssid === accessPoint.bssid ? ", in use" : ""}`,
                }),
              ),
            ),
          )
        : el("p", {
            className: "setting-desc",
            textContent: "None in the last scan.",
          }),
      // What this box can do, as facts beside the version they depend on: no state badges in running text.
      el("p", {
        className: "net-label",
        textContent: "Roaming options on this box",
      }),
      ...["roam", "no-scan", "lock"].map((c) =>
        netLine(
          ROAM_WORDS[c][0],
          roaming.choices.includes(c) ? "Available" : `Not available: ${roaming.why[c]}`,
        ),
      ),
      roaming.nm_version ? netLine("NetworkManager", roaming.nm_version) : null,
    ),
  );
}

function drawNetTabs(data, inv, uplink) {
  const up = inv && inv.uplink;
  // Status: one line for the whole, then a card per link the box could reach a network by.
  netTabs.overview.textContent = !inv
    ? "Not checked yet."
    : !up || !up.iface
      ? "The box has no link to a network right now."
      : `The box reaches your network through ${up.iface} (${up.kind === "wifi" ? "WiFi" : "wired"}). ${upStatusText(uplink)}`;
  const links = inv
    ? [...inv.radios.filter((radio) => radio.type !== "AP"), ...inv.wired]
    : [];
  AW.drawKept(netTabs.statusCards, [
    ...links.map((link) =>
      el(
        "div",
        { className: "net-card setting" },
        netHead(link.iface, [
          "carrier" in link ? "Wired" : "WiFi",
          up && up.iface === link.iface ? "The box's link" : null,
        ]),
        netLine("Current connection", linkNow(inv, link), "now"),
        uptimeSection(link.iface),
      ),
    ),
  ]);
  const netLadKey =
    String((data.ladder || []).length) + JSON.stringify(data.ladder_gaps || []);
  if (
    typeof LadderChart !== "undefined" &&
    netTabs.ladder.dataset.key !== netLadKey
  ) {
    netTabs.ladder.dataset.key = netLadKey;
    LadderChart.render(netTabs.ladder, data.ladder || [], {
      gaps: data.ladder_gaps,
    });
  }
  // Connection settings: its WiFi now, the networks it knows (NetworkManager's saved ones), its wired port.
  const wifi = inv ? inv.radios.filter((radio) => radio.type === "managed") : [];
  AW.drawKept(netTabs.wifiNow, [
    ...(wifi.length
      ? wifi.map((radio) =>
          el(
            "div",
            {},
            netLine(radio.iface, linkNow(inv, radio), "now"),
            radio.link && radio.link.bssid
              ? netLine(
                  "Access point",
                  `${radio.link.bssid}${radio.profile && radio.profile.bssid_lock ? " (locked to it)" : ""}`,
                )
              : null,
            radio.profile
              ? netLine(
                  "Profile",
                  `${radio.profile.name}${radio.profile.autoconnect ? "" : ", autoconnect off"}`,
                )
              : null,
            meteredNow && meteredNow.iface === radio.iface
              ? netLine(
                  "Metered",
                  meteredNow.metered
                    ? `yes (${meteredNow.how}). Scheduled updates and downloads wait for another network.`
                    : `no (${meteredNow.how})`,
                )
              : null,
          ),
        )
      : [
          el("p", {
            className: "setting-desc",
            textContent: inv
              ? "No WiFi client here. The box reaches its network another way."
              : "Not checked yet.",
          }),
        ]),
  ]);
  const nm = inv && inv.stacks && inv.stacks.networkmanager;
  const known = ((nm && nm.wifi_profiles) || []).filter((profile) => profile.mode !== "ap");
  const current = new Set(
    wifi.map((radio) => radio.profile && radio.profile.uuid).filter(Boolean),
  );
  const mine = new Map((data.joined || []).map((j) => [j.uuid, j]));
  const busy = data.pending > 0 || !!netWaiting;
  // Not redrawn while a field in it has focus: the poll would take the field away mid-edit.
  if (!netTabs.saved.contains(document.activeElement))
    netTabs.saved.replaceChildren(
      ...(known.length
        ? [
            el(
              "ul",
              { className: "net-known" },
              ...known.map((profile) =>
                el(
                  "li",
                  {},
                  el("strong", { textContent: profile.ssid || profile.name }),
                  current.has(profile.uuid)
                    ? el("span", {
                        className: "ok-pill",
                        textContent: "in use",
                      })
                    : null,
                  el("span", {
                    className: "setting-desc",
                    textContent:
                      ` ${profile.name}${profile.autoconnect ? `, connects automatically${profile.priority ? ` (priority ${profile.priority})` : ""}` : ", manual connection only"}` +
                      `${profile.bssid_lock ? `, locked to ${profile.bssid_lock}` : ""}${profile.iface ? `, on ${profile.iface} only` : ""}.`,
                  }),
                  mine.has(profile.uuid)
                    ? el("span", {
                        className: "info-pill",
                        textContent: "added here",
                      })
                    : null,
                  connSettings(
                    profile,
                    inv,
                    data,
                    busy,
                    current.has(profile.uuid)
                      ? wifi.find((radio) => radio.profile && radio.profile.uuid === profile.uuid)
                      : null,
                  ),
                  mine.has(profile.uuid)
                    ? actionButton(
                        "Remove saved network",
                        async (event) => {
                          if (
                            await AW.confirmHere(
                              `Remove the saved network ${profile.ssid || profile.name}? The box deletes its profile and does not join it automatically again.`, { anchor: event.currentTarget })
                          )
                            netRequest(
                              { action: "forget", uuid: profile.uuid },
                              "join",
                              null,
                              event.currentTarget,
                            );
                        },
                        {
                          className: "small",
                          disabled: busy || current.has(profile.uuid),
                          dataset: { wait: `net:forget:${profile.uuid}` },
                          title: current.has(profile.uuid)
                            ? "In use: the box is on it now"
                            : "",
                        },
                      )
                    : null,
                ),
              ),
            ),
          ]
        : [
            el("p", {
              className: "setting-desc",
              textContent:
                nm && nm.running
                  ? "None saved in NetworkManager."
                  : "NetworkManager does not run this box's WiFi, so its saved networks are not listed here.",
            }),
          ]),
    );
  drawRoaming(inv, uplink, wifi);
  const wired = inv ? inv.wired : [];
  netTabs.wiredCard.hidden = !!inv && !wired.length;
  AW.drawKept(netTabs.wiredNow, [
    ...wired.map((w) =>
      netLine(
        w.iface,
        linkNow(inv, w) +
          (up && up.iface === w.iface
            ? " The box's link to your network."
            : ""),
      ),
    ),
  ]);
  drawApHealth();
}

// The hotspot's status card: switched on or off (the root helper's record, apRun), against what runs (the inventory's
// radios in AP mode), and its up and down from the watchdog's record, as the Overview draws it. Switched on but no
// radio serving it is said as a fault, not as "Not running".
function drawApHealth(data = netData) {
  const inv = data && data.inventory;
  const wifi = inv ? inv.radios.filter((radio) => radio.type !== "AP") : [];
  const aps = inv ? inv.radios.filter((radio) => radio.type === "AP") : [];
  const on = apRun ? !!apRun.up : null;
  const lines = aps.flatMap((accessPoint) => {
    const shared = wifi.find((radio) => radio.phy === accessPoint.phy);
    const n = (accessPoint.stations || []).length;
    return [
      netLine(
        accessPoint.iface,
        `Running${accessPoint.channel ? `, channel ${accessPoint.channel}${accessPoint.freq ? ` (${bandOf(accessPoint.freq)})` : ""}` : ""}. ${n} guest device${n === 1 ? "" : "s"} joined.`,
      ),
      shared
        ? netLine(
            "Its radio",
            `Shared with the WiFi of the box (${shared.iface}). It follows the channel of that network, so a roam or a reconnect there moves guests too.`,
          )
        : null,
    ];
  });
  if (!aps.length) {
    lines.push(
      !inv
        ? el("p", {
            className: "setting-desc",
            textContent: "Not checked yet.",
          })
        : on
          ? el("p", {
              className: "setting-desc bad",
              textContent:
                "Down: the hotspot is switched on, but no radio is serving it. Guests cannot join. " +
                "The Box doctor says why (hostapd, its connection, or dnsmasq). Disable and enable the hotspot below to start it again.",
            })
          : el("p", {
              className: "setting-desc",
              textContent: on === false ? "Switched off." : "Not running.",
            }),
    );
  }
  // Its record, by hour and by day: the hotspot's interface as the watchdog saw it.
  const hist = Object.keys((data && data.uptime) || {}).filter(
    (i) => data.uptime[i].kind === "hotspot",
  );
  AW.drawKept(netTabs.apHealth, [
    ...lines.filter(Boolean),
    ...hist.map((i) => uptimeSection(i, data)),
  ]);
}

function renderNetwork(data) {
  if (data.metered) meteredNow = data.metered.now || null;
  netData = data;
  const busy = data.pending > 0 || !!netWaiting;
  if (netWaiting) {
    const done = (data.results || []).find((result) => result.id === netWaiting.id);
    if (done) {
      netNotes[netWaiting.where] = { text: resultSaid(done), ok: done.ok };
      if (netWaiting.onDone) netWaiting.onDone(done.ok, resultSaid(done));
      clearWait(netWaiting);
      netWaiting = null;
      return renderNetwork(data);
    }
  }
  const inv = data.inventory;
  let uplink = data.uplink;
  const levels = data.levels;
  // What the box has
  net.when.textContent = inv
    ? `Last checked ${new Date(inv.at * 1000).toLocaleString()}${agoText(inv.at)}${inv.focus ? ` at ${inv.focus} only` : ""}.` +
      (busy ? " Checking…" : "")
    : busy
      ? "Checking…"
      : "Not checked yet.";
  net.scan.disabled = busy;
  // A card per radio (one radio, one card, however many interfaces it has) and per wired port, in plain words:
  // what it is, what each interface is doing, and the capabilities the settings depend on.
  const radioGroups = new Map();
  for (const radio of inv ? inv.radios : []) {
    const key = radio.phy || radio.iface;
    if (!radioGroups.has(key)) radioGroups.set(key, []);
    radioGroups.get(key).push(radio);
  }
  // A review item accepted (on this page or the Box doctor's, one list: "net:<id>") is said as that and sorts with the passed.
  const accNet = data.accepted || {};
  const hz = inv
    ? netHazards(inv)
        .map((h) =>
          h.status === "warn" && accNet[`net:${h.id}`]
            ? { ...h, status: "accepted" }
            : h,
        )
        .sort((x, y) => (RANK[x.status] ?? 2) - (RANK[y.status] ?? 2))
    : [];
  AW.drawKept(net.devices, [
    ...(inv
      ? [
          ...[...radioGroups.values()].map((group) => radioCard(inv, group)),
          ...inv.wired.map((w) => deviceCard(inv, w, false, hz)),
        ]
      : []),
  ]);
  drawNetTabs(data, inv, uplink);
  syncHotspotMove();
  AW.drawKept(net.hazards, [
    ...hz
      .map((h) =>
        el(
          "div",
          { className: "net-device setting" },
          netHead(h.title, [], h.status),
          h.detail
            ? el("p", { className: "setting-desc", textContent: h.detail })
            : null,
          h.fix
            ? el("p", { className: "setting-desc", textContent: h.fix })
            : null,
          hazardControls(h),
        ),
      ),
  ]);
  const sn = netNotes.scan;
  say(sn ? sn.text : "", sn ? sn.ok : true, net.scanNote);
  const jn = netNotes.join;
  say(jn ? jn.text : "", jn ? jn.ok : true, noteEl("net-join-note"));

  // Network recovery
  buildUpFields();
  // The saved settings again only when they changed (or the scope did): a draft is kept over them, said as
  // changed elsewhere if they moved under it.
  const chosen = (uplink && uplink.chosen) || levels.default;
  if (
    !upSec.saving() &&
    JSON.stringify(chosen) + "|" + upScope !== upChosenKey
  )
    upRebase(chosen);
  if (!upSec.dirty()) drawUpScope(inv);
  if (!upSec.dirty() || !net.watchRows.childElementCount) renderUpWatch(inv, uplink);
  net.status.textContent = upStatusText(uplink);
  // Stalled: the step that could help, one press away; the watchdog's
  // guards (guests on the hotspot, the reboot caps) still apply, and its log says what it did.
  // Or a wedged driver, with a radio reset possible: offered by hand whatever the ladder is doing.
  const wedgedRadio =
    uplink &&
    !uplink.stale &&
    uplink.wedged &&
    (uplink.repairs || []).includes("radio") &&
    !((uplink.outage || {}).done || []).includes("radio");
  const need =
    uplink &&
    !uplink.stale &&
    ((uplink.state === "stalled" && uplink.stall && uplink.stall.needs) ||
      (wedgedRadio && "radio"));
  if (need && !(uplink.stall && uplink.stall.needs))
    uplink = { ...uplink, stall: { needs: "radio", label: "reset the radio" } };
  net.stall.hidden = !need;
  net.stall.replaceChildren(
    ...(need
      ? [
          el("button", {
            type: "button",
            className: "action-btn primary",
            dataset: { wait: `net:stall:${need}`, helperWait: busy ? "1" : "0" },
            disabled: busy,
            textContent: `${uplink.stall.label[0].toUpperCase()}${uplink.stall.label.slice(1)} now`,
            onclick: (event) => netRequest({ action: "do", step: need }, "up", null, event.currentTarget),
          }),
          // What it costs, beside it: an action acts at once.
          el("span", {
            className: "setting-desc",
            textContent:
              need === "reboot"
                ? " The box restarts. All its services are unavailable for 1 to 2 minutes."
                : " The WiFi and the hotspot stop for a moment.",
          }),
        ]
      : []),
  );
  const held = uplink && uplink.chosen && uplink.chosen.hold_until > Date.now() / 1000;
  net.hold.hidden = !!held;
  net.unhold.hidden = !held;
  net.hold.disabled = net.unhold.disabled = busy;
  const un = netNotes.up;
  say(un ? un.text : "", un ? un.ok : true, net.note);

  renderCountry(inv, busy);
  renderHostname(inv, busy);
  renderDefaults(inv, busy);
  renderHandover(inv, busy);
  renderVisible(inv, busy);
  renderOtherAp(inv, data, busy);
  renderWifisync(inv, data, busy);
  const change = uplink && uplink.profile_change;
  // The connection's name: a string from netinv.uplink_verdict, or the profile itself ({name, …}) from an inventory
  // that carries it whole; never drawn as an object.
  const profOf = (p) => (typeof p === "string" ? p : p && typeof p.name === "string" ? p.name : null);
  const prof =
    inv && inv.uplink && inv.uplink.backend === "networkmanager"
      ? profOf(inv.uplink.profile)
      : null;
  const trap =
    inv &&
    netHazards(inv).find(
      (h) =>
        h.id.startsWith("auth-retries:") ||
        h.id.startsWith("autoconnect-retries:"),
    );
  if (change && trap) {
    net.profile.replaceChildren(
      el(
        "p",
        { className: "setting-desc" },
        `Your WiFi connection ${change.name} was set to retry without limit. netplan wrote the connection again at boot, and the setting was lost. ` +
          "The settings above persist, whichever program writes the connection. ",
        actionButton(
          "Enable automatic retries",
          (event) => netRequest({ action: "profile", on: true }, "up", null, event.currentTarget),
          { disabled: busy, dataset: { wait: "net:profile:on", helperWait: busy ? "1" : "0" } },
        ),
        " ",
        actionButton(
          "Undo",
          (event) => netRequest({ action: "profile", on: false }, "up", null, event.currentTarget),
          { disabled: busy, dataset: { wait: "net:profile:off", helperWait: busy ? "1" : "0" } },
        ),
      ),
    );
  } else if (change) {
    net.profile.replaceChildren(
      el(
        "p",
        { className: "setting-desc" },
        `Your WiFi connection ${change.name} is also set to retry without limit, by a separate setting (since ${new Date(change.at * 1000).toLocaleDateString()}). `,
        actionButton(
          "Undo",
          (event) => netRequest({ action: "profile", on: false }, "up", null, event.currentTarget),
          { disabled: busy, dataset: { wait: "net:profile:off", helperWait: busy ? "1" : "0" } },
        ),
      ),
    );
  } else if (prof && trap) {
    net.profile.replaceChildren(
      el(
        "p",
        { className: "setting-desc" },
        `Your WiFi connection ${prof} stops after a few failures. It then waits for someone to reconnect it manually. A box with no screen cannot ask for this. ` +
          "Enable automatic retries to set the connection to retry without limit. Wrong passwords are also retried. You can undo this here or by uninstalling. ",
        actionButton(
          "Enable automatic retries",
          (event) => {
            netRequest({ action: "profile", on: true }, "up", null, event.currentTarget);
          },
          { disabled: busy, dataset: { wait: "net:profile:on", helperWait: busy ? "1" : "0" } },
        ),
      ),
    );
  } else {
    net.profile.replaceChildren();
  }
  document.getElementById("up-retries-group").hidden =
    !document.getElementById("net-retry-defaults").childElementCount &&
    !net.profile.childElementCount;
  const changes = ["net-handover", "net-other-ap", "net-wifisync"].some(
    (id) => document.getElementById(id).childElementCount,
  );
  document.getElementById("net-changes").hidden = !changes;
  applyChangesHidden();
  const lead = document.getElementById("net-changes-lead");
  lead.hidden = !(inv && inv.uplink && inv.uplink.backend === "networkmanager");
  lead.textContent =
    "NetworkManager runs this box's WiFi and network connections, and irate-box makes its changes through it.";
  const evs = (uplink && uplink.events) || [];
  // One line per event: when, then what.
  AW.drawKept(net.events, [
    ...evs
      .slice(-25)
      .reverse()
      .map((entry) =>
        el(
          "li",
          {},
          el("time", {
            className: "ev-time",
            dateTime: new Date(entry.at * 1000).toISOString(),
            textContent: new Date(entry.at * 1000).toLocaleString([], {
              month: "short",
              day: "numeric",
              hour: "2-digit",
              minute: "2-digit",
            }),
          }),
          el("span", {
            className: "ev-text",
            textContent:
              entry.iface &&
              Object.values((uplink && uplink.links) || {}).filter((l) => l.watched)
                .length > 1
                ? `${entry.iface}: ${entry.text}`
                : entry.text,
          }),
        ),
      ),
  ]);
  const down = uplink && !uplink.stale && uplink.state !== "up" && !uplink.unsteady;
  badge("network", down ? "!" : "");

  const stale = !inv || Date.now() / 1000 - inv.at > 60 * 60;
  if (stale && !busy && !netAsked && paneShown("network")) {
    netAsked = true;
    netRequest({ action: "scan" }, "scan");
    return;
  }
  showWait(netWaiting);
  markHelperWait(document.getElementById("network"), busy);
  clearTimeout(netPoll);
  netPoll = setTimeout(
    loadNetwork,
    busy ? 2000 : paneShown("network") ? 10000 : 60000,
  );
}

async function loadNetwork() {
  try {
    renderNetwork(await getJSON("/admin/network"));
  } catch (err) {
    console.error("network pane:", err);
    net.when.textContent = "Could not read the network report.";
    clearTimeout(netPoll);
    netPoll = setTimeout(loadNetwork, 30000);
  }
}

// NetworkManager's box defaults: each with the value in use and the file it comes from; a change goes
// to irate-box's own drop-in. Choices kept while the page polls, until saved.
let defaultsScope = ""; // '' the whole box, else an interface
const PER_IFACE = ["auth_retries", "cloned_mac", "powersave", "scan_mac"];
const RETRY_DEFAULTS = ["autoconnect_retries", "auth_retries"];
// One section for the box defaults, the retries beside Network recovery included: one Save and one Discard, under
// the defaults' card. Each value is a setting's choice as the page offers it ("default": irate-box sets nothing).
let defaultsSavedKey = "";
const defSec = AW.section({
  id: "net-defaults",
  label: "NetworkManager defaults",
  saved: null,
  warn: () =>
    "NetworkManager reads them at once. Connections use them the next time they connect.",
  save: (changes) => {
    const j = AW.job();
    netRequest(
      {
        action: "defaults",
        changes,
        ...(defaultsScope ? { iface: defaultsScope } : {}),
      },
      "defaults",
      j.done,
    );
    return j;
  },
  onChange: () => renderDefaults(netData && netData.inventory, false),
});
document
  .getElementById("net-defaults-foot")
  .append(defSec.foot, defSec.reason);
document.getElementById("net-retry-go").addEventListener("click", () => {
  const card = document.getElementById("net-defaults-card");
  if (card.scrollIntoView) card.scrollIntoView({ block: "center" });
});
// The WiFi country (hub/wificountry.py): the kernel's now, and the one saved for boot, chosen from tzdata's list.
// A setting: it asks nothing. A warning beside it says where the box and the choice disagree.
// Drawn again only when what it shows changes, so a choice not yet saved isn't lost to the page's polling.
let countryShown = null;
function renderCountry(inv, busy) {
  const box = document.getElementById("net-country");
  if (!box || !inv || !(inv.countries || []).length) return;
  const now = inv.country && inv.country !== "00" ? inv.country : null;
  const saved = inv.country_saved || null;
  const shown = JSON.stringify([now, saved, busy]);
  if (shown === countryShown) return;
  countryShown = shown;
  const names = Object.fromEntries(inv.countries);
  const nameOf = (code) => (names[code] ? `${names[code]} (${code})` : code);
  // Why the radios may not use the country set: an access point announcing another (a client takes it on, and the
  // kernel allows only what both do: its global country reads 98), or a radio that keeps its own (self-managed).
  const announcing = (inv.radios || []).filter((radio) => radio.link && radio.link.country);
  const ownCountry = (inv.radios || []).filter(
    (radio) => ((inv.country_by_phy || {})[radio.phy] || {}).self_managed,
  );
  setupStep(
    "country",
    saved || (now && now !== "98") ? `${nameOf(saved || now)}.` : "No WiFi country is set.",
    saved || now ? "ok" : "warn",
  );
  box.replaceChildren(
    AW.settings(
      [
        {
          key: "country",
          label: "Country",
          kind: "select",
          value: saved || (now && now !== "98" ? now : ""),
          options: [
            ["", "Not set"],
            ...inv.countries.map(([code, name]) => [code, `${name} (${code})`]),
          ],
          warn: (value) => {
            if (!value)
              return now
                ? null
                : "No WiFi country is set. The radios keep to the channels and power allowed everywhere, so the hotspot has fewer channels.";
            const said = [];
            const other = announcing.find((radio) => radio.link.country !== value);
            if (other)
              said.push(
                `The WiFi network that ${other.iface} joins says it is in ${nameOf(other.link.country)}, so the radios use only the channels both countries allow.`,
              );
            if (ownCountry.length)
              said.push(
                `${ownCountry.map((radio) => radio.iface).join(" and ")} ${ownCountry.length === 1 ? "keeps a country of its own" : "keep a country of their own"} and ${ownCountry.length === 1 ? "ignores" : "ignore"} this setting.`,
              );
            if (!said.length && now && now !== value && now !== "98")
              said.push(
                `The radios use ${nameOf(now)} now, not ${nameOf(value)}. The next start applies the saved one.`,
              );
            return said.join(" ") || null;
          },
        },
      ],
      {
        id: "net-country",
        label: "WiFi country",
        why: (changes, values) =>
          !values.country ? "Select a country." : null,
        save: (changes, values) => {
          const j = AW.job();
          netRequest({ action: "country", country: values.country }, "country", j.done);
          return j;
        },
      },
    ),
  );
}

// The box's name on its networks (hub_control box-hostname). Drawn again only when the name or the busy state changes.
const HOSTNAME_RE = /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/;
let hostnameShown = null;
function renderHostname(inv, busy) {
  const box = document.getElementById("net-hostname");
  if (!box || !inv || !inv.host) return;
  const shown = JSON.stringify([inv.host, busy]);
  if (shown === hostnameShown) return;
  hostnameShown = shown;
  box.replaceChildren(
    AW.settings(
      [
        {
          key: "hostname",
          label: "Name",
          kind: "text",
          value: inv.host,
          warn: (value) =>
            value && !HOSTNAME_RE.test(value)
              ? "Use 1 to 63 lowercase letters, digits and hyphens, with no hyphen at the start or the end."
              : value && value !== inv.host
                ? `Devices that open ${inv.host}.local need the new address: ${value}.local.`
                : null,
        },
      ],
      {
        id: "net-hostname",
        label: "Box name",
        why: (changes, values) => (HOSTNAME_RE.test(values.hostname || "") ? null : "Enter a valid name."),
        save: (changes, values) => {
          const j = AW.job();
          netRequest({ action: "hostname", hostname: values.hostname }, "hostname", j.done);
          return j;
        },
      },
    ),
  );
}

// A list said whole: "a", "a and b", "a, b and c".
function listSaid(items) {
  return items.length < 2 ? items.join("") : `${items.slice(0, -1).join(", ")} and ${items[items.length - 1]}`;
}
// NetworkManager's match-device list in words: "driver:eagle_sdio,driver:wl" is "devices with the driver eagle_sdio
// or wl"; "type:wifi" is "WiFi devices". A kind it has no words for is said as written.
function matchSaid(match) {
  const kinds = { driver: "the driver", "interface-name": "the interface name", mac: "the MAC address" };
  const types = { wifi: "WiFi", ethernet: "wired" };
  const by = new Map();
  for (const part of (match || "").split(",").map((p) => p.trim()).filter(Boolean)) {
    const [kind, value] = part.includes(":") ? part.split(/:(.*)/s) : ["", part];
    const key = kinds[kind] || kind === "type" ? kind : "";
    by.set(key, [...(by.get(key) || []), key ? value : part]);
  }
  const typed = by.get("type") || [];
  by.delete("type");
  const said = [...by].map(([kind, values]) =>
    kind ? `${kinds[kind]} ${values.join(" or ")}` : values.join(", "),
  );
  const devices = typed.length ? `${listSaid(typed.map((t) => types[t] || t)).replace(/ and /g, " or ")} devices` : "devices";
  return typed.length || said.length ? `${devices}${said.length ? ` with ${said.join(" or ")}` : ""}` : "";
}
function renderDefaults(inv, busy) {
  const manager =
    inv &&
    inv.stacks &&
    inv.stacks.networkmanager &&
    inv.stacks.networkmanager.defaults;
  const card = document.getElementById("net-defaults-card");
  card.hidden = !manager;
  if (!manager) return;
  const own = (path) => (path || "").split("/").pop();
  const ifaces = Object.keys(manager.ifaces || {});
  if (defaultsScope && !ifaces.includes(defaultsScope)) defaultsScope = "";
  const scope = el(
    "select",
    { "aria-label": "Which connections", disabled: busy },
    el("option", { value: "", textContent: "Every connection on the box" }),
    ...ifaces.map((i) =>
      el("option", { value: i, textContent: `Connections on ${i} only` }),
    ),
  );
  scope.value = defaultsScope;
  scope.addEventListener("change", async (event) => {
    if (
      defSec.dirty() &&
      !await AW.confirmHere("Discard the unsaved changes to the box defaults?", { anchor: event.currentTarget })
    ) {
      scope.value = defaultsScope;
      return;
    }
    defSec.discard();
    defaultsScope = scope.value;
    renderDefaults(netData && netData.inventory, false);
  });
  const savedNow = {};
  const names = defaultsScope ? PER_IFACE : Object.keys(manager.settings);
  // In the settings' words: which one, set to what, and the file's own line after it. Each goes under the setting
  // it is about; one on no setting shown here goes at the end.
  const notesFor = new Map();
  const loose = [];
  const note = (setting, text) => {
    if (names.includes(setting)) notesFor.set(setting, [...(notesFor.get(setting) || []), text]);
    else loose.push(text);
  };
  for (const l of manager.legacy)
    note(
      l.setting,
      `${own(l.file)} also sets this: ${l.means}. It uses an older name that NetworkManager still reads (${l.key}=${l.value}).`,
    );
  for (const x of manager.scoped)
    note(
      (x.settings || [])[0],
      `${own(x.file)} sets ${listSaid(x.labels || Object.keys(x.keys))} only for ${matchSaid(x.match) || `the devices in its section [${x.section}]`}.`,
    );
  for (const path of manager.broken)
    loose.push(`${path} could not be read. NetworkManager can also fail to read it.`);
  const mineIf = (manager.ifaces_mine || {})[defaultsScope] || {};
  const rows = names.map((name) => {
    const setting = manager.settings[name];
    const sel = el("select", {
      "aria-label": setting.label,
      disabled: busy || defSec.disabled(),
    });
    const boxNow =
      setting.value === null
        ? `NetworkManager's own: ${setting.nm_default}`
        : setting.values[setting.value] || setting.value;
    // "default" means irate-box sets nothing here: said as what applies then, not as NetworkManager's
    // own when another file (the image's) sets it.
    const other =
      setting.value !== null && setting.mine === null
        ? "Leave as set by another file"
        : null;
    const opts = [
      [
        "default",
        defaultsScope
          ? "Use box default"
          : other || "Use NetworkManager default",
      ],
      ...Object.entries(setting.values).map(([v, l]) => [v, cap1(l)]),
    ];
    const cur = defaultsScope ? (mineIf[name] ?? null) : setting.mine;
    if (setting.kind === "count" && cur !== null && !(cur in setting.values))
      opts.push([cur, `${cur} tries`]);
    for (const [v, label] of opts)
      sel.append(el("option", { value: v, textContent: label }));
    const known = (v) => (opts.some(([o]) => o === v) ? v : "default");
    savedNow[name] = known(cur !== null ? cur : "default");
    const chosen = defSec.loaded() ? defSec.get(name) : undefined;
    sel.value = chosen !== undefined ? known(chosen) : savedNow[name];
    sel.addEventListener("change", () => defSec.set(name, sel.value, true));
    let now;
    if (defaultsScope) {
      const effective = manager.ifaces[defaultsScope][name];
      now =
        effective.value === null
          ? `now NetworkManager's own: ${setting.nm_default}`
          : `now ${setting.values[effective.value] || effective.value}, from ${
              effective.section && effective.section.includes("-irate-box-")
                ? `irate-box's setting for ${defaultsScope}`
                : `${own(effective.file)} [${effective.section}]`
            }${effective.unsure ? " (if it matches this device)" : ""}`;
    } else {
      now =
        setting.value === null
          ? `now NetworkManager's own: ${setting.nm_default}`
          : `now ${setting.values[setting.value] || setting.value}, set by ${setting.mine !== null ? "irate-box's file" : own(setting.file)}`;
    }
    // What each word choice means, said once under them: the box default, NetworkManager's own.
    const means = [
      defaultsScope ? `the box default is ${boxNow}` : null,
      setting.value !== null || defaultsScope
        ? `NetworkManager's own is ${setting.nm_default}`
        : null,
    ].filter(Boolean);
    const row = el(
      "label",
      { className: "net-default" },
      el("span", { className: "setting-name", textContent: setting.label }),
      sel,
      el("span", {
        className: "setting-desc",
        textContent:
          cap1(now) + "." + means.map((m) => ` ${cap1(m)}.`).join(""),
      }),
      // Other files' lines on this setting, under it rather than under the card's last setting.
      ...(notesFor.get(name) || []).map((t) =>
        el("span", { className: "setting-desc net-default-note", textContent: t }),
      ),
    );
    row.dataset.name = name;
    return row;
  });
  // The retries go beside the watchdog's own (Network recovery), for the whole box.
  const retries = defaultsScope
    ? []
    : rows.filter((row) => RETRY_DEFAULTS.includes(row.dataset.name));
  document.getElementById("net-retry-defaults").replaceChildren(...retries);
  document.getElementById("up-retries-group").hidden =
    !retries.length && !net.profile.childElementCount;
  rows.unshift(
    el(
      "label",
      { className: "net-default net-default-scope" },
      el("span", { className: "setting-name", textContent: "For" }),
      scope,
      el("span", {
        className: "setting-desc",
        textContent: defaultsScope
          ? `Only what NetworkManager takes per interface. The retry setting applies to the whole box.`
          : "A connection's own setting, or one for its interface, comes first.",
      }),
    ),
  );
  net.defaults.replaceChildren(
    ...rows.filter((row) => !retries.includes(row)),
    ...(loose.length
      ? [
          el(
            "ul",
            { className: "setting-desc" },
            ...loose.map((t) => el("li", { textContent: t })),
          ),
        ]
      : []),
  );
  // The saved values, each time they (or the scope) change: a choice not saved yet is kept over them.
  const key = defaultsScope + "|" + JSON.stringify(savedNow);
  if (key !== defaultsSavedKey && !defSec.saving()) {
    defaultsSavedKey = key;
    defSec.update(savedNow);
  }
  // What the root helper did; a failure is said under Save.
  const dn = netNotes.defaults;
  say(dn && dn.ok ? dn.text : "", true, net.defaultsNote);
}
// mPWRD-OS's wifisync, which switches the WiFi radio off while meshtasticd's WiFi setting is off: a switch, with
// undo back to how the image had it. Shown only where it is installed.
function renderWifisync(inv, data, busy) {
  const box = document.getElementById("net-wifisync");
  const h = inv && netHazards(inv).find((x) => x.id === "wifisync");
  const rec = data.wifisync || {};
  if (!h) {
    box.replaceChildren();
    return;
  }
  const on = h.status !== "ok";
  // How systemd has it (enabled, disabled, masked, or another of is-enabled's words) and whether it runs: an
  // older inventory without them says enabled or disabled from the finding alone.
  const unitWord = (word) => (["enabled", "disabled", "masked"].includes(word) ? word : `set to "${word}" by systemd`);
  const said =
    h.unit_state === undefined
      ? on
        ? "enabled"
        : "disabled"
      : `${unitWord(h.unit_state)}, and ${h.running ? "running" : "stopped"}`;
  const rows = [
    el(
      "p",
      { className: "setting-desc", dataset: { change: "wifisync" } },
      `The mPWRD-OS wifisync service is ${said}. ${
        on
          ? "It switches the WiFi radio off whenever the WiFi setting of meshtasticd is off. " +
            "This disconnects the box from its network and stops the hotspot."
          : "It leaves the WiFi radio alone."
      } `,
      actionButton(
        on ? "Disable wifisync" : "Enable wifisync",
        (event) =>
          netRequest({ action: "wifisync", do: on ? "off" : "on" }, "wifisync", null, event.currentTarget),
        { className: "small", disabled: busy, dataset: { wait: `net:wifisync:${on ? "off" : "on"}`, helperWait: busy ? "1" : "0" } },
      ),
      rec.was ? " " : null,
      rec.was
        ? actionButton(
            `Undo: ${unitWord(rec.was)}, as the image had it`,
            (event) => netRequest({ action: "wifisync", do: "undo" }, "wifisync", null, event.currentTarget),
            { className: "small", disabled: busy, dataset: { wait: "net:wifisync:undo", helperWait: busy ? "1" : "0" } },
          )
        : null,
    ),
  ];
  const n = netNotes.wifisync;
  if (n)
    rows.push(
      el("p", {
        className: `setting-desc action-note${n.ok ? "" : " bad"}`,
        role: "status",
        textContent: n.text,
      }),
    );
  box.replaceChildren(...rows);
}

// Hotspot profiles that are not irate-box's (an image's setup hotspot): removed (kept for undo), or left
// and no longer listed. Started, one would take the box off its own network.
function renderOtherAp(inv, data, busy) {
  const box = document.getElementById("net-other-ap");
  const nm = inv && inv.stacks && inv.stacks.networkmanager;
  const chosen = data.other_ap || {};
  const others = ((nm && nm.wifi_profiles) || []).filter(
    (profile) => profile.mode === "ap" && profile.name !== "irate-box-ap",
  );
  const rows = [];
  for (const other of others) {
    const c = chosen[other.uuid];
    const what = `an earlier hotspot profile, ${other.name} (network name ${other.ssid})${/^armbian/i.test(other.ssid || "") ? ", Armbian's setup hotspot" : ", probably the system's own setup hotspot"}`;
    if (c && c.choice === "left") {
      rows.push(
        el(
          "p",
          {
            className: "setting-desc",
            dataset: { change: `otherap:${other.uuid}` },
          },
          `Ignored: ${what}. The profile is not disabled. `,
          actionButton(
            "Stop ignoring profile",
            (event) =>
              netRequest(
                { action: "otherap", uuid: other.uuid, do: "undo" },
                "otherap",
                null,
                event.currentTarget,
              ),
            { className: "small", disabled: busy, dataset: { wait: `net:otherap:${other.uuid}:undo`, helperWait: busy ? "1" : "0" } },
          ),
        ),
      );
      continue;
    }
    rows.push(
      el(
        "p",
        { className: "setting-desc", dataset: { change: `otherap:${other.uuid}` } },
        `This box has ${what}. ` +
          (other.active
            ? "It is running now. It holds the WiFi, so the network link of the box and the irate-box hotspot cannot use it. "
            : other.autoconnect
              ? "It is set to connect automatically. At boot it can take over the WiFi and disconnect the box from its network. "
              : "It is disabled and does not connect automatically, so irate-box has the WiFi and runs its own hotspot. ") +
          "Delete the profile (the box keeps a copy that you can restore) or ignore it. Ignoring does not disable the profile. ",
        actionButton(
          "Delete profile",
          (event) => {
            netRequest(
                { action: "otherap", uuid: other.uuid, do: "remove" },
                "otherap",
                null,
                event.currentTarget,
              );
          },
          { className: "small", disabled: busy, dataset: { wait: `net:otherap:${other.uuid}:remove`, helperWait: busy ? "1" : "0" } },
        ),
        " ",
        actionButton(
          "Ignore profile",
          (event) =>
            netRequest(
              { action: "otherap", uuid: other.uuid, do: "leave" },
              "otherap",
              null,
              event.currentTarget,
            ),
          { className: "small", disabled: busy, dataset: { wait: `net:otherap:${other.uuid}:leave`, helperWait: busy ? "1" : "0" } },
        ),
      ),
    );
  }
  for (const [uuid, c] of Object.entries(chosen)) {
    if (c.choice !== "removed") continue;
    rows.push(
      el(
        "p",
        { className: "setting-desc", dataset: { change: `otherap:${uuid}` } },
        `The earlier hotspot profile ${c.name} (network name ${c.ssid}) was deleted on ${new Date(c.at * 1000).toLocaleDateString()}. The box keeps a copy. `,
        actionButton(
          "Restore profile",
          (event) => netRequest({ action: "otherap", uuid, do: "undo" }, "otherap", null, event.currentTarget),
          { className: "small", disabled: busy, dataset: { wait: `net:otherap:${uuid}:undo`, helperWait: busy ? "1" : "0" } },
        ),
        " ",
        actionButton(
          "Delete retained copy permanently",
          async (event) => {
            if (
              await AW.confirmHere(
                `Delete the retained copy of ${c.name} permanently? You cannot restore it afterwards.`, { anchor: event.currentTarget })
            )
              netRequest({ action: "otherap", uuid, do: "forget" }, "otherap", null, event.currentTarget);
          },
          { className: "small", disabled: busy },
        ),
      ),
    );
  }
  const n = netNotes.otherap;
  if (n)
    rows.push(
      el("p", {
        className: `setting-desc action-note${n.ok ? "" : " bad"}`,
        role: "status",
        textContent: n.text,
      }),
    );
  box.replaceChildren(...rows);
}

// The networks NetworkManager has seen, to pick one rather than type its name: the form filled with its
// name and security, the password left to type. A fresh scan on a radio the hotspot shares can move it.
function renderVisible(inv, busy) {
  const box = document.getElementById("net-visible");
  const nm = inv && inv.stacks && inv.stacks.networkmanager;
  const nets = (nm && nm.visible) || [];
  const shared =
    inv &&
    inv.radios.some(
      (radio) =>
        radio.type === "AP" &&
        inv.radios.some((m) => m.type === "managed" && m.phy === radio.phy),
    );
  const scanAgain = actionButton(
    "Run scan",
    (event) => netRequest({ action: "scan", rescan: true }, "scan", null, event.currentTarget),
    { disabled: busy, className: "small", dataset: { wait: "net:scan:rescan", helperWait: busy ? "1" : "0" } },
  );
  const fields = joinForm.elements;
  box.replaceChildren(
    el(
      "p",
      { className: "setting-desc" },
      nets.length
        ? `Networks the box can see (from ${inv ? new Date(inv.at * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "its last look"}). Select one, then enter its password. `
        : "No networks were seen in the last scan. ",
      scanAgain,
      shared
        ? " The hotspot shares this radio, so guests can lose it for a moment."
        : "",
    ),
    ...(nets.length
      ? [
          el(
            "div",
            { className: "table-scroll" },
            el(
              "table",
              { className: "admin-table net-visible-table" },
              el(
                "thead",
                {},
                el(
                  "tr",
                  {},
                  ...[
                    "Network",
                    "Signal",
                    "Band",
                    "Channel",
                    "Access points",
                    "Security",
                    "",
                  ].map((h) => el("th", { textContent: h })),
                ),
              ),
              el(
                "tbody",
                {},
                ...nets.slice(0, 25).map((n) =>
                  el(
                    "tr",
                    {},
                    el(
                      "td",
                      {},
                      el("strong", { textContent: n.ssid }),
                      n.known
                        ? el("span", {
                            className: "info-pill",
                            textContent: "known",
                          })
                        : null,
                    ),
                    el("td", { className: "num", textContent: `${n.signal}%` }),
                    el("td", { textContent: n.bands.join(", ") }),
                    el("td", {
                      className: "num",
                      textContent: n.channels.join(", "),
                    }),
                    el("td", {
                      className: "num",
                      textContent: String(n.aps || 1),
                    }),
                    el("td", { textContent: n.security || "open" }),
                    el(
                      "td",
                      {},
                      n.kind
                        ? actionButton(
                            "Use this network",
                            () => {
                              fields.ssid.value = n.ssid;
                              fields.security.value = n.kind;
                              fields.hidden.checked = false;
                              joinOpen();
                              (n.kind === "open" ? fields.ssid : fields.psk).focus();
                            },
                            {
                              className: "small",
                              disabled: busy || n.known,
                              title: n.known ? "Already known" : "",
                            },
                          )
                        : el("span", {
                            className: "setting-desc",
                            textContent: "needs a sign-in (802.1X)",
                          }),
                    ),
                  ),
                ),
              ),
            ),
          ),
        ]
      : []),
  );
}

// One connection's own settings: each with its value now and the choices, the risky side said; a change
// goes to that connection's profile (where it lasts) and takes effect the next time it connects.
const CONN_FIELDS = [
  [
    "autoconnect",
    "Autoconnect",
    [
      ["yes", "yes"],
      ["no", "no, manual connection only"],
    ],
    (profile) => (profile.autoconnect ? "yes" : "no"),
    "Disabled: the box never joins this network automatically.",
  ],
  [
    "priority",
    "Connection priority",
    "num:-999:999",
    (profile) => String(profile.priority ?? 0),
    "A higher number wins when several known networks are in range. 0 is the NetworkManager default.",
  ],
  [
    "autoconnect_retries",
    "Connection retries",
    [
      ["-1", "use box default"],
      ["0", "without limit"],
      ["1", "once"],
      ["4", "4 times, then 5 minutes blocked"],
    ],
    (profile) => String(profile.autoconnect_retries ?? -1),
    "",
  ],
  [
    "auth_retries",
    "Authentication retries",
    [
      ["-1", "use box default"],
      ["0", "without limit"],
      ["3", "3 times, then waits for manual reconnection"],
    ],
    (profile) => String(profile.auth_retries ?? -1),
    "Without limit also means that a wrong password is retried without limit.",
  ],
  [
    "metered",
    "Metered connection",
    [
      ["unknown", "NetworkManager detects it"],
      ["yes", "yes"],
      ["no", "no"],
    ],
    (profile) => profile.metered || "unknown",
    "For the hotspot of a phone, select yes. Updates and library downloads then wait for another network.",
  ],
  [
    "cloned_mac",
    "Randomised MAC",
    [
      ["", "use box default"],
      ["permanent", "the hardware address of the board"],
      ["preserve", "as the device has it"],
      ["random", "random each time"],
      ["stable", "stable, generated for this connection"],
      ["stable-ssid", "stable, generated for each network"],
    ],
    (profile) => profile.cloned || "",
    "Random: the router sees a new device each time. A reserved address or MAC filter stops working.",
  ],
  [
    "bssid",
    "Access-point lock",
    "bssid",
    (profile) => profile.bssid_lock || "",
    "Locked: the box cannot roam. If that access point goes away, the box stays off the network.",
  ],
  [
    "band",
    "Band",
    [
      ["", "any"],
      ["bg", "2.4 GHz only"],
      ["a", "5 GHz only"],
    ],
    (profile) => profile.band_lock || "",
    "2.4 GHz reaches further and is busier. 5 GHz is faster with less reach. A hotspot on the same radio follows it.",
  ],
  [
    "channel",
    "Channel",
    "num:0:196",
    (profile) => String(profile.channel ?? 0),
    "0 is any. A band must be selected.",
  ],
  [
    "powersave",
    "Power saving",
    [
      ["0", "use box default"],
      ["2", "disabled"],
      ["3", "enabled"],
      ["1", "leave to the driver"],
    ],
    (profile) => String(profile.powersave ?? 0),
    "Enabled: the box answers more slowly, and some drivers disconnect.",
  ],
  [
    "hidden",
    "Hidden network",
    [
      ["no", "no"],
      ["yes", "yes"],
    ],
    (profile) => (profile.hidden ? "yes" : "no"),
    "Yes when the network does not announce its name.",
  ],
  [
    "dhcp_timeout",
    "Address timeout (s)",
    "num:0:3600",
    (profile) => String(profile.dhcp_timeout ?? 0),
    '0 is the NetworkManager default of 45 s. A longer time can hide a dead link as "connecting".',
  ],
];
const connOpen = new Set();
// One network's own settings: a section each (its id the connection's), drawn again with the list and its draft kept.
function connSettings(profile, inv, data, busy, radio) {
  const ho = inv && inv.handover;
  const lasts = !profile.netplan || (ho && ho.integrated);
  const changed = (data.conn_changes || {})[profile.uuid];
  const sec = AW.section({
    id: `net-conn-${profile.uuid}`,
    label: `Settings for ${profile.ssid || profile.name}`,
    saved: Object.fromEntries(CONN_FIELDS.map(([n, , , now]) => [n, now(profile)])),
    warn: () =>
      "They take effect the next time the box connects. Undo restores the previous settings.",
    save: (changes) => {
      const j = AW.job();
      netRequest(
        { action: "connection", uuid: profile.uuid, changes },
        "connection",
        j.done,
      );
      return j;
    },
    onChange: () => netData && renderNetwork(netData),
  });
  const fields = CONN_FIELDS.map(([name, label, kind, now, help]) => {
    let input;
    const cur = now(profile);
    if (Array.isArray(kind)) {
      const opts = kind.some(([v]) => v === cur) ? kind : [...kind, [cur, cur]];
      input = el(
        "select",
        { "aria-label": label, disabled: busy || !lasts },
        ...opts.map(([v, t]) => el("option", { value: v, textContent: t })),
      );
    } else if (kind === "bssid") {
      const aps = new Set(
        [cur, radio && radio.link && radio.link.bssid]
          .filter(Boolean)
          .map((b) => b.toLowerCase()),
      );
      input = el(
        "select",
        { "aria-label": label, disabled: busy || !lasts },
        el("option", { value: "", textContent: "any (roams)" }),
        ...[...aps].map((b) =>
          el("option", {
            value: b,
            textContent: `${b}${radio && radio.link && radio.link.bssid && radio.link.bssid.toLowerCase() === b ? " (on it now)" : ""}`,
          }),
        ),
      );
    } else {
      const [, lo, hi] = kind.split(":");
      input = el("input", {
        type: "number",
        min: lo,
        max: hi,
        step: 1,
        "aria-label": label,
        disabled: busy || !lasts,
      });
    }
    input.value = sec.get(name) ?? cur;
    input.addEventListener("change", () => sec.set(name, input.value, true));
    return el(
      "label",
      { className: "net-default" },
      el("span", { className: "setting-name", textContent: label }),
      input,
      help
        ? el("span", { className: "setting-desc", textContent: help })
        : null,
    );
  });
  const cn = netNotes.connection;
  const box = el(
    "details",
    { className: "net-conn-settings", open: connOpen.has(profile.uuid) },
    el("summary", { textContent: "Settings for this network" }),
    lasts
      ? null
      : el("p", {
          className: "setting-desc",
          textContent:
            "netplan writes this connection again at every boot, so a setting for this connection alone is lost. Select Manage with NetworkManager (above) to change these settings.",
        }),
    changed
      ? el(
          "p",
          { className: "setting-desc" },
          `Changed here: ${changed.changed.join(", ")}. `,
          actionButton(
            "Undo",
            (event) => {
              netRequest(
                  { action: "connection", uuid: profile.uuid, undo: true },
                  "connection",
                  null,
                  event.currentTarget,
                );
            },
            { disabled: busy, dataset: { wait: `net:connection:${profile.uuid}:undo`, helperWait: busy ? "1" : "0" } },
          ),
        )
      : null,
    el("div", { className: "net-defaults" }, ...fields),
    ...(lasts ? [sec.foot, sec.reason] : []),
    cn && cn.ok
      ? el("p", {
          className: `setting-desc action-note${cn.ok ? "" : " bad"}`,
          role: "status",
          textContent: cn.text,
        })
      : null,
  );
  box.addEventListener("toggle", () => {
    if (box.open) connOpen.add(profile.uuid);
    else connOpen.delete(profile.uuid);
  });
  return box;
}

// Connections netplan makes: on a box whose NetworkManager cannot write changes back into netplan,
// offered to be handed over (and back), so a connection's own settings last.
function renderHandover(inv, busy) {
  const ho = inv && inv.handover;
  const rows = [];
  if (ho && ho.integrated) {
    rows.push(
      el("p", {
        className: "setting-desc",
        textContent:
          "NetworkManager here keeps its connections in netplan itself, so a change made to one connection lasts.",
      }),
    );
  } else if (ho && !ho.error) {
    for (const file of ho.files || []) {
      const names = file.connections.map((c) => c.name).join(", ");
      if (file.ok) {
        rows.push(
          el(
            "p",
            {
              className: "setting-desc",
              dataset: { change: `handover:${file.name}` },
            },
            `${names || "Your connection"}: at every boot, netplan writes ${file.connections.length === 1 ? "it" : "them"} again from the file ${file.name}. This undoes any change made here. ` +
              "Select Manage with NetworkManager to keep changes permanently. The connection keeps the same name, password and settings. The box keeps the netplan file aside, so you can undo this. ",
            actionButton(
              "Manage with NetworkManager",
              (event) => {
                netRequest({ action: "handover", name: file.name }, "handover", null, event.currentTarget);
              },
              { disabled: busy, dataset: { wait: `net:handover:${file.name}:on`, helperWait: busy ? "1" : "0" } },
            ),
          ),
        );
      } else {
        rows.push(
          el("p", {
            className: "setting-desc",
            textContent: `${file.name}: ${file.why}`,
          }),
        );
      }
    }
    for (const handover of ho.done || []) {
      const conns = (handover.connections || [])
        .map((c) =>
          (c.keyfile || "")
            .split("/")
            .pop()
            .replace(/\.nmconnection$/, ""),
        )
        .filter(Boolean)
        .join(", ");
      rows.push(
        el(
          "p",
          {
            className: "setting-desc",
            dataset: { change: `handover:${handover.name}` },
          },
          `${conns ? `Your connection ${conns} is` : "Your connections are"} managed by NetworkManager since ${new Date(handover.at * 1000).toLocaleDateString()}. ` +
            `Before, netplan wrote ${conns ? "it" : "them"} again from the file ${handover.name} at every boot, which undid any change made here. The box keeps that file aside. `,
          actionButton(
            "Restore netplan management",
            (event) => {
              netRequest(
                  { action: "handover", name: handover.name, undo: true },
                  "handover",
                  null,
                  event.currentTarget,
                );
            },
            { disabled: busy, dataset: { wait: `net:handover:${handover.name}:undo`, helperWait: busy ? "1" : "0" } },
          ),
        ),
      );
    }
  }
  const hn = netNotes.handover;
  if (hn)
    rows.push(
      el("p", {
        className: `setting-desc action-note${hn.ok ? "" : " bad"}`,
        role: "status",
        textContent: hn.text,
      }),
    );
  net.handover.replaceChildren(...rows);
}

// The changes made here are old news once set up: each can be hidden (a hub setting, the same on every
// device), and one button shows the hidden ones again for a look.
let changesHidden = null,
  changesShowAll = false;
getJSON("/admin/settings")
  .then((st) => {
    changesHidden = st.net_changes_hidden || [];
    applyChangesHidden();
  })
  .catch(() => {});
async function setChangesHidden(list) {
  try {
    changesHidden = (
      await postJSON("/admin/settings", { net_changes_hidden: list })
    ).net_changes_hidden;
  } catch (_) {
    /* kept as it was */
  }
  applyChangesHidden();
}
function applyChangesHidden() {
  const sec = document.getElementById("net-changes");
  if (!sec || changesHidden === null) return;
  const rows = [...sec.querySelectorAll("[data-change]")];
  let hiddenNow = 0;
  for (const row of rows) {
    const id = row.dataset.change,
      isHidden = changesHidden.includes(id);
    row.hidden = isHidden && !changesShowAll;
    hiddenNow += isHidden;
    let b = row.querySelector(":scope > .change-hide");
    if (!b) {
      b = el("button", {
        type: "button",
        className: "link-button change-hide",
      });
      row.append(" ", b);
    }
    b.textContent = isHidden ? "Show this change" : "Hide this change";
    b.title = isHidden
      ? "Show this change here again from now on"
      : "Hide this change here. The change stays as it is. Select Show hidden changes to see it.";
    b.onclick = () =>
      setChangesHidden(
        isHidden
          ? changesHidden.filter((x) => x !== id)
          : [...changesHidden, id],
      );
  }
  // A part whose every change is hidden goes too, box and all.
  for (const id of ["net-handover", "net-other-ap", "net-wifisync"]) {
    const part = document.getElementById(id),
      own = part ? [...part.querySelectorAll("[data-change]")] : [];
    if (part) part.hidden = own.length > 0 && own.every((change) => change.hidden);
  }
  let more = document.getElementById("net-changes-more");
  if (!more) {
    more = el("button", {
      type: "button",
      className: "action-btn small",
      id: "net-changes-more",
    });
    more.addEventListener("click", () => {
      changesShowAll = !changesShowAll;
      applyChangesHidden();
    });
    sec.append(more);
  }
  more.hidden = !hiddenNow;
  more.textContent = changesShowAll
    ? "Hide changes again"
    : `Show hidden changes (${hiddenNow})`;
  // All hidden and folded: the section's heading alone, with its button.
  const lead = document.getElementById("net-changes-lead");
  if (lead)
    lead.dataset.allHidden = String(
      hiddenNow === rows.length && !changesShowAll,
    );
}

// What a review item on this page can do here: another hotspot profile, delete or ignore it (as under Changes made
// here); any review item, accept it as it is (or take that back), on the Box doctor's list as "net:<id>".
function hazardControls(h) {
  const btns = [];
  const ap = /^other-ap:(.+)$/.exec(h.id || "");
  if (ap && h.status === "warn") {
    btns.push(
      actionButton(
        "Delete profile",
        (event) => {
          netRequest(
              { action: "otherap", uuid: ap[1], do: "remove" },
              "otherap",
              null,
              event.currentTarget,
            );
        },
        { className: "small", dataset: { wait: `hazard:otherap:${ap[1]}:remove` } },
      ),
      " ",
      actionButton(
        "Ignore profile",
        (event) =>
          netRequest(
            { action: "otherap", uuid: ap[1], do: "leave" },
            "otherap",
            null,
            event.currentTarget,
          ),
        { className: "small", dataset: { wait: `hazard:otherap:${ap[1]}:leave` } },
      ),
    );
  }
  if (h.status === "warn" || h.status === "accepted") {
    const on = h.status === "accepted";
    btns.push(
      " ",
      el("button", {
        type: "button",
        className: "action-btn small",
        textContent: on ? "Reopen" : "Accept",
        title: on
          ? "Return this item to the review list."
          : "Leave it as it is and take it out of the review count. The Box doctor shows it as accepted too.",
        onclick: async () => {
          try {
            await postJSON("/admin/health", {
              action: on ? "unaccept" : "accept",
              key: `net:${h.id}`,
              title: h.title,
            });
            loadNetwork();
          } catch (error) {
            say(error.message, false, net.scanNote);
          }
        },
      }),
    );
  }
  return btns.length
    ? el("p", { className: "library-buttons" }, ...btns)
    : null;
}

// onDone(ok, why): told whether the root helper did it (a draft cleared only then), or false when the hub refused it.
async function netRequest(body, where, onDone, button) {
  const waitKey = waitKeyOf(button);
  if (button) AW.setBusy(button, true);
  try {
    netWaiting = {
      id: (await postJSON("/admin/network", body)).id,
      where,
      onDone,
      button,
      waitKey,
    };
    delete netNotes[where];
  } catch (err) {
    clearWait({ button, waitKey });
    netNotes[where] = { text: err.message, ok: false };
    if (onDone) onDone(false, err.message);
  }
  loadNetwork();
}

net.scan.addEventListener("click", (event) =>
  netRequest({ action: "scan" }, "scan", null, event.currentTarget),
);
// A network for the box to join: added with consent, at once only when asked (and then said what it means).
const joinForm = document.getElementById("net-join-form");
const joinPsk = document.getElementById("net-join-psk");
const joinOpen = () => {
  joinPsk.hidden = joinForm.elements.security.value === "open";
  joinForm.elements.psk.required = !joinPsk.hidden;
};
joinForm.elements.security.addEventListener("change", joinOpen);
joinOpen();
function joinAsk(now, button) {
  const fields = joinForm.elements;
  if (!joinForm.reportValidity()) return;
  const ssid = fields.ssid.value;
  // What each button does is said under them (#net-join-says): it acts at once.
  netRequest(
    {
      action: "join",
      ssid,
      security: fields.security.value,
      psk: fields.security.value === "open" ? "" : fields.psk.value,
      hidden: fields.hidden.checked,
      now,
    },
    "join",
    null,
    button,
  );
  fields.psk.value = "";
}
joinForm.addEventListener("submit", (event) => {
  event.preventDefault();
  joinAsk(false, event.submitter);
});
document
  .getElementById("net-join-now")
  .addEventListener("click", (event) => joinAsk(true, event.currentTarget));
// One question at Save for what needs saying, from the settings as they would be saved.
// What a change of the watchdog's levels does, beside Save.
function upWarn(all) {
  let settings = all;
  try {
    settings = readUpForm();
  } catch (_) {
    /* said under Save already; save() says it again */
  }
  const was = (netData && netData.uplink && netData.uplink.chosen) || {};
  const asks = [];
  if (
    settings.roaming === "lock" &&
    (was.roaming !== "lock" || was.lock_bssid !== settings.lock_bssid)
  )
    asks.push(
      `The box reconnects to ${settings.lock_bssid} and stays with it, briefly off the network while it does. If that access point does not answer, the box removes the lock.`,
    );
  if (settings.roaming === "no-scan" && was.roaming !== "no-scan")
    asks.push(
      "No background scans while the hotspot shares the radio. This changes the running WiFi settings, not the WiFi profile.",
    );
  if (
    settings.guests === "ignore" &&
    ["restart", "radio", "reboot"].includes(settings.reach)
  )
    asks.push(
      `The box can ${settings.reach === "restart" ? "restart the network service" : settings.reach === "radio" ? "reset the radio" : "reset the radio and reboot the box"} while guests are on the hotspot.`,
    );
  return asks.length ? asks.join(" ") : null;
}
function upSave() {
  const settings = readUpForm(); // a number that is not one: its reason under Save
  const j = AW.job();
  netRequest({ action: "settings", settings }, "up", j.done);
  return j;
}
net.hold.addEventListener("click", (event) =>
  netRequest({ action: "hold", minutes: 60 }, "up", null, event.currentTarget),
);
net.unhold.addEventListener("click", (event) =>
  netRequest({ action: "hold", minutes: 0 }, "up", null, event.currentTarget),
);
window.addEventListener("hashchange", () => {
  if (paneShown("network")) loadNetwork();
});

// --- the hotspot itself (root/ap.py, the plan from hub/apmode.py) -------------------------------------
const apEl = {
  state: document.getElementById("ap-state"),
  form: document.getElementById("ap-form"),
  radio: document.getElementById("ap-radio"),
  channel: document.getElementById("ap-channel"),
  ssid: document.getElementById("ap-ssid"),
  ssidLabel: document.getElementById("ap-ssid-label"),
  second: document.getElementById("ap-second"),
  secondField: document.getElementById("ap-second-field"),
  nameNote: noteEl("ap-name-note"),
  saveNames: document.getElementById("ap-save-names"),
  take: document.getElementById("ap-take"),
  takeLabel: document.getElementById("ap-take-label"),
  sw: document.getElementById("ap-switch"),
  tryB: document.getElementById("ap-try"),
  confirmB: document.getElementById("ap-confirm"),
  note: noteEl("ap-note"),
};
let apRun = null;
let apWait = null; // {id, until}: a request to the root helper, and when to stop waiting for it
function apFill(sel, values, keep) {
  const want = keep !== undefined ? keep : sel.value;
  sel.replaceChildren(
    el("option", { value: "", textContent: "Automatic" }),
    ...values.map((v) =>
      el("option", { value: String(v), textContent: String(v) }),
    ),
  );
  sel.value = values.map(String).includes(String(want)) ? String(want) : "";
}
function renderAp(run) {
  apRun = run;
  if (netData) drawApHealth();
  const plan = run.up ? run.plan : run.preview;
  // Every plan runs on ap0 (hotspot_iface): beside the WiFi link on a shared radio, alone on a radio it holds. A plan
  // recorded before (no hotspot_iface) ran on the radio's own interface when it had the radio to itself.
  const shared = (q) => q.kind === "own-channel" || q.kind === "follow";
  const where = (q) =>
    q && q.channel
      ? ` on ${
          q.hotspot_iface
            ? shared(q)
              ? "a second interface beside " + q.iface
              : `${q.hotspot_iface}, on the radio of ${q.iface}`
            : q.iface === "ap0" || shared(q)
              ? "a second interface beside " + q.iface
              : q.iface
        }, channel ${q.channel}`
      : "";
  apEl.state.textContent = run.up
    ? `On${where(plan)}. ${plan.text}${run.confirmed === false ? " Your WiFi link is disabled. Join the hotspot network and open the hub. Then select Keep hotspot settings. If you do not, the WiFi link returns automatically." : ""}`
    : plan
      ? `Off. Switched on, it would run${where(plan)}. ${plan.text}${plan.to_try ? " Whether it can keep a channel of its own here is still to be tried." : ""}${plan.why ? ` (${plan.why})` : ""}`
      : "Off. The radios have not been checked yet. Select Refresh, above.";
  if (run.note) say(run.note, true, apEl.note);
  const radio = apEl.radio.value;
  apFill(
    apEl.radio,
    (run.radios || []).map((runRadio) => runRadio.iface),
    (run.owner || {}).radio || radio,
  );
  const chans = (
    (run.radios || []).find(
      (runRadio) => runRadio.iface === (apEl.radio.value || (plan && plan.iface)),
    ) ||
    (run.radios || [])[0] || { channels: [] }
  ).channels;
  apFill(apEl.channel, chans, (run.owner || {}).channel);
  apEl.sw.textContent = run.up ? "Disable hotspot" : "Enable hotspot";
  apEl.takeLabel.hidden = run.up || !(plan && plan.needs_choice);
  apEl.tryB.hidden = run.up || !(plan && plan.to_try);
  apEl.confirmB.hidden = !(run.up && run.confirmed === false);
  [apEl.sw, apEl.tryB, apEl.confirmB, apEl.saveNames].forEach((b) => {
    b.disabled = !!apWait;
  });
  apNamesShow();
}
// The hotspot's name, and the second network's in two-network mode: the first is "Hotspot name" in the
// one-network modes and "Open network name" in two. A field the owner is typing in is not overwritten.
function apBytes(text) {
  return typeof TextEncoder !== "undefined"
    ? new TextEncoder().encode(text).length
    : text.length;
}
function apSuffix(ssid) {
  const suffix = " (encrypted)";
  let name = ssid || "Irate-Box";
  while (apBytes(name) > 32 - apBytes(suffix)) name = name.slice(0, -1);
  return name.trimEnd() + suffix;
}
function apNamesShow() {
  if (!apEl.ssid) return;
  const settings = (hsData && hsData.settings) || {};
  const mode =
    (hsData && (hsChosen() || settings.mode)) || settings.mode || "open";
  const two = mode === "two";
  apEl.ssidLabel.textContent = two ? "Open network name" : "Hotspot name";
  apEl.secondField.hidden = !two;
  if (!apEl.ssid.dataset.dirty) apEl.ssid.value = settings.ssid || "Irate-Box";
  if (two && !apEl.second.dataset.dirty)
    apEl.second.value = settings.second_ssid || "";
  if (two) apEl.second.placeholder = apSuffix(apEl.ssid.value.trim());
  apEl.saveNames.disabled = !!apWait;
}
async function apSaveNames() {
  if (!hsData) {
    say(
      "The hotspot settings have not been read yet. Try again in a moment.",
      false,
      apEl.nameNote,
    );
    return;
  }
  const ssid = apEl.ssid.value.trim();
  const second = apEl.second.value.trim();
  const settings = { ...hsData.settings, ssid, second_ssid: second };
  try {
    const reply = await postJSON("/admin/hotspot", { settings });
    hsData.settings = reply.settings || settings;
    hsSavedKey = "";
    delete apEl.ssid.dataset.dirty;
    delete apEl.second.dataset.dirty;
    say(
      "Saved. Devices on the hotspot rejoin under the new name.",
      true,
      apEl.nameNote,
    );
    if (apRun && apRun.up) {
      const body = { action: "on" };
      if (apEl.radio.value) body.radio = apEl.radio.value;
      if (apEl.channel.value) body.channel = Number(apEl.channel.value);
      apAct(body);
    } else {
      loadHotspot();
    }
    apNamesShow();
  } catch (err) {
    say(err.message, false, apEl.nameNote);
  }
}
async function loadAp() {
  try {
    const reply = await getJSON("/admin/hotspot");
    renderAp(reply.running || {});
    if (apWait) {
      const done = ((reply.running || {}).at || 0) * 1000 > apWait.since;
      if (done || Date.now() > apWait.until) {
        apWait = null;
        renderAp(reply.running || {});
      } else setTimeout(loadAp, 2000);
    }
  } catch (_) {
    apEl.state.textContent = "Could not read the hotspot.";
  }
}
async function apAct(body) {
  try {
    await postJSON("/admin/hotspot", body);
    apWait = { since: Date.now() - 1000, until: Date.now() + 90000 };
    say("Request sent. The box is applying it…", true, apEl.note);
    renderAp(apRun || {});
    setTimeout(loadAp, 2000);
  } catch (err) {
    say(err.message, false, apEl.note);
  }
}
apEl.form.addEventListener("submit", (event) => {
  event.preventDefault();
  if (apRun && apRun.up) {
    apAct({ action: "off" });
    return;
  }
  const body = { action: "on" };
  if (apEl.radio.value) body.radio = apEl.radio.value;
  if (apEl.channel.value) body.channel = Number(apEl.channel.value);
  if (!apEl.takeLabel.hidden) {
    if (!apEl.take.checked) {
      say(
        "This radio can do only one thing at a time. Select the checkbox to use it for the hotspot, or leave the hotspot disabled.",
        false,
        apEl.note,
      );
      return;
    }
    body.take_radio = true;
  }
  apAct(body);
});
apEl.radio.addEventListener("change", () => renderAp(apRun || {}));
apEl.tryB.addEventListener("click", () => apAct({ action: "try" }));
apEl.confirmB.addEventListener("click", () => apAct({ action: "confirm" }));
apEl.ssid.addEventListener("input", () => {
  apEl.ssid.dataset.dirty = "1";
  apNamesShow();
});
apEl.second.addEventListener("input", () => {
  apEl.second.dataset.dirty = "1";
  apNamesShow();
});
apEl.saveNames.addEventListener("click", apSaveNames);
window.addEventListener("hashchange", () => {
  if (paneShown("network")) loadAp();
});
if (paneShown("network")) loadAp();
loadNetwork();

// --- the hotspot's own WiFi ----------------------------------------------------------------
// A choice kept in the hub's state (hotspot.py) for the hotspot add-on to apply: open, OWE,
// WPA3 with a published password, or two networks. Modes the radios cannot do are shown, greyed,
// with the reason; the chosen mode's warnings are listed under the choices.
const hs = {
  modes: document.getElementById("hs-modes"),
  fields: document.getElementById("hs-fields"),
  second: document.getElementById("hs-second"),
  secondLabel: document.getElementById("hs-second-label"),
  secondBox: document.getElementById("hs-second-box"),
  password: document.getElementById("hs-password"),
  passwordLabel: document.getElementById("hs-password-label"),
  generate: document.getElementById("hs-generate"),
  wpa2: document.getElementById("hs-wpa2"),
  wpa2Label: document.getElementById("hs-wpa2-label"),
  wpa2Desc: document.getElementById("hs-wpa2-desc"),
  warnings: document.getElementById("hs-warnings"),
  note: document.getElementById("hs-note"),
};
let hsData = null,
  hsSavedKey = "";
// The hotspot's own WiFi as a section: the mode, the second network, the password and WPA2; a reload of the page's
// data keeps a change in progress (and says if the saved settings moved under it).
const hsSec = AW.section({
  id: "hotspot-security",
  label: "Hotspot security",
  saved: null,
  warn: (c, v) =>
    v.mode !== "open" ? "Read the warnings under the choices." : null,
  save: async (c, v) => {
    const settings = {
      ...v,
      ssid: (hsData && hsData.settings && hsData.settings.ssid) || "Irate-Box",
      second_ssid:
        (hsData && hsData.settings && hsData.settings.second_ssid) || "",
    };
    const reply = await postJSON("/admin/hotspot", { settings });
    loadHotspot();
    return resultSaid(reply);
  },
  onChange: () => hsDraw(hsSec.values()),
});
document.getElementById("hs-foot").append(hsSec.foot, hsSec.reason);
// The hotspot's move interval (hub/uplink.py's hotspot_move, still saved in /etc/hub/uplink.json): a hotspot that
// follows the link moves at most this often, by channel switch or by starting again.
const hsMove = { input: document.getElementById("hs-move-seconds") };
const hsMoveSec = AW.section({
  id: "hotspot-move",
  label: "Hotspot moves",
  saved: null,
  why: (changes) => {
    const n = Number(changes.hotspot_move);
    return Number.isInteger(n) && n >= 30 && n <= 86400 ? "" : "Enter a whole number of seconds from 30 to 86400.";
  },
  onChange: () => hsMoveDraw(),
  save: (changes, values) => {
    const base = (netData && netData.uplink && netData.uplink.chosen) || {};
    const j = AW.job();
    netRequest({ action: "settings", settings: { ...base, hotspot_move: Number(values.hotspot_move) } }, "up", j.done);
    return j;
  },
});
document.getElementById("hs-move-foot").append(hsMoveSec.foot, hsMoveSec.reason);
function hsMoveDraw() {
  if (!hsMoveSec.loaded() || document.activeElement === hsMove.input) return;
  hsMove.input.value = String(hsMoveSec.get("hotspot_move") ?? 300);
}
hsMove.input.addEventListener("input", () => {
  const n = Number(hsMove.input.value);
  hsMoveSec.set("hotspot_move", Number.isInteger(n) ? n : hsMove.input.value, true);
});
function syncHotspotMove() {
  const chosen = netData && netData.uplink && netData.uplink.chosen;
  if (chosen) hsMoveSec.update({ hotspot_move: Number(chosen.hotspot_move ?? 300) });
}
// What the page shows, into the draft (the controls drew themselves).
function hsTouched() {
  for (const [k, v] of Object.entries({
    mode: hsChosen(),
    second: hs.second.value,
    password: hs.password.value,
    allow_wpa2: hs.wpa2.checked,
  }))
    hsSec.set(k, v, true);
}
// The draft (or the saved settings) drawn.
function hsDraw(v) {
  if (!hsData || !v) return;
  const data = hsData;
  AW.choices(
    hs.modes,
    "hs-mode",
    data.modes.map((m) => ({
      value: m,
      title: data.label[m],
      desc: data.what[m],
      why: data.available[m],
    })),
    {
      value: v.mode,
      onChange: () => {
        hsTouched();
        hsShowFields();
      },
    },
  );
  hs.second.value = v.second;
  hs.password.value = v.password || "";
  hs.wpa2.checked = !!v.allow_wpa2;
  hsShowFields();
}

function hsChosen() {
  const checked = hs.modes.querySelector('input[name="hs-mode"]:checked');
  return checked ? checked.value : "open";
}

function hsShowFields() {
  if (!hsData) return;
  const mode = hsChosen();
  const needsPw =
    mode === "sae" || (mode === "two" && hs.second.value === "sae");
  // The whole group: the drop-down shows as chips, which are not the <select> and would stay.
  hs.secondBox.hidden = mode !== "two";
  hs.password.parentElement.hidden = hs.passwordLabel.hidden = !needsPw;
  hs.wpa2Label.hidden = !needsPw;
  hs.fields.hidden = mode !== "two" && !needsPw;
  const warn = [...(hsData.warnings[mode] || [])];
  if (mode === "two")
    warn.push(
      ...(hsData.warnings[hs.second.value] || []).filter(
        (w) => !/^Someone can still|^Anyone who knows/.test(w),
      ),
    );
  if (needsPw && hs.wpa2.checked) warn.push(hsData.wpa2_warning);
  hs.warnings.replaceChildren(
    ...warn.map((w) => checkItem("warn", w, "", "")),
    checkItem("warn", hsData.always, "", ""),
  );
  apNamesShow();
}

function renderHotspot(data) {
  const first = !hsData;
  hsData = data;
  hs.wpa2Desc.textContent =
    "Let older WPA2 devices join too (WPA3 transition mode).";
  const settings = data.settings;
  const saved = {
    mode: settings.mode,
    second: settings.second,
    password: settings.password || "",
    allow_wpa2: !!settings.allow_wpa2,
  };
  // Drawn again only when the saved settings change: a field being typed in is not taken away.
  const key = JSON.stringify(saved);
  if (key !== hsSavedKey && !hsSec.saving()) {
    hsSavedKey = key;
    hsSec.update(saved);
  } else if (first) hsDraw(hsSec.values());
  else hsShowFields();
  drawGuestNet(data.share || "off", data.results);
  apNamesShow();
}

// Guests' onward internet (root/share.py): five stops from nobody to everyone, the safest the
// default; held until Save. The "welcome page" is the page a phone is shown when it joins the hotspot.
const GUEST_NET = [
  ["off", "Disabled", "Guests reach the box and nothing else."],
  [
    "users-web",
    "Signed-in devices: web only",
    "A device that is signed in to an account on the hub reaches the web (ports 80 and 443).",
  ],
  [
    "sheet-web",
    "After portal consent: web only",
    "A phone that joins the hotspot is shown the captive portal page of the box. Any device that accepts it reaches the web (ports 80 and 443).",
  ],
  [
    "sheet-all",
    "After portal consent: all permitted traffic",
    "A device that accepts the captive portal page reaches the internet. The containment rules still apply. The box does not forward guest traffic into your local network, into Tailscale or into tunnels, unless an administrator disables them.",
  ],
  [
    "open",
    "All devices: no portal consent",
    "Every device on the hotspot reaches the internet at once, with the same containment rules. The captive portal page stops appearing.",
  ],
];
// Guests' internet as a section of one value. Saved when the box reports the level asked for (the root helper
// applies it); after 40 s without that, the Save is said to have failed and the choice kept.
let guestNetWaiting = null;
const guestSec = AW.section({
  id: "guest-internet",
  label: "Guest internet access",
  saved: null,
  warn: (c) =>
    c.level !== "off"
      ? "Guests' online activity shows as coming from your internet connection."
      : null,
  save: async (c) => {
    await postJSON("/admin/hotspot", { action: "share", level: c.level });
    const j = AW.job();
    guestNetWaiting = { level: c.level, at: Date.now(), job: j };
    setTimeout(loadHotspot, 1500);
    return j;
  },
  onChange: () => drawGuestNet(),
});
document.getElementById("guest-net-foot").append(guestSec.foot, guestSec.reason);
function drawGuestNet(level) {
  const box = document.getElementById("guest-net-chips");
  if (!box) return;
  if (level !== undefined) {
    // Asked: done when the box says the level it was asked for (or, after 40 s, said to look again).
    const w = guestNetWaiting;
    if (w && level === w.level) {
      guestNetWaiting = null;
      w.job.done(true, `Saved: ${GUEST_NET.find((x) => x[0] === level)[2]}`);
    } else if (w && Date.now() - w.at > 40000) {
      guestNetWaiting = null;
      w.job.done(
        false,
        "The box has not applied the change yet. Check the Security doctor, or try again.",
      );
    } else if (w) setTimeout(loadHotspot, 2000);
    if (!guestNetWaiting && guestSec.savedValue("level") !== level)
      return guestSec.update({ level });
  }
  const cur = guestSec.get("level");
  if (!cur) return;
  box.replaceChildren(
    ...GUEST_NET.map(([v, label]) => {
      const b = el("button", {
        type: "button",
        className: "chip" + (v === cur ? " selected" : ""),
        textContent: label,
        disabled: guestSec.disabled(),
        onclick: () => guestSec.set("level", v),
      });
      b.setAttribute("role", "radio");
      b.setAttribute("aria-checked", String(v === cur));
      return b;
    }),
  );
  document.getElementById("guest-net-said").textContent =
    GUEST_NET.find((x) => x[0] === cur)[2] +
    (["users-web", "sheet-web", "sheet-all"].includes(cur)
      ? " The box authorises each device for 12 hours at a time."
      : "");
}

async function loadHotspot() {
  try {
    renderHotspot(await getJSON("/admin/hotspot"));
  } catch (err) {
    console.error("hotspot section:", err);
    say("Could not read the hotspot settings.", false, hs.note);
  }
}

hs.second.addEventListener("change", () => {
  hsTouched();
  hsShowFields();
});
hs.wpa2.addEventListener("change", () => {
  hsTouched();
  hsShowFields();
});
hs.password.addEventListener("input", hsTouched);
hs.generate.addEventListener("click", () => {
  // Easy to read out and type on a phone: no 0/O, 1/l/I. getRandomValues works on plain HTTP.
  const abc = "abcdefghjkmnpqrstuvwxyz23456789";
  // Bytes past the last whole multiple of the alphabet are dropped, so every letter is as likely.
  const chars = [];
  const limit = 256 - (256 % abc.length);
  while (chars.length < 12) {
    for (const v of crypto.getRandomValues(new Uint8Array(16))) {
      if (v < limit && chars.length < 12) chars.push(abc[v % abc.length]);
    }
  }
  hs.password.value = [0, 4, 8]
    .map((i) => chars.slice(i, i + 4).join(""))
    .join("-");
  hsTouched();
});
loadHotspot();

// --- Backup and a new box: offers with sizes -------------------------------------------------
// A backup at a chosen level (settings, settings and data, full image) and a new box or an offline box's
// update (books, toolkits, git repositories), each with its estimated size against a budget.
// The sizes are the hub's (/admin/backup/plan); the kit, the image and the stick are the root helper's.
const bku = {
  level: document.getElementById("backup-level"),
  keys: document.getElementById("backup-syncthing"),
  keysLabel: document.getElementById("backup-keys-label"),
  leftOut: document.getElementById("backup-left-out"),
  goBox: document.getElementById("backup-go-box"),
  go: document.getElementById("backup-go"),
  imageBox: document.getElementById("backup-image-box"),
  stick: document.getElementById("backup-image-stick"),
  imageGo: document.getElementById("backup-image-go"),
  note: noteEl("backup-note"),
  progress: document.getElementById("backup-progress"),
  bar: document.getElementById("backup-bar"),
  step: document.getElementById("backup-step"),
};
let bkPlan = null,
  bkLevel = "data",
  bkWaiting = null,
  bkPoll = null,
  usbSticks = [];
const BK_WORDS = {
  settings: [
    "Settings archive",
    "The settings of the hub, the accounts, the settings of apps and add-ons, and the sources of the library and the mirrors. It does not include notes, saved work, the hub board, the hub shoutbox, dropped files or git repositories.",
  ],
  data: [
    "Settings and shared-data archive",
    "The settings archive, plus the data made on the box: notes, saved work, the hub board, the hub shoutbox, dropped files and the git repositories of the box.",
  ],
  image: [
    "Full storage image",
    "The whole card, written to a USB drive: the system, the hub, books and all. The box creates the image while it runs, so the files might not match one point in time. Write it back with any image writer.",
  ],
};
function drawBackup() {
  const plan = bkPlan;
  if (!plan) return;
  const img = plan.image || {};
  AW.choices(
    bku.level,
    "backup-level",
    ["settings", "data", "image"].map((v) => ({
      value: v,
      title: BK_WORDS[v][0],
      desc: BK_WORDS[v][1],
      does:
        v === "image"
          ? `About ${size(img.used)} (what the card holds)${img.card ? `, at most ${size(img.card)} (the card)` : ""}, compressed.`
          : `About ${size(plan.levels[v] + (bku.keys.checked ? plan.syncthing : 0))}.`,
    })),
    {
      value: bkLevel,
      onChange: (v) => {
        bkLevel = v;
        drawBackupGo();
      },
    },
  );
  const lo = plan.left_out || {};
  bku.leftOut.textContent =
    `Omitted from every download: books (${size(lo.books)}), the firmware mirror (${size(lo.firmware)}), ` +
    `the App store files (${size(lo.holds)}), the git mirrors, builds and their caches, crash evidence and ` +
    "the archive of the library. The box can download them again.";
  drawBackupGo();
}
function drawBackupGo() {
  const image = bkLevel === "image";
  bku.goBox.hidden = image;
  bku.keysLabel.hidden = image;
  bku.imageBox.hidden = !image;
  if (!bkPlan) return;
  if (!image) {
    // the image has no download, so no link and no size of its own here
    const q = `level=${bkLevel}${bku.keys.checked ? "&syncthing=1" : ""}`;
    bku.go.href = `/admin/backup?${q}`;
    bku.go.textContent = `Download the backup (about ${size(bkPlan.levels[bkLevel] + (bku.keys.checked ? bkPlan.syncthing : 0))})`;
  }
  bku.stick.replaceChildren(
    ...(usbSticks.length
      ? usbSticks.map((usbStick) =>
          el("option", {
            value: usbStick.name,
            textContent: `${usbStick.label || usbStick.name} (${usbStick.fstype}, ${size(Number(usbStick.size))})`,
          }),
        )
      : [el("option", { value: "", textContent: "No drive found yet" })]),
  );
  bku.imageGo.disabled = !usbSticks.length || !!bkWaiting;
  for (const select of [document.getElementById("offline-stick")]) {
    const keep = select.value;
    select.replaceChildren(...bku.stick.cloneNode(true).children);
    if ([...select.options].some((o) => o.value === keep)) select.value = keep;
  }
  drawKitTotal();
}
// The tick is the choice: its label says what the file then holds, no question.
bku.keys.addEventListener("change", () => drawBackup());
// The kit's and the offline stick's offers: a checkbox per book, toolkit and repository, with its size.
const pickList = (box, items, name, label) => {
  const keep = new Set(
    [...box.querySelectorAll("input:checked")].map((i) => i.value),
  );
  box.replaceChildren(
    ...(items.length
      ? items.map((it) =>
          el(
            "label",
            { className: "inline" },
            el("input", {
              type: "checkbox",
              name,
              value: it.value,
              checked: keep.has(it.value),
            }),
            ` ${label(it)}`,
          ),
        )
      : [
          el("span", {
            className: "setting-desc",
            textContent: "None on this box.",
          }),
        ]),
  );
};
const picked = (box) =>
  [...box.querySelectorAll("input:checked")].map((i) => i.value);
const kitEl = {
  form: document.getElementById("kit-form"),
  make: document.getElementById("kit-make"),
  refresh: document.getElementById("kit-refresh"),
  when: document.getElementById("kit-when"),
  books: document.getElementById("kit-books"),
  kits: document.getElementById("kit-kits"),
  repos: document.getElementById("kit-repos"),
  total: document.getElementById("kit-total"),
  progress: document.getElementById("kit-progress"),
  bar: document.getElementById("kit-bar"),
  step: document.getElementById("kit-step"),
  note: noteEl("kit-note"),
  state: document.getElementById("kit-state"),
  details: document.getElementById("kit-details"),
  contents: document.getElementById("kit-contents"),
};
const stickEl = {
  box: document.getElementById("offline-stick-box"),
  stick: document.getElementById("offline-stick"),
  hubSize: document.getElementById("kit-hub-size"),
  presets: document.getElementById("export-presets"),
  presetSays: document.getElementById("export-preset-says"),
};
// Presets set the hub program, the state and the repositories; the books and toolkits stay as picked.
const EXPORT_PRESETS = {
  update: [
    "Books and toolkits for a box that has irate-box. The hub program, the repositories and the state are omitted.",
    { hub: false, state: "none", repos: false },
  ],
  level: [
    "For a box that has irate-box but is out of date. It includes every repository and the settings of this box.",
    { hub: false, state: "settings", repos: true },
  ],
  new: [
    "For a box without irate-box. It includes the hub program and what you select below. Unpack it on that box and run setup.sh.",
    { hub: true },
  ],
};
let exportPreset = "update",
  kitBusy = false;
function applyPreset(key) {
  const fields = kitEl.form.elements,
    [, set] = EXPORT_PRESETS[key];
  exportPreset = key;
  if ("hub" in set) fields.hub.checked = set.hub;
  if ("state" in set) fields.state.value = set.state;
  if ("repos" in set)
    kitEl.repos.querySelectorAll("input").forEach((i) => {
      i.checked = set.repos;
    });
  drawPresets();
  drawKitTotal();
}
function drawPresets() {
  stickEl.presets.querySelectorAll("[data-export]").forEach((b) => {
    b.classList.toggle("selected", b.dataset.export === exportPreset);
    b.setAttribute("aria-pressed", String(b.dataset.export === exportPreset));
  });
  stickEl.presetSays.textContent = EXPORT_PRESETS[exportPreset][0];
}
stickEl.presets.addEventListener("click", (event) => {
  const b = event.target.closest("[data-export]");
  if (b) applyPreset(b.dataset.export);
});
drawPresets(); // the default preset shown chosen before any is pressed
function drawPicks() {
  const plan = bkPlan;
  const book = (b) => `${b.name} (${size(b.size)})`,
    kit = (k) => `${k.title} (${size(k.size)})`;
  pickList(
    kitEl.books,
    plan.books.map((b) => ({ ...b, value: b.name })),
    "book",
    book,
  );
  pickList(
    kitEl.kits,
    plan.kits.map((k) => ({ ...k, value: k.id })),
    "kit",
    kit,
  );
  pickList(
    kitEl.repos,
    plan.repos.map((repo) => ({ ...repo, value: `${repo.area}/${repo.name}` })),
    "repo",
    (repo) =>
      `${repo.name}${repo.area === "private" ? " (administrators only)" : ""}${repo.mirror ? ", a mirror" : ""} (${size(repo.size)})`,
  );
  stickEl.hubSize.textContent = `about ${size(plan.hub)} (its code, apps and release files)`;
  drawPresets();
  drawKitTotal();
}
function kitBytes() {
  const plan = bkPlan,
    fields = kitEl.form.elements;
  const sum = (box, list, key) =>
    picked(box).reduce(
      (n, v) => n + ((list.find((x) => x[key] === v) || {}).size || 0),
      0,
    );
  return (
    (fields.hub.checked ? plan.hub : 0) +
    sum(kitEl.books, plan.books, "name") +
    sum(kitEl.kits, plan.kits, "id") +
    picked(kitEl.repos).reduce(
      (n, v) =>
        n +
        ((plan.repos.find((repo) => `${repo.area}/${repo.name}` === v) || {}).size || 0),
      0,
    ) +
    (fields.state.value === "none" ? 0 : plan.levels[fields.state.value])
  );
}
function drawKitTotal() {
  if (!bkPlan) return;
  const fields = kitEl.form.elements;
  // The hub program goes only as a download (one file that setup.sh runs from).
  let moved = false;
  if (fields.hub.checked && fields.dest.value === "stick") {
    fields.dest.value = "download";
    moved = true;
  }
  const stick = fields.dest.value === "stick";
  stickEl.box.hidden = !stick;
  const total = kitBytes(),
    budget = Number(fields.budget.value) || 0;
  const over = budget && total > budget * 2 ** 20;
  kitEl.total.textContent =
    (total ? `About ${size(total)}` : "Nothing selected yet") +
    (budget
      ? ` of a ${size(budget * 2 ** 20)} budget${over ? ". This is over the budget. Remove something from the export." : "."}`
      : " (no budget set).") +
    (fields.hub.checked ? " The hub program is in it." : "") +
    (moved ? " With the hub program, the export is a download." : "");
  kitEl.total.classList.toggle("bad", !!over);
  kitEl.make.dataset.over = over ? "1" : "";
  kitEl.make.textContent = stick ? "Copy export to USB drive" : "Create export";
  kitEl.make.disabled =
    kitBusy || !total || (stick && (!usbSticks.length || !!bkWaiting));
}
kitEl.form.addEventListener("change", drawKitTotal);
kitEl.form.addEventListener("input", drawKitTotal);
async function loadBackupPlan() {
  try {
    bkPlan = await getJSON("/admin/backup/plan");
    drawBackup();
    drawPicks();
  } catch (err) {
    console.error("backup plan:", err);
  }
}
// The sticks, the image and the offline copy: the root helper, through /admin/usb, as the Books page's exports.
async function bkSticks(scan, button) {
  const waitKey = waitKeyOf(button);
  if (scan && button) AW.setBusy(button, true);
  try {
    if (scan) {
      bkWaiting = {
        id: (await postJSON("/admin/usb", { action: "scan" })).id,
        note: bku.note,
        button,
        waitKey,
      };
    }
    const reply = await getJSON("/admin/usb");
    usbSticks = (reply.scan && reply.scan.devices) || [];
    if (bkWaiting) {
      const done = (reply.results || []).find((result) => result.id === bkWaiting.id);
      if (done) {
        say(resultSaid(done), done.ok, bkWaiting.note);
        clearWait(bkWaiting);
        bkWaiting = null;
      }
    }
    const progress = reply.progress;
    bku.progress.hidden = !progress;
    if (progress) {
      bku.bar.value = progress.total ? Math.min(progress.done / progress.total, 1) : 0;
      bku.step.textContent = `${said(progress.label)}${progress.total ? `: ${size(progress.done)} of ${size(progress.total)} (${Math.round((100 * progress.done) / progress.total)}%)` : "…"}`;
    }
    drawBackupGo();
    showWait(bkWaiting);
    clearTimeout(bkPoll);
    if (bkWaiting || progress || reply.pending > 0)
      bkPoll = setTimeout(() => bkSticks(false), 1500);
  } catch (err) {
    clearWait({ button, waitKey });
    say(err.message, false, bku.note);
  }
}
document
  .getElementById("backup-image-scan")
  .addEventListener("click", (event) => bkSticks(true, event.currentTarget));
document
  .getElementById("offline-scan")
  .addEventListener("click", (event) => bkSticks(true, event.currentTarget));
bku.imageGo.addEventListener("click", async (event) => {
  const usbStick = usbSticks.find((x) => x.name === bku.stick.value);
  if (
    !usbStick ||
    !await AW.confirmHere(
      `Write an image of the whole card to ${usbStick.label || usbStick.name}? The image is about ${size((bkPlan.image || {}).used)} or more. ` +
        "On this board it can take an hour or more. The box stays in use meanwhile.", { anchor: event.currentTarget })
  )
    return;
  const waitKey = waitKeyOf(event.currentTarget);
  AW.setBusy(event.currentTarget, true);
  try {
    bkWaiting = {
      id: (await postJSON("/admin/usb", { action: "image", device: usbStick.name }))
        .id,
      note: bku.note,
      button: event.currentTarget,
      waitKey,
    };
    say("Writing the image. The progress shows here.", true, bku.note);
    bkSticks(false);
  } catch (err) {
    clearWait({ button: event.currentTarget, waitKey });
    say(err.message, false, bku.note);
  }
});

// The kit: the root helper makes it (hub_control.py offline_kit); the hub streams the download.
let kitWaiting = null;
let kitWait = null; // the button that asked for the kit (and its data-wait key)
let kitPoll = null;
function renderKit(data) {
  if (kitWaiting) {
    const done = (data.results || []).find((result) => result.id === kitWaiting);
    if (done) {
      say(resultSaid(done), done.ok, kitEl.note);
      clearWait(kitWait);
      kitWait = null;
      kitWaiting = null;
    }
  }
  const busy = !!kitWaiting || data.pending > 0 || !!data.progress;
  kitBusy = busy;
  drawKitTotal();
  kitEl.progress.hidden = !data.progress;
  if (data.progress) {
    const progress = data.progress;
    kitEl.bar.value = Math.min(
      Math.max(progress.step - 1, 0) / Math.max(progress.steps, 1),
      1,
    );
    kitEl.step.textContent = `Step ${Math.max(progress.step, 1)} of ${progress.steps}${progress.label ? ` — ${said(progress.label)}` : ""}.`;
  }
  const k = data.kit;
  const held = k
    ? [
        k.books.length &&
          `${k.books.length} book${k.books.length === 1 ? "" : "s"}`,
        (k.kits || []).length &&
          `${k.kits.length} toolkit${k.kits.length === 1 ? "" : "s"}`,
        (k.repos || []).length &&
          `${k.repos.length} repositor${k.repos.length === 1 ? "y" : "ies"}`,
        k.state &&
          k.state !== "none" &&
          (k.state === "data" ? "settings and data" : "settings"),
      ].filter(Boolean)
    : [];
  kitEl.state.replaceChildren(
    ...(k
      ? [
          el("a", {
            href: "/admin/kit/download",
            download: k.name,
            textContent: `Download ${k.name}`,
          }),
          document.createTextNode(
            ` — ${size(k.size)}, made ${new Date(k.at * 1000).toLocaleString()}, with ${held.length ? held.join(", ") : "the hub alone"}${k.kind === "content" ? ", without the hub program" : ""}.`,
          ),
        ]
      : [
          document.createTextNode(
            busy ? "Creating the export…" : "No export created yet.",
          ),
        ]),
  );
  const auto = data.auto || {};
  kitEl.refresh.disabled = busy || !auto.can_refresh;
  if (document.activeElement !== kitEl.when)
    kitEl.when.value = auto.when || "manual";
  kitEl.details.hidden = !(k && k.contents && k.contents.length);
  if (k)
    kitEl.contents.replaceChildren(
      ...(k.contents || []).map((t) => el("li", { textContent: t })),
    );
  showWait(kitWait);
  clearTimeout(kitPoll);
  if (busy) kitPoll = setTimeout(loadKit, 2000);
}
// Refresh export: the last export's choices again; Make the export again: when the librarian does it by itself.
kitEl.refresh.addEventListener("click", async (event) => {
  const button = event.currentTarget;
  const waitKey = waitKeyOf(button);
  if (button) AW.setBusy(button, true);
  try {
    kitWaiting = (await postJSON("/admin/kit", { action: "refresh" })).id;
    kitWait = { id: kitWaiting, button, waitKey };
    loadKit();
  } catch (err) {
    clearWait({ button, waitKey });
    say(err.message, false, kitEl.note);
  }
});
kitEl.when.addEventListener("change", async () => {
  try {
    renderKit(
      await postJSON("/admin/kit", {
        action: "schedule",
        when: kitEl.when.value,
      }),
    );
    say("Saved.", true, kitEl.note);
  } catch (err) {
    say(err.message, false, kitEl.note);
  }
});
async function loadKit() {
  try {
    renderKit(await getJSON("/admin/kit"));
  } catch (err) {
    console.error("kit:", err);
  }
}
kitEl.form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (kitEl.make.dataset.over) {
    say(
      "The export is over the budget. Remove something from it, or raise the budget.",
      false,
      kitEl.note,
    );
    return;
  }
  const fields = kitEl.form.elements,
    budget = Number(fields.budget.value) || null;
  const books = picked(kitEl.books),
    kits = picked(kitEl.kits),
    repos = picked(kitEl.repos),
    state = fields.state.value;
  const button = event.submitter;
  const waitKey = waitKeyOf(button);
  if (button) AW.setBusy(button, true);
  try {
    if (fields.dest.value === "stick") {
      const usbStick = usbSticks.find((x) => x.name === stickEl.stick.value);
      if (!usbStick) return;
      bkWaiting = {
        id: (
          await postJSON("/admin/usb", {
            action: "export-many",
            device: usbStick.name,
            books,
            kits,
            repos,
            state,
          })
        ).id,
        note: kitEl.note,
        button,
        waitKey,
      };
      say(
        "Copying. The progress shows above, under Back up this box.",
        true,
        kitEl.note,
      );
      bkSticks(false);
      return;
    }
    kitWaiting = (
      await postJSON("/admin/kit", {
        action: "make",
        hub: fields.hub.checked,
        books,
        kits,
        repos,
        state,
        budget_mb: budget,
      })
    ).id;
    kitWait = { id: kitWaiting, button, waitKey };
    say(
      "Creating the export. This takes a minute or two, and longer with books.",
      true,
      kitEl.note,
    );
    loadKit();
  } catch (err) {
    clearWait({ button, waitKey });
    say(err.message, false, kitEl.note);
  }
});
window.addEventListener("hashchange", () => {
  if (paneShown("backup")) {
    loadKit();
    loadBackupPlan();
    bkSticks(false);
  }
});
loadKit();
loadBackupPlan();

// --- who can open each app --------------------------------------------------------------
// Public, private or off (access.py): a three-way switch on each app (Apps), each add-on
// (Add-ons) and the hub's own parts (Apps, Built into the hub). The root helper rewrites the
// web server's part and answers; each switch keeps its node, so a list that re-renders moves
// it rather than losing what it shows.
const accessNodes = new Map(); // id -> { node, app }
let accessWaiting = null; // { id, app }
let accessNote = null; // { app, text, ok }
let accessPoll = null;

const SEEN_LABEL = {
  auto: "as its access",
  guests: "guests",
  users: "signed-in users",
  hidden: "nobody",
};
function accessDesc(app) {
  if (app.mode === "public")
    return app.login
      ? "Guests: the hub shows the tile. The app still asks for the administrator sign-in."
      : "Guests: the hub shows the tile. Every device on the box's network can open the app.";
  if (app.mode === "users")
    return "Users: the hub shows the tile to signed-in users. A guest must sign in to an account first (Accounts).";
  if (app.mode === "private")
    return "Administrators: the hub does not show the tile. The app address asks for the administrator sign-in.";
  return `Disabled: the hub does not show the tile. The app address answers "Not found"${app.unit ? ". The service is stopped" : ""}.`;
}

// A list may render before the choices arrive: its slot is made empty and filled in later.
function accessSlot(id) {
  if (!accessNodes.has(id))
    accessNodes.set(id, { node: el("span", { className: "access" }) });
  return accessNodes.get(id).node;
}

// What a change of access needs saying, asked once at Save.
// What a change of an app's access does, beside Save.
function accessWarn(app, mode) {
  if (mode === "off" && app.unit)
    return "Its service stops until you enable it again.";
  if (mode === "public" && app.mode !== "public" && !app.login)
    return "Every device on the box's network can open it without a sign-in.";
  return null;
}
// The change, as a job: done when the root helper's answer comes back with the poll (renderAccess).
async function accessSet(app, mode) {
  const j = AW.job();
  const reply = await postJSON("/admin/access", { app: app.id, mode });
  accessWaiting = { id: reply.id, app: app.id, job: j };
  accessNote = null;
  loadAccess();
  return j;
}

function renderAccess(data) {
  if (accessWaiting) {
    const done = (data.results || []).find((result) => result.id === accessWaiting.id);
    if (done) {
      accessNote = {
        app: accessWaiting.app,
        text: resultSaid(done),
        ok: done.ok,
      };
      const j = accessWaiting.job;
      accessWaiting = null;
      if (j) j.done(done.ok, resultSaid(done));
      return loadAccess();
    }
  }
  const builtin = [];
  lastAccess = data;
  for (const app of data.apps) {
    accessSlot(app.id).replaceChildren(...accessControls(app));
    if (app.kind === "builtin") builtin.push(app);
  }
  fillAccessBlocks();
  const paged = new Set(
    [...document.querySelectorAll(".access-block[data-app]")].map(
      (b) => b.dataset.app,
    ),
  );
  const unpaged = builtin.filter((app) => !paged.has(app.id));
  document
    .getElementById("builtin-list")
    .replaceChildren(
      ...unpaged.map((app) =>
        el(
          "div",
          { className: "setting library-source" },
          el(
            "span",
            {},
            el("span", { className: "setting-name", textContent: app.title }),
            accessSlot(app.id),
          ),
        ),
      ),
    );
  document.getElementById("builtin-more").hidden = !unpaged.length;
  renderInventory();
  clearTimeout(accessPoll);
  if (accessWaiting) accessPoll = setTimeout(loadAccess, 1000);
}

// Each app's own page starts with its access: the same controls, drawn again there.
let lastAccess = null;
const TAB_SEEN = {
  guests: "guests",
  users: "signed-in users",
  hidden: "nobody",
};
// Its tab's visibility on the hub page: a section per app (the same setting as on Home tiles), held until Save.
function fillSeenBlocks() {
  if (!lastAccess) return;
  document.querySelectorAll(".seen-block[data-app]").forEach((block) => {
    const app = block.dataset.app,
      cur = ((lastAccess.pages || {})[app] || "auto").replace("auto", "guests");
    const sec = AW.section({
      id: `tab-seen-${app}`,
      label: "Visibility of its tab",
      saved: { visible: cur },
      save: async (c) => {
        await postJSON("/admin/visibility", { app, visible: c.visible });
        setTimeout(loadAccess);
      },
      onChange: () => fillSeenBlocks(),
    });
    const v = sec.get("visible");
    block.replaceChildren(
      el(
        "span",
        { className: "chip-group access-seen" },
        el("span", {
          className: "setting-desc",
          textContent: "Visibility of its tab on the hub page:",
        }),
        ...Object.entries(TAB_SEEN).map(([k, label]) => {
          const b = el("button", {
            type: "button",
            className: "chip" + (v === k ? " selected" : ""),
            textContent: label,
            disabled: sec.disabled(),
            onclick: () => sec.set("visible", k),
          });
          b.setAttribute("aria-pressed", String(v === k));
          return b;
        }),
      ),
      sec.foot,
      sec.reason,
    );
  });
}
function fillAccessBlocks() {
  if (!lastAccess) return;
  fillSeenBlocks();
  // The rows in the lists (Apps, the built-in parts, add-ons) carry the same block: redrawn too.
  for (const app of lastAccess.apps)
    if (accessNodes.has(app.id))
      accessSlot(app.id).replaceChildren(...accessControls(app));
  document.querySelectorAll(".access-block[data-app]").forEach((block) => {
    const app = lastAccess.apps.find((x) => x.id === block.dataset.app);
    block.replaceChildren(
      ...(app
        ? accessControls(app)
        : [
            el("p", {
              className: "setting-desc",
              textContent: "Always on the hub: no switch.",
            }),
          ]),
    );
  });
  drawTileOrder();
  fillTileBlocks();
}

// An app's or folder's tile on its own page: what Home tiles has for it, and the way there.
let tileFocus = null; // the row Home tiles opens next
function fillTileBlocks() {
  document.querySelectorAll(".tile-block[data-app]").forEach((block) => {
    const id = block.dataset.app;
    const t = tilesData && tilesData.tiles.find((x) => x.id === id);
    const app = lastAccess && lastAccess.apps.find((x) => x.id === id);
    if (!tilesData) {
      block.replaceChildren(
        el("p", {
          className: "setting-desc",
          textContent: "Loading the tiles.",
        }),
      );
      return;
    }
    if (!t) {
      block.replaceChildren(
        el("p", {
          className: "setting-desc",
          textContent:
            app && app.mode === "off"
              ? "No tile while it is disabled."
              : "No tile on the home page.",
        }),
      );
      return;
    }
    const order = tilesData.tiles.map((x) => x.id);
    const mode = app ? app.mode : "public";
    const seen = app
      ? seenOf(app.mode, app.visible)
      : seenOf("public", ((lastAccess && lastAccess.seen) || {})[id]);
    const lock = ((lastAccess && lastAccess.locked_as) || {})[id] || "signin";
    const go = el("a", {
      className: "action-btn",
      href: "#tile-order",
      textContent: "Edit Home tiles →",
    });
    go.addEventListener("click", () => {
      tileFocus = id;
    });
    block.replaceChildren(
      el("p", {
        className: "setting-desc",
        textContent:
          `${seenWords(seen, mode)} Place ${order.indexOf(id) + 1} of ${order.length}. ` +
          `${t.size || "single"} size. Icon: ${t.own_icon ? `its own (${t.own_icon})` : "the icon of the app"}.` +
          (app && mode !== "public" && seen !== "hidden"
            ? ` Locked-tile action: ${LOCK_WORDS[lock]}.`
            : ""),
      }),
      el("div", { className: "library-buttons" }, go),
    );
  });
}
window.addEventListener("hashchange", () => {
  if (location.hash === "#tile-order" && tileFocus) {
    const id = tileFocus;
    tileFocus = null;
    tileFocusScroll = true;
    drawTileOrder(id);
    tileFocusScroll = false;
  }
});

// An app's docs, when its manifest names a book: whether the book is on the box, being fetched, or
// still to add, and whether Kiwix (which serves it) is here. Step 3's line on the app's page and its
// All apps line read this.
function docsOf(m) {
  return m && Array.isArray(m.docs) ? m.docs : [];
}
function docState(doc) {
  const st = (lastLibrary && lastLibrary.status && lastLibrary.status[doc.book]) || {};
  const onBox = !!st.current;
  const fetching = !onBox && !!(st.fetched || st.pending);
  const added =
    !!lastLibrary &&
    (lastLibrary.sources || []).some(
      (src) => src.name === doc.book && src.kind !== "app",
    );
  const kiwix =
    lastAddons &&
    (lastAddons.addons || []).find((addon) => addon.id === "wiki");
  const kiwixReady = kiwix ? kiwix.added !== false && kiwix.added !== null : null;
  return { st, onBox, fetching, added, kiwixReady };
}
function docsFacts(m) {
  return docsOf(m).map((doc) => {
    const st = docState(doc);
    if (st.onBox) return `Docs: ${doc.title} on the box`;
    if (st.fetching) return `Docs: ${doc.title} downloading`;
    if (st.kiwixReady === false) return `Docs: ${doc.title} needs Kiwix`;
    if (st.added) return `Docs: ${doc.title} added`;
    return `Docs: ${doc.title} not on the box`;
  });
}
async function addDoc(doc, button) {
  const st = docState(doc);
  try {
    if (st.kiwixReady === false) {
      await postJSON("/admin/addons", { addon: "wiki", on: true });
      await libAct(`docs:${doc.book}`, {
        action: "add",
        source: { name: doc.book, ...doc.source },
      });
      loadLibrary();
      if (button)
        button.textContent = "Kiwix queued; the book waits";
      return;
    }
    await libAct(
      `docs:${doc.book}`,
      { action: "add", source: { name: doc.book, ...doc.source } },
      button,
    );
    await libAct(
      `docs:${doc.book}`,
      { action: "update", names: [doc.book] },
      button,
    );
  } catch (error) {
    libNote = { key: `docs:${doc.book}`, busy: false, text: error.message };
    loadLibrary();
  }
}
const docsWanted = new Set();
function docsLine(m) {
  const docs = docsOf(m);
  if (!docs.length) return null;
  const line = el("p", { className: "library-buttons docs-line" });
  for (const doc of docs) {
    const st = docState(doc);
    const bits = [el("span", { className: "setting-name", textContent: `Docs: ${doc.title}` })];
    if (st.onBox) {
      bits.push(
        AW.pill("On the box", "ok"),
        el("a", {
          className: "button-link small",
          href: `/wiki/content/${encodeURIComponent(doc.book)}/`,
          target: "_blank",
          rel: "noopener",
          textContent: "Open",
        }),
        el("span", { className: "setting-desc", textContent: "Kept up to date with Kiwix → Books" }),
      );
    } else if (st.fetching) {
      bits.push(AW.pill("Downloading", "warn"));
    } else if (st.kiwixReady === false) {
      bits.push(
        AW.pill("Needs Kiwix", "bad"),
        el("a", {
          className: "button-link small",
          href: "#app-install-wiki",
          textContent: "Open Kiwix",
        }),
      );
    } else if (st.added) {
      bits.push(
        AW.pill("Added, not downloaded yet", "info"),
        actionButton("Download now", (event) =>
          libAct(`docs:${doc.book}`, { action: "update", names: [doc.book] }, event.currentTarget), {
          className: "small",
          dataset: { wait: `docs:${doc.book}` },
        }),
      );
    } else {
      bits.push(
        el("span", { className: "setting-desc", textContent: `${doc.size_mb} MB` }),
        actionButton("Add", (event) => addDoc(doc, event.currentTarget), {
          className: "small",
          dataset: { wait: `docs:${doc.book}` },
        }),
      );
    }
    line.append(...bits);
  }
  return line;
}

// The top of an app's page: what it is and what state it is in, and what can be done now: open
// it, add it, start or stop its service. The facts are the All apps line's.
function fillHeadBlocks() {
  const rows = AL.apps() ? inventoryRows() : [];
  const manifests = AL.apps() || [];
  document.querySelectorAll(".head-block[data-app]").forEach((block) => {
    const id = block.dataset.app;
    const row = rows.find((x) => x.id === id);
    const m = manifests.find((x) => x.id === id) || {};
    const app = lastAccess && lastAccess.apps.find((x) => x.id === id);
    const svc = lastBox && (lastBox.services || []).find((x) => x.app === id);
    const buttons = [];
    if (
      m.href &&
      row &&
      ["installed", "builtin"].includes(row.state) &&
      !(app && app.mode === "off")
    ) {
      buttons.push(
        el("a", {
          className: "action-btn primary",
          href: m.href,
          target: "_blank",
          rel: "noopener",
          textContent: "Open",
        }),
      );
    }
    // Read Docs sits beside Open. No docs: greyed. On the box: open them. Missing Kiwix: reveal the
    // "Needs Kiwix" line and its shortcut. Kiwix there: download the docs.
    const docs = docsOf(m);
    const doc = docs[0];
    if (!doc) {
      buttons.push(actionButton("Read Docs", () => {}, { disabled: true }));
    } else {
      const st = docState(doc);
      if (st.onBox) {
        buttons.push(
          el("a", {
            className: "action-btn",
            href: `/wiki/content/${encodeURIComponent(doc.book)}/`,
            target: "_blank",
            rel: "noopener",
            textContent: "Read Docs",
          }),
        );
      } else if (st.fetching) {
        buttons.push(actionButton("Downloading docs…", () => {}, { disabled: true }));
      } else if (st.kiwixReady === false) {
        buttons.push(
          actionButton("Read Docs", () => {
            docsWanted.add(id);
            fillHeadBlocks();
          }),
        );
      } else if (st.added) {
        buttons.push(
          actionButton(
            "Download docs",
            (event) => libAct(`docs:${doc.book}`, { action: "update", names: [doc.book] }, event.currentTarget),
            { dataset: { wait: `docs:${doc.book}` } },
          ),
        );
      } else {
        buttons.push(
          actionButton(
            "Download docs",
            (event) => addDoc(doc, event.currentTarget),
            { dataset: { wait: `docs:${doc.book}` } },
          ),
        );
      }
    }
    const addon =
      lastAddons && (lastAddons.addons || []).find((x) => x.id === id);
    // Its install card on this page says what adding it means first (its consent text, addonButtons).
    if (row && row.kind === "addon" && addon && addon.added === false)
      buttons.push(
        el("a", {
          className: "action-btn primary",
          href: `#app-install-${id}`,
          textContent: "Add…",
        }),
      );
    const held =
      row &&
      row.kind === "local" &&
      lastLocal &&
      (lastLocal.added || []).find(
        (x) => x.id === id && x.catalogue && x.catalogue.status === "held",
      );
    if (held)
      buttons.push(approveButton(held, lastLocal, "action-btn primary"));
    if (row && row.kind === "local" && row.state !== "installed")
      buttons.push(
        el("a", {
          className: "action-btn",
          href: row.offered ? "#local-catalogue" : "#local-added",
          textContent: "Add from the catalogue",
        }),
      );
    if (row && row.kind === "app" && row.state === "available")
      buttons.push(
        el("a", {
          className: "action-btn",
          href: `#app-updates-${id}`,
          textContent: "Install…",
        }),
      );
    if (svc && svc.unit && svc.state !== "missing") {
      const running = svc.state === "running";
      const slot = el("span", { className: "btn-wait", dataset: { wait: `svc:${svc.unit}` }, "aria-hidden": "true" });
      const ops = (svc.ops || []).filter((op) =>
        op === "start"
          ? !running
          : op === "stop" || op === "restart"
            ? running
            : op === "enable"
              ? !svc.enabled
              : op === "disable"
                ? svc.enabled
                : true,
      );
      buttons.push(
        ...ops.map((op) =>
          actionButton(
            OP_LABEL[op],
            () => control(svc, op, slot),
            {
              ...(OP_TITLE[op] ? { title: OP_TITLE[op] } : {}),
              className: "no-wait",
              dataset: { wait: `svc:${svc.unit}:${op}` },
            },
          ),
        ),
      );
      if (ops.length) buttons.push(slot);
    }
    const facts = row ? [INV_KIND[row.kind] || row.kind, ...row.facts] : ["Loading."];
    if (svc && svc.unit)
      facts.push(`Service: ${STATE_LABEL[svc.state] || svc.state}`);
    block.replaceChildren(
      ...[
        el(
          "p",
          { className: "inv-facts" },
          ...facts.map((t) =>
            el("span", { className: "inv-fact", textContent: t }),
          ),
          ...(row ? row.attention : []).map((t) =>
            el("span", { className: "inv-fact bad", textContent: t }),
          ),
        ),
        buttons.length
          ? el("p", { className: "library-buttons" }, ...buttons)
          : null,
        docsWanted.has(id) ? docsLine(m) : null,
      ].filter(Boolean),
    );
  });
}
AL.onBuild(fillHeadBlocks);
AL.onBuild(fillTileBlocks);
AL.onBuild(fillAccessBlocks);

// A tile with no switch of its own (a folder, About): anyone may open it, so only who sees
// its tile is to choose. Hidden, its address still works.
const SEEN_ONLY = {
  auto: "guests",
  guests: "guests",
  users: "signed-in users",
  admin: "administrators",
  hidden: "nobody",
};

// The box-wide sign-in offer (the setup decision "sign-in-offer"): an app for users, left at
// "as its access", shows its tile to guests too, locked, leading to sign-in.
let lockAll = ""; // the box-wide way a seen-but-unopenable tile behaves ('' = each app's own)
async function loadSignInOffer() {
  const box = document.getElementById("sign-in-offer-box");
  if (!box) return;
  let st;
  try {
    st = await getJSON("/admin/settings");
  } catch {
    return;
  }
  lockAll = st.locked_all || "";
  box.replaceChildren(
    AW.settings(
      [
        {
          key: "sign_in_offer",
          label:
            "Show guests the tiles of apps for users, locked, with sign-in",
          kind: "toggle",
          value: !!st.sign_in_offer,
          decision: "sign-in-offer",
          note: "Disabled: an app for users shows its tile only to signed-in users. Enabled: guests also see the tile, with a lock that leads to sign-in. The Visibility setting of each app overrides this setting.",
        },
        {
          key: "locked_all",
          label: "Locked-tile action for every app",
          kind: "choice",
          value: lockAll,
          options: [
            ["", "Per app"],
            ["signin", "Sign in"],
            ["signup", "Sign up"],
            ["padlock", "Padlock"],
            ["grey", "Greyed"],
          ],
          note: "Per app (the default): the page of each app sets the action. Any other option: every app uses that action and the setting of the app is ignored. Sign up applies only where accounts are open or by application.",
        },
      ],
      {
        id: "sign-in-offer",
        save: async (changed) => {
          await postJSON("/admin/settings", changed);
          await loadSignInOffer();
          loadAccess();
        },
      },
    ),
  );
}
loadSignInOffer();

// The apps row's order, on "All apps": each tile with who opens it and who sees it; moved
// with ↑/↓, held until Save, kept by the hub (/admin/tiles).
let tilesData = null;
let tilesDraft = null; // the section's draft, as the list's controls change it
// Home tiles as one section: its value the whole arrangement (freshTilesDraft's shape, visibility and the locked
// action as changes only), so a change undone turns Save off; reloaded, a draft is kept over the saved one.
const tilesSec = AW.section({
  id: "home-tiles",
  label: "Home tiles",
  saved: null,
  why: (c, v) =>
    Object.values(v.all.icon || {}).some((x) => x && !ICON_OK(x))
      ? "A tile icon is not valid: use emoji, or up to four letters and digits."
      : null,
  save: (c, v) => saveTiles(v.all),
  onChange: () => {
    tilesDraft = JSON.parse(JSON.stringify(tilesSec.get("all")));
    drawTileOrder();
  },
});
const tilesTouched = () =>
  tilesSec.set("all", JSON.parse(JSON.stringify(tilesDraft)), true);
async function loadTileOrder() {
  try {
    tilesData = await getJSON("/admin/tiles");
  } catch {
    return;
  }
  tilesSec.update({ all: freshTilesDraft() });
  renderInventory();
}
async function saveTiles(tiles) {
  const appOf = (id) => lastAccess && lastAccess.apps.find((x) => x.id === id);
  tilesData = await postJSON("/admin/tiles", {
    state: { order: tiles.order, size: tiles.size || {}, icon: tiles.icon || {} },
  });
  for (const [id, v] of Object.entries(tiles.seen)) {
    const app = appOf(id),
      auto = app ? seenOf(app.mode, "auto") : "guests";
    await postJSON("/admin/visibility", {
      app: id,
      visible: v === auto ? "auto" : v,
    });
  }
  for (const [id, v] of Object.entries(tiles.lock))
    await postJSON("/admin/visibility", { app: id, locked: v });
  // Saved: the arrangement read back (visibility and the locked action as they are now, no changes left).
  setTimeout(() => {
    tilesSec.update({ all: freshTilesDraft() });
    loadAccess();
  });
}
// Home tiles' draft: the order, sizes and icons (/admin/tiles), and who sees each tile and what a
// locked one does (/admin/visibility), changed ones only. All held until Save.
function freshTilesDraft() {
  return {
    order: tilesData.tiles.map((x) => x.id),
    size: { ...tilesData.state.size },
    icon: { ...tilesData.state.icon },
    seen: {},
    lock: {},
  };
}
const OPENS = {
  public: "guests",
  users: "users",
  private: "administrators",
  off: "disabled",
};
function tileWords(id) {
  const app = lastAccess && lastAccess.apps.find((x) => x.id === id);
  if (app) {
    const seen =
      app.mode === "off"
        ? "nobody"
        : app.visible === "auto" || !app.visible
          ? "as its access"
          : SEEN_LABEL[app.visible];
    return {
      summary: `Access: ${OPENS[app.mode] || app.mode} · Visibility: ${seen}`,
      badges: [app.mode === "off" ? "off" : app.mode],
    };
  }
  const seen = lastAccess && (lastAccess.seen || {})[id];
  return {
    summary: `Access: guests · Visibility: ${SEEN_ONLY[seen || "auto"]}`,
    badges: [seen === "hidden" ? "hidden" : "shown"],
  };
}
function drawTileOrder(openId) {
  const box = document.getElementById("tile-order-box");
  if (!box || !tilesData || !tilesDraft) return;
  const asked = openId; // a row to open, asked for by a control (not the poll)
  // The row open before a redraw stays open (the poll and the other controls draw the list again).
  if (!openId) {
    const was = box.querySelector('.aw-row-head[aria-expanded="true"]');
    openId = was ? was.closest(".aw-row").dataset.awId : null;
  }
  const byId = new Map(tilesData.tiles.map((x) => [x.id, x]));
  const order = tilesDraft.order.filter((i) => byId.has(i));
  const redraw = (id) => {
    tilesTouched();
    drawTileOrder(id);
  };
  const move = (id, step) => {
    const i = order.indexOf(id),
      k = i + step;
    if (k < 0 || k >= order.length) return;
    [order[i], order[k]] = [order[k], order[i]];
    tilesDraft.order = order;
    redraw(id);
  };
  const appOf = (id) => lastAccess && lastAccess.apps.find((x) => x.id === id);
  const folderIds = new Set(
    (AL.apps() || []).filter((x) => x.folder).map((x) => x.id),
  );
  const seenNow = (id) => {
    const app = appOf(id);
    return app
      ? seenOf(app.mode, app.visible)
      : seenOf("public", ((lastAccess && lastAccess.seen) || {})[id]);
  };
  const lockNow = (id) =>
    ((lastAccess && lastAccess.locked_as) || {})[id] || "signin";
  const items = order.map((id) => {
    const t = byId.get(id),
      app = appOf(id),
      w = tileWords(id);
    const sz = (tilesDraft.size || {})[id];
    const seen = tilesDraft.seen[id] || seenNow(id),
      lock = tilesDraft.lock[id] || lockNow(id);
    // The icon field's own draft shape: undefined while unchanged.
    const iconNow = (tilesData.state.icon || {})[id] || "";
    const iconDraft = {
      icon:
        (tilesDraft.icon || {})[id] !== iconNow
          ? (tilesDraft.icon || {})[id] || ""
          : undefined,
    };
    const setIcon = () => {
      const v = iconDraft.icon;
      tilesDraft.icon = { ...tilesDraft.icon };
      if (v) tilesDraft.icon[id] = v;
      else delete tilesDraft.icon[id];
      redraw(id);
    };
    const setSeen = (v) => {
      if (v === seenNow(id)) delete tilesDraft.seen[id];
      else tilesDraft.seen[id] = v;
      redraw(id);
    };
    const setLock = (v) => {
      if (v === lockNow(id)) delete tilesDraft.lock[id];
      else tilesDraft.lock[id] = v;
      redraw(id);
    };
    return {
      id,
      title: `${tilesDraft.icon[id] || iconWords(t.icon)} ${t.name}`.trim(),
      summary:
        w.summary +
        (sz
          ? ` · ${(TILE_SIZES.find((x) => x[0] === sz) || [])[1] || sz}`
          : ""),
      badges: [folderIds.has(id) ? "folder" : "app", ...w.badges],
      detail: () =>
        [
          AW.h(
            "div",
            { class: "aw-field" },
            AW.h("span", { class: "aw-label", text: "Place" }),
            AW.btn("↑ Earlier", { onclick: () => move(id, -1) }),
            AW.btn("↓ Later", { onclick: () => move(id, 1) }),
          ),
          AW.h(
            "div",
            { class: "aw-field" },
            AW.h("span", { class: "aw-label", text: "Size" }),
            sizeChips((tilesDraft.size || {})[id] || "single", (v) => {
              setSize(tilesDraft, id, v);
              redraw(id);
            }),
          ),
          chipRow(
            "Visibility",
            SEEN_CHIPS,
            seen,
            setSeen,
            () => !!(app && app.mode === "off"),
          ),
          el("p", {
            className: "setting-desc",
            textContent:
              seenWords(seen, app ? app.mode : "public") +
              " If hidden, the address still works for everyone who can open the app.",
          }),
          app && app.mode !== "public"
            ? chipRow(
                "Locked-tile action",
                LOCK_CHIPS,
                lock,
                setLock,
                (v) => !!lockAll || (v === "signup" && app.mode !== "users"),
              )
            : null,
          app && app.mode !== "public"
            ? el("p", {
                className: "setting-desc",
                textContent: lockAll
                  ? `The global locked-tile action for every app is "${LOCK_CHIPS.find((c) => c[0] === lockAll)[1]}". It overrides the setting of this app (All apps, under "App access").`
                  : `Locked-tile action: ${LOCK_WORDS[lock]}.`,
              })
            : null,
          iconField(iconDraft, t, iconNow, setIcon),
          document.getElementById("page-app-" + id)
            ? AW.h(
                "a",
                { href: "#page-app-" + id, class: "action-btn" },
                folderIds.has(id)
                  ? "Open folder page →"
                  : "Open app settings →",
              )
            : null,
        ].filter(Boolean),
    };
  });
  // Drawn again only when what it shows changed (a poll of access that brings nothing new leaves it, a filter
  // typed and a selection in it too).
  const key = JSON.stringify([
    items.map(({ detail, ...x }) => x),
    tilesDraft,
    lockAll,
  ]);
  if (key === box.dataset.key && !asked && box.childElementCount) {
    fillTileBlocks();
    return;
  }
  box.dataset.key = key;
  box.replaceChildren(
    AW.shortList(items, { id: "tile-order-list" }),
    tilesSec.foot,
    tilesSec.reason,
  );
  const open =
    openId &&
    [...box.querySelectorAll(".aw-row")].find((row) => row.dataset.awId === openId);
  if (open) {
    AW.foldRow(open.querySelector(".aw-row-head"), true);
    if (tileFocusScroll && open.scrollIntoView)
      open.scrollIntoView({ block: "center" });
  }
  fillTileBlocks();
}
let tileFocusScroll = false;
loadTileOrder();

// Who opens it, who sees it, and its place on the hub: a set of four chips each, and two buttons
// for moving it: guests, users, admin, off; guests, users, admin, hidden; ↑ Earlier, ↓ Later. Held until Save, as every
// setting is; drafts kept per app, so a poll redrawing the page doesn't lose one.
const OPEN_CHIPS = [
  ["public", "Guests"],
  ["users", "Users"],
  ["private", "Administrators"],
  ["off", "Disabled"],
];
const SEEN_CHIPS = [
  ["guests", "Guests"],
  ["users", "Users"],
  ["admin", "Administrators"],
  ["hidden", "Hidden"],
];
// What the tile does for one who sees it but may not open it.
const LOCK_CHIPS = [
  ["signin", "sign in"],
  ["signup", "sign up"],
  ["padlock", "padlock"],
  ["grey", "greyed"],
];
const LOCK_WORDS = {
  signin: "it leads to the sign-in page",
  signup:
    "it leads to sign-up while accounts are open or by application, otherwise to sign-in",
  padlock: "it shows a padlock and does nothing",
  grey: "it is greyed out and does nothing",
};
// "As its access" (auto), shown as the chip it amounts to.
const seenOf = (mode, visible) =>
  visible && visible !== "auto"
    ? visible
    : { public: "guests", users: "users", private: "admin", off: "hidden" }[
        mode
      ] || "guests";
function chipRow(label, opts, cur, set, disabledOf = () => false) {
  const g = el(
    "div",
    { className: "chip-group" },
    ...opts.map(([v, word]) => {
      const b = el("button", {
        type: "button",
        className: "chip" + (cur === v ? " selected" : ""),
        textContent: word,
        disabled: disabledOf(v),
        onclick: () => set(v),
      });
      b.setAttribute("aria-pressed", String(cur === v));
      return b;
    }),
  );
  g.setAttribute("role", "group");
  g.setAttribute("aria-label", label);
  return el(
    "div",
    { className: "aw-field access-field" },
    el("span", { className: "aw-label", textContent: label }),
    g,
  );
}
// The block: who can open an app. Its tile (who sees it, what a locked one does, its place,
// size and icon) is arranged on Home tiles; the app's page shows that as a summary.
function accessBlock(id, app) {
  // A section per app (drawn in its row and on its page alike, the draft shared by id); root's, answered by poll:
  // the draft stays until it is done (renderAccess), so Cancel or a failure keeps it.
  const sec = AW.section({
    id: `access-${id}`,
    label: `Access to ${app.title}`,
    saved: { mode: app.mode },
    warn: (c) => accessWarn(app, c.mode),
    save: (c) => accessSet(app, c.mode),
    busy: () => !!(accessWaiting && accessWaiting.app === id),
    onChange: () => fillAccessBlocks(),
  });
  const mode = sec.get("mode");
  const waiting = sec.saving();
  const note =
    accessNote && accessNote.app === id && accessNote.ok
      ? el("span", {
          className: "setting-desc action-note",
          role: "status",
          textContent: accessNote.text,
        })
      : null;
  const seen =
    mode === "off"
      ? "Disabled: no tile."
      : `Visibility: ${seenWords(seenOf(mode, app.visible), mode)}`;
  return el(
    "div",
    { className: "access-set" },
    chipRow(
      "Access",
      OPEN_CHIPS,
      mode,
      (v) => sec.set("mode", v),
      (v) => waiting || (v === "users" && !app.users),
    ),
    el("p", {
      className: "setting-desc",
      textContent: waiting
        ? "Changing…"
        : `${accessDesc({ ...app, mode })} ${seen}`,
    }),
    sec.foot,
    sec.reason,
    note,
  );
}
const SEEN_WORDS = {
  guests: "Every visitor sees the tile",
  users: "Signed-in users see the tile",
  admin: "Only a signed-in administrator sees the tile",
  hidden: "No tile",
};
function seenWords(seen, mode) {
  if (mode === "off") return "Disabled: no tile.";
  return `${SEEN_WORDS[seen]}${seen !== "hidden" && ((mode === "users" && seen === "guests") || (mode === "private" && seen !== "admin")) ? ". A lock shows for visitors who cannot open the app" : ""}.`;
}
function accessControls(app) {
  return [accessBlock(app.id, app)];
}
// The tile's own icon: emoji, or up to four letters and digits drawn as text;
// blank goes back to the app's own. Checked here as the hub checks it (server.valid_icon).
const ICON_OK = (icon) =>
  /^[A-Za-z0-9]{1,4}$/.test(icon) ||
  (icon.length > 0 &&
    [...icon].length <= 16 &&
    [...icon].every((c) => c.codePointAt(0) > 0x7f));
// An app's own icon in words: an emoji as it is; a picture of the hub's (svg:<name>) by its name.
const iconWords = (icon) => ((icon || "").startsWith("svg:") ? "" : icon || "");
function iconField(draft, tile, iconNow, redraw) {
  const val = draft.icon !== undefined ? draft.icon : iconNow;
  const input = el("input", {
    type: "text",
    value: val,
    placeholder: iconWords(tile.icon),
    maxLength: 16,
    size: 8,
    spellcheck: false,
  });
  input.setAttribute(
    "aria-label",
    "Tile icon: emoji, or up to four letters and digits",
  );
  const bad = val && !ICON_OK(val);
  const hint = el("span", {
    className: "setting-desc" + (bad ? " bad" : ""),
    textContent: bad
      ? "Emoji, or up to four letters and digits (no spaces)."
      : val
        ? "Its own icon. A blank field restores the icon of the app."
        : (tile.icon || "").startsWith("svg:")
          ? `Icon of the app: the picture ${tile.icon.slice(4)}`
          : `Icon of the app: ${tile.icon}`,
  });
  input.addEventListener("change", () => {
    draft.icon = input.value.trim();
    redraw();
  });
  // A pick from the emoji picker arrives as an input event of the page's own.
  input.addEventListener("input", (event) => {
    if (!event.isTrusted) {
      draft.icon = input.value.trim();
      redraw();
    }
  });
  const field = el(
    "div",
    { className: "aw-field access-field" },
    el("span", { className: "aw-label", textContent: "Tile icon" }),
    input,
    hint,
  );
  if (window.EMOJI) window.EMOJI.attach(input);
  return field;
}

async function loadAccess() {
  try {
    renderAccess(await getJSON("/admin/access"));
  } catch (err) {
    console.error("access:", err);
    clearTimeout(accessPoll);
    if (accessWaiting) accessPoll = setTimeout(loadAccess, 3000);
  }
}
loadAccess();

// --- add-ons ---------------------------------------------------------------------------
// Each add-on from apps.d: Add (after its consent text) or Remove, through the root helper,
// which reruns install.sh. The run's bar and output are the update's own (one installer at a
// time), so the Updates pane shows it too.
const ado = {
  list: document.getElementById("addons-list"),
  progress: document.getElementById("addons-progress"),
  bar: document.getElementById("addons-bar"),
  step: document.getElementById("addons-step"),
  output: document.getElementById("addons-output"),
  log: document.getElementById("addons-log"),
};
let adoWaiting = null; // { id, addon }
let adoNote = null; // { addon, text, ok }
let adoPoll = null;
let lastAddons = null;
AL.onBuild(() => {
  if (lastAddons) renderAddons(lastAddons);
});

// What installing or removing an add-on means, on its card before the button, not in a pop-up: its
// consent text with a box to tick (the button waits for it), or what the installer does; Uninstall…
// shows what removing does, with Uninstall and Cancel. Kept across the page's redraws.
const agreedTo = new Set(); // "kind:id" of the consent texts ticked, kept across redraws
let adoAsking = null; // the add-on whose Uninstall… is open
// A text to agree to on the page: the text, a box to tick, and the button, which waits for the tick.
function agreeRow(key, text, label, disabled, go, wait) {
  const button = el("button", {
    type: "button",
    className: "action-btn",
    textContent: label,
    dataset: wait ? { wait } : undefined,
    disabled: disabled || !agreedTo.has(key),
    onclick: go,
  });
  return el(
    "span",
    { className: "agree-row" },
    el("span", { className: "setting-desc agree-text", textContent: text }),
    el(
      "label",
      { className: "setting-desc" },
      el("input", {
        type: "checkbox",
        checked: agreedTo.has(key),
        onchange: (event) => {
          if (event.target.checked) agreedTo.add(key);
          else agreedTo.delete(key);
          button.disabled = disabled || !event.target.checked;
        },
      }),
      " I have read this and I agree.",
    ),
    el("span", { className: "library-buttons" }, button),
  );
}
// A change asked for on the page: what it does, then the button and Cancel.
function askRow(text, label, go, cancel, disabled, wait) {
  return el(
    "span",
    { className: "agree-row" },
    el("span", { className: "setting-desc", textContent: text }),
    el(
      "span",
      { className: "library-buttons" },
      actionButton(label, go, { disabled: !!disabled, dataset: wait ? { wait } : undefined }),
      actionButton("Cancel", cancel),
    ),
  );
}
const ADDON_INSTALL_SAYS =
  "The installer runs for a few minutes. The hub server can restart during the installation.";
const ADDON_REMOVE_SAYS =
  "Its service stops. Its data stays, so installing it again finds the data.";
function addonButtons(addon, busy) {
  const redraw = () => lastAddons && renderAddons(lastAddons);
  if (addon.added) {
    if (adoAsking !== addon.id)
      return el(
        "span",
        { className: "library-buttons" },
        actionButton(
          "Uninstall add-on…",
          () => {
            adoAsking = addon.id;
            redraw();
          },
          { disabled: busy },
        ),
      );
    return askRow(
      `Uninstall ${addon.title}? ${ADDON_REMOVE_SAYS}`,
      "Uninstall add-on",
      (event) => {
        adoAsking = null;
        addonSet(addon, false, event.currentTarget);
      },
      () => {
        adoAsking = null;
        redraw();
      },
      busy,
      `addon:remove:${addon.id}`,
    );
  }
  const install = (event) => addonSet(addon, true, event.currentTarget);
  if (addon.consent)
    return agreeRow(`addon:${addon.id}`, `${addon.consent} ${ADDON_INSTALL_SAYS}`, "Install add-on", busy, install, `addon:install:${addon.id}`);
  return el(
    "span",
    { className: "agree-row" },
    el("span", { className: "setting-desc", textContent: ADDON_INSTALL_SAYS }),
    el(
      "span",
      { className: "library-buttons" },
      actionButton("Install add-on", install, { disabled: busy, dataset: { wait: `addon:install:${addon.id}` } }),
    ),
  );
}

function groupState(addon) {
  return addon.added === null
    ? "Installation status unavailable."
    : addon.added
      ? addon.active
        ? "Installed. Service running."
        : "Installed. Service not running (see Overview)."
      : "Not installed.";
}

function groupMemberButtons(member, installed, busy) {
  if (member.added === null) return null;
  if (member.added || !installed) return addonButtons(member, busy);
  const key = `addon-switch:${installed.id}:${member.id}`;
  const consent = member.consent
    ? `${member.consent} Switching removes ${installed.title} and adds ${member.title}.`
    : `Switching removes ${installed.title} and adds ${member.title}.`;
  return agreeRow(key, `${consent} ${ADDON_INSTALL_SAYS}`, `Switch to ${member.title}`, busy,
    () => addonSwitch(installed, member, key), key);
}

function addonGroupCard(group, members, busy, progressText, withAccess = true) {
  const installed = members.find((x) => x.added);
  const note = adoNote && members.some((x) => x.id === adoNote.addon)
    ? el("span", { className: `setting-desc action-note${adoNote.ok ? "" : " bad"}`, role: "status", textContent: adoNote.text })
    : null;
  return el(
    "div",
    { className: "setting library-source addon-group", "data-addon-group": group },
    el(
      "span",
      {},
      el("span", { className: "setting-name", textContent: members[0].group_title || members[0].title }),
      el("span", { className: "setting-desc", textContent: members[0].group_summary || "One of these at a time." }),
      ...members.map((member) =>
        el("span", { className: `addon-group-member${member.added ? " added" : ""}` },
          el("strong", { textContent: member.title }),
          el("span", { className: "setting-desc", textContent: ` ${member.summary}` }),
          el("span", { className: `setting-desc${member.added && !member.active ? " bad" : ""}`, textContent: ` ${groupState(member)}` }),
          withAccess ? accessSlot(member.id) : null,
          groupMemberButtons(member, installed, busy))),
      note,
      progressText ? el("span", { className: "setting-desc addon-progress", role: "status", textContent: progressText }) : null),
  );
}

async function addonSwitch(from, to, waitKey) {
  try {
    const next = await postJSON("/admin/addons", { switch: [from.id, to.id] });
    adoWaiting = { id: next.id, addon: to.id, waitKey };
    adoNote = { addon: to.id, text: `Switching from ${from.title} to ${to.title}…`, ok: true };
    showWait(adoWaiting);
    loadAddons();
  } catch (err) {
    clearWait({ waitKey });
    adoNote = { addon: to.id, text: err.message, ok: false };
    loadAddons();
  }
}

function addonCard(addon, busy, withAccess, progressText) {
  const state =
    addon.added === null
      ? "Installation status unavailable. This box records no install options."
      : addon.added
        ? addon.active
          ? "Installed. Service running."
          : "Installed. Service not running (see Overview)."
        : "Not installed.";
  const note =
    adoNote && adoNote.addon === addon.id
      ? el("span", {
          className: `setting-desc action-note${adoNote.ok ? "" : " bad"}`,
          role: "status",
          textContent: adoNote.text,
        })
      : null;
  return el(
    "div",
    { className: "setting library-source" },
    el(
      "span",
      {},
      el("span", { className: "setting-name", textContent: addon.title }),
      withAccess ? accessSlot(addon.id) : null,
      el("span", { className: "setting-desc", textContent: addon.summary }),
      el("span", {
        className: `setting-desc${addon.added && !addon.active ? " bad" : ""}`,
        textContent: state,
      }),
      !addon.added && addon.needs
        ? el("span", {
            className: "setting-desc",
            textContent: `Needs: ${addon.needs}`,
          })
        : null,
      addon.added === null ? null : addonButtons(addon, busy),
      note,
      !withAccess && progressText
        ? el("span", {
            className: "setting-desc addon-progress",
            role: "status",
            textContent: progressText,
          })
        : null,
      !withAccess && (progressText || note)
        ? el("a", { href: "#addons", textContent: "Installation output" })
        : null,
    ),
  );
}

function renderAddons(data) {
  lastAddons = data;
  const progress = data.progress;
  const busy = data.pending > 0 || !!adoWaiting || !!progress;
  if (adoWaiting) {
    const done = (data.results || []).find((result) => result.id === adoWaiting.id);
    if (done) {
      adoNote = {
        addon: adoWaiting.addon,
        text: resultSaid(done),
        ok: done.ok,
      };
      clearWait(adoWaiting);
      adoWaiting = null;
      return renderAddons(data);
    }
  }
  const steps = progress ? Math.max(progress.steps, progress.step, 1) : 0;
  const progressText = progress
    ? `${UPD_DOING[progress.action] || "Working"}, step ${Math.max(progress.step, 1)} of ${progress.estimate ? "about " : ""}${steps}` +
      (progress.label ? ` — ${said(progress.label)}` : "") +
      "."
    : "";
  // Each add-on's card is on its own page; All apps keeps one only where no page holds it.
  // A group's page holds the whole group (the server choice), so none of its members is listed here.
  const paged = new Set(
    [...document.querySelectorAll(".addon-block[data-addon]")].map(
      (b) => b.dataset.addon,
    ),
  );
  for (const addon of data.addons)
    if (addon.group && paged.has(addon.id))
      for (const member of data.addons)
        if (member.group === addon.group) paged.add(member.id);
  const listed = data.addons.filter((addon) => !paged.has(addon.id));
  const cards = [], grouped = new Set();
  for (const addon of listed) {
    if (!addon.group) {
      cards.push(addonCard(addon, busy, true, progressText));
    } else if (!grouped.has(addon.group)) {
      grouped.add(addon.group);
      cards.push(addonGroupCard(addon.group, listed.filter((x) => x.group === addon.group), busy, progressText));
    }
  }
  const addonKey = JSON.stringify([data.addons, busy, adoAsking, adoNote]);
  AW.redrawIfChanged(ado.list, addonKey, () => cards);
  document.querySelectorAll(".addon-block").forEach((block) => {
    const addon = data.addons.find((entry) => entry.id === block.dataset.addon);
    const group = addon && addon.group ? data.addons.filter((entry) => entry.group === addon.group) : [];
    AW.redrawIfChanged(block, JSON.stringify([addon, group, busy, adoAsking, adoNote]), () => (addon
      ? group.length > 1
        ? addonGroupCard(addon.group, group, busy, progressText, false)
        : addonCard(addon, busy, false, progressText)
      : el("p", {
          className: "setting-desc",
          textContent: "Installation status is unavailable.",
        })));
  });
  // The progress line changes at every poll; it is its own text, so the cards' fields and selection stay.
  document.querySelectorAll(".addon-progress").forEach((line) => {
    line.textContent = progressText || "";
    line.hidden = !progressText;
  });
  // The run in flight: the same bar as Updates, for an add-on's run or an update's.
  ado.progress.hidden = !progress;
  if (progress) {
    ado.bar.value = Math.min(Math.max(progress.step - 1, 0) / steps, 1);
    ado.step.textContent = progressText;
  }
  renderInventory();
  ado.output.hidden = !(data.log.length && (busy || adoNote));
  ado.log.textContent = data.log.join("\n");
  ado.log.scrollTop = ado.log.scrollHeight;
  if (progress && progress.action === "addon") ado.output.open = true;
  badge("addons", progress && progress.action === "addon" ? "working" : "");
  const added = data.addons.filter((addon) => addon.added).map((addon) => addon.title);
  setupStep(
    "addons",
    added.length
      ? `Installed: ${added.join(", ")}.`
      : "None installed. The hub works without them.",
    "ok",
  );
  showWait(adoWaiting);
  clearTimeout(adoPoll);
  if (busy) adoPoll = setTimeout(loadAddons, 1500);
}

async function loadAddons() {
  try {
    renderAddons(await getJSON("/admin/addons"));
  } catch (_) {
    clearTimeout(adoPoll);
    if (adoWaiting) adoPoll = setTimeout(loadAddons, 3000); // the hub restarts during the run
  }
}

// Asked on the card first (addonButtons): its consent ticked, or Uninstall… then Uninstall.
async function addonSet(addon, on, button) {
  const waitKey = waitKeyOf(button);
  if (button) AW.setBusy(button, true);
  try {
    adoWaiting = {
      id: (await postJSON("/admin/addons", { addon: addon.id, on })).id,
      addon: addon.id,
      button,
      waitKey,
    };
    adoNote = {
      addon: addon.id,
      text: on ? `Installing ${addon.title}…` : `Uninstalling ${addon.title}…`,
      ok: true,
    };
    loadAddons();
  } catch (err) {
    clearWait({ button, waitKey });
    adoNote = { addon: addon.id, text: err.message, ok: false };
    loadAddons();
  }
}

loadAddons();

// --- web add-ons ---------------------------------------------------------------------------
// Added, kept current and removed by the hub itself, no installer; switched like any app
// (accessSlot). Adding one asks its consent text first; a pasted one needs the warning read.
const loc = {
  added: document.getElementById("local-added"),
  cat: document.getElementById("local-catalogue"),
  errors: document.getElementById("local-errors"),
  port: document.getElementById("local-port"),
  paste: document.getElementById("local-paste-text"),
  pasteOk: document.getElementById("local-paste-ok"),
  pasteGo: document.getElementById("local-paste-go"),
  pasteNote: document.getElementById("local-paste-note"),
};
let locNote = null; // { id, text, ok }
let locPoll = null;
const LOC_UNDERSTOOD =
  "I understand this runs someone else's code on this box's address";

function capsText(c) {
  const connect = (c && c.connect) || [];
  return (
    (connect.length
      ? `Allowed connections: ${connect.join(", ")} ({box} is this hub).`
      : "Allowed connections: its own address only.") +
    (c && c.storage ? " Stores data in this browser." : "")
  );
}

let lastLocal = null;
function renderLocal(data) {
  lastLocal = data;
  renderInventory();
  loc.port.textContent = data.addon_port;
  const note = (id) =>
    locNote && locNote.id === id
      ? el("span", {
          className: `setting-desc action-note${locNote.ok ? "" : " bad"}`,
          role: "status",
          textContent: locNote.text,
        })
      : null;
  const fetching =
    data.running || !!(data.job && data.job.action && !data.job.result);
  // Its cards hold a box to tick: drawn again only when what they show changes, so a poll that brings
  // nothing new leaves a selection or a typed field alone.
  AW.redrawIfChanged(loc.added, JSON.stringify([data.added, fetching, locNote, locAsking]), () => [
    ...(data.added.length
      ? data.added.map((addon) => {
          const inst = addon.installed;
          const st = addon.status || {};
          const state =
            inst && inst.commit
              ? `Installed: ${inst.commit.slice(0, 7)} (${inst.ref === "pinned" ? "the pinned commit" : inst.ref}), from ${addon.repo}.`
              : st.error
                ? `Not installed: ${errorSaid(st)}`
                : fetching
                  ? "Downloading…"
                  : "Not installed yet.";
          return el(
            "div",
            { className: "setting library-source" },
            el(
              "span",
              {},
              el("span", { className: "setting-name", textContent: addon.title }),
              accessSlot(addon.id),
              el("span", { className: "setting-desc", textContent: addon.summary }),
              el("span", {
                className: `setting-desc${st.error && !(inst && inst.commit) ? " bad" : ""}`,
                textContent: state,
              }),
              el("span", {
                className: "setting-desc",
                textContent:
                  capsText(addon.capabilities) +
                  (addon.from_catalogue ? "" : " Added by pasting its manifest."),
              }),
              catalogueNote(addon),
              el(
                "span",
                { className: "library-buttons" },
                inst && inst.commit
                  ? el("a", {
                      className: "action-btn",
                      href: addon.href,
                      target: "_blank",
                      rel: "noopener",
                      textContent: "Open",
                    })
                  : null,
                addon.catalogue && addon.catalogue.status === "held" && locAsking !== `approve:${addon.id}`
                  ? approveButton(addon, data)
                  : null,
                locAsking === `remove:${addon.id}`
                  ? null
                  : actionButton("Remove web add-on…", () => {
                      locAsking = `remove:${addon.id}`;
                      renderLocal(data);
                    }),
              ),
              locAsking === `approve:${addon.id}` ? approveRow(addon, data) : null,
              locAsking === `remove:${addon.id}`
                ? askRow(
                    `Remove ${addon.title}? The box deletes its files. Adding it again downloads it again.`,
                    "Remove web add-on",
                    (event) => {
                      locAsking = null;
                      localRemove(addon, event.currentTarget);
                    },
                    () => {
                      locAsking = null;
                      renderLocal(data);
                    },
                    false,
                    `local:remove:${addon.id}`,
                  )
                : null,
              note(addon.id),
            ),
          );
        })
      : [
          el("p", {
            className: "setting-desc",
            textContent: "None added yet.",
          }),
        ]),
  ]);
  const offered = data.catalogue.filter((c) => !c.added);
  // Drawn again only when it would show something else: its cards hold a box to tick, so the
  // guard for a selection (AW keepSelections) cannot tell an unchanged block by its HTML.
  const catKey = JSON.stringify([
    data.catalogue_error || "",
    offered,
    fetching,
    offered.filter((c) => agreedTo.has(`local:${c.id}`)).map((c) => c.id),
    locNote,
  ]);
  AW.redrawIfChanged(loc.cat, catKey, () => [
    ...(data.catalogue_error
      ? [
          el("p", {
            className: "setting-desc bad",
            textContent: `The catalogue has a fault: ${data.catalogue_error}`,
          }),
        ]
      : []),
    ...(offered.length
      ? offered.map((c) =>
          el(
            "div",
            { className: "setting library-source" },
            el(
              "span",
              {},
              el("span", { className: "setting-name", textContent: c.title }),
              el("span", { className: "setting-desc", textContent: c.summary }),
              el("span", {
                className: "setting-desc",
                textContent: `${capsText(c.capabilities)} From ${c.repo} at ${String(c.pin).slice(0, 7)}.`,
              }),
              agreeRow(
                `local:${c.id}`,
                `${c.consent || ""} It starts disabled. Enable it here after the installation.`.trim(),
                "Add web add-on",
                fetching,
                (event) => localAdd(c, event.currentTarget),
                `local:add:${c.id}`,
              ),
              note(c.id),
            ),
          ),
        )
      : [
          el("p", {
            className: "setting-desc",
            textContent: "Everything in the catalogue is added.",
          }),
        ]),
  ]);
  loc.errors.replaceChildren(
    ...Object.values(data.errors || {}).map((why) =>
      el("p", {
        className: "setting-desc bad",
        textContent: `Omitted: ${why}`,
      }),
    ),
  );
  clearTimeout(locPoll);
  if (fetching)
    locPoll = setTimeout(() => {
      loadLocal();
      loadAccess();
    }, 1500);
}

// A held catalogue update: what changed in what the administrator agreed to (server.py _agreed_changes). Only its
// consent text: the catalogue reworded it, nothing more is allowed than before. Anything else: the permissions changed.
const CONSENT_TEXT = "its consent text";
const heldTextOnly = (addon) => {
  const h = (addon.catalogue || {}).held || [];
  return h.length > 0 && h.every((x) => x === CONSENT_TEXT);
};
const approveLabel = (addon) =>
  heldTextOnly(addon) ? "Review and approve" : "Approve changed permissions";
let locAsking = null; // "approve:id" or "remove:id": the web add-on whose step is open on its card
const approveButton = (addon, data, cls = "action-btn") =>
  el("button", {
    type: "button",
    className: cls,
    textContent: approveLabel(addon),
    onclick: (event) => {
      locAsking = `approve:${addon.id}`;
      renderLocal(data);
      // From the app's own page: to its card, where the new text is.
      if (!event.target.closest("#local-added")) location.hash = "#local-added";
    },
  });
// A held catalogue update, approved on its card: what changed, the new text and permissions, a box to tick.
function approveRow(addon, data) {
  const c = (data.catalogue || []).find((x) => x.id === addon.id) || {};
  const changed = heldTextOnly(addon)
    ? "The catalogue reworded the text you agreed to. Permissions, connections and source are the same."
    : `What changed: ${((addon.catalogue || {}).held || []).join(", ")}.`;
  return el(
    "span",
    {},
    agreeRow(
      `approve:${addon.id}:${c.consent || ""}`,
      `${changed} The new text: ${c.consent || ""} ${capsText(c.capabilities)}`,
      "Approve",
      false,
      (event) => {
        locAsking = null;
        localAccept(addon, event.currentTarget);
      },
      `local:approve:${addon.id}`,
    ),
    actionButton("Cancel", () => {
      locAsking = null;
      renderLocal(data);
    }),
  );
}

// Where an added add-on stands against the catalogue (server.py catalogue_sync).
function catalogueNote(addon) {
  const c = addon.catalogue;
  if (!c) return null;
  const day = new Date(c.at * 1000).toLocaleDateString();
  if (c.status === "updated") {
    return el("span", {
      className: "setting-desc",
      textContent: `Updated from the catalogue on ${day}. Changes: ${(c.changed || []).join(", ") || "none to permissions, trust or source"}.`,
    });
  }
  if (c.status === "held") {
    return el("span", {
      className: "setting-desc bad",
      textContent:
        (heldTextOnly(addon)
          ? "The catalogue reworded the text you agreed to. Permissions, connections and source are the same. "
          : `The catalogue has a newer version that changes permissions, trust or source: ${(c.held || []).join(", ")}. `) +
        `The version that you approved keeps running until you select ${approveLabel(addon)}.`,
    });
  }
  if (c.status === "gone")
    return el("span", {
      className: "setting-desc",
      textContent:
        "No longer in the catalogue. It keeps working, but the catalogue no longer updates it.",
    });
  return null;
}

// Agreed on its card first (approveRow).
function localAccept(addon, button) {
  localPost(
    { action: "accept", id: addon.id, agree: true },
    addon.id,
    `${addon.title}: the changed permissions are approved. Downloading the new version…`,
    button,
  );
}

async function loadLocal() {
  try {
    renderLocal(await getJSON("/admin/local-addons"));
  } catch (err) {
    console.error("local add-ons:", err);
  }
}

async function localPost(body, id, doing, button) {
  if (button) AW.setBusy(button, true);
  try {
    await postJSON("/admin/local-addons", body);
    locNote = { id, text: doing, ok: true };
  } catch (err) {
    locNote = { id, text: err.message, ok: false };
  } finally {
    if (button) AW.setBusy(button, false);
  }
  loadLocal();
  loadAccess();
}

// Agreed on its card first (agreeRow); its permissions are on the card.
function localAdd(c, button) {
  localPost(
    { action: "add", id: c.id, agree: true },
    c.id,
    `Adding ${c.title}. Downloading it…`,
    button,
  );
}

// Asked on its card first (Remove web add-on…).
function localRemove(addon, button) {
  localPost({ action: "remove", id: addon.id }, addon.id, `${addon.title} removed.`, button);
}

// A pasted manifest: read, then its consent text and permissions shown under the box, with Add and Cancel.
loc.pasteGo.addEventListener("click", () => {
  const bad = (text) => {
    loc.pasteNote.textContent = text;
    loc.pasteNote.className = "setting-desc bad";
  };
  let manifest;
  try {
    manifest = JSON.parse(loc.paste.value);
  } catch (err) {
    bad(`Invalid manifest JSON: ${err.message}`);
    return;
  }
  if (!loc.pasteOk.checked) {
    bad("Read the warning and select the checkbox first.");
    return;
  }
  const addon = (manifest && manifest.addon) || {};
  loc.pasteNote.className = "setting-desc";
  loc.pasteNote.replaceChildren(
    askRow(
      `Add "${addon.title}" from this manifest? ${addon.consent || ""} ${capsText(manifest.capabilities)}`,
      "Add web add-on",
      (event) => pasteAdd(manifest, bad, event.currentTarget),
      () => loc.pasteNote.replaceChildren(),
      false,
      "local:paste",
    ),
  );
});
async function pasteAdd(manifest, bad, button) {
  if (button) AW.setBusy(button, true);
  try {
    await postJSON("/admin/local-addons", {
      action: "paste",
      manifest,
      understood: LOC_UNDERSTOOD,
    });
    loc.pasteNote.textContent = "Added. Downloading it.";
    loc.pasteNote.className = "setting-desc";
    loc.paste.value = "";
    loc.pasteOk.checked = false;
  } catch (err) {
    bad(err.message);
  } finally {
    if (button) AW.setBusy(button, false);
  }
  loadLocal();
  loadAccess();
}

loadLocal();

// --- setup steps -----------------------------------------------------------------------
// The rest of the first-use setup (the password is step 1, on admin-setup.html). Each step's
// line is filled in by the part of this page that already loads its data; the pane shows
// until the owner finishes it, and Overview's link brings it back.

// Each setup step's state, as the part of the page that knows it says; the tour draws the list.
const SETUP_STATE = {};
window.SETUP_STATE = SETUP_STATE; // the tour reads it there too (scripts evaluated one by one, as in the page tests)
function setupStep(step, text, status) {
  SETUP_STATE[step] = { text, status };
  if (window.TOUR) TOUR.drawList();
}

function applySetup(done) {
  AL.hide("welcome", done);
  if (!done && !location.hash) location.hash = "#presets";
}

async function setSetupDone(done) {
  try {
    await postJSON("/admin/settings", { setup_done: done });
    applySetup(done);
    location.hash = done ? "#overview" : "#presets";
  } catch (err) {
    say(err.message, false, noteEl("setup-note"));
  }
}

// The hub's own address, which these pages (on a port of their own) name in what they show and copy: this
// page's host with the hub's port, which the box tells (/admin/box). secure: the HTTPS port, else the plain
// HTTP one; by default this page's protocol. An address written with http:// asks for the plain one.
var hubPorts = null;
function hubHost(secure = location.protocol === "https:") {
  const port = hubPorts ? (secure ? hubPorts.tls : hubPorts.plain) : null;
  return port && port !== (secure ? 443 : 80) ? `${location.hostname}:${port}` : location.hostname;
}
function hubOrigin() {
  return `${location.protocol}//${hubHost()}`;
}
// How guests reach the box: the address of the hub's page, and whether it is on port 80.
function drawConnectionStep() {
  const host = hubHost(false);
  const port = host.includes(":") ? host.split(":").pop() : "";
  setupStep(
    "connection",
    port
      ? `At http://${host}/ on port ${port}. Something else uses port 80, so a phone that joins a hotspot does not get the captive portal page.`
      : `At http://${host}/ on the network that the box is already on.`,
    port ? "warn" : "ok",
  );
}
// The box's own login (the user admin, for scripts), as the accounts data has it: no password after
// the first run made an account, until one is set on Access.
function drawPasswordStep(al) {
  setupStep(
    "password",
    !al.password_set
      ? "No password yet. Scripts cannot sign in as admin."
      : al.on
        ? "Set. Scripts can sign in as admin."
        : "Set. Script sign-in is off (Accounts).",
    al.password_set ? "ok" : "",
  );
}
drawConnectionStep();
document
  .getElementById("setup-finish")
  .addEventListener("click", () => setSetupDone(true));
document.getElementById("setup-again").addEventListener("click", (event) => {
  event.preventDefault();
  setSetupDone(false);
});

// --- books on a USB drive ---------------------------------------------------------------
// The root helper mounts a stick only for a scan or a copy (usbstick.py); this lists what the
// last scan found, offers Import for each book and Export of the hub's books, and shows the
// copy's bar.
const usb = {
  scan: document.getElementById("usb-scan"),
  note: document.getElementById("usb-note"),
  progress: document.getElementById("usb-progress"),
  bar: document.getElementById("usb-bar"),
  step: document.getElementById("usb-step"),
  devices: document.getElementById("usb-devices"),
};
let usbWaiting = null; // { id, at }
let usbNote = null; // { at, text, ok }
let usbPoll = null;

// Which filesystems root mounts from a USB drive (root/usbstick.py LEVELS), safest first: each one more is a kernel
// driver a hostile drive can attack. Chosen here, saved at once; the warning beside it says what a wider one adds.
const USB_FS_LEVELS = [
  ["common", "FAT, exFAT and NTFS"],
  ["linux", "FAT, exFAT, NTFS and Linux's ext2–4"],
  ["all", "Every filesystem the box has a driver for"],
];
const USB_FS_WARN = {
  common: "",
  linux:
    "The box also mounts ext2, ext3 and ext4 drives. Each is a kernel driver a drive made to attack it can reach. Use it for drives you made yourself.",
  all: "The box mounts every filesystem it has a driver for, btrfs, XFS and F2FS too. Each is a kernel driver a drive made to attack it can reach.",
};
function drawUsbFilesystems(data, busy) {
  const box = document.getElementById("usb-filesystems");
  if (!box) return;
  const chosen = data.filesystems || "common";
  if (box.dataset.chosen !== chosen) {
    box.dataset.chosen = chosen;
    box.replaceChildren(...USB_FS_LEVELS.map(([value, label]) =>
      el("option", { value, textContent: label, selected: value === chosen })));
  }
  box.disabled = !!busy;
  box.onchange = async () => {
    const value = box.value;
    if (value === chosen) return;
    usbWaiting = {
      id: (await postJSON("/admin/usb", { action: "filesystems", level: value })).id,
      at: "scan",
    };
    loadUsb();
  };
  document.getElementById("usb-filesystems-warn").textContent = USB_FS_WARN[chosen] || "";
}
function renderUsb(data) {
  const progress = data.progress;
  const busy = data.pending > 0 || !!usbWaiting || !!progress;
  if (usbWaiting) {
    const done = (data.results || []).find((result) => result.id === usbWaiting.id);
    if (done) {
      usbNote = { at: usbWaiting.at, text: resultSaid(done), ok: done.ok };
      clearWait(usbWaiting);
      usbWaiting = null;
      if (done.ok) loadLibrary();
      return renderUsb(data);
    }
  }
  const noteAt = (at) =>
    usbNote && usbNote.at === at
      ? el("span", {
          className: `setting-desc action-note${usbNote.ok ? "" : " bad"}`,
          role: "status",
          textContent: usbNote.text,
        })
      : null;
  say(
    usbNote && usbNote.at === "scan" ? usbNote.text : "",
    usbNote ? usbNote.ok : true,
    usb.note,
  );
  usb.scan.disabled = busy;
  drawUsbFilesystems(data, busy);
  const devs = (data.scan && data.scan.devices) || [];
  // Its drive rows hold a book picker: drawn again only when what they show changes, so a selection stays.
  AW.redrawIfChanged(usb.devices, JSON.stringify([data.scan, data.books, busy, usbNote]), () => [
    ...devs.map((device) => {
      const pick = el(
        "select",
        { disabled: busy || !data.books.length },
        ...data.books.map((b) =>
          el("option", { value: b, textContent: `${b}.zim` }),
        ),
      );
      return el(
        "div",
        { className: "setting library-source" },
        el(
          "span",
          {},
          el("span", {
            className: "setting-name",
            textContent: `${device.label || device.name} (${device.fstype}, ${size(Number(device.size))})`,
          }),
          device.error
            ? el("span", {
                className: "setting-desc bad",
                textContent: errorSaid(device),
              })
            : null,
          ...(device.zims.length
            ? device.zims.map((z) =>
                el(
                  "span",
                  { className: "usb-book" },
                  el("span", {
                    className: "setting-desc",
                    textContent: `${z.file} · ${size(z.size)}${z.zim ? "" : ` · Cannot import: ${z.problem || "not a ZIM file"}`}`,
                  }),
                  z.zim
                    ? el("button", {
                        type: "button",
                        className: "action-btn small",
                        dataset: { wait: `usb:import:${device.name}:${z.file}`, helperWait: busy ? "1" : "0" },
                        textContent: "Copy book to library",
                        disabled: busy,
                        onclick: (event) =>
                          usbRequest(
                            { action: "import", device: device.name, file: z.file },
                            `${device.name}:${z.file}`,
                            event.currentTarget,
                          ),
                      })
                    : null,
                  noteAt(`${device.name}:${z.file}`),
                ),
              )
            : [
                el("span", {
                  className: "setting-desc",
                  textContent: device.error ? "" : "No books on this drive.",
                }),
              ]),
          data.books.length
            ? el(
                "span",
                { className: "library-buttons" },
                pick,
                el("button", {
                  type: "button",
                  className: "action-btn",
                  dataset: { wait: `usb:export:${device.name}`, helperWait: busy ? "1" : "0" },
                  textContent: "Export book to USB drive",
                  disabled: busy,
                  onclick: (event) =>
                    usbRequest(
                      { action: "export", device: device.name, book: pick.value },
                      `export:${device.name}`,
                      event.currentTarget,
                    ),
                }),
              )
            : null,
          noteAt(`export:${device.name}`),
        ),
      );
    }),
    ...(data.scan && !devs.length
      ? [
          el("p", {
            className: "setting-desc",
            textContent:
              "No USB drive found. Connect a USB drive. Select Scan USB drives.",
          }),
        ]
      : []),
  ]);
  usb.progress.hidden = !progress;
  if (progress) {
    usb.bar.value = progress.total ? Math.min(progress.done / progress.total, 1) : 0;
    usb.step.textContent = `${said(progress.label)}${progress.total ? `: ${size(progress.done)} of ${size(progress.total)} (${Math.round((100 * progress.done) / progress.total)}%)` : "…"}`;
  }
  showWait(usbWaiting);
  markHelperWait(document.getElementById("usb"), busy);
  clearTimeout(usbPoll);
  if (busy) usbPoll = setTimeout(loadUsb, 1000);
}

async function loadUsb() {
  try {
    renderUsb(await getJSON("/admin/usb"));
  } catch (_) {
    /* shown on the next poll */
  }
}

async function usbRequest(body, at, button) {
  const waitKey = waitKeyOf(button);
  if (button) AW.setBusy(button, true);
  try {
    usbWaiting = { id: (await postJSON("/admin/usb", body)).id, at, button, waitKey };
    usbNote = null;
    loadUsb();
  } catch (err) {
    clearWait({ button, waitKey });
    usbNote = { at, text: err.message, ok: false };
    loadUsb();
  }
}

usb.scan.addEventListener("click", (event) =>
  usbRequest({ action: "scan" }, "scan", event.currentTarget),
);
loadUsb();

// --- git: the two servers' repositories (gitrepos.py) ----------------------------------
// The hub owns the repositories, so these changes need no root helper: each answer is the
// new list.
const git = {
  usage: noteEl("git-usage"),
  note: noteEl("git-note"),
  form: document.getElementById("git-create"),
  createNote: noteEl("git-create-note"),
  grid: noteEl("git-grid"),
  filter: document.getElementById("git-filter"),
  mirrors: noteEl("git-mirrors"),
  mirrorForm: document.getElementById("git-mirror-add"),
  mirrorNote: noteEl("git-mirror-note"),
};
const commitDate = (unix) => new Date(unix * 1000).toISOString().slice(0, 10);
// The Git page as cards (Kiwix's library as the model): a filter bar, a card per
// repository with its badges in words, and Manage, opening under its card.
let gitData = null;
const gitView = { open: null };
const gitChecks = {}; // a local repository has no upstream; Check now records when it was read
const builds = (repo) => repo.can_build && repo.build && repo.has_script;
const repoKey = (repo) => `${repo.area}/${repo.name}`;
// One sentence for the card: who sees it, who pushes, whether pushes are built.
function accessSentence(repo) {
  const see =
    repo.area === "public"
      ? "Anyone on the network can see and clone it."
      : "Only administrators can see and clone it.";
  const push = repo.mirror_of
    ? "Nobody can push to it. The librarian updates it."
    : {
        everyone: "Anyone can push to it.",
        admin: "Only administrators can push to it.",
        nobody: "Nobody can push to it.",
      }[repo.write];
  const build = builds(repo)
    ? " The box builds each push."
    : repo.can_build && repo.has_script && !repo.build
      ? " Builds are disabled."
      : "";
  return `${see} ${push}${build}`;
}

// Said wherever Git's removal changes what a page does (gitrepos.served), in these words each time.
const GIT_ADD_BACK = "To add Git back, run install.sh again with --with-git.";
const gitRemoved = () => gitData && gitData.served === false;

function renderGit(data) {
  gitData = data;
  if (!data.installed) {
    git.usage.textContent =
      "The git servers are not set up on this box. Run install.sh again.";
    git.grid.replaceChildren();
    return;
  }
  renderMirrors(data);
  const total = data.repos.reduce((n, repo) => n + repo.size, 0);
  git.usage.textContent =
    `${data.repos.length} repositor${data.repos.length === 1 ? "y" : "ies"}, ${size(total)}` +
    (data.free != null ? `, ${size(data.free)} free on the card` : "") +
    (gitRemoved()
      ? `. Git is removed from this box. The repositories are kept, but nobody can browse, clone or push to them. ${GIT_ADD_BACK}`
      : `. A single push can be up to ${size(data.max_push)}.`);
  // The mirror repositories and their submodules belong to Git Mirrors, not this list.
  const shown = data.repos.filter((repo) => !repo.submodule_of && !repo.mirror_of);
  const items = shown.map((repo) => ({
    id: repoKey(repo),
    title: repo.name,
    summary: repo.description || "",
    badges: [
      repo.area === "public" ? "Guests" : "Administrators",
      ...(builds(repo) ? ["Builds"] : []),
    ],
  }));
  const key = JSON.stringify([data.repos, data.mirrors, gitView.open, gitChecks]);
  AW.redrawIfChanged(git.grid, key, () => {
    const cards = [];
    for (const repo of shown) {
      const card = repoCard(repo, data);
      card.dataset.repo = "1";
      card.dataset.text = `${repo.name} ${repo.description || ""}`.toLowerCase();
      card.dataset.tags = items.find((item) => item.id === repoKey(repo)).badges.join("|");
      cards.push(card);
    }
    if (!shown.length)
      cards.push(el("p", { className: "setting-desc", textContent: "No repositories yet." }));
    // The New card last, after the repositories, its drawer after it.
    cards.push(newCard());
    return cards;
  });
  // The same filter bar as the short lists: a search box, tag chips, a count.
  AW.redrawIfChanged(git.filter, key, () => (shown.length
    ? [AW.filterBar(git.grid, ".source-card[data-repo]", items)]
    : []));
}

function newCard() {
  return AW.sourceCard({
    id: "git-add",
    add: true,
    title: "New repository",
    source: "an empty repository, or a mirror",
    state: "Name, access and a description",
    facts: ["Access", "Clone URL"],
    body: [git.form, git.createNote],
    actions: [AW.enterButton()],
    open: gitView.open === "new",
    onToggle: (open) => { gitView.open = open ? "new" : null; },
  });
}
const withAttrs = (node, attrs) => {
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  return node;
};

const closeButton = () =>
  actionButton(
    "Close",
    () => {
      gitView.open = null;
      renderGit(gitData);
    },
    { className: "small" },
  );
const copyUrl = (repo) =>
  gitRemoved()
    ? null
    : actionButton(
    "Copy clone URL",
    () => {
      const url = `${hubOrigin()}${repo.url.replace(/\/$/, "")}`;
      navigator.clipboard?.writeText(url).then(
        () => say(`Copied ${url}`, true, git.note),
        () => say(url, true, git.note),
      );
    },
    { className: "small" },
  );

function repoCard(repo, data) {
  const m = repo.mirror_of
    ? (data.mirrors || []).find((x) => x.name === repo.name && x.area === repo.area)
    : null;
  const ms = (m && m.status) || {};
  const open = gitView.open === repoKey(repo);
  const checked = repo.mirror_of ? ms.checked : gitChecks[repoKey(repo)];
  const newer = repo.mirror_of ? !!(ms.missing && ms.missing.length) : false;
  const failed = repo.mirror_of ? !!ms.error : false;
  const when = checked ? new Date(checked * 1000).toLocaleString() : "";
  return AW.sourceCard({
    id: `repo-${repoKey(repo)}`,
    title: `${repo.name}.git`,
    source: repo.mirror_of ? repo.mirror_of.replace(/^https:\/\//, "") : "Local repository",
    pill: AW.updatePill(checked, newer, failed),
    state: checked ? `Checked ${when} · ${ms.outcome || "up to date"}` : "Not checked yet",
    facts: [
      `Access: ${repo.area === "public" ? "Guests" : "Administrators"}`,
      repo.mirror_of ? "Schedule: shared" : "Schedule: on push",
      `${size(repo.size)}`,
    ],
    actions: [
      actionButton(
        "Check now",
        (event) => {
          if (repo.mirror_of) {
            const m2 = (gitData.mirrors || []).find((x) => x.name === repo.name && x.area === repo.area);
            if (m2) {
              AW.setBusy(event.currentTarget, true);
              postJSON("/admin/git", { action: "mirror-check", name: m2.name })
                .then((out) => {
                  renderGit(out);
                  say("Started. The outcome shows here when it is done.", true, git.note);
                })
                .catch((err) => say(err.message, false, git.note))
                .finally(() => AW.setBusy(event.currentTarget, false));
            }
            return;
          }
          gitChecks[repoKey(repo)] = Math.floor(Date.now() / 1000);
          renderGit(gitData);
          say("Checked: up to date. A local repository has no upstream.", true, git.note);
        },
        { className: "small" },
      ),
      copyUrl(repo),
      repo.mirror_of
        ? el("a", { href: "#mirrors", className: "button-link small", textContent: "Open Mirrors" })
        : null,
    ],
    body: [
      repo.description
        ? el("p", { className: "setting-desc" }, el("span", { className: "git-label", textContent: "About " }), repo.description)
        : null,
      repo.mirror_of ? null : managePanel(repo, data, "source-drawer-manage"),
    ],
    open,
    onToggle: (isOpen) => {
      gitView.open = isOpen ? repoKey(repo) : null;
    },
  });
}

function managePanel(repo, data, cls) {
  // Only Delete asks, on the page (confirmText): a move can be moved back.
  const act = (body, confirmText, done) => async (event) => {
    // Cancelled: drawn again as it is, so a radio clicked does not stay showing a choice not made.
    if (
      body.action === "delete" &&
      !(await AW.confirmHere(confirmText, { anchor: event && event.currentTarget, label: "Delete" }))
    ) {
      renderGit(gitData);
      return false;
    }
    try {
      const out = await postJSON("/admin/git", body);
      if (body.action === "move") gitView.open = `${body.to}/${repo.name}`;
      if (body.action === "delete") gitView.open = null;
      renderGit(out);
      say(done || "", true, git.note);
      return true;
    } catch (err) {
      say(err.message, false, git.note);
      renderGit(gitData);
      return false;
    }
  };
  // A choice is a chip, as every other choice on these cards: not a radio button.
  const chip = (label, checked, onpick, title) =>
    el("button", {
      type: "button",
      className: `chip${checked ? " selected" : ""}`,
      role: "radio",
      "aria-checked": String(checked),
      title: title || null,
      textContent: label,
      onclick: onpick,
    });
  // Who can see it: the area. Moving changes the clone URL, said under the choices.
  const see = el(
    "fieldset",
    { className: "git-q" },
    el("legend", { textContent: "Who can see it?" }),
    el("div", { className: "chip-group", role: "radiogroup", "aria-label": "Who can see it?" },
      chip(
        "Guests",
        repo.area === "public",
        act(
          { action: "move", area: repo.area, name: repo.name, to: "public" },
          null,
          `${repo.name}.git is now visible to guests.`,
        ),
        "Everyone on the network can browse and clone it.",
      ),
      chip(
        "Administrators",
        repo.area === "private",
        act(
          { action: "move", area: repo.area, name: repo.name, to: "private" },
          null,
          `${repo.name}.git is now visible to administrators only.`,
        ),
        "Only administrators can browse and clone it.",
      ),
    ),
    el("p", {
      className: "setting-desc",
      textContent:
        "Moving it changes its clone URL. Clones elsewhere need git remote set-url.",
    }),
  );
  const presets = (data.presets || {})[repo.area] || [];
  const WHO = {
    everyone: "Anyone",
    users: "Users (account name and password)",
    admin: "Only administrators",
    nobody: "Nobody (read-only)",
  };
  const CHIP_WHO = {
    everyone: "Anyone",
    users: "Users",
    admin: "Administrators",
    nobody: "Nobody",
  };
  const push = el(
    "fieldset",
    { className: "git-q" },
    el("legend", { textContent: "Who can push?" }),
    el("div", { className: "chip-group", role: "radiogroup", "aria-label": "Who can push?" },
    ...presets.map((preset) =>
      chip(
        CHIP_WHO[preset.write] || WHO[preset.write],
        preset.name === repo.preset,
        act(
          { action: "preset", area: repo.area, name: repo.name, preset: preset.name },
          null,
          `${repo.name}.git: ${preset.text}.`,
        ),
        preset.text,
      ),
    ),
    ),
    el("p", {
      className: "setting-desc",
      textContent:
        "The hub server decides each push. Nobody can rewrite or delete history in a repository that guests can read.",
    }),
    presets.some((preset) => preset.write === "everyone")
      ? el("p", {
          className: "setting-desc",
          textContent:
            "With Anyone, people on the network push without signing in. Repositories that guests can read have a storage limit. The box serves anything they push.",
        })
      : null,
  );
  const buildNow =
    repo.can_build && repo.build && repo.has_script
      ? actionButton(
          "Build now",
          async () => {
            try {
              const out = await postJSON("/admin/ci", {
                action: "build",
                repo: repo.name,
              });
              say(
                `Queued: ${repo.name}.git ${out.branch} at ${out.commit.slice(0, 7)}. Its run shows under Builds.`,
                true,
                git.note,
              );
            } catch (err) {
              say(err.message, false, git.note);
            }
          },
          { className: "small" },
        )
      : null;
  const build = el(
    "fieldset",
    { className: "git-q" },
    el("legend", { textContent: "Build on push?" }),
    repo.can_build
      ? onOffLine(
          "label",
          { className: "inline aw-onoff-line" },
          el("input", {
            type: "checkbox",
            className: "git-build",
            checked: repo.build,
            onchange: (event) =>
              act(
                {
                  action: "build",
                  area: repo.area,
                  name: repo.name,
                  on: event.target.checked,
                },
                null,
                `${repo.name}.git: builds ${event.target.checked ? "enabled" : "disabled"}.`,
              )(),
          }),
          " Build each push that has a .irate-ci.sh",
        )
      : null,
    el("p", {
      className: "setting-desc",
      textContent: repo.can_build
        ? repo.has_script
          ? "Its newest commit has a .irate-ci.sh. A build runs as a dedicated user in a sandbox at the lowest priority (its own page, Builds)."
          : "Its newest commit has no .irate-ci.sh yet. Add one at the top of the repository to build."
        : repo.area === "public"
          ? "Repositories that guests can push to never build, because anyone could push code that runs."
          : "Only for repositories that only administrators can push to.",
    }),
    buildNow,
  );
  // Its description: a section of one value (a redraw of the list keeps what is being typed).
  const desc = el("textarea", {
    rows: 2,
    maxLength: 200,
    className: "git-desc",
  });
  const descSec = AW.section({
    id: `git-desc-${repoKey(repo)}`,
    label: `Description of ${repo.name}.git`,
    saved: { description: repo.description || "" },
    save: async (c) =>
      (await act(
        {
          action: "describe",
          area: repo.area,
          name: repo.name,
          description: c.description,
        },
        null,
        "Saved.",
      )())
        ? "Saved."
        : false,
    onChange: () => {
      desc.value = descSec.get("description");
    },
  });
  desc.value = descSec.get("description");
  desc.addEventListener("input", () =>
    descSec.set("description", desc.value, true),
  );
  const about = el(
    "section",
    {},
    el("h4", { textContent: "About" }),
    el("p", {
      className: "setting-desc",
      textContent: "A line on what it is, shown on its card and in cgit.",
    }),
    desc,
    descSec.foot,
    descSec.reason,
  );
  const others = data.repos.filter(
    (o) => !(o.area === repo.area && o.name === repo.name) && !o.mirror_of,
  );
  const NEW_TARGET = "+new";
  const target = el(
    "select",
    { className: "git-publish-to" },
    ...others.map((o) =>
      el("option", {
        value: repoKey(o),
        textContent: `${o.area}/${o.name}.git`,
      }),
    ),
    el("option", { value: NEW_TARGET, textContent: "New repository…" }),
  );
  const refs = withAttrs(
    el("input", { value: "main", className: "git-publish-refs" }),
    { "aria-label": "Branches or tags, separated by spaces" },
  );
  // A new destination: its name, area and description, made and published to in one step.
  const newName = withAttrs(
    el("input", {
      value: `${repo.name}-releases`,
      className: "git-publish-new-name",
      maxLength: 64,
    }),
    { "aria-label": "Name of the new repository" },
  );
  const newArea = withAttrs(
    el(
      "select",
      { className: "git-publish-new-area" },
      el("option", { value: "public", textContent: "Guests (/git/)" }),
      el("option", {
        value: "private",
        textContent: "Administrators (/git-private/)",
      }),
    ),
    { "aria-label": "Access to the new repository" },
  );
  const newDesc = withAttrs(
    el("input", {
      value: `Releases of ${repo.name}`,
      className: "git-publish-new-desc",
      maxLength: 200,
    }),
    { "aria-label": "Description of the new repository" },
  );
  const newFields = el(
    "p",
    { className: "library-buttons", hidden: true },
    newName,
    newArea,
    newDesc,
  );
  target.addEventListener("change", () => {
    newFields.hidden = target.value !== NEW_TARGET;
  });
  const publish = el(
    "section",
    {},
    el("h4", { textContent: "Publish to…" }),
    el("p", {
      className: "setting-desc",
      textContent:
        "Copy branches or tags into another repository on the box, or into a new one. They replace branches or tags of the same name there. Example: copy a draft from an administrator-only repository to a repository that guests can read.",
    }),
    el(
      "p",
      { className: "library-buttons" },
      target,
      refs,
      actionButton(
        "Publish branches or tags",
        () => {
          const body = {
            action: "publish",
            from: { area: repo.area, name: repo.name },
            refs: refs.value.trim().split(/\s+/),
          };
          if (target.value === NEW_TARGET)
            body.create_to = {
              area: newArea.value,
              name: newName.value.trim(),
              description: newDesc.value.trim(),
            };
          else {
            const [toArea, toName] = target.value.split("/");
            body.to = { area: toArea, name: toName };
          }
          act(body, null, "Published.")();
        },
        { className: "small" },
      ),
    ),
    newFields,
  );
  return el(
    "div",
    { className: `git-manage ${cls}` },
    el(
      "div",
      { className: "git-manage-head" },
      el("strong", { textContent: `Manage ${repo.name}.git` }),
      closeButton(),
    ),
    el(
      "section",
      {},
      el("h4", { textContent: "Access" }),
      el("p", { className: "setting-desc", textContent: accessSentence(repo) }),
      see,
      push,
      build,
    ),
    about,
    publish,
    el(
      "section",
      { className: "git-danger" },
      el("h4", { textContent: "Delete" }),
      el("p", {
        className: "setting-desc",
        textContent:
          "Deleting it removes its history. Clones elsewhere keep their own history. You cannot restore this repository.",
      }),
      actionButton(
        `Delete repository ${repo.name}.git`,
        act(
          { action: "delete", area: repo.area, name: repo.name },
          `Delete the repository ${repo.name}.git and all its history? Clones elsewhere keep their own history. You cannot restore this repository.`,
          "Deleted.",
        ),
        { className: "small danger" },
      ),
    ),
  );
}

// Mirrors (mirrors.py): what each keeps, its size and last outcome, and check / update / remove.
function renderMirrors(data) {
  // A mirror removed can be mirrored again from upstream: it acts at once.
  const act = (body) => async (event) => {
    const button = event && event.currentTarget;
    if (button) AW.setBusy(button, true);
    try {
      renderGit(await postJSON("/admin/git", body));
      say(
        body.action === "mirror-remove"
          ? "Removed."
          : "Started. The outcome shows here when it is done.",
        true,
        git.mirrorNote,
      );
    } catch (err) {
      say(err.message, false, git.mirrorNote);
    } finally {
      if (button) AW.setBusy(button, false);
    }
  };
  const list = data.mirrors || [];
  AW.redrawIfChanged(git.mirrors, JSON.stringify([data.mirrors, data.running]), () => [
    ...(gitRemoved()
      ? [
          el("p", {
            className: "setting-desc",
            textContent: `Git is removed from this box, so the mirrors are kept on disk and updated, but nobody can browse or clone them. ${GIT_ADD_BACK}`,
          }),
        ]
      : []),
    ...(list.length
      ? list.map((m) => {
          const st = m.status || {};
          const keeps = [
            m.branches.join(", "),
            ...m.groups.map(
              (g) =>
                `${g.keep} ${g.kind === "tags" ? `tag${g.keep === 1 ? "" : "s"} ${g.pattern}` : g.kind + (g.keep === 1 ? "" : "s")}`,
            ),
            m.history,
            m.submodules ? "with submodules" : null,
            `budget ${m.budget_mb} MB`,
          ]
            .filter(Boolean)
            .join(" · ");
          const subs = Object.entries(st.submodules || {}).map(
            ([path, submodule]) =>
              `${path} (${submodule.kept.length} commit${submodule.kept.length === 1 ? "" : "s"}, ${size(submodule.size)})`,
          );
          const state = st.error
            ? `error: ${errorSaid(st)}`
            : st.outcome
              ? `${st.outcome}${st.size != null ? ` · ${size(st.size)}` : ""}${st.checked ? ` · checked ${commitDate(st.checked)}` : ""}`
              : "not downloaded yet";
          // Release groups: revoked releases (named so by their project) are left out unless switched off.
          const relGroups = m.groups.filter((g) => g.kind !== "tags");
          const skipping = relGroups.some((g) => g.skip_revoked !== false);
          const revoked = ((st.releases || {}).list || [])
            .filter((release) => release[2])
            .map((release) => release[0]);
          const relNote = !relGroups.length
            ? null
            : [
                skipping
                  ? revoked.length
                    ? `Revoked releases are excluded: ${revoked.join(", ")}`
                    : "Revoked releases are excluded"
                  : "Revoked releases are included",
                st.releases_cached
                  ? `release list from the cache of ${st.releases_cached.since ? commitDate(st.releases_cached.since) : "earlier"} (${st.releases_cached.why})`
                  : null,
              ]
                .filter(Boolean)
                .join(" · ");
          return AW.sourceCard({
            id: `mirror-${m.name}`,
            title: `${m.name}.git`,
            source: m.upstream.replace(/^https:\/\//, ""),
            pill: AW.updatePill(st.checked, !!(st.missing && st.missing.length), !!st.error),
            state: st.error
              ? "Check failed"
              : st.checked
                ? `Checked ${commitDate(st.checked)} · ${st.outcome || "up to date"}`
                : "Not checked yet",
            facts: [
              `Access: ${m.area === "public" ? "Guests" : "Administrators"}`,
              "Schedule: shared",
              `${st.size != null ? size(st.size) : "0 MB"} of ${m.budget_mb} MB`,
            ],
            actions: [
              actionButton(
                "Check now",
                act({ action: "mirror-check", name: m.name }),
                { className: "small", disabled: data.running },
              ),
              actionButton(
                "Update",
                act({ action: "mirror-update", name: m.name }),
                {
                  className: "small",
                  disabled: data.running,
                  title: "Updating a mirror downloads new data from the upstream repository",
                },
              ),
            ],
            body: [
              el("p", {
                className: "setting-desc",
                textContent: m.description || st.described || "",
                hidden: !(m.description || st.described),
              }),
              el("p", { className: "setting-desc", textContent: `keeps ${keeps}` }),
              subs.length
                ? el("p", { className: "setting-desc", textContent: `submodules: ${subs.join(", ")}` })
                : null,
              relNote
                ? el("p", {
                    className: `setting-desc${st.releases_cached ? " warn" : ""}`,
                    textContent: relNote,
                  })
                : null,
              st.error || st.over_budget
                ? el("p", { className: "setting-desc bad", textContent: state })
                : null,
              st.tags
                ? el("p", {
                    className: `setting-desc${(st.tags.moved || []).length ? " bad" : ""}`,
                    textContent:
                      `Holds all ${st.tags.count} tags of its upstream repository (${st.tags.signed} carry a signature that the box does not verify), without their files.` +
                      ((st.tags.moved || []).length
                        ? ` Moved upstream since first detected: ${st.tags.moved.join(", ")}.`
                        : ""),
                  })
                : null,
              st.tags_error
                ? el("p", { className: "setting-desc bad", textContent: `The tags: ${st.tags_error}` })
                : null,
              el("div", { className: "library-buttons mirror-description" },
                el("input", {
                  type: "text",
                  maxLength: 200,
                  value: m.description || "",
                  placeholder: st.described || "From the README's first heading",
                  ariaLabel: `Description of ${m.name}.git`,
                  id: `mirror-description-${m.name}`,
                }),
                actionButton(
                  "Change description",
                  async () => {
                    const text = document.getElementById(`mirror-description-${m.name}`).value.trim();
                    try {
                      renderGit(
                        await postJSON("/admin/git", {
                          action: "mirror-change",
                          mirror: Object.assign({}, m, { status: undefined, description: text }),
                        }),
                      );
                      say("Saved. It shows on cgit after the next update.", true, git.mirrorNote);
                    } catch (err) {
                      say(err.message, false, git.mirrorNote);
                    }
                  },
                  { className: "small" },
                ),
              ),
              el("div", { className: "aw-field mirror-submodules" },
                el("span", { className: "aw-label", textContent: "Submodules" }),
                AW.onOffChips("Mirror its submodules too", !!m.submodules, false, (on) =>
                  act({
                    action: "mirror-change",
                    mirror: Object.assign({}, m, { status: undefined, submodules: on }),
                  })(),
                ),
              ),
              el("p", { className: "library-buttons source-danger" },
                relGroups.length
                  ? actionButton(
                      skipping ? "Include revoked releases" : "Exclude revoked releases",
                      act(
                        {
                          action: "mirror-change",
                          mirror: Object.assign({}, m, {
                            status: undefined,
                            groups: m.groups.map((g) =>
                              g.kind === "tags" ? g : Object.assign({}, g, { skip_revoked: !skipping }),
                            ),
                          }),
                        },
                        skipping
                          ? "Include releases that their project has revoked? The mirror excludes them by default. Include them only to investigate them."
                          : null,
                      ),
                      { className: "small" },
                    )
                  : null,
                actionButton(
                  "Remove local mirror",
                  act(
                    { action: "mirror-remove", name: m.name },
                    `Remove the local mirror ${m.name}.git and its copy on the box? The upstream repository is not changed.`,
                  ),
                  { className: "small" },
                ),
              ),
            ],
          });
        })
      : [el("p", { className: "setting-desc", textContent: "None yet." })]),
    mirrorAddCard(),
  ]);
}

// The add form is a mini-card in the same grid: the Git card's shape, Add as its footer.
let mirrorAddOpen = false;
function mirrorAddCard() {
  const form = git.mirrorForm;
  return AW.sourceCard({
    id: "mirror-add",
    add: true,
    title: "Add a mirror",
    source: "a repository on the internet",
    state: "Upstream, access, branches and budget",
    facts: ["Access", "Schedule", "Budget"],
    body: [form, git.mirrorNote],
    actions: [AW.enterButton()],
    open: mirrorAddOpen,
    onToggle: (open) => { mirrorAddOpen = open; },
  });
}

git.mirrorForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const fields = git.mirrorForm.elements;
  const groups = [];
  if (fields.pattern.value.trim())
    groups.push({
      kind: "tags",
      pattern: fields.pattern.value.trim(),
      keep: Number(fields.releases.value) || 0,
    });
  else {
    if (Number(fields.releases.value))
      groups.push({ kind: "release", keep: Number(fields.releases.value) });
    if (Number(fields.prereleases.value))
      groups.push({ kind: "prerelease", keep: Number(fields.prereleases.value) });
  }
  const mirror = {
    upstream: fields.upstream.value.trim(),
    name: fields.name.value.trim(),
    description: fields.description.value.trim(),
    area: fields.area.value,
    branches: fields.branches.value.trim().split(/\s+/).filter(Boolean),
    groups,
    history: fields.history.value,
    budget_mb: Number(fields.budget.value) || 2048,
    submodules: fields.submodules.checked,
  };
  try {
    renderGit(await postJSON("/admin/git", { action: "mirror-add", mirror }));
    say(
      `Added ${mirror.name}.git. Select Update mirror to download it now, or the librarian downloads it on its schedule.`,
      true,
      git.mirrorNote,
    );
  } catch (err) {
    say(err.message, false, git.mirrorNote);
  }
});

async function loadGit() {
  try {
    renderGit(await getJSON("/admin/git"));
  } catch (_) {
    git.usage.textContent = "Could not read the repositories.";
  }
}

git.form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const fields = git.form.elements;
  const button = event.submitter;
  if (button) AW.setBusy(button, true);
  try {
    renderGit(
      await postJSON("/admin/git", {
        action: "create",
        area: fields.area.value,
        name: fields.name.value,
        description: fields.description.value,
      }),
    );
    say(
      `Created ${fields.name.value.replace(/\.git$/, "")}.git. Push to it with: git push http://${hubHost(false)}${fields.area.value === "public" ? "/git/" : "/git-private/"}${fields.name.value.replace(/\.git$/, "")}.git main`,
      true,
      git.createNote,
    );
    git.form.reset();
  } catch (err) {
    say(err.message, false, git.createNote);
  } finally {
    if (button) AW.setBusy(button, false);
  }
});
loadGit();

// --- builds on push: its page, and the menu's mark for a failed build ------------------------
// Builds has its own page now (admin-git.js). The menu keeps a mark for builds that failed since
// /admin last showed them; the Builds page clears it when it opens.
let ciBadgePoll = null;
async function loadCiBadge() {
  let data;
  try {
    data = await getJSON("/admin/ci");
  } catch (_) {
    return;
  }
  let seen = 0;
  try {
    seen = Number(localStorage.getItem("irate-ci-seen")) || 0;
  } catch (_) {
    /* no storage */
  }
  const runs = Array.isArray(data.runs) ? data.runs : [];
  const newBad = runs.filter(
    (run) => run.finished && run.finished > seen && run.state !== "passed",
  ).length;
  if (paneShown("git")) {
    try {
      localStorage.setItem("irate-ci-seen", String(Date.now() / 1000));
    } catch (_) {
      /* no storage */
    }
  }
  badge("git", !paneShown("git") && newBad ? String(newBad) : "");
  clearTimeout(ciBadgePoll);
  if (data.queued || runs.some((run) => run.state === "running"))
    ciBadgePoll = setTimeout(loadCiBadge, 5000);
}
loadCiBadge();

// --- firmware for the web flasher (firmware.py) ---------------------------------------------
// The board picker lists what the newest kept release offers; until a first check has run,
// there is nothing to pick yet, and Check now fetches the list.
const fw = {
  form: document.getElementById("fw-form"),
  status: noteEl("fw-status"),
  note: noteEl("fw-note"),
  boards: noteEl("fw-boards"),
  filter: noteEl("fw-filter"),
  kept: noteEl("fw-kept"),
  source: noteEl("fw-source"),
};
// The firmware's source, as a mirror: what the Mirror the source button adds.
const FW_SOURCE_MIRROR = {
  upstream: "https://github.com/meshtastic/firmware",
  name: "meshtastic-firmware",
  area: "public",
  branches: ["master"],
  groups: [
    { kind: "release", keep: 2 },
    { kind: "prerelease", keep: 2 },
  ],
  history: "shallow",
  budget_mb: 2048,
  submodules: true,
};
let fwPoll = null;
let fwChosen = new Set();

function renderFirmware(data) {
  const cfg = data.settings;
  const st = data.status || {};
  const fields = fw.form.elements;
  fwSec.fill({
    enabled: cfg.enabled,
    configs: cfg.configs !== false,
    keep_alpha: cfg.keep_alpha,
    keep_beta: cfg.keep_beta,
    all_boards: cfg.boards === "all",
    boards: cfg.boards === "all" ? [] : [...cfg.boards].sort(),
    proving: cfg.proving === true,
    proving_releases: cfg.proving_releases || "stable",
    proving_families: Array.isArray(cfg.proving_families) ? "chosen" : cfg.proving_families || "chosen",
    proving_families_list: Array.isArray(cfg.proving_families) ? cfg.proving_families.join(", ") : "",
    proving_when: cfg.proving_when || "idle",
    proving_window_start: cfg.proving_window_start || "22:00",
    proving_window_end: cfg.proving_window_end || "06:00",
    proving_tooling: cfg.proving_tooling || "flag",
    proving_keep: cfg.proving_keep || 3,
  });
  const running = data.running
    ? data.progress
      ? ` Working: ${data.progress.name} (${size(data.progress.done)}${data.progress.total ? ` of ${size(data.progress.total)}` : ""}).`
      : " Working…"
    : "";
  fw.status.replaceChildren(
    AW.updatePill(st.last_check, false, !!st.error),
    " ",
    st.last_check
      ? `Last checked ${st.last_check.replace("T", " ").replace("Z", " UTC")}: ${st.outcome || ""}.`
      : "Not checked yet.",
    st.error ? ` Error: ${errorSaid(st)}` : "",
    running,
    data.free_mb != null ? ` ${size(data.free_mb * 2 ** 20)} free.` : "",
  );
  // The firmware is one subscription, in the same card as the Git repositories: terse here, the settings in its fold.
  const record = document.getElementById("fw-record");
  if (record) {
    const move = (...ids) => ids.map((id) => document.getElementById(id)).filter(Boolean);
    // The head already says what it is, who may open it, the check's state and the space: the old notes stay
    // hidden rather than repeated in the drawer.
    ["fw-source", "fw-access-note", "fw-status", "fw-space-note"].forEach((id) => {
      const node = document.getElementById(id);
      if (node) node.hidden = true;
    });
    const body = [
      ...move("fw-policy"),
      ...move("fw-policy-note"),
      ...move("fw-settings-head", "fw-form", "fw-note"),
    ];
    const actions = move("fw-check", "fw-update");
    AW.redrawIfChanged(record, JSON.stringify([st, data.source, data.free_mb, data.settings, data.targets]), () => [AW.sourceCard({
      id: "firmware-source",
      title: "Meshtastic firmware",
      source: data.source ? `${data.source.name}.git` : "not mirrored",
      pill: AW.updatePill(st.last_check, false, !!st.error),
      state: st.last_check
        ? `Checked ${whenShort(st.last_check)} · ${st.outcome || "up to date"}`
        : "Not checked yet",
      facts: [
        "Access: Administrators",
        "Schedule: daily",
        `${Object.keys(st.versions || {}).length} releases`,
      ],
      actions,
      body,
    })]);
  }
  const q = fw.filter.value.trim().toLowerCase();
  const targets = (data.targets || []).filter(
    (t) => !q || t.board.includes(q) || t.platform.includes(q),
  );
  fw.source.replaceChildren(
    ...(data.source
      ? [
          `Source: mirrored as `,
          el("a", {
            href: `${data.source.area === "public" ? "/git/" : "/git-private/"}${data.source.name}.git/`,
            textContent: `${data.source.name}.git`,
          }),
          " (Git → Mirrors). The pinout map reads the board configs from this mirror, without internet access.",
        ]
      : [
          "Source: not mirrored on this box. ",
          actionButton(
            "Mirror source code",
            async () => {
              try {
                await postJSON("/admin/git", {
                  action: "mirror-add",
                  mirror: FW_SOURCE_MIRROR,
                });
                say(
                  "Added meshtastic-firmware.git (master, 2 releases, 2 pre-releases, shallow, with submodules). The library downloads it on its schedule, or select Update mirror on Git → Mirrors.",
                  true,
                  fw.note,
                );
                loadFirmware();
              } catch (err) {
                say(err.message, false, fw.note);
              }
            },
            { className: "small" },
          ),
        ]),
  );
  fw.boards.hidden = fields.all_boards.checked;
  AW.redrawIfChanged(fw.boards, JSON.stringify([data.targets, q, [...fwChosen].sort()]), () => [
    ...(data.targets && data.targets.length
      ? targets.map((t) =>
          el(
            "label",
            { className: "inline" },
            el("input", {
              type: "checkbox",
              dataset: { board: t.board },
              checked: fwChosen.has(t.board),
              onchange: (event) => {
                if (event.target.checked) fwChosen.add(t.board);
                else fwChosen.delete(t.board);
                fwSec.set("boards", [...fwChosen].sort());
              },
            }),
            ` ${t.board} `,
            el("span", { className: "setting-desc", textContent: t.platform }),
          ),
        )
      : [
          el("p", {
            className: "setting-desc",
            textContent:
              "No board list available. Enable firmware downloads, select Save, then select Check now.",
          }),
        ]),
  ]);
  const versions = Object.entries(st.versions || {});
  fw.kept.replaceChildren(
    ...(versions.length
      ? versions.map(([v, info]) =>
          el(
            "div",
            { className: "admin-item" },
            el(
              "span",
              {},
              el("strong", { textContent: `${v} (${info.channel})` }),
              el("span", {
                className: "setting-desc",
                textContent:
                  `${info.boards.length} board${info.boards.length === 1 ? "" : "s"}, ` +
                  `${info.files} files, ${size(info.bytes)}` +
                  (info.missing && info.missing.length
                    ? `. Boards not in this release: ${info.missing.join(", ")}`
                    : "") +
                  (info.unavailable && info.unavailable.length
                    ? `. Omitted because a file is missing from the release: ${info.unavailable.map((entry) => entry.board).join(", ")}`
                    : "") +
                  (st.cache && st.cache.version === v
                    ? `. Build cache (${st.cache.mode}): ${size(st.cache.bytes)}`
                    : "") +
                  ".",
              }),
            ),
          ),
        )
      : [
          el("p", {
            className: "setting-desc",
            textContent: "No stored firmware yet.",
          }),
        ]),
  );
  clearTimeout(fwPoll);
  if (data.running) fwPoll = setTimeout(loadFirmware, 2000);
}

let fwData = null;
async function loadFirmware() {
  try {
    fwData = await getJSON("/admin/firmware");
    renderFirmware(fwData);
  } catch (_) {
    fw.status.textContent = "Could not read the firmware settings.";
  }
}
fw.filter.addEventListener("input", () => fwData && renderFirmware(fwData));
// The boards ticked are kept in fwChosen (the list is drawn again as the filter changes), not in a field: the
// section's extra value, drawn back into the list on Discard.
const fwSec = AW.form(fw.form, {
  label: "Firmware",
  extra: {
    boards: {
      set: (v) => {
        fwChosen = new Set(v || []);
        fw.boards
          .querySelectorAll("input[type=checkbox]")
          .forEach((i) => {
            i.checked = fwChosen.has(i.dataset.board);
          });
      },
    },
  },
  save: async (c, v) => {
    fwData = await postJSON("/admin/firmware", {
      action: "settings",
      enabled: v.enabled,
      configs: v.configs,
      keep_alpha: Number(v.keep_alpha),
      keep_beta: Number(v.keep_beta),
      boards: v.all_boards ? "all" : v.boards,
      proving: v.proving === true,
      proving_releases: v.proving_releases,
      proving_families: String(v.proving_families_list || "").trim()
        ? String(v.proving_families_list)
            .split(",")
            .map((x) => x.trim())
            .filter(Boolean)
        : v.proving_families,
      proving_when: v.proving_when,
      proving_window_start: v.proving_window_start,
      proving_window_end: v.proving_window_end,
      proving_tooling: v.proving_tooling,
      proving_keep: Number(v.proving_keep),
    });
    setTimeout(() => renderFirmware(fwData));
    return "Saved. Select Update now to download the missing files. The schedule handles the rest.";
  },
});
for (const [id, action] of [
  ["fw-check", "check"],
  ["fw-update", "update"],
]) {
  document.getElementById(id).addEventListener("click", async (event) => {
    const button = event.currentTarget;
    AW.setBusy(button, true);
    try {
      fwData = await postJSON("/admin/firmware", { action });
      renderFirmware(fwData);
      say("", true, fw.note);
    } catch (err) {
      say(err.message, false, fw.note);
    } finally {
      AW.setBusy(button, false);
    }
  });
}
loadFirmware();

// --- the App store (appstore_admin.py, holder.py, holdsurvey.py): one card per holder -----------
// The page shows state; the Updates doctor says what is wrong (findings-in-doctors). A card opens to its
// status, its kept versions, its settings (AW.form, saved as edit-holder), the survey's table of kinds of
// file with a tick each (saved as holds: a tick is the kind's pattern, read again from its heading), and its own
// check, download and removals. Add is one choice: a preset, a pasted Obtainium recipe, or a repository. The policy pair is
// the generic surface-policy form (holders_every_hours / holders_auto), set on this page and shown as the
// "App store" row in the librarian's "Other updates".
const asEl = {
  status: noteEl("appstore-status"),
  holders: noteEl("appstore-holders"),
  add: noteEl("appstore-add"),
  enabled: document.getElementById("appstore-enabled"),
};
let asPoll = null;
let asData = null;
// Kept across redraws, which every answer and every poll makes: the cards left open, and ticks not yet held.
const asOpen = new Set();
const asDrafts = {};

const asPost = async (body, flash, button) => {
  if (button) AW.setBusy(button, true);
  try {
    asData = await postJSON("/admin/appstore", body);
    if (flash) asData.flash = flash;
    renderAppstore(asData);
    return asData;
  } finally {
    if (button) AW.setBusy(button, false);
  }
};

// The survey's table: one tick a kind. Draft ticks live on the holder until Hold these; one the hub's own
// pattern already decides cannot be undone here (with_kind says so, and the save refuses it).
function asSurveyTable(holder, at) {
  const survey = holder.survey;
  const note = el("p", { className: "setting-desc action-note", role: "status", hidden: true });
  // The table's own button beside its heading: reading the releases again redraws this table, nothing else.
  const heading = el("div", { className: "appstore-hold-head" },
    el("h3", { textContent: "What to hold" }),
    asRun("Read the releases again", "survey", holder.id, note));
  if (!survey) {
    at.append(
      heading,
      note,
      el("p", {
        className: "setting-desc",
        textContent: holder.status.survey_error
          ? `The last reading failed: ${holder.status.survey_error}`
          : "The releases have not been read yet. Select Read the releases again.",
      }),
    );
    return;
  }
  const draft = asDrafts[holder.id] || (asDrafts[holder.id] = {});
  const table = el("table", { className: "appstore-kinds" });
  table.append(
    el("tr", {},
      el("th", { textContent: "Keep" }),
      el("th", { textContent: "A kind of file" }),
      el("th", { textContent: "In releases" }),
      el("th", { textContent: "Size" })),
  );
  for (const kind of survey.kinds) {
    const saved = kind.state === "all";
    const box = el("input", { type: "checkbox", checked: kind.shape in draft ? !!draft[kind.shape] : saved });
    box.addEventListener("change", () => {
      if (box.checked === saved) delete draft[kind.shape];
      else draft[kind.shape] = box.checked;
      say(Object.keys(draft).length ? "The ticks are not saved yet: select Hold these." : "", true, note);
    });
    table.append(
      el("tr", { dataset: { shape: kind.shape } },
        el("td", {}, box),
        el("td", {},
          el("code", { textContent: kind.shape }),
          el("span", {
            className: "setting-desc",
            textContent: ` ${kind.class}${
              (kind.companions || []).length
                ? ` · +${kind.companions.length} companion${kind.companions.length === 1 ? "" : "s"}`
                : ""
            }`,
          })),
        el("td", { textContent: `${(kind.releases || []).length}` }),
        el("td", { textContent: size(kind.size_max) })),
    );
  }
  const keep =
    Object.values(holder.channels).reduce((sum, count) => sum + Number(count), 0) +
    (holder.extra_channels || []).reduce((sum, extra) => sum + Number(extra.keep || 0), 0);
  at.append(
    heading,
    note,
    el("p", {
      className: "setting-desc",
      textContent: survey.estimate.per_version
        ? `About ${size(survey.estimate.per_version)} a release, ${size(survey.estimate.total)} for ${keep}.`
        : "Nothing is taken by this selection.",
    }),
    table,
    el("p", { className: "library-buttons" },
      actionButton("Hold these", async () => {
        const sends = { ...draft };
        if (!Object.keys(sends).length) return;
        try {
          delete asDrafts[holder.id];
          await asPost({ action: "holds", id: holder.id, kinds: sends });
        } catch (err) {
          say(err.message, false, note);
        }
      }, { className: "small" })),
  );
  if ((survey.own || []).length) {
    at.append(el("p", { className: "setting-desc" },
      "A pattern of your own, not a tick: ",
      ...survey.own.map((own) =>
        el("code", { textContent: `${own.include} (${own.files} file${own.files === 1 ? "" : "s"} here) ` }))));
  }
}

function asSettingsForm(holder) {
  const form = el("form", { className: "appstore-settings" });
  // One setting a row, its name on the left, as Home tiles draw a tile's settings.
  const row = (name, label, control) => {
    control.id = `as-${holder.id}-${name}`;
    const words = el("label", { className: "aw-label", textContent: label });
    words.setAttribute("for", control.id);
    form.append(el("div", { className: "aw-field" }, words, control));
    return control;
  };
  const input = (name, label, value, type = "text", extra = {}) =>
    row(name, label, el("input", { name, type, value: String(value ?? ""), ...extra }));
  input("title", "Name", holder.title, "text", { maxlength: "80" });
  input("repo", "Repository", holder.repo);
  input("stable", "Stable to keep", holder.channels.stable, "number", { min: "0", max: "5" });
  input("prerelease", "Pre-releases to keep", holder.channels["pre-release"], "number", { min: "0", max: "5" });
  input("age", "Not before (days)", holder.min_age_days, "number", { min: "0", max: "365" });
  input("budget", "Space (MB, 0: the free limit)", holder.budget_mb, "number", { min: "0" });
  // Visibility, in the words Home tiles use; the line under the chips says what the chosen one means.
  const vis = row("visibility", "Visibility", el("select", { name: "visibility", "aria-label": "Visibility" }));
  for (const [value, text, says] of [
    ["public", "Guests", "Guests: every device on the box's network sees this project and can download its files."],
    ["members", "Users", "Users: signed-in accounts see this project and download its files. Guests do not see it."],
  ]) {
    vis.append(el("option", { value, textContent: text, dataset: { says } }));
  }
  const companions = row(
    "companions",
    "Also hold checksums and signatures",
    el("input", { name: "companions", type: "checkbox", checked: !!holder.companions }),
  );
  AW.onOff(companions, "Also hold checksums and signatures");
  const sec = AW.form(form, {
    label: `${holder.title || holder.id} settings`,
    save: async (c, v) => {
      await asPost({
        action: "edit-holder",
        id: holder.id,
        title: v.title,
        repo: v.repo,
        channels: { stable: Number(v.stable), "pre-release": Number(v.prerelease) },
        min_age_days: Number(v.age),
        budget_mb: Number(v.budget),
        visibility: v.visibility,
        companions: !!v.companions,
      });
      return "Saved.";
    },
  });
  sec.fill({
    title: holder.title,
    repo: holder.repo,
    stable: holder.channels.stable,
    prerelease: holder.channels["pre-release"],
    age: holder.min_age_days,
    budget: holder.budget_mb,
    visibility: holder.visibility,
    companions: !!holder.companions,
  });
  return form;
}

function asFirmware(fw) {
  return AW.sourceCard({
    id: "firmware-holder",
    title: "Meshtastic firmware",
    source: "Firmware page",
    pill: AW.pill("kept", "ok"),
    state: "Managed on Firmware",
    facts: ["Access: Administrators", "Schedule: shared", `${size(fw.bytes)}`],
    actions: [el("a", { href: fw.href, className: "button-link small", textContent: "Open Firmware" })],
    body: [
      el("p", { className: "setting-desc", textContent: "The App store only lists it; its check and its settings are on the Firmware page." }),
    ],
  });
}

function asCard(holder) {
  const st = holder.status || {};
  const note = el("p", { className: "setting-desc action-note", role: "status", hidden: true });
  const checked = st.last_check ? String(st.last_check).replace("T", " ").replace("Z", " UTC") : "";
  // A failed check's outcome is its error already ("error: …"): said once, with its own full stop.
  const sentence = (text) => `${String(text).trim().replace(/\.+$/, "")}.`;
  const failed = !!st.error;
  const newer = !!(st.latest && st.latest.length) && !/up to date|nothing chosen/i.test(st.outcome || "");
  const pol = (asData && asData.policy) || {};
  const body = [
    failed
      ? el("p", { className: "setting-desc bad" },
          `The check failed: ${sentence(st.error)} `,
          el("a", { href: "#updoctor", textContent: "Open the Updates doctor." }))
      : null,
    el("div", { className: "admin-list" },
      ...(holder.kept.length
        ? holder.kept.map((v) => el("p", { className: "setting-desc" },
            el("strong", { textContent: `${v.tag} (${v.channel})` }),
            ` ${v.files.length} file${v.files.length === 1 ? "" : "s"}, ${size(v.bytes)}.`))
        : [el("p", { className: "setting-desc", textContent: "Nothing kept yet." })])),
    asSettingsForm(holder),
  ];
  const survey = el("div", {});
  asSurveyTable(holder, survey);
  body.push(survey, note,
    el("p", { className: "library-buttons source-danger" },
      asRun("Delete the kept files", "remove-files", holder.id, note,
        `Delete the files kept for ${holder.title || holder.id}? The project and its settings stay, and the next download gets the files again.`),
      asRun("Remove this project", "remove-holder", holder.id, note,
        `Remove ${holder.title || holder.id} from the App store? Its settings and its kept files go too.`,
        { className: "danger" })));
  return AW.sourceCard({
    id: `holder-${holder.id}`,
    title: holder.title || holder.id,
    source: holder.repo,
    pill: AW.updatePill(st.last_check, newer, failed),
    state: !checked ? "Not checked yet" : failed ? `Checked ${whenShort(st.last_check)} · check failed` : `Checked ${whenShort(st.last_check)} · ${newer ? "update available" : "up to date"}`,
    facts: [
      `Access: ${holder.visibility === "members" ? "Users" : "Guests"}`,
      `Schedule: ${scheduleShort(pol.holders_every_hours)}`,
      `${size(holder.bytes)} of ${holder.budget_mb ? `${holder.budget_mb} MB` : "free"}`,
    ],
    actions: [
      asRun("Check now", "holder-check", holder.id, note),
      asRun("Download", "holder-update", holder.id, note),
    ],
    body,
    open: asOpen.has(holder.id),
    onToggle: (open) => {
      if (open) asOpen.add(holder.id);
      else asOpen.delete(holder.id);
    },
  });
}

function asRun(label, action, id, note, ask, extra = {}) {
  return actionButton(label, async (event) => {
    if (ask && !(await AW.confirmHere(ask, { anchor: event.currentTarget, label }))) return;
    try {
      await asPost({ action, id }, null, event.currentTarget);
    } catch (err) {
      say(err.message, false, note);
    }
  }, { className: `small${extra.className ? ` ${extra.className}` : ""}` });
}

// Add is one choice: a preset, a pasted recipe, or a repository. Each shows its own fields and one Add.
function asAddFlow(data) {
  asEl.add.replaceChildren();
  const note = el("p", { className: "setting-desc action-note", role: "status", hidden: true });
  const mode = { value: "" };
  const modes = [
    ["", "Select what to add"],
    ...(data.presets || []).map((p) => [`preset:${p.id}`, `Preset: ${p.title || p.id}`]),
    ["recipe", "Paste an Obtainium recipe"],
    ["repo", "A GitHub repository"],
  ];
  const modeGroup = el("div", { className: "chip-group", role: "radiogroup", "aria-label": "What to add" });
  const drawMode = () => modeGroup.replaceChildren(...modes.map(([value, text]) => {
    const chip = el("button", {
      type: "button",
      className: `chip${mode.value === value ? " selected" : ""}`,
      role: "radio",
      "aria-checked": String(mode.value === value),
      textContent: text,
    });
    chip.addEventListener("click", () => { mode.value = value; drawMode(); draw(); });
    return chip;
  }));
  const part = el("div", { className: "appstore-add-part" });
  const add = actionButton("Add", async () => {
    const presetId = mode.value.startsWith("preset:") ? mode.value.slice(7) : null;
    let body = null;
    if (presetId) body = { action: "add-holder", preset: presetId };
    else if (mode.value === "recipe") body = { action: "add-holder", recipe: part.querySelector("textarea[name=recipe]").value };
    else if (mode.value === "repo") {
      body = {
        action: "add-holder",
        id: part.querySelector("input[name=id]").value.trim(),
        repo: part.querySelector("input[name=repo]").value.trim(),
      };
    }
    if (!body) return;
    try {
      await asPost(body, "Added. Open its card and select Read the releases again.");
    } catch (err) {
      say(err.message, false, note);
    }
  });
  add.disabled = true;
  const draw = () => {
    part.replaceChildren(note);
    add.disabled = !mode.value;
    const presetId = mode.value.startsWith("preset:") ? mode.value.slice(7) : null;
    if (presetId) {
      const preset = (data.presets || []).find((p) => p.id === presetId);
      if (preset.summary) part.append(el("p", { className: "setting-desc", textContent: preset.summary }));
    } else if (mode.value === "recipe") {
      part.append(el("textarea", { name: "recipe", rows: "3", placeholder: "the recipe's JSON, or an obtainium:// link" }));
    } else if (mode.value === "repo") {
      const id = el("input", { name: "id", placeholder: "a name on the box", maxlength: "64" });
      const repo = el("input", { name: "repo", placeholder: "meshtastic/Meshtastic-Android" });
      part.append(el("label", {}, "Name", id), el("label", {}, "Repository", repo));
    }
  };
  drawMode();
  draw();
  asEl.add.replaceChildren(AW.sourceCard({
    id: "appstore-add",
    add: true,
    title: "Add a project",
    source: "a GitHub repository",
    state: "A preset, a recipe, or a repository",
    facts: ["Access: Guests", "Schedule: shared"],
    body: [modeGroup, part, el("p", { className: "library-buttons" }, add)],
    actions: [AW.enterButton()],
  }));
}

function asStatus(data) {
  asEl.status.textContent =
    `${data.holders.length} project${data.holders.length === 1 ? "" : "s"}, ${size(data.bytes_all)} kept.` +
    (data.firmware ? ` Plus ${size(data.firmware.bytes)} of firmware, on the Firmware page.` : "") +
    (data.free_mb != null ? ` ${size(data.free_mb * 2 ** 20)} free.` : "") +
    (data.running ? ` Working${data.progress ? `: ${data.progress.name}` : "…"} (in the background).` : "") +
    // A redraw replaces the add flow's note, so a finished add is said on the status line instead.
    (data.flash ? ` ${data.flash}` : "") +
    ((data.notes || []).length ? ` ${data.notes.map(said).join(" ")}` : "");
}

// While a run works, a poll only says so on the status line: the cards, a settings form being typed into and
// the add flow are drawn again once it is over.
function renderAppstore(data, statusOnly = false) {
  asEl.enabled.checked = data.enabled;
  asStatus(data);
  if (!statusOnly) {
    asEl.holders.replaceChildren(
      ...(data.firmware ? [asFirmware(data.firmware)] : []),
      ...data.holders.map(asCard),
    );
    asAddFlow(data);
    // The add form is a mini-card in the same grid as the projects.
    if (asEl.add.firstElementChild) {
      asEl.holders.append(asEl.add.firstElementChild);
      AW.chipSelects(asEl.holders);
    }
  }
  clearTimeout(asPoll);
  if (data.running) asPoll = setTimeout(() => loadAppstore(true), 2000);
}

async function loadAppstore(polling = false) {
  try {
    asData = await getJSON("/admin/appstore");
    renderAppstore(asData, polling && asData.running);
  } catch (_) {
    asEl.status.textContent = "Could not read the App store's settings.";
  }
}

asEl.enabled.addEventListener("change", async () => {
  try {
    await asPost({ action: "enable", enabled: asEl.enabled.checked });
  } catch (err) {
    asEl.enabled.checked = !asEl.enabled.checked;
    asEl.status.textContent = err.message;
  }
});
for (const [id, action] of [
  ["appstore-check", "holder-check"],
  ["appstore-update", "holder-update"],
]) {
  document.getElementById(id).addEventListener("click", async () => {
    try {
      await asPost({ action });
    } catch (err) {
      asEl.status.textContent = err.message;
    }
  });
}
loadAppstore();

// --- toolkits (toolkits.py, root's kits.py): a card per kit, Kiwix's library as the model --------
// Each action is a request for the root helper; the page shows "Working…" until its answer is in.
const kitsEl = {
  summary: noteEl("kits-summary"),
  note: noteEl("kits-note"),
  grid: noteEl("kits-grid"),
  problems: noteEl("kits-problems"),
  budget: document.getElementById("kits-budget"),
  add: document.getElementById("kits-add"),
  addTitle: noteEl("kits-form-title"),
  addCancel: document.getElementById("kits-add-cancel"),
  custom: document.getElementById("kits-custom"),
};
const kitsHome = document.getElementById("kits-custom"); // where the form waits while its card is closed
const kitsFormNodes = [...kitsHome.childNodes];
const kitsFormHome = () => {
  if (
    !kitsEl.add.isConnected ||
    (!kitsHome.contains(kitsEl.add) && !kitsEl.grid.contains(kitsEl.add))
  )
    kitsHome.append(...kitsFormNodes);
};
// Its card closed (✕, Esc, another card): the form goes back to wait.
new MutationObserver(kitsFormHome).observe(kitsEl.grid, {
  childList: true,
  subtree: true,
});
const REMOVE_AFTER = [
  [1, "an hour"],
  [4, "4 hours"],
  [24, "a day"],
  [168, "a week"],
  [720, "a month"],
  [null, "never"],
];
const dayOf = (unix) =>
  unix ? new Date(unix * 1000).toISOString().slice(0, 10) : "";
// A toolkit's dates, in the format the other admin pages use: the browser's own, date and time.
const kitWhen = (unix) =>
  unix ? new Date(unix * 1000).toLocaleString() : "";
const kitsWaiting = new Set();
const kitWaits = new Map(); // a request id -> the button that asked (and its data-wait key), for the redraw
let kitsData = null;
let kitsPoll = null;

function hoursPicker(value) {
  return el(
    "select",
    { className: "kit-hours" },
    ...REMOVE_AFTER.map(([v, label]) =>
      el("option", {
        value: v == null ? "never" : String(v),
        textContent: label,
        selected: v === value,
      }),
    ),
  );
}
const pickedHours = (sel) => (sel.value === "never" ? null : Number(sel.value));

// True once the hub or the root helper has it; false when cancelled or refused (said in the note).
async function kitAct(body, quiet, button) {
  const waitKey = waitKeyOf(button);
  if (button) AW.setBusy(button, true);
  try {
    const data = await postJSON("/admin/kits", body);
    if (data.id) {
      kitsWaiting.add(data.id);
      kitWaits.set(data.id, { button, waitKey });
    } else clearWait({ button, waitKey });
    if (!quiet)
      say(
        data.id
          ? "Queued. The root helper works on it now. A download takes a few minutes."
          : "Saved.",
        true,
        kitsEl.note,
      );
    renderKits(data);
    return true;
  } catch (err) {
    clearWait({ button, waitKey });
    say(err.message, false, kitsEl.note);
    return false;
  }
}

function renderKits(data) {
  data = AW.localise(data); // the Security doctor's flags (flag_details) are messages
  kitsData = data;
  const st = data.status || {};
  const cfg = data.settings;
  const kits = Object.values(data.kits || {});
  // Answers to what this page asked: shown, and the waiting ends.
  for (const result of data.results || []) {
    if (kitsWaiting.has(result.id)) {
      kitsWaiting.delete(result.id);
      clearWait(kitWaits.get(result.id));
      kitWaits.delete(result.id);
      say(resultSaid(result), result.ok, kitsEl.note);
    }
  }
  const cached = kits.filter((k) => ((st.kits || {})[k.id] || {}).cached);
  const newest = Math.max(
    0,
    ...cached.map((k) => st.kits[k.id].cached.fetched),
  );
  const feed = (data.feeds || {}).debsecan;
  kitsEl.summary.textContent =
    (st.at
      ? `${cached.length} of ${kits.length} toolkits cached, ${size(st.pool_bytes || 0)} of ${cfg.budget_mb} MB` +
        (newest ? `. Newest download: ${dayOf(newest)}` : "") +
        ". Cached toolkits install without internet access."
      : "Not checked yet.") +
    (feed && feed.fetched ? ` debsecan's data: ${dayOf(feed.fetched)}.` : "") +
    (kitsWaiting.size ? " Working…" : "");
  kitsBudget.fill({
    budget: cfg.budget_mb,
    previous: cfg.previous_days == null ? "" : cfg.previous_days,
  });
  kitsEl.problems.replaceChildren(
    ...(st.problems || []).map((problem) =>
      checkItem(
        "problem",
        "Cache integrity check failed",
        problem,
        "Refresh the toolkit cache while online. The box does not install from a cache that fails its integrity check.",
      ),
    ),
  );
  // A card per kit, and the "+ Custom toolkit" card the same shape; its details in a drawer inside
  // the card. An open card opens again after a redraw, and only one is open at a time.
  const open = kitsEl.grid.querySelector(".aw-card.open");
  if (!(open && open._dirty && open._dirty())) {
    const openId = open && open.dataset.awId;
    // Its cards hold a budget form and each drawer's fields: drawn again only when what they show changes,
    // so a poll that brings nothing new leaves a selection, a field or an open drawer alone.
    const gridKey = JSON.stringify([kits, st.kits, st.installed, cfg.kits, data.flag_details || {}]);
    const drew = AW.redrawIfChanged(kitsEl.grid, gridKey, () => {
      kitsHome.append(...kitsFormNodes);
      return AW.cards(
        [
          ...kits.map((k) => kitItem(k, st)),
          {
            id: "kit-custom",
            title: "+ Custom toolkit",
            summary: "Your own packages, managed by the librarian",
            badges: [],
          },
        ],
        {
          id: "kits-cards",
          body: (it, setDirty) =>
            it.id === "kit-custom" ? customBody() : kitBody(it.kit, st, cfg, setDirty),
          save: (it) => kitSave(it),
        },
      );
    });
    const again =
      drew && openId &&
      kitsEl.grid.querySelector(
        `.aw-card[data-aw-id="${openId}"] .aw-card-head`,
      );
    if (again) again.click();
  }
  for (const id of kitsWaiting) showWait(kitWaits.get(id));
  clearTimeout(kitsPoll);
  if (kitsWaiting.size) kitsPoll = setTimeout(loadKits, 3000);
}

// A kit's card: its name, what it is for and its state in words.
function kitItem(k, st) {
  const kitState = (st.kits || {})[k.id] || {},
    c = kitState.cached,
    inst = (st.installed || {})[k.id];
  // Badges are states, the same words on every card, so each is a filter too; dates, sizes and hours are said in
  // the drawer's first line (kitFacts).
  const badges = [
    c ? "Cached" : "Not cached",
    kitState.previous ? "+1 set for rollback" : null,
    inst ? "Installed" : null,
    inst && inst.remove_at ? "Removal due" : null,
    k.owner ? "Yours" : null,
    ((kitsData || {}).flag_details || {})[k.id] ? "Flagged" : null,
    (k.extra || []).length ? "Extra packages" : null,
  ].filter(Boolean);
  return {
    id: "kit-" + k.id,
    title: k.title,
    summary: k.tagline || k.summary || "",
    tagline: k.tagline || "",
    badges,
    kit: k,
  };
}
// What the badges leave out, in words: when the cache was made and its size, the set kept for rollback, and when
// an installed kit is removed.
function kitFacts(k, st) {
  const kitState = (st.kits || {})[k.id] || {},
    c = kitState.cached,
    inst = (st.installed || {})[k.id];
  const left =
    inst && inst.remove_at
      ? Math.max(0, Math.round((inst.remove_at - Date.now() / 1000) / 3600))
      : null;
  return [
    c ? `Cached ${kitWhen(c.from_usb || c.fetched)}, ${size(c.bytes)}.` : "Not cached.",
    kitState.previous
      ? `A set for rollback kept${kitState.previous.extra_bytes ? `, ${size(kitState.previous.extra_bytes)} more` : ""}.`
      : "",
    inst
      ? inst.remove_at
        ? `Installed: removed in ${left < 1 ? "under an hour" : `${left} h`}.`
        : "Installed, kept."
      : "",
    (k.extra || []).length ? `${k.extra.length} extra package${k.extra.length === 1 ? "" : "s"}.` : "",
  ]
    .filter(Boolean)
    .join(" ");
}
function kitCheckLine(check) {
  if (!check) return "Not checked for updates yet.";
  const at = kitWhen(check.at);
  if (check.state === "current") return `Checked ${at}: up to date.`;
  if (check.state === "newer") {
    const changes = (check.changes || []).map((c) => `${c.name} ${c.from} → ${c.to}`);
    return `Checked ${at}: ${changes.length} package${changes.length === 1 ? "" : "s"} newer (${changes.slice(0, 6).join(", ")}${changes.length > 6 ? ", …" : ""}); ${size(check.download_bytes || 0)} to download.`;
  }
  if (check.state === "not-cached") return `Checked ${at}: not cached yet; ${check.packages || 0} packages to download.`;
  if (check.state === "imported") return `Checked ${at}: imported from a USB drive; not checked against the package lists.`;
  return `Checked ${at}: could not check (${check.why || "?"}).`;
}
// Its drawer (steps 2, 3): settings held until Save (keep current, removed after by default, extra
// tools); jobs at once (install, remove, keep longer, refresh, roll back, edit, delete), said so.
const kitDrafts = new Map();
function kitBody(k, st, cfg, setDirty) {
  const kitState = (st.kits || {})[k.id] || {},
    c = kitState.cached,
    inst = (st.installed || {})[k.id],
    mine = cfg.kits[k.id];
  const draft = {
    keep_current: mine.keep_current,
    remove_after: mine.remove_after,
    extra: (k.extra || []).join(" "),
  };
  kitDrafts.set(k.id, draft);
  const jobs = el("div", { className: "kit-jobs" });
  const jobRow = (...kids) =>
    el("p", { className: "library-buttons" }, ...kids);
  jobs.append(
    jobRow(
      actionButton(
        "Check for updates",
        (event) => kitAct({ action: "check", kit: k.id }, false, event.currentTarget),
        { className: "small", dataset: { wait: `kit:check:${k.id}` } },
      ),
    ),
    el("p", { className: "setting-desc", textContent: kitCheckLine(kitState.check) }),
  );
  if (inst) {
    const keep = hoursPicker(mine.remove_after);
    jobs.append(
      jobRow(
        actionButton(
          "Remove toolkit",
          (event) => kitAct({ action: "remove", kit: k.id }, false, event.currentTarget),
          { className: "small", dataset: { wait: `kit:remove:${k.id}` } },
        ),
        el("span", {
          className: "setting-desc",
          textContent: "Keep installed for ",
        }),
        keep,
        actionButton(
          "Extend installation period",
          (event) => kitAct({ action: "keep", kit: k.id, hours: pickedHours(keep) }, false, event.currentTarget),
          { className: "small", dataset: { wait: `kit:keep:${k.id}` } },
        ),
      ),
    );
    if (inst.upgraded && inst.upgraded.length)
      jobs.append(
        el("p", {
          className: "setting-desc",
          textContent: `The installation also upgraded these packages. They remain upgraded after removal: ${inst.upgraded.join(", ")}.`,
        }),
      );
  } else {
    // Install… first shows the consent step: what the kit can do, and when it goes again.
    const consent = () => {
      const hours = hoursPicker(mine.remove_after);
      const flag = ((kitsData || {}).flag_details || {})[k.id];
      return el(
        "div",
        { className: "kit-consent" },
        el("p", { textContent: k.consent }),
        flag
          ? el("p", {
              className: "kit-flag",
              textContent: `The Security doctor flags the cache of this toolkit: ${flag} Refresh the cache first if the box has internet access.`,
            })
          : null,
        jobRow(
          el("span", {
            className: "setting-desc",
            textContent: "Remove after ",
          }),
          hours,
          actionButton(
            "Install toolkit",
            (event) =>
              kitAct(
                {
                  action: "install",
                  kit: k.id,
                  hours: pickedHours(hours),
                },
                false,
                event.currentTarget,
              ),
            { className: "small", dataset: { wait: `kit:install:${k.id}` } },
          ),
          actionButton(
            "Cancel",
            (event) => event.target.closest(".kit-consent").replaceWith(installRow()),
            { className: "small" },
          ),
        ),
      );
    };
    const installRow = () =>
      jobRow(
        actionButton(
          "Install toolkit…",
          (event) => event.target.closest("p").replaceWith(consent()),
          {
            className: "small",
            disabled: !c,
            title: c
              ? ""
              : "Not cached yet. Refresh the cache while the box has internet access.",
          },
        ),
        c
          ? null
          : el("span", {
              className: "setting-desc",
              textContent:
                "Refresh the cache while the box has internet access.",
            }),
      );
    jobs.append(installRow());
  }
  // The set before this one, kept for Roll back: what it holds beyond the current set. The Security doctor judges the
  // cache by its newest versions only, so these older copies are not flagged.
  if (kitState.previous) {
    const older = kitState.previous.older || [];
    jobs.append(
      el("p", {
        className: "setting-desc",
        textContent:
          `Kept for rollback: the set downloaded ${kitWhen(kitState.previous.fetched)}` +
          (older.length
            ? `, with older versions of ${older.length} package${older.length === 1 ? "" : "s"} (${older.slice(0, 6).join(", ")}${older.length > 6 ? ", …" : ""})`
            : ", the same versions as now") +
          (kitState.previous.extra_bytes
            ? `, ${size(kitState.previous.extra_bytes)} more in the cache`
            : "") +
          ". The Security doctor checks only the newest version of each package." +
          (cfg.previous_days && c && c.fetched
            ? ` The box removes it on ${kitWhen(c.fetched + cfg.previous_days * 86400)} (Older sets kept for Roll back).`
            : ""),
      }),
    );
  }
  jobs.append(
    jobRow(
      actionButton(
        "Download",
        (event) => kitAct({ action: "fetch", kit: k.id }, false, event.currentTarget),
        { className: "small", dataset: { wait: `kit:fetch:${k.id}` } },
      ),
      kitState.previous
        ? actionButton(
            `Roll back to ${kitWhen(kitState.previous.fetched)}`,
            (event) => {
              kitAct({ action: "rollback", kit: k.id }, false, event.currentTarget);
            },
            { className: "small", dataset: { wait: `kit:rollback:${k.id}` } },
          )
        : null,
      kitState.previous
        ? actionButton(
            `Remove older set${kitState.previous.extra_bytes ? ` (frees ${size(kitState.previous.extra_bytes)})` : ""}`,
            async (event) => {
              if (
                await AW.confirmHere(
                  `Remove the older set of ${k.title}, downloaded ${kitWhen(kitState.previous.fetched)}? This frees ${size(kitState.previous.extra_bytes || 0)}. Roll back is not possible until a refresh brings new versions.`, { anchor: event.currentTarget })
              )
                kitAct({ action: "drop-previous", kit: k.id }, false, event.currentTarget);
            },
            { className: "small" },
          )
        : null,
      k.owner
        ? actionButton("Edit", () => editKit(k, mine), { className: "small" })
        : null,
      k.owner
        ? actionButton(
            "Delete toolkit",
            async (event) => {
              if (await AW.confirmHere(`Delete ${k.title} and its cache?`, { anchor: event.currentTarget }))
                kitAct({ action: "undefine", kit: k.id }, false, event.currentTarget);
            },
            {
              className: "small",
              disabled: !!inst,
              title: inst ? "Remove the toolkit first" : "",
            },
          )
        : null,
    ),
  );
  // Save is on only while the drawer differs from what is saved: changing a setting back turns it off again.
  const saved = JSON.stringify(draft);
  const changed = () => setDirty(JSON.stringify(draft) !== saved);
  // Automatic cache refresh: On and Off.
  let keepChips;
  const drawKeep = () => {
    const next = AW.onOffChips("Automatic cache refresh", !!draft.keep_current, false, (on) => {
      draft.keep_current = on;
      drawKeep();
      changed();
    });
    if (keepChips) keepChips.replaceWith(next);
    keepChips = next;
  };
  drawKeep();
  const def = hoursPicker(mine.remove_after);
  def.addEventListener("change", () => {
    draft.remove_after = pickedHours(def);
    changed();
  });
  const extra = k.owner
    ? null
    : el("input", {
        className: "kit-extra",
        value: draft.extra,
        placeholder: "e.g. ltrace gdbserver",
      });
  if (extra)
    extra.addEventListener("input", () => {
      draft.extra = extra.value;
      changed();
    });
  const field = (label, ...kids) =>
    el(
      "div",
      { className: "aw-field" },
      el("span", { className: "aw-label", textContent: label }),
      ...kids,
    );
  changed();
  return [
    el("p", { className: "setting-desc kit-facts", textContent: kitFacts(k, st) }),
    el("p", {
      className: "setting-desc",
      textContent: "These actions run immediately:",
    }),
    jobs,
    field(
      "Automatic cache refresh",
      keepChips,
      el("span", {
        className: "setting-desc",
        textContent: "The library refreshes the cache on its schedule.",
      }),
    ),
    field("Default removal period", def),
    extra ? field("Additional packages", extra) : null,
    el(
      "ul",
      { className: "kit-notes" },
      ...(k.notes || []).map((n) => el("li", { textContent: n })),
    ),
    // Where its drivers come from (Driver resources): each link with its version and licence, and why it's here.
    (k.links || []).length
      ? el(
          "ul",
          { className: "kit-links" },
          ...k.links.map((link) =>
            el(
              "li",
              {},
              el("a", {
                href: link.url,
                target: "_blank",
                rel: "noopener noreferrer",
                textContent: link.title,
              }),
              [link.version, link.licence].filter(Boolean).length
                ? ` (${[link.version, link.licence].filter(Boolean).join(", ")})`
                : "",
              link.note ? `. ${link.note}` : "",
            ),
          ),
        )
      : null,
    c
      ? el("p", {
          className: "setting-desc",
          textContent:
            `${c.packages} packages: ` +
            Object.entries(c.versions || {})
              .map(([n, v]) => `${n} ${v}`)
              .join(", ") +
            (c.on_box && c.on_box.length
              ? `. Already on the box: ${c.on_box.join(", ")}.`
              : "."),
        })
      : null,
    c && c.left_out && c.left_out.length
      ? el("p", {
          className: "setting-desc",
          textContent: c.left_out_why
            ? `Omitted on this ${c.arch || ""} board: ${c.left_out_why}.`
            : `Omitted on this ${c.arch || ""} board because they need a 64-bit board: ${c.left_out.join(", ")}.`,
        })
      : null,
    (k.git || []).length
      ? el("p", {
          className: "setting-desc",
          textContent: `From git: ${k.git.map((g) => `${g.name} (${g.upstream.replace(/^https:\/\//, "")}, a mirror)`).join(", ")}.`,
        })
      : null,
  ];
}
// The settings the card's section saves: keep current, the removal period and any extra tools.
async function kitSave(it) {
  const k = it.kit,
    draft = kitDrafts.get(k.id),
    mine = kitsData.settings.kits[k.id];
  const ch = {};
  if (draft.keep_current !== mine.keep_current) ch.keep_current = draft.keep_current;
  if (draft.remove_after !== mine.remove_after) ch.remove_after = draft.remove_after;
  const extra = draft.extra
    .trim()
    .split(/[\s,]+/)
    .filter(Boolean);
  if (Object.keys(ch).length && !(await kitAct({ action: "settings", kits: { [k.id]: ch } })))
    return false;
  if (!k.owner && extra.join(" ") !== (k.extra || []).join(" ") && !(await kitAct({ action: "extra", kit: k.id, packages: extra })))
    return false;
  return true;
}
// The "+ Custom toolkit" card: the form, moved into its drawer while it is open.
function customBody() {
  const box = el("div", { className: "kit-custom" }, ...kitsFormNodes);
  return [box];
}

function editKit(k, mine) {
  const fields = kitsEl.add.elements;
  fields.id.value = k.id;
  fields.title.value = k.title;
  fields.summary.value = k.summary || "";
  fields.packages.value = k.packages.join(" ");
  fields.hours.value =
    mine.remove_after == null ? "never" : String(mine.remove_after);
  kitsEl.addTitle.textContent = `Change ${k.title}`;
  kitsEl.addCancel.hidden = false;
  kitsEl.add.querySelector("button[type=submit]").textContent = "Update toolkit";
  // In the custom card's drawer: open it if it isn't.
  const card = kitsEl.grid.querySelector('.aw-card[data-aw-id="kit-custom"]');
  if (card && !card.classList.contains("open"))
    card.querySelector(".aw-card-head").click();
  kitsEl.add.scrollIntoView?.({ block: "center" });
}
function resetKitForm() {
  kitsEl.add.reset();
  kitsEl.add.elements.id.value = "";
  kitsEl.addTitle.textContent = "Add a toolkit of your own";
  kitsEl.addCancel.hidden = true;
  kitsEl.add.querySelector("button[type=submit]").textContent = "Add toolkit";
}
kitsEl.add.addEventListener("submit", (event) => {
  event.preventDefault();
  const fields = kitsEl.add.elements;
  const kit = {
    title: fields.title.value.trim(),
    summary: fields.summary.value.trim(),
    packages: fields.packages.value
      .trim()
      .split(/[\s,]+/)
      .filter(Boolean),
    remove_after_hours:
      fields.hours.value === "never" ? null : Number(fields.hours.value),
  };
  if (fields.id.value) kit.id = fields.id.value;
  kitAct({ action: "define", kit });
  resetKitForm();
});
kitsEl.addCancel.addEventListener("click", resetKitForm);

// Kits by USB drive (usbstick.py, kits.py): the root helper's last stick scan, Import for each kit
// found for this box's architecture, and a cached kit to copy onto each drive.
let kitsUsbWaiting = null;
let kitsUsbWait = null; // the button that asked (and its data-wait key), for the redraw
let kitsUsbAsked = null; // what the waiting request asked: an import refused for the clock is offered again below
async function loadKitsUsb() {
  let data;
  try {
    data = await getJSON("/admin/usb");
  } catch (_) {
    return;
  }
  const note = noteEl("kits-usb-note");
  if (kitsUsbWaiting) {
    const done = (data.results || []).find((result) => result.id === kitsUsbWaiting);
    if (done) {
      clearWait(kitsUsbWait);
      kitsUsbWait = null;
      kitsUsbWaiting = null;
      say(resultSaid(done), done.ok, note);
      // The clock cannot date the release: the owner may import it anyway, knowing its freshness goes unchecked.
      // Root decides whether the hub may give that approval (the security policy) and says so if not.
      const asked = kitsUsbAsked;
      if (!done.ok && done.msg && done.msg.id === "kits.usb.time-untrusted" && asked && asked.action === "kit-import")
        note.append(
          " ",
          el("button", {
            type: "button",
            className: "action-btn small",
            dataset: { wait: "kits:usb:retry" },
            textContent: "Import without a freshness check",
            onclick: (event) =>
              kitsUsbAsk(
                { ...asked, freshness: "unknown-time" },
                "Import this toolkit without checking that its packages are current? Their signatures and hashes " +
                  "are still checked, but a USB drive could carry an older signed set with problems fixed since. " +
                  "Set the clock on the Clock page first if you can.",
                event.currentTarget,
              ),
          }),
        );
      loadKits();
    }
  }
  const progress = data.progress;
  const busy = !!kitsUsbWaiting || !!progress || data.pending > 0;
  document.getElementById("kits-usb-scan").disabled = busy;
  const st = (kitsData || {}).status || {};
  const cached = Object.entries(st.kits || {}).filter(([, v]) => v.cached);
  const here = (cached[0] && cached[0][1].cached.arch) || "";
  const devs = (data.scan && data.scan.devices) || [];
  // The drives' choices hold fields: drawn again only when what they show changes. The progress line, which
  // changes every poll, is its own text under them.
  AW.redrawIfChanged(noteEl("kits-usb"), JSON.stringify([data.scan, cached, here, busy]), () => [
    ...(data.scan && !devs.length
      ? [
          el("p", {
            className: "setting-desc",
            textContent:
              "No USB drive found. Connect a USB drive. Select Scan USB drives.",
          }),
        ]
      : []),
    ...devs.map((device) => {
      const pick = el(
        "select",
        { disabled: busy || !cached.length },
        ...cached.map(([kid]) =>
          el("option", {
            value: kid,
            textContent: ((kitsData.kits || {})[kid] || {}).title || kid,
          }),
        ),
      );
      return el(
        "div",
        { className: "setting library-source" },
        el(
          "span",
          {},
          el("span", {
            className: "setting-name",
            textContent: `${device.label || device.name} (${device.fstype}, ${size(Number(device.size))})`,
          }),
          device.error
            ? el("span", {
                className: "setting-desc bad",
                textContent: errorSaid(device),
              })
            : null,
          ...((device.kits || []).length
            ? device.kits.map((k) =>
                el(
                  "span",
                  { className: "usb-book" },
                  el("span", {
                    className: "setting-desc",
                    textContent:
                      `${k.title}: ${k.packages} packages, ${size(k.bytes)}, ${k.arch}` +
                      (here && k.arch !== here
                        ? ` (Architecture mismatch: this board is ${here})`
                        : ""),
                  }),
                  !here || k.arch === here
                    ? el("button", {
                        type: "button",
                        className: "action-btn small",
                        dataset: { wait: `kits:usb:import:${device.name}:${k.kit}`, helperWait: busy ? "1" : "0" },
                        textContent: "Import toolkit",
                        disabled: busy,
                        onclick: (event) =>
                          kitsUsbAsk(
                            {
                              action: "kit-import",
                              device: device.name,
                              kit: k.kit,
                            },
                            null,
                            event.currentTarget,
                          ),
                      })
                    : null,
                ),
              )
            : [
                el("span", {
                  className: "setting-desc",
                  textContent: "No toolkits on this drive.",
                }),
              ]),
          cached.length
            ? el(
                "span",
                { className: "library-buttons" },
                pick,
                el("button", {
                  type: "button",
                  className: "action-btn",
                  dataset: { wait: `kits:usb:export:${device.name}`, helperWait: busy ? "1" : "0" },
                  textContent: "Export toolkit to USB drive",
                  disabled: busy,
                  onclick: (event) =>
                    kitsUsbAsk(
                      { action: "kit-export", device: device.name, kit: pick.value },
                      null,
                      event.currentTarget,
                    ),
                }),
              )
            : null,
        ),
      );
    }),
  ]);
  const progressLine = document.getElementById("kits-usb-progress");
  progressLine.hidden = !progress;
  progressLine.textContent = progress
    ? `${said(progress.label)}${progress.total ? `: ${size(progress.done)} of ${size(progress.total)}` : "…"}`
    : "";
  showWait(kitsUsbWait);
  markHelperWait(document.getElementById("toolkits"), busy);
  if (busy) setTimeout(loadKitsUsb, 1500);
}
// confirmText: only where the box cannot go on without a decision (an import with the clock unknown).
async function kitsUsbAsk(body, confirmText, button) {
  if (confirmText && !(await AW.confirmHere(confirmText))) return;
  kitsUsbAsked = body;
  const waitKey = waitKeyOf(button);
  if (button) AW.setBusy(button, true);
  try {
    kitsUsbWaiting = (await postJSON("/admin/usb", body)).id;
    kitsUsbWait = { id: kitsUsbWaiting, button, waitKey };
    say("Working…", true, noteEl("kits-usb-note"));
    loadKitsUsb();
  } catch (err) {
    clearWait({ button, waitKey });
    say(err.message, false, noteEl("kits-usb-note"));
  }
}
document
  .getElementById("kits-usb-scan")
  .addEventListener("click", (event) => kitsUsbAsk({ action: "scan" }, null, event.currentTarget));

async function loadKits() {
  try {
    const data = await getJSON("/admin/kits");
    // Root writes what is cached and installed; on a first visit, ask it to.
    if (!(data.status || {}).at && !kitsWaiting.size) {
      kitAct({ action: "status" }, true);
      return;
    }
    renderKits(data);
  } catch (_) {
    kitsEl.summary.textContent = "Could not read the toolkits.";
  }
}
// The budget waits for Save; Discard puts back the saved one.
// The cache's budget and how long an older set is kept: a section of the toolkits' page.
const kitsBudget = AW.form(kitsEl.budget, {
  label: "Toolkits' cache budget",
  save: async (c, v) => {
    renderKits(
      await postJSON("/admin/kits", {
        action: "settings",
        budget_mb: Number(v.budget),
        previous_days: v.previous === "" ? null : Number(v.previous),
      }),
    );
  },
});
document
  .getElementById("kits-check-all")
  .addEventListener("click", async (event) => {
    kitAct({ action: "check-all" }, false, event.currentTarget);
    say("Checking every toolkit. The root helper asks apt what a download would bring; nothing is downloaded.", true, kitsEl.note);
  });
document
  .getElementById("kits-refresh-all")
  .addEventListener("click", async (event) => {
    const button = event.currentTarget;
    AW.setBusy(button, true);
    try {
      for (const k of Object.keys((kitsData || {}).kits || {}))
        await kitAct({ action: "fetch", kit: k }, true);
    } finally {
      AW.setBusy(button, false);
    }
    say(
      "Queued a refresh for each toolkit. The root helper refreshes them one after another. Each takes several minutes.",
      true,
      kitsEl.note,
    );
  });
// Clear old rollback cache: every toolkit's older set at once (each kit's own Remove older set, for all).
document.getElementById("kits-drop-all").addEventListener("click", async (event) => {
  if (
    await AW.confirmHere(
      "Remove the older set of every toolkit? This frees their cache space. Roll back is not possible until a refresh brings new versions.", { anchor: event.currentTarget })
  ) {
    kitAct({ action: "drop-all-previous" }, false, event.currentTarget);
  }
});
window.addEventListener("hashchange", () => {
  if (paneShown("toolkits")) {
    loadKits();
    loadKitsUsb();
  }
});
if (paneShown("toolkits")) {
  loadKits();
  loadKitsUsb();
}

// --- HTTPS (root/tls.py, /admin/tls) ----------------------------------------------------------------
const tlsEl = {
  state: document.getElementById("tls-state"),
  make: document.getElementById("tls-make"),
  again: document.getElementById("tls-again"),
  note: noteEl("tls-note"),
  box: document.getElementById("tls-box"),
  own: document.getElementById("tls-own-form"),
  plain: document.getElementById("tls-own-plain"),
  transport: document.getElementById("tls-transport"),
  adminHttp: document.getElementById("tls-admin-http"),
};
let tlsWaiting = null;
let tlsWait = null; // the button that asked (and its data-wait key), for the redraw
let tlsData = null;
let tlsOperation = null,
  tlsJob = null; // the section's save waiting for the root helper (AW.job)
// HTTPS's two choices, and the security policy: a section each, saved by the root helper (renderTls says when).
const tlsLocked = () =>
  !!tlsData && (tlsData.policy || {}).mode === "console";
const tlsSave = (body) => {
  const j = AW.job();
  tlsJob = j;
  tlsAct(body);
  return j;
};
const tlsSec = AW.section({
  id: "https-settings",
  label: "HTTPS",
  saved: null,
  why: (c, v) =>
    tlsLocked()
      ? "Security policy is locked. Changes require the console or SSH."
      : v.transport === "http" && v.admin_http === "block"
        ? "Closing the administration pages over HTTP needs HTTPS on."
        : null,
  warn: (c, v) =>
    v.transport === "https"
      ? "Captive-portal discovery over HTTP stops."
      : null,
  save: (c, v) => tlsSave({ action: "settings", ...v }),
  onChange: () => drawTlsChoices(),
});
const policySec = AW.section({
  id: "security-policy",
  label: "Security policy",
  saved: null,
  warn: (c) =>
    c.mode === "console"
      ? "After Save, only a root-capable SSH session or the console can change security policy. The hub cannot undo it."
      : null,
  why: () =>
    tlsLocked()
      ? "Security policy is locked. Changes require the console or SSH."
      : null,
  save: (c) => tlsSave({ action: "policy", mode: c.mode, confirmed: true }),
  onChange: () => drawTlsChoices(),
});
document.getElementById("tls-foot").append(tlsSec.foot, tlsSec.reason);
document.getElementById("policy-foot").append(policySec.foot, policySec.reason);
const TLS_TRANSPORT = [
  ["http", "HTTPS disabled"],
  ["both", "HTTP and HTTPS"],
  ["discovery", "HTTPS with HTTP discovery/redirect only"],
  ["https", "HTTP disabled entirely"],
];
const TLS_ADMIN_HTTP = [
  ["allow", "Fully open"],
  ["warning", "Open with warning"],
  ["block", "Closed"],
];
const ROOT_POLICY = [
  ["hub", "Allow changes from hub admin"],
  ["console", "Require console/SSH for changes"],
];
function tlsChoices(box, choices, selected, disabled, choose) {
  box.replaceChildren(
    ...choices.map(([value, label]) => {
      const button = el("button", {
        type: "button",
        className: "chip" + (selected === value ? " selected" : ""),
        textContent: label,
        disabled: disabled(value),
        role: "radio",
        dataset: { value },
        onclick: () => choose(value),
      });
      button.setAttribute("aria-checked", String(selected === value));
      if (button.disabled)
        button.title =
          "This choice requires HTTPS, a certificate, or console/SSH policy access.";
      return button;
    }),
  );
}
function drawTlsChoices() {
  if (!tlsData) return;
  const busy = !!tlsWaiting || tlsData.pending > 0,
    locked = (tlsData.policy || {}).mode === "console";
  const secure = location.protocol === "https:";
  const applied = {
    transport: tlsData.transport || (tlsData.on ? "both" : "http"),
    admin_http: tlsData.admin_http || (tlsData.admin_only ? "block" : "allow"),
  };
  // The applied settings, when they change: a choice not saved yet kept over them.
  const appliedMode = (tlsData.policy || {}).mode || "hub";
  if (
    !tlsSec.saving() &&
    (!tlsSec.loaded() ||
      tlsSec.savedValue("transport") !== applied.transport ||
      tlsSec.savedValue("admin_http") !== applied.admin_http)
  )
    return tlsSec.update(applied);
  if (
    !policySec.saving() &&
    (!policySec.loaded() || policySec.savedValue("mode") !== appliedMode)
  )
    return policySec.update({ mode: appliedMode });
  const draft = tlsSec.values(),
    mode = policySec.get("mode");
  // Plain HTTP for the administration pages is the owner's choice at install (--allow-admin-http); without it,
  // neither it nor turning HTTPS off is offered (root refuses both too).
  const plainChosen = !!tlsData.admin_http_allowed;
  tlsChoices(
    tlsEl.transport,
    TLS_TRANSPORT,
    draft.transport,
    (value) =>
      busy ||
      locked ||
      (value !== "http" && !tlsData.set_up) ||
      (!secure && ["discovery", "https"].includes(value)) ||
      (value === "http" &&
        applied.transport !== "http" &&
        !plainChosen &&
        !tlsData.http_only_install),
    (value) => tlsSec.set("transport", value),
  );
  tlsChoices(
    tlsEl.adminHttp,
    TLS_ADMIN_HTTP,
    draft.admin_http,
    (value) =>
      busy ||
      locked ||
      (value === "block" && (!secure || draft.transport === "http")) ||
      ["discovery", "https"].includes(draft.transport) ||
      (value !== "block" && value !== applied.admin_http && !plainChosen),
    (value) => tlsSec.set("admin_http", value),
  );
  tlsChoices(
    document.getElementById("policy-choices"),
    ROOT_POLICY,
    mode,
    () => busy || locked,
    (value) => policySec.set("mode", value),
  );
  // Beside the setting, while the administration pages answer over plain HTTP (as set, saved or not).
  const plainAdmin =
    draft.admin_http !== "block" &&
    !["discovery", "https"].includes(draft.transport);
  document.getElementById("tls-admin-http-warn").textContent = !plainAdmin
    ? plainChosen || draft.transport === "http"
      ? ""
      : "Opening the administration pages over plain HTTP is a choice made at install: run install.sh again with --allow-admin-http."
    : draft.transport === "http"
      ? "The administrator password travels over plain HTTP. Anyone who listens on an open hotspot can read it."
      : "The administration pages also answer over plain HTTP. A browser that opens them as http:// sends the administrator password unencrypted.";
  const changed = tlsSec.dirty();
  document.getElementById("policy-state").textContent = locked
    ? "Applied: console/SSH only. The hub cannot change security policy."
    : "Applied: hub administrators may change policy. This trusts the hub to convey administrator approval.";
  document.getElementById("tls-session-note").textContent = locked
    ? "Security policy is locked. Changes require the console or SSH."
    : !secure
      ? "Open this page over HTTPS to enable either HTTPS-only transport choice or close administrator access over HTTP."
      : "Disabling HTTP entirely also disables HTTP captive-portal discovery.";
  document.getElementById("tls-draft-note").textContent = changed
    ? "Changed, not saved."
    : "The applied settings are shown.";
}
async function loadTls() {
  try {
    renderTls(await getJSON("/admin/tls"));
  } catch (_) {
    tlsEl.state.textContent = "Could not read the HTTPS state.";
  }
}
function renderTls(data) {
  tlsData = data;
  if (tlsWaiting) {
    const done = (data.results || []).find((result) => result.id === tlsWaiting);
    if (done) {
      say(
        resultSaid(done),
        done.ok,
        tlsOperation === "policy" ? noteEl("policy-note") : tlsEl.note,
      );
      if (tlsJob) tlsJob.done(done.ok, resultSaid(done));
      tlsJob = null;
      if (done.ok) {
        document
          .getElementById(
            tlsOperation === "policy" ? "security-policy" : "security-https",
          )
          .dispatchEvent(new Event("settings-saved"));
      }
      clearWait(tlsWait);
      tlsWait = null;
      tlsWaiting = null;
    }
  }
  const busy = !!tlsWaiting || data.pending > 0;
  const c = data.cert || {};
  const day = (t) => new Date(t * 1000).toLocaleDateString();
  tlsEl.state.textContent = !data.set_up
    ? "No certificate yet. The box serves pages over plain HTTP only."
    : `${data.on ? `HTTPS enabled: https://<this box>/ (port ${data.ports.main}) and the HTTPS address of each app.` : "HTTPS disabled. The box keeps the certificate. Pages are plain HTTP only."}` +
      ` The certificate covers ${[...(c.names || []), ...(c.addresses || [])].join(", ")}. Certificate expires ${c.expires ? day(c.expires) : "?"}` +
      `${c.own ? " (your own certificate: renew it before then)" : " (the box renews it before then)"}.${data.ca ? ` Certificate-authority fingerprint: ${data.ca.fingerprint}.` : ""}` +
      (data.outside && data.outside.length
        ? ` The box is now at ${data.outside.join(", ")}. These addresses are outside the names that its CA can certify. Make a new certificate authority for that network.`
        : "");
  tlsEl.state.classList.toggle("bad", !!(data.outside && data.outside.length));
  tlsEl.make.hidden = !!data.set_up;
  tlsEl.again.hidden = !data.set_up;
  tlsEl.box.hidden = !(c.own && data.ca);
  tlsEl.make.hidden = !!(data.set_up && data.ca);
  tlsEl.plain.hidden = location.protocol === "https:";
  // /admin over HTTPS only: offered while HTTPS is on, and turned on only from a page that came
  // over HTTPS (this device trusts the box, so it can't lock its owner out).
  [
    tlsEl.make,
    tlsEl.again,
    tlsEl.box,
    ...tlsEl.own.querySelectorAll("input, textarea, button"),
  ].forEach((button) => {
    button.disabled = busy || (data.policy || {}).mode === "console";
  });
  drawTlsChoices();
  showWait(tlsWait);
  if (busy) setTimeout(loadTls, 1500);
}
async function tlsAct(body, button) {
  const waitKey = waitKeyOf(button);
  if (button) AW.setBusy(button, true);
  try {
    const reply = await postJSON("/admin/tls", body);
    tlsWaiting = reply.id;
    tlsWait = { id: reply.id, button, waitKey };
    tlsOperation = body.action;
    say(
      "Working…",
      true,
      body.action === "policy" ? noteEl("policy-note") : tlsEl.note,
    );
    loadTls();
  } catch (err) {
    clearWait({ button, waitKey });
    if (tlsJob) {
      tlsJob.done(false, err.message);
      tlsJob = null;
    } else say(err.message, false, tlsEl.note);
  }
}
tlsEl.make.addEventListener("click", (event) => tlsAct({ action: "make" }, event.currentTarget));
tlsEl.box.addEventListener("click", (event) => tlsAct({ action: "box" }, event.currentTarget));
tlsEl.own.addEventListener("submit", (event) => {
  event.preventDefault();
  const fields = tlsEl.own.elements;
  tlsAct({ action: "import", chain: fields.chain.value, key: fields.key.value }, event.submitter);
  fields.key.value = ""; // not left in the page
});
tlsEl.again.addEventListener("click", async (event) => {
  if (
    await AW.confirmHere(
      "Make a new certificate authority? Every phone and computer that installed the old one must install the new one, or it shows a warning about the box.", { anchor: event.currentTarget })
  ) {
    tlsAct({ action: "make", again: true }, event.currentTarget);
  }
});
window.addEventListener("hashchange", () => {
  if (paneShown("security")) loadTls();
});
if (paneShown("security")) loadTls();

// --- accounts (accounts.py, /admin/accounts) ---------------------------------------------------------
const acctEl = {
  settings: document.getElementById("accounts-settings"),
  note: noteEl("accounts-note"),
  counts: document.getElementById("accounts-counts"),
  make: document.getElementById("accounts-make"),
  code: document.getElementById("accounts-code"),
  list: document.getElementById("accounts-list"),
  login: document.getElementById("accounts-admin-login"),
  loginChoices: document.getElementById("accounts-admin-login-choices"),
};
let acctWaiting = null; // the root helper's request for the box's own login (an AW.job, with its id)
async function loadAccounts() {
  try {
    renderAccounts(await getJSON("/admin/accounts"));
  } catch (_) {
    acctEl.counts.textContent = "Could not read the accounts.";
  }
}
// The box's own login (for scripts): its reach, from the safest. A chip only selects; Save applies it,
// after the page has said what the change stops. The password only at the console.
const LOGIN_REACH = [
  [
    "off",
    "Script sign-in disabled",
    "Scripts cannot sign in with the box password. The administration pages open only for a signed-in administrator account.",
  ],
  [
    "local",
    "Local scripts only",
    "Scripts that run on the box (over SSH, or on its own timers) can use the box password. From any other device, the password does not work.",
  ],
  [
    "network",
    "Network scripts permitted",
    "Any device that has the password can use it. The password goes with every request. Over plain HTTP, anyone on the WiFi can read it, so use it over HTTPS.",
  ],
];
// The reach as a section: a chip only selects; Save applies it, after one question saying what the change stops.
let acctLast = null,
  acctAdmins = "";
const reachSec = AW.section({
  id: "script-sign-in",
  label: "Script sign-in",
  saved: null,
  // What the change stops is said beside the choices (reach-change).
  why: (c) =>
    reachChange(c.reach, acctAdmins).lockout
      ? "Create an administrator account first."
      : null,
  save: async (c) => {
    const j = AW.job();
    j.id = (
      await postJSON("/admin/accounts", {
        action: "admin-login",
        reach: c.reach,
      })
    ).id;
    acctWaiting = j;
    loadAccounts();
    return j;
  },
  onChange: () => acctLast && renderAccounts(acctLast),
});
// What saving a reach stops, said before it is saved; and whether it would leave no way into /admin from another device.
function reachChange(v, admins) {
  const accounts = admins
    ? ` The administrator accounts (${admins}) can still sign in from any device.`
    : "";
  const lockout = !admins;
  if (v === "off") {
    return {
      lockout,
      says:
        "Saving this disables the box password. Scripts that use it (for example curl -u admin) stop working, and the browser sign-in window for the administration pages stops accepting it." +
        (lockout
          ? " This box has no administrator account that has signed in over HTTPS, so nobody could open the administration pages. Create an administrator account and sign in with it over HTTPS first."
          : accounts),
    };
  }
  if (v === "local") {
    return {
      lockout,
      says:
        "Saving this limits the box password to the box itself. On every other device, including the one you are using now, scripts and the browser sign-in window stop accepting it." +
        (lockout
          ? " This box has no administrator account that has signed in over HTTPS, so no other device could open the administration pages. Create an administrator account and sign in with it over HTTPS first."
          : accounts),
    };
  }
  return {
    lockout: false,
    says: "Saving this lets the box password work from every device on the box's network. The password goes with every request. Over plain HTTP, anyone on the WiFi can read it, so use it over HTTPS.",
  };
}
function renderAccounts(data) {
  const al = data.admin_login || {
    on: true,
    reach: "network",
    password_set: true,
    https_admins: [],
    results: [],
  };
  acctLast = data;
  if (data.admin_login) drawPasswordStep(data.admin_login);
  if (acctWaiting) {
    const done = (al.results || []).find((result) => result.id === acctWaiting.id);
    if (done) {
      const j = acctWaiting;
      acctWaiting = null;
      j.done(done.ok, resultSaid(done));
    } else setTimeout(loadAccounts, 1000);
  }
  const admins = al.https_admins.join(", ");
  acctAdmins = admins;
  // The saved reach, when it changes: the section draws the page again (onChange) over it.
  if (
    !reachSec.saving() &&
    (!reachSec.loaded() || reachSec.savedValue("reach") !== al.reach)
  )
    return reachSec.update({ reach: al.reach });
  const draft = reachSec.get("reach");
  // A reach other than off needs a password, set at the console.
  const blocked = (v) =>
    reachSec.disabled() || (v !== "off" && !al.password_set);
  const change = reachSec.dirty() && reachChange(draft, admins);
  acctEl.loginChoices.replaceChildren(
    chipRow(
      "Script sign-in",
      LOGIN_REACH.map(([v, w]) => [v, w]),
      draft,
      (v) => reachSec.set("reach", v),
      blocked,
    ),
    ...(change
      ? [
          el("p", {
            className: "setting-desc reach-change",
            textContent: `Selected, not saved. ${change.says}`,
          }),
        ]
      : []),
    reachSec.foot,
    reachSec.reason,
  );
  const said = (LOGIN_REACH.find(([v]) => v === al.reach) || LOGIN_REACH[0])[2];
  acctEl.login.textContent =
    `Now: ${said}${!al.password_set ? " It has no password yet: set one at the box's console first (above)." : ""}` +
    (al.reach !== "off" && !admins
      ? " To disable it or limit it to the box itself, first create an administrator account and sign in with it over HTTPS."
      : "");
  acctSettings.fill({ signup: data.settings.signup, http: data.settings.http });
  const c = data.counts;
  acctEl.counts.textContent = `${c.user} user${c.user === 1 ? "" : "s"} (${c.admins} administrator${c.admins === 1 ? "" : "s"}), ${c.asked} waiting for approval, ${c.disabled} disabled.`;
  const when = (t) => (t ? ago(Date.now() / 1000 - t) : "never");
  acctEl.list.replaceChildren(
    ...(data.accounts.length
      ? data.accounts.map((account) => {
          const act = (action, label) =>
            actionButton(label, (event) => acctAct({ action, name: account.name }, event.currentTarget));
          const state =
            account.state === "asked"
              ? "Awaiting approval"
              : account.state === "disabled"
                ? "Disabled"
                : account.role === "admin"
                  ? "Administrator"
                  : "User";
          return el(
            "div",
            { className: "admin-item" },
            el("span", {
              className: `state state-${account.state === "user" ? "running" : "stopped"}`,
              textContent: state,
            }),
            el("span", {
              className: "setting-name",
              textContent: ` ${account.name}`,
            }),
            el("span", {
              className: "setting-desc",
              textContent: ` ${account.by}, ${when(account.created)}. Last activity ${when(account.seen)}.${account.password_set ? "" : " Password not set."} ${account.shown_online ? "Name shown online" : "Name not shown"} (their own choice).`,
            }),
            el(
              "span",
              { className: "library-buttons" },
              account.state === "asked" ? act("accept", "Approve account") : null,
              account.state === "user"
                ? act("disable", "Disable account")
                : account.state === "disabled"
                  ? act("enable", "Enable account")
                  : null,
              account.state === "user"
                ? act(
                    account.role === "admin" ? "user" : "admin",
                    account.role === "admin"
                      ? "Set user role"
                      : "Set administrator role",
                  )
                : null,
              account.state !== "asked" ? act("reset", "Reset password") : null,
              acctCodes[account.name.toLowerCase()]
                ? codeBox(account.name, acctCodes[account.name.toLowerCase()])
                : null,
              act(
                "delete",
                account.state === "asked" ? "Refuse request" : "Delete account",
              ),
            ),
          );
        })
      : [el("p", { className: "setting-desc", textContent: "None yet." })]),
  );
}
// Notebooks per account (notebooks.py): private or communal, and how many can run at once.
async function loadNotebooksAdmin() {
  const box = document.getElementById("notebooks-box");
  let st, nb;
  try {
    [st, nb] = await Promise.all([
      getJSON("/admin/settings"),
      getJSON("/admin/notebooks"),
    ]);
  } catch (_) {
    return;
  }
  box.replaceChildren(
    AW.settings(
      [
        {
          key: "notebooks",
          label: "Notebooks",
          kind: "choice",
          value: st.notebooks || "",
          options: [
            ["communal", "Shared notebook only"],
            ["", "Private notebooks when registration is enabled"],
            ["private", "Private notebooks for all accounts"],
          ],
          note: "Shared notebook only: no account has its own notebook. Private notebooks when registration is enabled (the default): each account has its own notebook where people can create accounts. Private notebooks for all accounts: every account has its own notebook.",
        },
        {
          key: "notebooks_max",
          label: "Maximum active notebooks",
          kind: "choice",
          value: st.notebooks_max,
          options: [
            [1, "1"],
            [2, "2"],
            [3, "3"],
            [4, "4"],
            [5, "5"],
            [6, "6"],
            [8, "8"],
            [10, "10"],
          ],
          note: "An extra notebook waits until a running notebook stops. Five is an estimate for a board with 512 MB of memory.",
        },
        {
          key: "notebooks_keep_free_mb",
          label: "Minimum free memory (MB)",
          kind: "choice",
          value: st.notebooks_keep_free_mb,
          options: [
            [48, "48 MB"],
            [64, "64 MB"],
            [96, "96 MB"],
            [128, "128 MB"],
            [192, "192 MB"],
          ],
          note: "No notebook starts while the box has less free memory than this. Running notebooks continue.",
        },
      ],
      {
        id: "notebooks",
        save: async (changed) => {
          await postJSON("/admin/settings", changed);
          loadNotebooksAdmin();
        },
      },
    ),
  );
  const words = !nb.supported
    ? "The web server of this box (Caddy) cannot serve separate notebooks. Only the shared notebook is available."
    : nb.mode !== "private"
      ? "Current mode: shared notebook only."
      : `Current mode: private notebooks. ${nb.notebooks.length} created. ${nb.running.length ? `Running: ${nb.running.join(", ")}.` : "None running."}`;
  document.getElementById("notebooks-state").textContent =
    words + (nb.free_mb != null ? ` ${nb.free_mb} MB of memory free now.` : "");
}
loadNotebooksAdmin();

// A one-time code shows beside the account it is for, in a box to copy, until the
// page is reloaded: the hub keeps only its hash.
const acctCodes = {};
function showCode(name, code) {
  acctCodes[name.toLowerCase()] = code;
  acctEl.code.hidden = false;
  acctEl.code.replaceChildren(
    el("span", {
      textContent: `The one-time code of ${name} is beside the name below. Give it to this person now. The box does not show it again.`,
    }),
  );
}
function codeBox(name, code) {
  const box = el("input", {
    type: "text",
    readOnly: true,
    value: code,
    className: "code-box",
    size: code.length + 1,
  });
  box.setAttribute("aria-label", `${name}'s one-time code`);
  const note = el("span", { className: "setting-desc" });
  const copy = async () => {
    box.select();
    try {
      await navigator.clipboard.writeText(code);
      note.textContent = " Copied.";
      return;
    } catch (_) {
      /* plain HTTP: no clipboard API */
    }
    try {
      note.textContent = document.execCommand("copy")
        ? " Copied."
        : " Select and copy.";
    } catch (_) {
      note.textContent = " Select and copy.";
    }
  };
  return el(
    "span",
    { className: "code-copy" },
    box,
    actionButton("Copy", copy, { className: "small" }),
    note,
  );
}
// True when the hub did it; false when cancelled or refused (said in the note).
async function acctAct(body, button) {
  if (
    body.action === "delete" &&
    !await AW.confirmHere(
      `Delete the account ${body.name}? This person can no longer sign in. You cannot undo this.`)
  )
    return false;
  if (button) AW.setBusy(button, true);
  try {
    const reply = await postJSON("/admin/accounts", body);
    if (reply.code) showCode(body.name, reply.code);
    say("Done.", true, acctEl.note);
    renderAccounts(reply);
    return true;
  } catch (err) {
    say(err.message, false, acctEl.note);
    return false;
  } finally {
    if (button) AW.setBusy(button, false);
  }
}
const acctSettings = AW.form(acctEl.settings, {
  label: "Account settings",
  save: async (c, v) => {
    const reply = await postJSON("/admin/accounts", {
      action: "settings",
      signup: v.signup,
      http: v.http,
    });
    setTimeout(() => renderAccounts(reply));
    return "Saved.";
  },
});
acctEl.make.addEventListener("submit", (event) => {
  event.preventDefault();
  const fields = acctEl.make.elements;
  acctAct(
    {
      action: "make",
      name: fields.name.value.trim(),
      role: (event.submitter && event.submitter.value) || "user",
    },
    event.submitter,
  );
  fields.name.value = "";
});
// Who may post on the shoutbox and the forum, and the users' marks (the hub's settings): a form on
// each app's own page.
// Who may post, and the users' marks: a section per form (AW.form), held until Save.
const postingForms = [...document.querySelectorAll(".posting-form")].map(
  (form) =>
    AW.form(form, {
      label: "Posting rules",
      save: async (c) => {
        const out = {};
        for (const [k, v] of Object.entries(c)) out[k] = v;
        fillPosting(await postJSON("/admin/settings", out));
        return "Saved.";
      },
    }),
);
const fillPosting = (st) =>
  postingForms.forEach((sec) => {
    const form = sec.foot.closest("form");
    sec.fill(
      Object.fromEntries(
        [...form.elements]
          .filter((field) => field.name && field.name in st)
          .map((field) => [field.name, st[field.name]]),
      ),
    );
  });
async function loadPosting() {
  try {
    fillPosting(await getJSON("/admin/settings"));
  } catch (_) {
    /* the page says if the hub can't be read */
  }
}
const postingShown = () =>
  paneShown("shoutbox-settings") || paneShown("board-settings");
window.addEventListener("hashchange", () => {
  if (postingShown()) loadPosting();
});
if (postingShown()) loadPosting();
window.addEventListener("hashchange", () => {
  if (paneShown("accounts")) loadAccounts();
});
loadAccounts(); // once on any page: the setup's password step says what the box's own login has

// --- the mesh (meshbridge.py, /admin/mesh) ----------------------------------------------------------
const meshEl = {
  state: document.getElementById("mesh-admin-state"),
  channels: document.getElementById("mesh-channels"),
  form: document.getElementById("mesh-channel-form"),
  longfast: document.getElementById("mesh-longfast"),
  note: noteEl("mesh-note"),
};
let meshPoll = null;
async function loadMesh() {
  try {
    renderMesh(await getJSON("/admin/mesh"));
  } catch (_) {
    meshEl.state.textContent = "Could not read the mesh.";
  }
}
function renderMesh(data) {
  meshEl.state.textContent =
    data.state === "listening"
      ? `Connected to MQTT broker: ${data.nodes.length} node${data.nodes.length === 1 ? "" : "s"} heard in the last 7 days.`
      : `Reconnecting to broker${data.error ? ` (${errorSaid(data)})` : ""}. Check that the MQTT broker is installed (Add-ons, MQTT broker) and running. The box tries again automatically.`;
  meshEl.channels.replaceChildren(
    ...(data.channels.length
      ? data.channels.map((c) =>
          el(
            "div",
            { className: "admin-item" },
            el("span", { className: "setting-name", textContent: c.name }),
            el("span", {
              className: "setting-desc",
              textContent: c.public_key
                ? " Default public key. Anyone can read this channel."
                : c.no_key
                  ? " Unencrypted channel."
                  : " Custom key (not shown).",
            }),
            el(
              "span",
              { className: "library-buttons" },
              actionButton("Remove channel", () =>
                meshAct({ action: "remove-channel", name: c.name }),
              ),
            ),
          ),
        )
      : [
          el("p", {
            className: "setting-desc",
            textContent:
              "No channels configured. The box cannot decode channel-encrypted messages without a configured key. Add a channel and its key as your Meshtastic app shows them.",
          }),
        ]),
  );
  clearTimeout(meshPoll);
  if (paneShown("mesh")) meshPoll = setTimeout(loadMesh, 15000);
}
async function meshAct(body) {
  try {
    await postJSON("/admin/mesh", body);
    say(
      body.action === "add-channel"
        ? `Added ${body.name}.`
        : `Removed ${body.name}.`,
      true,
      meshEl.note,
    );
    loadMesh();
  } catch (err) {
    say(err.message, false, meshEl.note);
  }
}
meshEl.form.addEventListener("submit", (event) => {
  event.preventDefault();
  const fields = meshEl.form.elements;
  meshAct({
    action: "add-channel",
    name: fields.name.value.trim(),
    key: fields.key.value.trim(),
  });
  fields.key.value = "";
});
meshEl.longfast.addEventListener("click", () =>
  meshAct({ action: "add-channel", name: "LongFast", key: "AQ==" }),
);
window.addEventListener("hashchange", () => {
  if (paneShown("mesh")) loadMesh();
});
if (paneShown("mesh")) loadMesh();

// ---- Appearance: the page widths, for everyone, read by every page from
// /layout.css. A choice shows on this page at once; Save keeps it.
const WIDTHS = [45, 60, 80, 90, 100];
// A width as pixels, at the browsers' default text size (16 px a rem); stored in rem.
const widthOption = (w) => [w, `${w * 16} px`];
let appearanceSettings = null;
// WCAG's relative luminance and contrast ratio, for the palettes' checks.
function luminance(hex) {
  const ch = (i) => {
    const v = parseInt(hex.slice(i, i + 2), 16) / 255;
    return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * ch(1) + 0.7152 * ch(3) + 0.0722 * ch(5);
}
function contrast(first, second) {
  const [x, y] = [luminance(first), luminance(second)].sort((larger, smaller) => smaller - larger);
  return (x + 0.05) / (y + 0.05);
}
// ---- The light and dark palettes (Appearance → Colours): each mode its own, the standard theme's colours under
// whatever is left out. Every pair a page draws as text is checked against WCAG's 4.5:1; a palette that falls short
// is saved only once the administrator says so, the pair, its ratio and the target said beside it.
const PALETTE_ROLES = [
  ["bg", "Page"],
  ["surface", "Tiles and panels"],
  ["border", "Edges"],
  ["text", "Text colour"],
  ["muted", "Secondary text"],
  ["accent", "Accent (links, buttons)"],
];
const PALETTE_STANDARD = {
  light: {
    bg: "#f4f5f9",
    surface: "#ffffff",
    border: "#d9dbe6",
    text: "#1b1d27",
    muted: "#5f6380",
    accent: "#5b4bd6",
  },
  dark: {
    bg: "#0f1117",
    surface: "#1a1d27",
    border: "#2a2d3a",
    text: "#e2e4ef",
    muted: "#8a8fa8",
    accent: "#9d8ff9",
  },
};
// Paired presets: a light accent a shade deeper than its dark one, so each reads on its own ground.
const PALETTE_PRESETS = [
  ["standard", "Standard palette", {}],
  // The standard's earlier colours: quieter secondary text, a deeper dark accent (under 4.5:1 for secondary text).
  [
    "low",
    "Standard, low contrast",
    {
      light: { muted: "#6b6f8a" },
      dark: { muted: "#6b6f8a", accent: "#7c6af7" },
    },
  ],
  [
    "teal",
    "Teal",
    {
      light: { muted: "#5f6380", accent: "#0f766e" },
      dark: { muted: "#8a8fa8", accent: "#2dd4bf" },
    },
  ],
  [
    "rose",
    "Rose",
    {
      light: { muted: "#5f6380", accent: "#be123c" },
      dark: { muted: "#8a8fa8", accent: "#fb7185" },
    },
  ],
  [
    "green",
    "Green",
    {
      light: { muted: "#5f6380", accent: "#15803d" },
      dark: { muted: "#8a8fa8", accent: "#4ade80" },
    },
  ],
];
const PALETTE_PAIRS = [
  ["text", "bg", "Text on the page"],
  ["text", "surface", "Text on a tile"],
  ["muted", "bg", "Secondary text on the page"],
  ["muted", "surface", "Secondary text on a tile"],
  ["accent", "bg", "Link on the page"],
  ["accent", "surface", "Link on a tile"],
  ["ink", "accent", "Button text on the accent colour"],
];
const accentInk = (hex) =>
  contrast("#ffffff", hex) >= contrast("#0f1117", hex) ? "#ffffff" : "#0f1117";
// What a mode shows: the standard theme's, then the mode's own. The words on the accent are the theme's own (white in
// light, near-black in dark: palette.css's --accent-ink) until the accent is changed; then white or near-black,
// whichever stands out more, as /layout.css writes them.
const PALETTE_INK = { light: "#ffffff", dark: "#0f1117" };
function paletteShown(mode, pal) {
  const own = (pal || {})[mode] || {};
  const c = { ...PALETTE_STANDARD[mode], ...own };
  return { ...c, ink: own.accent ? accentInk(c.accent) : PALETTE_INK[mode] };
}
function paletteShort(mode, pal) {
  const c = paletteShown(mode, pal);
  return PALETTE_PAIRS.map(([pair, b, words]) => ({
    mode,
    words,
    ratio: contrast(c[pair], c[b]),
  })).filter((x) => x.ratio < 4.5);
}
function paletteEditor(st, onSaved) {
  // The one accent of before, where a mode has none of its own, taken in as that mode's: the page looks the same,
  // and a Save keeps it in the palette and clears the old setting.
  const saved = JSON.parse(JSON.stringify(st.palette || {}));
  if (st.accent)
    for (const m of ["light", "dark"])
      if (!(saved[m] || {}).accent)
        saved[m] = { ...saved[m], accent: st.accent };
  let mode = "light"; // the mode shown: a view, not a setting
  const box = el("div", { className: "aw-settings palette-editor" });
  // A section of one value, the whole palette; colours that fail the contrast check are asked about once, at Save.
  const pal = AW.section({
    id: "appearance-palette",
    label: "Colours",
    saved: { palette: saved },
    warn: (c) => {
      const short = [
        ...paletteShort("light", c.palette),
        ...paletteShort("dark", c.palette),
      ];
      return short.length
        ? `${short.length} colour pair${short.length === 1 ? " fails" : "s fail"} the 4.5:1 ratio. Some people will find that text hard to read.`
        : null;
    },
    save: async (c) => {
      await postJSON("/admin/settings", { palette: c.palette, accent: "" });
      reloadLayoutCss();
      setTimeout(onSaved);
    },
    onChange: () => draw(),
  });
  const put = (next) => pal.set("palette", next);
  const draw = () => {
    const draft = pal.get("palette");
    const c = paletteShown(mode, draft);
    const modeChips = el(
      "div",
      {
        className: "chip-group",
        role: "group",
        "aria-label": "The palette shown and changed",
      },
      ...["light", "dark"].map((m) => {
        const b = el("button", {
          type: "button",
          className: "chip" + (m === mode ? " selected" : ""),
          textContent: m === "light" ? "Light" : "Dark",
          onclick: () => {
            mode = m;
            draw();
          },
        });
        b.setAttribute("aria-pressed", String(m === mode));
        return b;
      }),
    );
    const presets = el(
      "div",
      { className: "chip-group", role: "group", "aria-label": "Presets" },
      ...PALETTE_PRESETS.map(([id, label, preset]) => {
        const on = JSON.stringify(preset) === JSON.stringify(draft);
        const b = el("button", {
          type: "button",
          className: "chip" + (on ? " selected" : ""),
          textContent: label,
          onclick: () => put(preset),
        });
        b.dataset.preset = id;
        b.setAttribute("aria-pressed", String(on));
        return b;
      }),
    );
    // Colours that match no preset: said as the owner's own, so the row always shows where it stands.
    if (
      !PALETTE_PRESETS.some(
        ([, , pal]) => JSON.stringify(pal) === JSON.stringify(draft),
      )
    ) {
      const own = el("button", {
        type: "button",
        className: "chip selected",
        textContent: "Custom palette",
        title: "Custom colours. Change them below.",
      });
      own.setAttribute("aria-pressed", "true");
      presets.append(own);
    }
    const roles = PALETTE_ROLES.map(([role, label]) => {
      const own = (draft[mode] || {})[role];
      const pick = el("input", { type: "color", value: c[role] });
      pick.setAttribute("aria-label", `${label}, ${mode}`);
      pick.dataset.role = role;
      pick.addEventListener("change", () =>
        put({
          ...draft,
          [mode]: { ...draft[mode], [role]: pick.value.toLowerCase() },
        }),
      );
      const back = el("button", {
        type: "button",
        className: "action-btn small",
        textContent: "Reset to default theme",
        disabled: !own,
        onclick: () => {
          const m = { ...draft[mode] };
          delete m[role];
          const next = { ...draft };
          if (Object.keys(m).length) next[mode] = m;
          else delete next[mode];
          put(next);
        },
      });
      return el(
        "div",
        { className: "aw-field" },
        el("span", { className: "aw-label", textContent: label }),
        el("span", { className: "aw-colour" }, pick, back),
      );
    });
    // The draft drawn as the page draws it: a page, a tile on it, its words, a link and a button.
    const preview = el(
      "div",
      { className: "palette-preview" },
      el(
        "div",
        { className: "palette-tile" },
        el("strong", { textContent: "A tile" }),
        el("span", {
          className: "palette-muted",
          textContent: "Secondary text",
        }),
        el("a", { href: "#appearance", textContent: "A link" }),
        el("span", { className: "palette-button", textContent: "A button" }),
      ),
      el("span", { textContent: "Words on the page" }),
    );
    for (const [k, v] of Object.entries({
      "--pv-bg": c.bg,
      "--pv-surface": c.surface,
      "--pv-border": c.border,
      "--pv-text": c.text,
      "--pv-muted": c.muted,
      "--pv-accent": c.accent,
      "--pv-ink": c.ink,
    }))
      preview.style.setProperty(k, v);
    const short = [
      ...paletteShort("light", draft),
      ...paletteShort("dark", draft),
    ];
    const report = el(
      "div",
      { className: "palette-report", role: "status" },
      short.length
        ? el(
            "ul",
            {},
            ...short.map((x) =>
              el("li", {
                className: "bad",
                textContent: `${x.mode === "light" ? "Light" : "Dark"}: ${x.words}, ${x.ratio.toFixed(1)}:1 (minimum 4.5:1)`,
              }),
            ),
          )
        : el("p", {
            className: "setting-desc",
            textContent:
              "These text pairs meet 4.5:1 or more in both modes (WCAG AA for text). This check does not cover focus, layout or the other themes.",
          }),
    );
    box.replaceChildren(
      el(
        "div",
        { className: "aw-field" },
        el("span", { className: "aw-label", textContent: "Presets" }),
        presets,
        el("small", {
          className: "setting-desc",
          textContent:
            "Each preset sets both modes. Standard is the theme as supplied.",
        }),
      ),
      el(
        "div",
        { className: "aw-field" },
        el("span", { className: "aw-label", textContent: "Mode" }),
        modeChips,
        el("small", {
          className: "setting-desc",
          textContent:
            "Each mode keeps its own colours. Auto follows the device of the visitor. Visitors see these colours as the Box palette, unless they select Standard, Increased contrast or another theme in the 🎨 menu.",
        }),
      ),
      ...roles,
      preview,
      report,
      pal.foot,
      pal.reason,
    );
  };
  draw();
  return box;
}
// The pictures of the administrator: the favicon (the browser tab's icon on every page) and the hub page's header picture.
// An upload acts at once (not a setting held for Save); Remove takes it away again.
const PICTURE_ROWS = {
  favicon: {
    label: "Browser icon (favicon)",
    url: "/favicon.ico",
    max: 64,
    accept: "image/png,image/x-icon,.ico,.png",
    size: 32,
    none: "No custom favicon.",
    note: "The icon of the browser tab on every page. Use a PNG or .ico file, up to 64 KB. A square file of 32 px or 64 px is enough.",
  },
  "hub-art": {
    label: "Header image",
    url: "/hub-art",
    max: 180,
    accept: "image/png,image/jpeg,image/webp",
    size: 64,
    none: "No header image. The hub page starts with its name.",
    note: "Shown above the name of the hub page. Use a PNG, JPEG or WebP image, up to 180 KB. A WebP banner about 1200 px wide fits.",
  },
};
function pictureRow(which) {
  const row = PICTURE_ROWS[which];
  const img = el("img", {
    className: "picture-preview",
    alt: `${row.label} now`,
    height: row.size,
  });
  const note = el("small", { className: "setting-desc", role: "status" });
  const remove = el("button", {
    type: "button",
    className: "action-btn",
    textContent: "Remove",
  });
  const file = el("input", { type: "file", accept: row.accept });
  file.setAttribute("aria-label", `Upload a ${row.label.toLowerCase()}`);
  const show = () => {
    img.hidden = true;
    img.onload = () => {
      img.hidden = false;
      remove.disabled = false;
      note.textContent = "";
    };
    img.onerror = () => {
      remove.disabled = true;
      note.textContent = row.none;
    };
    img.src = `${row.url}?${Date.now()}`;
  };
  // This tab's icon follows at once: the new favicon, or once removed, the page's own emoji (themes.js keeps it in data-own).
  const refreshTab = (removed) => {
    if (which !== "favicon") return;
    let link = document.querySelector('link[rel="icon"]');
    if (!link) {
      link = el("link", { rel: "icon" });
      document.head.append(link);
    }
    if (link.dataset.own === undefined)
      link.dataset.own = link.getAttribute("href") || "";
    if (removed && link.dataset.own) link.href = link.dataset.own;
    else link.href = `/favicon.ico?${Date.now()}`;
  };
  const send = async (body) => {
    try {
      await postJSON("/admin/picture", { which, ...body });
      show();
      refreshTab(!!body.remove);
    } catch (error) {
      note.textContent = error.message;
    }
  };
  file.addEventListener("change", async () => {
    const upload = file.files[0];
    file.value = "";
    if (!upload) return;
    if (upload.size > row.max * 1024) {
      note.textContent = `Maximum size: ${row.max} KB. This file is ${Math.ceil(upload.size / 1024)} KB.`;
      return;
    }
    const data = await new Promise((ok, fail) => {
      const reader = new FileReader();
      reader.onload = () => ok(String(reader.result).split(",")[1] || "");
      reader.onerror = fail;
      reader.readAsDataURL(upload);
    });
    send({ data });
  });
  remove.addEventListener("click", () => send({ remove: true }));
  show();
  return el(
    "div",
    { className: "aw-field picture-row" },
    el("span", { className: "aw-label", textContent: row.label }),
    el("span", { className: "aw-colour" }, img, file, remove),
    note,
    el("small", { className: "setting-desc", textContent: row.note }),
  );
}
const faviconRow = () => pictureRow("favicon");
// The page's own /layout.css again, so a saved colour shows here at once.
function reloadLayoutCss() {
  const link = document.querySelector('link[href^="/layout.css"]');
  if (link) link.href = "/layout.css?" + Date.now();
}
async function loadAppearance() {
  const box = document.getElementById("appearance-box");
  if (!box) return;
  let st;
  try {
    st = await getJSON("/admin/settings");
  } catch {
    return;
  }
  appearanceSettings = st;
  fillWidthBlocks();
  const hub = AW.settings(
    [
      {
        key: "hub_title",
        label: "Name",
        kind: "text",
        value: st.hub_title,
        max: 40,
        note: "the hub page's heading and its browser tab",
      },
      {
        key: "hub_subtitle",
        label: "Subtitle",
        kind: "text",
        value: st.hub_subtitle,
        max: 120,
        note: "Leave empty for no subtitle.",
      },
      {
        key: "krab_art",
        label: "Krab art",
        kind: "toggle",
        value: st.krab_art,
        note: "the pictures at the foot of the administration pages and a few others",
      },
    ],
    {
      id: "appearance-hub",
      save: async (changed) => {
        if ("hub_title" in changed && !changed.hub_title.trim())
          throw new Error("The hub needs a name.");
        const now = await postJSON("/admin/settings", changed);
        reloadLayoutCss();
        return now;
      },
    },
  );
  const row = (key, label, note) => ({
    key,
    label,
    kind: "choice",
    value: st[key],
    note,
    options: WIDTHS.map(widthOption),
  });
  box.replaceChildren(
    el("h3", { textContent: "The hub" }),
    hub,
    el("h3", { textContent: "Colours" }),
    el("p", {
      className: "setting-desc",
      textContent:
        "These colours apply to the light and dark themes for everyone. E-ink and Cybercore keep their own colours.",
    }),
    paletteEditor(st, loadAppearance),
    el("h3", { textContent: "Pictures" }),
    el(
      "div",
      { className: "aw-settings" },
      faviconRow(),
      pictureRow("hub-art"),
    ),
    el("h3", { textContent: "Widths" }),
    AW.settings(
      [
        row("page_width", "Hub", "the tiles, the menu and its pages"),
        row("admin_width", "Admin", "these pages"),
        row("shout_width", "Hub shoutbox", "its tab on the hub page"),
        row("board_width", "Hub board", "its tab on the hub page"),
      ],
      {
        id: "appearance-widths",
        save: async (changed) => {
          const now = await postJSON("/admin/settings", changed);
          document.body.style.setProperty(
            "--page-width",
            now.admin_width + "rem",
          ); // this page is an admin one
          return now;
        },
      },
    ),
    // The emoji pickers' set: newer sets have more, but a phone older than a set's
    // release draws its newest emoji as empty boxes. Chosen by the iPhones each reaches.
    el("h3", { textContent: "Emoji" }),
    el("p", {
      className: "setting-desc",
      textContent:
        "The emoji pickers offer this set to everyone. A newer set has more emoji. " +
        "A device that is older than the set can show the newest emoji as empty boxes. Support depends on the font and the browser, as well as the operating system. " +
        "Emoji 13.1 (1,812 emoji): iOS 14.5 and Android 12 and later. " +
        "Emoji 15.0 (1,870): iOS 16.4 (iPhone 8 and later) and Android 14 and later. Emoji 16.0 (1,906): iOS 18.4 (iPhone XS and later) and Android 16 and later.",
    }),
    AW.settings(
      [
        {
          key: "emoji_set",
          label: "Emoji compatibility",
          kind: "choice",
          value: st.emoji_set,
          note: "Select the newest set that your oldest expected device can show.",
          options: [
            ["13.1", "Emoji 13.1"],
            ["15.0", "Emoji 15.0"],
            ["16.0", "Emoji 16.0"],
          ],
        },
      ],
      { id: "appearance-emoji", save: (changed) => postJSON("/admin/settings", changed) },
    ),
  );
}
loadAppearance();

// The write-frequency levels (Recovery and monitoring), from the most kept to the least written.
const CARD_STOPS = [
  [
    "everything",
    "Frequent writes",
    "The box writes and syncs the crash-watch snapshots every 30 s. It saves the clock every minute.",
  ],
  [
    "thrifty",
    "Reduced clock writes",
    "The box writes and syncs the snapshots every 30 s. It saves the clock every 10 minutes and when the hub server stops. After a crash, the clock can resume up to 10 minutes behind.",
  ],
  [
    "gentle",
    "Buffered writes",
    "The box writes the snapshots without a sync. A hang can lose the last two minutes of snapshots. The box saves the clock every 30 minutes.",
  ],
  [
    "saver",
    "In-memory snapshots",
    "The box keeps the snapshots in memory and writes them every 15 minutes, or at once when crash watch sees trouble. It saves the clock every hour. A hang can lose up to 15 minutes of snapshots.",
  ],
];
async function loadCardWrites() {
  const box = document.getElementById("card-writes-box");
  if (!box) return;
  let st;
  try {
    st = await getJSON("/admin/settings");
  } catch (_) {
    return;
  }
  const stop = st.card_writes || "thrifty";
  box.replaceChildren(
    AW.settings(
      [
        {
          key: "card_writes",
          label: "Card write level",
          kind: "choice",
          value: stop,
          options: CARD_STOPS.map(([v, label]) => [v, label]),
          // What the level chosen does, as it is chosen.
          note: (chosen) =>
            (CARD_STOPS.find((c) => c[0] === chosen) || CARD_STOPS[1])[2] +
            " While the box still hangs, use Frequent writes or Reduced clock writes. The lower levels lose the data that crash watch collects.",
        },
      ],
      {
        id: "card-writes",
        save: async (changed) => {
          await postJSON("/admin/settings", changed);
          loadCardWrites();
        },
      },
    ),
  );
}
loadCardWrites();

// ---- Quick setup (presets.d/, server.py's preset_*): two independent dials -------------------------
// What the box is for, and how hard it writes. The preview is drawn as soon as either dial is chosen,
// with the other as the box's current choice or as not chosen yet. The dials are one settings block:
// Save applies what the preview shows, Discard puts them back to what the box has now, and Undo stays
// a separate action beside it.
const presetState = {
  data: null, busy: false, poll: null, setup: "", undone: "", plan: null, sec: null,
  preview: 0, touched: { purpose: false, durability: false },
};
function presetValue(value, type) {
  if (type === "addon" || type === "kit") return value ? "installed" : "not installed";
  if (value === true) return "on";
  if (value === false) return "off";
  if (value == null) return "not known yet";
  return String(value);
}
function presetWarn(changes, values) {
  const parts = [];
  const plan = presetState.plan;
  if (plan && (plan.installs || []).length) {
    const n = plan.installs.length;
    parts.push(`This installs ${n} app${n === 1 ? "" : "s"} or toolkit${n === 1 ? "" : "s"}.`);
  }
  if (values.durability === "full" && changes && "durability" in changes) {
    const full = ((presetState.data || {}).durabilities || []).find((p) => p.id === "full");
    parts.push(`${full ? full.title : "Full logging"} writes everything to the card.`);
  }
  return parts.join(" ") || null;
}
function presetSection() {
  if (presetState.sec) return presetState.sec;
  const current = (presetState.data && presetState.data.current) || {};
  const sec = AW.section({
    id: "quick-setup",
    label: "Quick setup",
    saved: { purpose: current.purpose || "", durability: current.durability || "" },
    idle: "Select what this box is for and how hard it writes.",
    why: (changes, values) =>
      values.purpose && values.durability ? "" : "Select a purpose and a durability.",
    warn: (changes, values) => presetWarn(changes, values),
    save: async (changes, values) => {
      const record = await postJSON("/admin/presets", {
        action: "apply",
        purpose: values.purpose,
        durability: values.durability,
      });
      if ((record.failed || []).length) throw new Error(record.failed.join(" "));
      setTimeout(loadPresets, 0);
      return "Applied. The page updates as the root helper answers.";
    },
    onChange: () => {
      if (!sec.dirty()) presetState.touched = { purpose: false, durability: false };
      drawQuickSetup();
      presetPreview();
    },
  });
  presetState.sec = sec;
  document.getElementById("preset-buttons").after(sec.foot, sec.reason);
  return sec;
}
function presetTile(preset, kind) {
  const sec = presetState.sec;
  const selected = !!sec && sec.get(kind) === preset.id;
  return el("button", {
    type: "button",
    className: `preset-tile${selected ? " selected" : ""}`,
    "aria-pressed": String(selected),
    onclick: () => {
      if (!sec) return;
      presetState.touched[kind] = true;
      sec.set(kind, preset.id);
    },
  },
    el("strong", { textContent: preset.title }),
    el("span", { textContent: preset.summary }),
    preset.auto_return_hours
      ? el("span", { className: "preset-suggested", textContent: `Returns by itself after ${preset.auto_return_hours} hours` })
      : null);
}
function drawQuickSetup() {
  const data = presetState.data;
  const sec = presetState.sec;
  if (!data || !sec) return;
  document.getElementById("preset-purpose-tiles").replaceChildren(...data.purposes.map((p) => presetTile(p, "purpose")));
  document.getElementById("preset-durability-tiles").replaceChildren(...data.durabilities.map((p) => presetTile(p, "durability")));
  const record = data.record || {};
  const active = record.status === "done";
  const line = document.getElementById("preset-current");
  if (active && record.purpose_title) {
    const own = (data.own_changes || []).length;
    line.textContent = `This box: ${record.purpose_title}, ${record.durability_title}.` +
      (own ? ` With ${own} change${own === 1 ? "" : "s"} of your own: ${(data.own_changes || []).map((x) => x.label).join(", ")}.` : "");
  } else if (data.suggested && (data.suggested.purpose || data.suggested.durability)) {
    line.textContent = "The install recorded a suggested preset. Select it below, or select another.";
  } else {
    line.textContent = "No preset has been applied yet. Select what this box is for and how hard it can write.";
  }
  const undo = active
    ? el("button", {
        type: "button",
        className: "action-btn",
        textContent: "Undo preset",
        disabled: presetState.busy || sec.saving(),
        onclick: () => presetUndo(),
      })
    : null;
  const row = document.getElementById("preset-buttons");
  row.hidden = !undo;
  row.replaceChildren(...(undo ? [undo] : []));
}
async function loadPresets() {
  let data;
  try {
    data = await getJSON("/admin/presets");
  } catch (_) {
    return;
  }
  presetState.data = data;
  const sec = presetSection();
  const current = data.current || {};
  const now = { purpose: current.purpose || "", durability: current.durability || "" };
  if (sec.savedValue("purpose") !== now.purpose || sec.savedValue("durability") !== now.durability) sec.update(now);
  drawQuickSetup();
  const record = data.record || {};
  // The setup steps this preset completed are already kept on the hub; show them done here now.
  const setup = record.status === "done" ? record.setup || [] : [];
  const setupKey = setup.join(" ");
  if (setupKey && setupKey !== presetState.setup) {
    presetState.setup = setupKey;
    if (window.TOUR) TOUR.decideMany(setup, false);
  }
  if (record.status === "undone") {
    presetState.setup = "";
    const back = (record.setup_added || []).filter((id) => !(record.setup_kept || []).includes(id));
    const undoneKey = `${record.undone_at || ""} ${back.join(" ")}`;
    if (back.length && undoneKey !== presetState.undone) {
      presetState.undone = undoneKey;
      if (window.TOUR) TOUR.forgetMany(back);
    }
  }
  if (["applying", "undoing"].includes(record.status) && !presetState.poll) {
    presetState.poll = setTimeout(() => { presetState.poll = null; loadPresets(); }, 2500);
  }
}
function presetPreviewLine(item) {
  const before = presetValue(item.before, item.type);
  const after = presetValue(item.after, item.type);
  return el("li", {},
    el("strong", { textContent: item.label ? `${item.label}: ` : "" }),
    el("span", { className: "before", textContent: before }),
    " → ",
    el("span", { className: "after", textContent: after }),
    item.why ? el("span", { className: "setting-desc", textContent: ` ${item.why}.` }) : null);
}
async function presetPreview() {
  const data = presetState.data;
  const sec = presetState.sec;
  const box = document.getElementById("preset-preview");
  if (!data || !sec) return;
  const purpose = sec.get("purpose") || "";
  const durability = sec.get("durability") || "";
  if (!purpose && !durability) {
    presetState.plan = null;
    if (sec) sec.refresh();
    box.replaceChildren();
    return;
  }
  const ticket = ++presetState.preview;
  try {
    const plan = await postJSON("/admin/presets", { action: "preview", purpose, durability });
    if (ticket !== presetState.preview) return;
    presetState.plan = plan;
    if (sec) sec.refresh();
    const current = data.current || {};
    const notes = [];
    for (const [kind, value] of [["purpose", purpose], ["durability", durability]]) {
      if (!value) notes.push(kind === "purpose" ? "No purpose selected yet." : "No durability selected yet.");
      else if (!presetState.touched[kind] && value === current[kind]) notes.push(`The ${kind} is what the box has now.`);
    }
    const parts = [
      notes.length ? el("p", { className: "setting-desc", textContent: notes.join(" ") }) : null,
      el("p", { className: "setting-desc", textContent: plan.summary }),
    ].filter(Boolean);
    if ((plan.changes || []).length) {
      parts.push(el("p", { className: "setting-name", textContent: "Settings" }));
      parts.push(el("ul", { className: "preset-preview" }, ...plan.changes.map(presetPreviewLine)));
    }
    if ((plan.installs || []).length) {
      parts.push(el("p", { className: "setting-name", textContent: "Apps and toolkits" }));
      parts.push(el("ul", { className: "preset-preview" }, ...plan.installs.map(presetPreviewLine)));
    }
    if ((plan.left_out || []).length) {
      parts.push(el("p", { className: "setting-name", textContent: "Left out on this box" }));
      parts.push(el("ul", { className: "preset-preview" }, ...plan.left_out.map((x) =>
        el("li", {}, el("strong", { textContent: `${x.label}: ` }), el("span", { textContent: x.why })))));
    }
    if ((plan.setup || []).length) {
      const labels = plan.setup.map((id) => {
        const step = window.TOUR && TOUR.ALL.find((x) => x.id === id);
        return step ? step.label : id;
      });
      parts.push(el("p", { className: "setting-desc", textContent: `Setup steps this answers: ${labels.join(", ")}.` }));
    }
    if (plan.automatic_undo) {
      parts.push(el("p", { className: "setting-desc", textContent: `Full logging returns to the durability this box had after ${plan.automatic_undo} hours, unless you keep it.` }));
    }
    box.replaceChildren(...parts);
  } catch (err) {
    if (ticket !== presetState.preview) return;
    presetState.plan = null;
    if (sec) sec.refresh();
    box.replaceChildren(el("p", { className: "setting-desc bad", textContent: err.message }));
  }
}
async function presetUndo() {
  if (presetState.busy || (presetState.sec && presetState.sec.saving())) return;
  presetState.busy = true;
  drawQuickSetup();
  const note = document.getElementById("preset-note");
  say("Putting back each setting the preset changed, unless you changed it since.", true, note);
  try {
    const record = await postJSON("/admin/presets", { action: "undo" });
    const kept = (record.kept || []).length;
    say(kept ? `Undone. ${kept} setting${kept === 1 ? "" : "s"} you changed since ${kept === 1 ? "was" : "were"} left.` : "Undone.", true, note);
  } catch (err) {
    say(err.message, false, note);
  }
  presetState.busy = false;
  await loadPresets();
}
loadPresets();
// The card's writes since boot, and per day at that rate: the evidence for the ladder.
function cardRate(sys) {
  if (!sys || sys.card_written == null || !sys.boot_uptime) return null;
  const perDay = (sys.card_written / sys.boot_uptime) * 86400;
  return `${size(sys.card_written)} since boot, about ${size(perDay)} a day at that rate.`;
}

// ---- Folders: each folder's page arranges its entries. The
// administrator can hide an entry from a folder, order a folder's entries, and put an entry in other
// folders as well. Each folder is a section with its own Save and Discard, on its own page; "Also included in"
// changes the other folder's section, saved from that folder's page.
let folders = null,
  folderDraft = null;
const folderSecs = new Map(); // folder -> its section
const folderFol = (folderId) => (folders.folders || []).find((x) => x.id === folderId);
const folderFull = (v, fol) => {
  const out = {
    hidden: [...((v || {}).hidden || [])],
    order: [...((v || {}).order || [])],
    extra: [...((v || {}).extra || [])],
  };
  const spec = fol && fol.keep_members;
  if (spec) {
    out.shown = (v && v.shown) || spec.shown || "auto";
    out.keep = v && typeof v.keep === "boolean" ? v.keep : spec.keep !== false;
  }
  return out;
};
const folderOne = (folderId, state) => {
  const fol = folderFol(folderId);
  return folderNorm({ [folderId]: folderFull((state || {})[folderId] || {}, fol) })[folderId] || folderFull({}, fol);
};
function folderSec(folderId) {
  if (folderSecs.has(folderId)) return folderSecs.get(folderId);
  const fol = (folders.folders || []).find((x) => x.id === folderId);
  const sec = AW.section({
    id: `folder-${folderId}`,
    label: `Folder: ${fol ? fol.title : folderId}`,
    saved: null,
    save: async (c, v) => {
      const state = { ...folders.state, [folderId]: folderFull(v.all, fol) };
      folders = await postJSON("/admin/folders", { state });
      setTimeout(folderSaved);
    },
    onChange: () => {
      folderDraft[folderId] = folderFull(sec.get("all"), fol);
      fillFolderBlocks();
    },
  });
  folderSecs.set(folderId, sec);
  return sec;
}
// The saved arrangement into every folder's section (a draft kept over it).
function folderSaved() {
  for (const fol of folders.folders)
    folderSec(fol.id).update({ all: folderOne(fol.id, folders.state) });
}
// After a change on the page: each folder's section told its draft.
function folderTouched() {
  for (const fol of folders.folders)
    folderSec(fol.id).set("all", folderOne(fol.id, folderDraft), true);
}
const folderOpen = {}; // folder -> the entry left open, so a change keeps it in view
const KIND_WORD = {
  switches: "starting switches",
  download: "a download",
  page: "a page",
};
async function loadFolders() {
  try {
    folders = await getJSON("/admin/folders");
  } catch {
    return;
  }
  if (!folderDraft)
    folderDraft = Object.fromEntries(
      folders.folders.map((x) => [x.id, folderFull((folders.state || {})[x.id], x)]),
    );
  folderSaved();
  fillFolderBlocks();
}
function fillFolderBlocks() {
  if (!folders) return;
  document
    .querySelectorAll(".folder-block[data-folder]")
    .forEach((b) => drawFolder(b, b.dataset.folder));
  drawFolderIndex();
}
// The managed app an entry opens, if any (an entry may be a download or a page instead).
function appFor(href) {
  const norm = (h) => String(h || "").replace(/\/$/, "");
  return (
    (AL.apps() || []).find(
      (app) =>
        !app.folder &&
        app.href &&
        norm(app.href) === norm(href) &&
        document.getElementById("page-app-" + app.id),
    ) || null
  );
}
// The Folders page: a line per folder, with how many entries it shows, leading to its own page.
function drawFolderIndex() {
  const list = document.getElementById("folder-index-list");
  const apps = AL.apps();
  if (!list || !apps) return;
  const changed = folders
    ? folders.folders.filter((x) => folderSec(x.id).dirty())
    : [];
  const rows = apps
    .filter((app) => app.folder)
    .map((app) => {
      const fol = folders && folders.folders.find((x) => x.id === app.id);
      let count = "";
      if (fol) {
        const hrefs = new Set([
          ...fol.entries.map((entry) => entry.href),
          ...((folderDraft[app.id] || {}).extra || []),
        ]);
        const n = [...hrefs].filter((h) => inFolder(app.id, h)).length;
        count = `${n} ${n === 1 ? "entry" : "entries"} visible`;
      }
      return el(
        "li",
        { className: "inv-row" },
        el(
          "a",
          { className: "inv-name", href: `#page-app-${app.id}` },
          iconWords(app.icon) ? `${iconWords(app.icon)} ${app.name}` : app.name,
        ),
        el(
          "span",
          { className: "inv-facts" },
          count
            ? el("span", { className: "inv-fact", textContent: count })
            : null,
        ),
      );
    });
  list.replaceChildren(
    ...(rows.length
      ? rows
      : [
          el("li", {
            className: "setting-desc",
            textContent: "This hub has no folders.",
          }),
        ]),
  );
  const note =
    document.getElementById("folder-index-note") ||
    el("p", {
      className: "setting-desc action-note",
      id: "folder-index-note",
      role: "status",
    });
  note.textContent = changed.length
    ? `Unsaved changes in ${changed.map((x) => x.title).join(", ")}. Each folder's page has its own Save and Discard.`
    : "";
  if (!note.isConnected) list.after(note);
}
AL.onBuild(drawFolderIndex);
drawFolderIndex(); // the menu may have been built before this script ran
AL.onBuild(fillFolderBlocks);
// The arrangement without its empty parts, sorted by folder: what changed, and nothing else.
const folderNorm = (byFolder) =>
  Object.fromEntries(
    Object.entries(byFolder || {})
      .sort()
      .map(([folderId, v]) => {
        const part = Object.fromEntries(
          ["hidden", "order", "extra"].filter((k) => (v[k] || []).length).map((k) => [k, v[k]]),
        );
        if (v.shown) part.shown = v.shown;
        if (typeof v.keep === "boolean") part.keep = v.keep;
        return [folderId, part];
      })
      .filter(([, v]) => Object.keys(v).length),
  );
const fpart = (folderId) => {
  folderDraft[folderId] = folderDraft[folderId] || folderFull({}, folderFol(folderId));
  return folderDraft[folderId];
};
// Is an entry in a folder: one of the folder's own and not hidden there, or put in from another.
function inFolder(folderId, href) {
  const own = (
    folders.folders.find((x) => x.id === folderId) || { entries: [] }
  ).entries.some((entry) => entry.href === href && !entry.extra);
  const st = folderDraft[folderId] || {};
  return own
    ? !(st.hidden || []).includes(href)
    : (st.extra || []).includes(href);
}
function setInFolder(folderId, href, yes) {
  const own = (
    folders.folders.find((x) => x.id === folderId) || { entries: [] }
  ).entries.some((entry) => entry.href === href && !entry.extra);
  const st = fpart(folderId);
  const without = (list) => list.filter((h) => h !== href);
  if (own) st.hidden = yes ? without(st.hidden) : [...without(st.hidden), href];
  else st.extra = yes ? [...without(st.extra), href] : without(st.extra);
}
const NUMBER_WORD = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"];
const numberWord = (n) => NUMBER_WORD[n] || String(n);
// A folder that may keep its apps off the home page: where its own tile is, and whether it keeps them.
function folderSettings(fol, st, spec) {
  const set = (key, value) => {
    st[key] = value;
    folderTouched();
    fillFolderBlocks();
  };
  const choice = (value, label) => AW.h("button", {
    type: "button",
    class: "chip" + (st.shown === value ? " selected" : ""),
    "aria-pressed": String(st.shown === value),
    onclick: () => set("shown", value),
  }, label);
  const conflict = st.shown === "hidden" && st.keep && spec.installed >= spec.min;
  return AW.h("div", { class: "folder-settings" },
    AW.h("div", { class: "aw-field", "data-setting": "shown" },
      AW.h("span", { class: "aw-label", text: `The ${fol.title} folder on the hub` }),
      AW.h("div", { class: "chip-group", role: "group", "aria-label": `The ${fol.title} folder on the hub` },
        choice("always", "Shown"),
        choice("auto", `When it holds the ${spec.word}`),
        choice("hidden", "Hidden"))),
    AW.h("div", { class: "aw-field", "data-setting": "keep" },
      AW.h("span", { class: "aw-label", text: `Show the ${spec.word} only in the ${fol.title} folder` }),
      AW.onOffChips(`Show the ${spec.word} only in the ${fol.title} folder`, st.keep, false, (on) => set("keep", on)),
      AW.h("small", {
        class: "setting-desc",
        text: `Takes effect while ${numberWord(spec.min)} or more ${spec.word} are installed: now ${spec.installed}.`,
      })),
    conflict
      ? AW.h("p", {
          class: "setting-desc aw-warn",
          role: "status",
          text: `The folder is hidden, so the ${spec.word} stay on the hub.`,
        })
      : null);
}

function drawFolder(block, folderId) {
  const fol = folders.folders.find((x) => x.id === folderId);
  if (!fol) {
    block.replaceChildren();
    return;
  }
  const st = fpart(folderId);
  const pos = (h) => {
    const i = st.order.indexOf(h);
    return i < 0 ? 1e6 : i;
  };
  // The folder's entries, plus any put in since the last save, in the draft's order.
  const pool = new Map(
    folders.folders.flatMap((x) => x.entries).map((entry) => [entry.href, entry]),
  );
  const hrefs = [
    ...new Set([...fol.entries.map((entry) => entry.href), ...st.extra]),
  ].filter((h) => pool.has(h));
  const list = hrefs
    .map((h, i) => ({ h, i }))
    .sort((left, right) => pos(left.h) - pos(right.h) || left.i - right.i)
    .map((x) => pool.get(x.h));
  const move = (entry, step) => {
    const order = list.map((x) => x.href),
      i = order.indexOf(entry.href),
      j = i + step;
    if (j < 0 || j >= order.length) return;
    [order[i], order[j]] = [order[j], order[i]];
    st.order = order;
    folderOpen[folderId] = entry.href;
    folderTouched();
    fillFolderBlocks();
  };
  const items = list.map((entry) => {
    const shown = inFolder(folderId, entry.href);
    return {
      id: entry.href,
      title: entry.name,
      summary: entry.desc || entry.href,
      badges: [shown ? "shown" : "hidden", KIND_WORD[entry.kind] || entry.kind].concat(
        entry.from !== folderId ? ["from " + entry.from] : [],
      ),
      detail: () =>
        [
          AW.h(
            "div",
            { class: "aw-field" },
            AW.h("span", { class: "aw-label", text: "Visible in this folder" }),
            AW.onOffChips("Visible in this folder", shown, false, (on) => {
              if (on === shown) return;
              setInFolder(folderId, entry.href, on);
              folderOpen[folderId] = entry.href;
              folderTouched();
              fillFolderBlocks();
            }),
            AW.btn("↑ Earlier", { onclick: () => move(entry, -1) }),
            AW.btn("↓ Later", { onclick: () => move(entry, 1) }),
          ),
          AW.h(
            "div",
            { class: "aw-field" },
            AW.h("span", { class: "aw-label", text: "Also included in" }),
            AW.h(
              "div",
              { class: "filter-chips" },
              folders.folders
                .filter((x) => x.id !== folderId)
                .map((x) => {
                  const on = inFolder(x.id, entry.href);
                  return AW.h(
                    "button",
                    {
                      type: "button",
                      class: "filter-chip" + (on ? " active" : ""),
                      "aria-pressed": String(on),
                      onclick: () => {
                        setInFolder(x.id, entry.href, !on);
                        folderOpen[folderId] = entry.href;
                        folderTouched();
                        fillFolderBlocks();
                      },
                    },
                    x.title,
                  );
                }),
            ),
          ),
          AW.dl({ Opens: entry.href }),
          // An entry that is a managed app: its access and settings are on the app's own page;
          // hiding it here only takes it out of this folder.
          appFor(entry.href)
            ? AW.h(
                "a",
                { href: "#page-app-" + appFor(entry.href).id, class: "action-btn" },
                `Open app settings: ${appFor(entry.href).name} →`,
              )
            : null,
        ].filter(Boolean),
    };
  });
  const shownCount = list.filter((entry) => inFolder(folderId, entry.href)).length;
  // A change made here to another folder (Also included in) is saved from that folder's page: said here.
  const others = folders.folders.filter(
    (x) => x.id !== folderId && folderSec(x.id).dirty(),
  );
  const sec = folderSec(folderId);
  block.replaceChildren(
    AW.h("p", {
      class: "setting-desc",
      text: `${shownCount} of ${list.length} visible on its page. The entries come from the manifests of apps, from the index of an app and from start switches on one page.`,
    }),
    fol.keep_members ? folderSettings(fol, st, fol.keep_members) : null,
    AW.shortList(items, { id: "folder-list-" + folderId }),
    sec.foot,
    sec.reason,
    ...(others.length
      ? [
          AW.h("p", {
            class: "setting-desc",
            text: `Also changed, and saved from their own pages: ${others.map((x) => x.title).join(", ")}.`,
          }),
        ]
      : []),
  );
  const open =
    folderOpen[folderId] &&
    [...block.querySelectorAll(".aw-row")].find(
      (row) => row.dataset.awId === folderOpen[folderId],
    );
  if (open) AW.foldRow(open.querySelector(".aw-row-head"), true);
}
loadFolders();

// An app drawn on the hub page has its width on its own page too, as on Appearance: one row of
// the same setting.
const WIDTH_LABEL = {
  shout_width: "Width on hub page",
  board_width: "Width on hub page",
};
function fillWidthBlocks() {
  if (!appearanceSettings) return;
  document.querySelectorAll(".width-block[data-key]").forEach((block) => {
    const key = block.dataset.key;
    block.replaceChildren(
      AW.settings(
        [
          {
            key,
            label: WIDTH_LABEL[key] || "Width",
            kind: "choice",
            value: appearanceSettings[key],
            note: "also on System → Appearance",
            options: WIDTHS.map(widthOption),
          },
        ],
        {
          id: `width-${key}`,
          save: async (changed) => {
            appearanceSettings = await postJSON("/admin/settings", changed);
            loadAppearance();
            return appearanceSettings;
          },
        },
      ),
    );
  });
}
AL.onBuild(fillWidthBlocks);

// ---- Status tiles: the box row arranged, held until Save.
let stTiles = null,
  stDraft = null;
// A tile's size, for all tiles: one cell, wide (two across) or large (two by two).
const TILE_SIZES = [
  ["single", "Single cell"],
  ["wide", "Two columns"],
  ["large", "Two-by-two"],
];
function sizeChips(cur, set) {
  return AW.h(
    "div",
    { class: "chip-group", role: "group", "aria-label": "Size" },
    TILE_SIZES.map(([v, label]) =>
      AW.h(
        "button",
        {
          type: "button",
          class: "chip" + (cur === v ? " selected" : ""),
          "aria-pressed": String(cur === v),
          title: label,
          onclick: () => set(v),
        },
        label,
      ),
    ),
  );
}
// Who sees a status tile, and its part of /status: everyone, signed-in users, or administrators only.
const TILE_SEEN = [
  ["guests", "everyone"],
  ["users", "signed-in users"],
  ["admin", "administrators only"],
];
function seenChips(cur, set) {
  return AW.h(
    "div",
    { class: "chip-group", role: "group", "aria-label": "Visible to" },
    TILE_SEEN.map(([v, label]) =>
      AW.h(
        "button",
        {
          type: "button",
          class: "chip" + (cur === v ? " selected" : ""),
          "aria-pressed": String(cur === v),
          title: label,
          onclick: () => set(v),
        },
        label,
      ),
    ),
  );
}
function setSeen(draft, id, v) {
  draft.seen_by = { ...draft.seen_by };
  if (v === "guests") delete draft.seen_by[id];
  else draft.seen_by[id] = v;
}
function setSize(draft, id, v) {
  draft.size = { ...draft.size };
  if (v === "single") delete draft.size[id];
  else draft.size[id] = v;
}
// The arrangement in one shape, so the same arrangement compares the same: every tile in order, the hidden ones
// and the sizes sorted.
function stNorm(state) {
  const pos = (i) => {
    const n = (state.order || []).indexOf(i);
    return n < 0 ? 1e6 : n;
  };
  return {
    order: stTiles.tiles
      .map((x, i) => ({ id: x.id, i }))
      .sort((left, right) => pos(left.id) - pos(right.id) || left.i - right.i)
      .map((x) => x.id),
    hidden: [...(state.hidden || [])].sort(),
    size: Object.fromEntries(Object.entries(state.size || {}).sort()),
    seen_by: Object.fromEntries(Object.entries(state.seen_by || {}).sort()),
  };
}
// Status tiles as one section: its value the arrangement.
const stSec = AW.section({
  id: "status-tiles",
  label: "Status tiles",
  saved: null,
  save: async (c, v) => {
    stTiles = await postJSON("/admin/status-tiles", { state: v.all });
    setTimeout(() => stSec.update({ all: stNorm(stTiles.state) }));
  },
  onChange: () => {
    stDraft = JSON.parse(JSON.stringify(stSec.get("all")));
    drawStatusTiles();
  },
});
async function loadStatusTiles() {
  try {
    stTiles = await getJSON("/admin/status-tiles");
  } catch {
    return;
  }
  stSec.update({ all: stNorm(stTiles.state) });
}
function drawStatusTiles(openId) {
  const box = document.getElementById("status-tiles-box");
  if (!box || !stTiles || !stDraft) return;
  if (!openId) {
    const was = box.querySelector('.aw-row-head[aria-expanded="true"]');
    openId = was ? was.closest(".aw-row").dataset.awId : null;
  }
  const pos = (i) => {
    const n = stDraft.order.indexOf(i);
    return n < 0 ? 1e6 : n;
  };
  const list = stTiles.tiles
    .map((x, i) => ({ x, i }))
    .sort((left, right) => pos(left.x.id) - pos(right.x.id) || left.i - right.i)
    .map((pair) => pair.x);
  const toggle = (k, id, on) => {
    stDraft[k] = on
      ? [...new Set([...stDraft[k], id])]
      : stDraft[k].filter((x) => x !== id);
  };
  const redraw = (id) => {
    stDraft = stNorm(stDraft);
    stSec.set("all", JSON.parse(JSON.stringify(stDraft)), true);
    drawStatusTiles(id);
  };
  const move = (id, step) => {
    const order = list.map((x) => x.id),
      i = order.indexOf(id),
      k = i + step;
    if (k < 0 || k >= order.length) return;
    [order[i], order[k]] = [order[k], order[i]];
    stDraft.order = order;
    redraw(id);
  };
  const items = list.map((t) => {
    const shown = !stDraft.hidden.includes(t.id),
      size = (stDraft.size || {})[t.id] || "single",
      seen = (stDraft.seen_by || {})[t.id] || "guests";
    return {
      id: t.id,
      title: t.name,
      summary: {
        single: "Single cell",
        wide: "Two columns",
        large: "Two-by-two",
      }[size],
      badges: [shown ? (seen === "guests" ? "shown" : TILE_SEEN.find(([v]) => v === seen)[1]) : "hidden"],
      detail: () => [
        AW.h(
          "div",
          { class: "aw-field" },
          AW.h("span", { class: "aw-label", text: "On the hub page" }),
          AW.onOffChips("On the hub page", shown, false, (on) => {
            if (on === shown) return;
            toggle("hidden", t.id, shown);
            redraw(t.id);
          }),
          AW.btn("↑ Earlier", { onclick: () => move(t.id, -1) }),
          AW.btn("↓ Later", { onclick: () => move(t.id, 1) }),
        ),
        AW.h(
          "div",
          { class: "aw-field" },
          AW.h("span", { class: "aw-label", text: "Visible to" }),
          seenChips(seen, (v) => {
            setSeen(stDraft, t.id, v);
            redraw(t.id);
          }),
          AW.h("small", {
            class: "setting-desc",
            text: "Who sees the tile. The readings it shows go only to the same people, on every page of the box.",
          }),
        ),
        AW.h(
          "div",
          { class: "aw-field" },
          AW.h("span", { class: "aw-label", text: "Size" }),
          sizeChips(size, (v) => {
            setSize(stDraft, t.id, v);
            redraw(t.id);
          }),
          t.id === "box-people"
            ? AW.h("small", {
                class: "setting-desc",
                text: "Two columns or Two-by-two shows the estimated number of distinct devices seen today and this week, if counting is enabled (Security).",
              })
            : null,
        ),
      ],
    };
  });
  box.replaceChildren(
    AW.shortList(items, { id: "status-tiles-list" }),
    stSec.foot,
    stSec.reason,
  );
  const open =
    openId &&
    [...box.querySelectorAll(".aw-row")].find((row) => row.dataset.awId === openId);
  if (open) AW.foldRow(open.querySelector(".aw-row-head"), true);
}
loadStatusTiles();

// Who sees the names of those signed in (a setup decision): users or administrators only.
async function loadNamesTo() {
  const box = document.getElementById("names-to-box");
  if (!box) return;
  let st;
  try {
    st = await getJSON("/admin/settings");
  } catch {
    return;
  }
  box.replaceChildren(
    AW.settings(
      [
        {
          key: "names_to",
          label: "Visible to",
          kind: "choice",
          value: st.names_to,
          decision: "names",
          options: [
            ["users", "signed-in users"],
            ["admin", "administrators only"],
          ],
          note: "Names appear only for users who chose to be shown on their own account page. Guests see only the number of users.",
        },
      ],
      { id: "names", save: (changed) => postJSON("/admin/settings", changed) },
    ),
  );
}
loadNamesTo();

// Saves tied to accounts: disabled by default, so a device lock is
// the only thing that guards a save unless an administrator enables this.
async function loadSavesCrossDevice() {
  const box = document.getElementById("saves-cross-device-box");
  if (!box) return;
  let st;
  try {
    st = await getJSON("/admin/settings");
  } catch {
    return;
  }
  box.replaceChildren(
    AW.settings(
      [
        {
          key: "saves_cross_device",
          label: "Let users edit their saved items from any device",
          kind: "toggle",
          value: st.saves_cross_device,
          note: "Disabled: only the device that made or locked a save can change it. Enabled: a signed-in user can change or remove any save of their own account on any device. This overrides the device lock for saves that belong to an account. Saves of guests do not change.",
        },
      ],
      { id: "saves", save: (changed) => postJSON("/admin/settings", changed) },
    ),
  );
}
loadSavesCrossDevice();

// Sign-in and identity (Security): one section, held until Save. Each choice's note says what it buys: the numbers
// for the levels are the hub's own, worked out by playing a day of an attacker (/admin/signin).
const SIGNIN_LEVELS = [
  ["relaxed", "Relaxed"],
  ["standard", "Standard"],
  ["strict", "Strict"],
];
const KNOWN_BY = {
  cookie:
    "Device cookie: a browser that signed in before carries a signed cookie. It cannot be copied by watching the WiFi on an encrypted hotspot. Clearing the browser's cookies makes it a new device.",
  device:
    "Device address: a device that signed in before from the same address. Nothing is stored in the browser, but anyone near the hotspot can see an address and copy it.",
  either:
    "Either: the cookie or the address. The most forgiving: a person who clears their cookies is still known. Also the easiest to copy.",
  both: "Both: the cookie and the address. The hardest to copy. A phone that changes its private WiFi address, or a cleared browser, becomes a new device.",
};
const SHARE_NOTE = {
  off: "No share: one person can fill the store and the file drop, and the oldest items of everyone else go to make room.",
  half: "Half: one person can write at most half of the store and half of the file drop in a day.",
  quarter: "A quarter: one person can write at most a quarter of each in a day. Four people together can still fill them.",
  eighth: "An eighth: the strictest. A person who draws a lot, or shares large files, reaches it sooner.",
};
async function loadSigninIdentity() {
  const box = document.getElementById("signin-identity-box");
  if (!box) return;
  let st, nums;
  try {
    [st, nums] = await Promise.all([getJSON("/admin/settings"), getJSON("/admin/signin")]);
  } catch {
    return;
  }
  const lv = nums.levels || {};
  const levelNote = (v) => {
    const n = lv[v];
    if (!n) return "";
    return `${v === "relaxed" ? "For a small group that knows each other." : v === "strict" ? "For a box at a large event, or one that has been attacked." : "The default."} ${n.free} wrong passwords before the first wait. Someone with any number of devices gets at most ${n.guesses_a_day} guesses a day at one account. On a device the account knows, you wait at most ${n.known_wait} seconds after your own wrong passwords.`;
  };
  const ad = nums.adaptive || {};
  const now = [
    ad.tight_names && ad.tight_names.length ? `Held a step tighter now: ${ad.tight_names.join(", ")}.` : "",
    ad.tight_devices ? `Devices held a step tighter now: ${ad.tight_devices}.` : "",
    ad.relaxed_until ? "The box is a step looser now: people needed several tries to sign in." : "",
  ]
    .filter(Boolean)
    .join(" ");
  box.replaceChildren(
    AW.settings(
      [
        {
          key: "signin_level",
          label: "Wrong passwords",
          kind: "choice",
          value: st.signin_level,
          options: SIGNIN_LEVELS,
          note: levelNote,
        },
        {
          key: "signin_adaptive",
          label: "Adapt to what the box sees",
          kind: "toggle",
          value: st.signin_adaptive,
          note: (v) =>
            (v
              ? "Enabled: when people keep needing several tries, the whole box is a step looser for a day. When an account or a device is clearly under attack, only that one is a step tighter for a day."
              : "Disabled: the level above applies at all times.") + (now ? ` ${now}` : ""),
        },
        {
          key: "signin_common",
          label: "Count common passwords as several failures",
          kind: "toggle",
          value: st.signin_common,
          note: "Enabled: a wrong password that is one of the 10,000 commonest counts as three failures. People guessing try those first. A person who mistypes their own password rarely types one of them.",
        },
        {
          key: "signin_known_by",
          label: "Know a returning device by",
          kind: "choice",
          value: st.signin_known_by,
          options: [
            ["cookie", "Device cookie"],
            ["device", "Device address"],
            ["either", "Either"],
            ["both", "Both"],
          ],
          note: (v) =>
            `${KNOWN_BY[v] || ""} A known device is not slowed by other people's wrong passwords for its account.`,
        },
        {
          key: "signin_min_length",
          label: "Shortest password",
          kind: "choice",
          value: st.signin_min_length,
          options: [
            [8, "8 characters"],
            [12, "12"],
            [15, "15"],
          ],
          note: (v) =>
            ({
              8: "8: quick to type on a phone. NIST allows 8 only when a second step also signs a person in, which the box does not have. The wrong-password waits above do most of the protecting.",
              12: "12: a short phrase. Much harder to guess than 8, still easy to type.",
              15: "15: what NIST requires when the password is the only thing that signs a person in, as on this box. A phrase of three or four words is enough.",
            })[v] + " For passwords set from now on. Passwords already set are not checked again.",
        },
        {
          key: "signin_rules",
          label: "Password rules",
          kind: "choice",
          value: st.signin_rules,
          options: [
            ["none", "No rules"],
            ["letters-digits", "Letters and digits"],
            ["three-kinds", "Three kinds"],
          ],
          note: (v) =>
            ({
              none: "No rules: any characters, as NIST requires: it forbids rules like these, because they push people to passwords like Password1!, which are easy to guess. Length and refusing common passwords protect more.",
              "letters-digits": "Letters and digits: at least one of each. Stops passwords of only letters or only digits, such as long PINs. NIST forbids rules like this one.",
              "three-kinds": "Three kinds: three of lower case letters, upper case letters, digits and other characters. The hardest to type on a phone, and people tend to meet it in predictable ways. NIST forbids rules like this one.",
            })[v],
        },
        {
          key: "signin_block_common",
          label: "Refuse common passwords",
          kind: "toggle",
          value: st.signin_block_common,
          note: "Enabled: a new password that is one of the 10,000 most common, or that contains the username, is refused. NIST requires a check like this. These are the passwords people guessing try first.",
        },
        {
          key: "pin_sessions",
          label: "Tie each sign-in on the hotspot to its device",
          kind: "toggle",
          value: st.pin_sessions,
          note: "Enabled: a sign-in made on a hotspot device works on the hotspot only from that device. Someone who copies its cookie from the open network cannot use it. A phone that changes its private WiFi address must sign in again. Disabled: a sign-in is its cookie alone, from any device.",
        },
        {
          key: "report_hide_min",
          label: "People needed to hide a post",
          kind: "choice",
          value: st.report_hide_min,
          options: [
            [1, "1"],
            [2, "2"],
            [3, "3"],
            [5, "5"],
          ],
          note: "When reported posts are hidden (Moderation), a post is hidden only after this many different people report it. Each person counts once: their account, or else their device. A person with several devices can still count more than once.",
        },
        {
          key: "storage_share",
          label: "Each person's storage a day",
          kind: "choice",
          value: st.storage_share,
          options: [
            ["off", "No share"],
            ["half", "Half"],
            ["quarter", "A quarter"],
            ["eighth", "An eighth"],
          ],
          note: (v) => SHARE_NOTE[v] || "",
        },
      ],
      { id: "signin-identity", save: (changed) => postJSON("/admin/settings", changed).then((r) => (setTimeout(loadSigninIdentity), r)) },
    ),
  );
}
loadSigninIdentity();

// --- Needs attention --------------------------------------------------------------------------
// One list at the top of Overview of what is waiting on an administrator, each a link to where it is dealt
// with: the words the sections already put beside their sidebar entries, and the setup decisions
// not yet made. Work in progress ("working") isn't waiting on anyone, so it is left out.
const ATTENTION = {
  health: (w) =>
    w === "!"
      ? "The root helper is stuck. Actions that need root cannot run"
      : `${w} unresolved finding${w === "1" ? "" : "s"} in Box doctor`,
  secdoctor: (w) =>
    `${w} unresolved finding${w === "1" ? "" : "s"} in Security doctor`,
  security: (w) =>
    `${w} security choice${w === "1" ? "" : "s"} waiting for a decision`,
  updoctor: (w) =>
    w === "!"
      ? "An update failed its checks"
      : `${w} problem${w === "1" ? "" : "s"} with updates`,
  updates: (w) =>
    ({ ready: "Update ready to install", new: "An update is available" })[w] ||
    null,
  clock: (w) => `${w} clock problem${w === "1" ? "" : "s"}`,
  network: () => "A network link is down",
  git: (w) => `${w} build${w === "1" ? "" : "s"} failed since your last visit`,
  moderation: (w) => `${w} pending report${w === "1" ? "" : "s"}`,
  "updates-security": () => "Debian security updates waiting to be installed",
};
function drawAttention() {
  const box = document.getElementById("attention");
  if (!box) return;
  const items = Object.entries(AL.badges())
    .filter(([, w]) => w && w !== "working")
    .map(([id, w]) => {
      const say = ATTENTION[id] ? ATTENTION[id](w) : `${AL.titleOf(id)}: ${w}`;
      return say && { id, text: say, where: AL.titleOf(id) };
    })
    .filter(Boolean);
  const T = window.TOUR;
  const left = T ? T.left() : 0;
  if (left > 0)
    items.push({
      id: "welcome",
      text: `${left} incomplete setup step${left === 1 ? "" : "s"}. The box uses default settings until you complete them`,
      where: "Setup steps",
    });
  box.replaceChildren(
    el("h3", { textContent: "Needs attention" }),
    items.length
      ? el(
          "ul",
          { className: "admin-checks attention-list" },
          ...items.map((i) =>
            el(
              "li",
              { className: "check" },
              el("a", { href: "#" + i.id, textContent: i.text }),
              el("span", {
                className: "setting-desc",
                textContent: ` — ${i.where}`,
              }),
            ),
          ),
        )
      : el("p", {
          className: "setting-desc",
          textContent: "No action required.",
        }),
  );
}
AL.onBadge(drawAttention);
AL.onBuild(drawAttention);
drawAttention();

// --- older lists, bounded --------------------------------------------------------------------------
// What people made and the box's records grow without end: each gets a limited height and, once it
// is long, a filter. The catalogue's results have a search of their own, so the height only.
[
  "store-saves",
  "mod-messages",
  "mod-threads",
  "mod-drops",
  "accounts-list",
  "ci-runs",
].forEach((id) => AW.bound(document.getElementById(id)));
AW.bound(document.getElementById("catalogue-results"), { filter: false });

// --- tabs ---------------------------------------------------------------------------------------
// [data-tabs]: a tablist of .view-switch-btn, each naming its panel (aria-controls). One showing;
// arrow keys move along; the choice kept in this browser; an address inside a panel opens its tab.
function initTabs(box) {
  const tabs = [...box.querySelectorAll('[role="tab"]')];
  const strip = box.querySelector(".view-switch");
  const key = "irate-tabs-" + box.dataset.tabs;
  // A phone's strip scrolls by itself: an address (or a kept tab) can select one that starts off-screen.
  const showTab = (tab) => {
    if (!strip || !strip.getClientRects().length) return;
    const sr = strip.getBoundingClientRect(), tr = tab.getBoundingClientRect();
    if (tr.left < sr.left) strip.scrollLeft -= sr.left - tr.left;
    else if (tr.right > sr.right) strip.scrollLeft += tr.right - sr.right;
  };
  const pick = (tab, focus) => {
    tabs.forEach((x) => {
      const on = x === tab;
      x.classList.toggle("active", on);
      x.setAttribute("aria-selected", String(on));
      x.tabIndex = on ? 0 : -1;
      document.getElementById(x.getAttribute("aria-controls")).hidden = !on;
    });
    showTab(tab);
    if (focus) tab.focus();
    try {
      localStorage.setItem(key, tab.id);
    } catch (_) {
      /* not kept */
    }
  };
  tabs.forEach((x, i) => {
    x.addEventListener("click", () => pick(x));
    x.addEventListener("keydown", (event) => {
      const k = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
      if (k) {
        event.preventDefault();
        pick(tabs[(i + k + tabs.length) % tabs.length], true);
      }
    });
  });
  let kept = null;
  try {
    kept = document.getElementById(localStorage.getItem(key));
  } catch (_) {
    /* none */
  }
  pick(tabs.includes(kept) ? kept : tabs[0]);
  const follow = () => {
    const target =
      location.hash.length > 1 &&
      document.getElementById(location.hash.slice(1));
    const panel =
      target && target.closest && target.closest('[role="tabpanel"]');
    const tab =
      panel && tabs.find((x) => x.getAttribute("aria-controls") === panel.id);
    if (tab) pick(tab);
    else {
      const active = tabs.find((x) => x.getAttribute("aria-selected") === "true");
      if (active) showTab(active);
    }
  };
  window.addEventListener("hashchange", follow);
  window.addEventListener("resize", () => {
    const active = tabs.find((x) => x.getAttribute("aria-selected") === "true");
    if (active) showTab(active);
  });
  follow();
}
document.querySelectorAll("[data-tabs]").forEach(initTabs);

// --- what an update must carry (root/signing.py) ----------------------------------------------
// off, merged on GitHub, or signed releases with the owner's keys. The keys are root's: the page
// gets back only their names and types, and each Save replaces the list with what is in the box.
const sigEl = {
  form: document.getElementById("update-signing-form"),
  note: noteEl("update-signing-note"),
  label: document.getElementById("update-signers-label"),
  kept: noteEl("update-signers-kept"),
};
let sigWaiting = null;
const SIG_WORDS = {
  off: "from the branch, without a signature check",
  github: "merged on GitHub (signed by GitHub)",
  tags: "signed releases only",
};
function sigShowKeys() {
  sigEl.label.hidden = sigEl.form.elements.level.value !== "tags";
}
function drawSigning(sig, results) {
  if (!sigEl.form || !sig) return;
  if (sigWaiting) {
    const done = (results || []).find((result) => result.id === sigWaiting.id);
    if (done) {
      sigWaiting.done(done.ok, resultSaid(done));
      sigWaiting = null;
      if (done.ok) say(resultSaid(done), true, sigEl.note);
    }
  }
  // The keys are root's: the box below starts empty, and what is in it is sent with a Save.
  sigSec.fill({ level: sig.level, signers: sigSec.savedValue("signers") ?? "" });
  const says = document.getElementById("update-signing-says");
  if (says) says.textContent = SIG_WORDS[sig.level] || sig.level;
  sigShowKeys();
  sigEl.kept.textContent =
    sig.level === "tags" && sig.keys.length
      ? `Trusted now: ${sig.keys.map((k) => `${k.name} (${k.type}${k.comment ? `, ${k.comment}` : ""})`).join(", ")}. Saving replaces the list with the keys in the box above.`
      : sig.level === "github" && sig.owner
        ? `Now: ${SIG_WORDS[sig.level]}, in ${sig.owner}'s repositories only.`
        : `Now: ${SIG_WORDS[sig.level] || sig.level}.`;
}
sigEl.form.addEventListener("change", sigShowKeys);
const sigSec = AW.form(sigEl.form, {
  label: "Update signing",
  warn: (c, v) =>
    v.level === "off" ? "Updates install without a signature check." : null,
  save: async (c, v) => {
    if (v.level === "tags" && !v.signers.trim())
      throw new Error(
        "Signed releases need at least one key. Paste it in the box.",
      );
    const j = AW.job();
    j.id = (
      await postJSON("/admin/update", {
        action: "signing",
        level: v.level,
        signers: v.signers,
      })
    ).id;
    sigWaiting = j;
    setTimeout(loadUpdate, 1500);
    return j;
  },
});

// ---- All apps: one line per app, from what the other loaders already hold (the manifests, access,
// the librarian, the installer's add-ons, the web add-ons, the tiles). It edits nothing: each line
// leads to the app's own page. What no loader has answered for yet is said as unknown.
let invShow = "all";
const INV_KIND = {
  builtin: "Built-in app",
  app: "App bundle",
  addon: "Service add-on",
  local: "Web add-on",
};
const INV_OPENS = {
  public: "Access: guests",
  users: "Access: users",
  private: "Access: administrators",
  off: "Disabled",
};
function inventoryRows() {
  const manifests = AL.apps() || [];
  const access = new Map(((lastAccess || {}).apps || []).map((app) => [app.id, app]));
  const libApps = lastLibrary ? lastLibrary.apps || {} : null;
  const addons = new Map(
    ((lastAddons || {}).addons || []).map((addon) => [addon.id, addon]),
  );
  const local = lastLocal;
  const tileIds = tilesData ? new Set(tilesData.tiles.map((t) => t.id)) : null;
  const pages = new Set(AL.pages().map((page) => page.id));
  const rows = new Map();
  const add = (id, name, kind) => {
    if (!rows.has(id))
      rows.set(id, { id, name, kind, facts: [], attention: [] });
    return rows.get(id);
  };
  for (const m of manifests.filter((x) => !x.folder)) {
    const appAccess = access.get(m.id);
    const row = add(
      m.id,
      m.name,
      (appAccess && appAccess.kind) ||
        (m.addon ? "addon" : m.local ? "local" : m.updates ? "app" : "builtin"),
    );
    row.docs = docsOf(m);
  }
  for (const appAccess of access.values()) add(appAccess.id, appAccess.title, appAccess.kind);
  for (const addon of addons.values()) add(addon.id, addon.title, "addon");
  if (libApps)
    for (const [id, libApp] of Object.entries(libApps)) add(id, libApp.title, "app");
  const offered = local ? (local.catalogue || []).filter((c) => !c.added) : [];
  for (const c of offered) add(c.id, c.title, "local").offered = true;
  for (const row of rows.values()) {
    const appAccess = access.get(row.id);
    let state = "unknown";
    if (row.kind === "builtin") state = "builtin";
    else if (row.offered) state = "available";
    else if (row.kind === "addon") {
      const x = addons.get(row.id);
      if (x)
        state =
          x.added === null ? "unknown" : x.added ? "installed" : "available";
      if (x && x.added && x.active === false && !(appAccess && appAccess.mode === "off"))
        row.attention.push("Service not running");
    } else if (row.kind === "app" && libApps) {
      const lib = libApps[row.id];
      state = lib ? (lib.installed ? "installed" : "available") : "unknown";
      const st = (lastLibrary.status || {})[row.id] || {};
      if (st.install_result && !st.install_result.ok)
        row.attention.push("Install failed");
      if (st.error) row.attention.push("Update check failed");
      const target =
        lib && lib.pin && (st.follow || "pinned") === "pinned"
          ? st.pinned
          : st.latest;
      if (target && st.current && target.version !== st.current.version)
        row.attention.push("Newer build known");
    } else if (row.kind === "local" && local) {
      const x = (local.added || []).find((y) => y.id === row.id);
      state = x
        ? x.installed && x.installed.commit
          ? "installed"
          : "fetching"
        : "unknown";
      if (x && x.catalogue && x.catalogue.status === "held")
        row.attention.push("Consent required");
    }
    row.state = state;
    if (state !== "builtin")
      row.facts.push(
        {
          installed: "Installed",
          available: "Not installed",
          fetching: "Downloading",
          unknown: "Installation status unavailable",
        }[state],
      );
    if (appAccess) row.facts.push(INV_OPENS[appAccess.mode] || appAccess.mode);
    if (appAccess && appAccess.mode !== "off" && tileIds) {
      row.facts.push(
        !tileIds.has(row.id)
          ? "No home tile"
          : appAccess.visible && appAccess.visible !== "auto"
            ? `Visibility: ${SEEN_LABEL[appAccess.visible] || appAccess.visible}`
            : "Visibility: as its access",
      );
    }
    row.href = pages.has("page-app-" + row.id)
      ? "#page-app-" + row.id
      : row.kind === "local"
        ? row.offered
          ? "#local-catalogue"
          : "#local-added"
        : row.kind === "addon"
          ? "#addons"
          : "#apps";
  }
  // One line for an add-on group: the installed one named, or both offered, not one row each.
  const groups = new Map();
  for (const m of manifests) {
    if (!m.group || !rows.has(m.id)) continue;
    if (!groups.has(m.group)) groups.set(m.group, []);
    groups.get(m.group).push(m);
  }
  for (const members of groups.values()) {
    if (members.length < 2) continue;
    const rowsHere = members.map((m) => rows.get(m.id)).filter(Boolean);
    if (rowsHere.length < 2) continue;
    const first = rowsHere[0];
    const state = rowsHere.some((r) => r.state === "installed")
      ? "installed"
      : rowsHere.every((r) => r.state === "available")
        ? "available"
        : first.state;
    rows.set(first.id, {
      id: first.id,
      name: members[0].group_title || first.name,
      kind: "addon",
      state,
      facts: [`One of: ${rowsHere.map((r) => r.name).join(", ")}`],
      attention: [...new Set(rowsHere.flatMap((r) => r.attention))],
      href: "#addons",
      group: true,
    });
    for (const row of rowsHere.slice(1)) rows.delete(row.id);
  }
  return [...rows.values()];
}
// ---- Quick installer: apps, add-ons and their known books, one list, one Install ----------
let quickQueue = { items: [], settings: {}, running: false, waiting: false, current: null, results: [] };
let quickBusy = false;
const quickTicks = new Set();
function quickKind(row) {
  return row.kind === "app"
    ? "app"
    : row.kind === "addon"
      ? "addon"
      : "local";
}
function quickDocItem(doc) {
  return {
    kind: "book",
    id: doc.book,
    book: doc.book,
    title: doc.title,
    source: doc.source,
    size_mb: doc.size_mb,
  };
}
function quickKey(item) {
  return `${item.kind}:${item.id}`;
}
function quickSave(items) {
  return postJSON("/admin/queue", { action: "save", items });
}
function quickState(data) {
  const out = data && typeof data === "object" ? data : {};
  return {
    items: Array.isArray(out.items) ? out.items : [],
    settings: out.settings && typeof out.settings === "object" ? out.settings : {},
    running: !!out.running,
    waiting: !!out.waiting,
    current: out.current || null,
    results: Array.isArray(out.results) ? out.results : [],
  };
}
function quickChosen() {
  return new Map(quickQueue.items.map((item) => [quickKey(item), item]));
}
// One change to the queue, saved at once, then both the list and the queue redrawn: the buttons on the
// apps' lines say whether each item is in the queue, and the queue pane is the same list.
function quickChange(change) {
  const chosen = quickChosen();
  change(chosen);
  quickQueue.items = [...chosen.values()];
  // The redraw replaces the pressed button; keyboard focus goes back to its successor on the same line.
  const pressed = document.activeElement && document.activeElement.dataset ? document.activeElement.dataset.queueKey : null;
  quickSave(quickQueue.items).then((data) => {
    quickQueue = quickState(data);
    renderInventory();
    if (pressed) {
      const again = [...document.querySelectorAll("#inv-list [data-queue-key]")].find((b) => b.dataset.queueKey === pressed);
      if (again) again.focus();
    }
  });
}
function quickAddDocs(chosen, docs) {
  for (const doc of docs) {
    chosen.set(`book:${doc.book}`, quickDocItem(doc));
    if (docState(doc).kiwixReady === false)
      chosen.set("addon:wiki", { kind: "addon", id: "wiki", title: "Kiwix" });
  }
}
// An app's own button on its line, or one of its docs' beside it. A second press takes it back out.
function quickAddButton(item, text, label, add, cls = "") {
  const chosen = quickChosen().has(quickKey(item));
  const button = el("button", {
    type: "button",
    className: `chip${cls ? ` ${cls}` : ""}${chosen ? " on" : ""}`,
    textContent: chosen ? (item.kind === "book" ? text.replace(/: add to queue$/, ": in the queue") : "In the queue") : text,
  });
  button.setAttribute(
    "aria-label",
    `${label}: ${chosen ? "in the queue" : "add to queue"}`,
  );
  button.dataset.queueKey = quickKey(item);
  button.addEventListener("click", () =>
    quickChange((map) => {
      if (map.has(quickKey(item))) map.delete(quickKey(item));
      else {
        map.set(quickKey(item), item);
        if (add) add(map);
      }
    }),
  );
  return button;
}
function renderQuickInstaller() {
  const box = document.getElementById("quick-installer");
  if (!box || !AL.apps()) return;
  quickQueue = quickState(quickQueue);
  const selection = (document.getSelection && document.getSelection()) || null;
  const range =
    selection && selection.rangeCount ? selection.getRangeAt(0) : null;
  if (
    selection &&
    !selection.isCollapsed &&
    range &&
    ((range.intersectsNode && range.intersectsNode(box)) ||
      box.contains(range.commonAncestorContainer))
  )
    return;
  const known = quickQueue.items.reduce(
    (total, item) => total + (item.kind === "book" ? item.size_mb || 0 : 0),
    0,
  );
  const list = el("ol", { className: "quick-queue" });
  for (const item of quickQueue.items) {
    const out = el("button", { type: "button", className: "small", textContent: "Take out" });
    out.addEventListener("click", () =>
      quickChange((map) => map.delete(quickKey(item))),
    );
    const state = quickQueue.results.find((r) => quickKey(r.item) === quickKey(item));
    const line =
      quickQueue.current && quickKey(quickQueue.current) === quickKey(item)
        ? quickQueue.waiting
          ? "waiting for the librarian"
          : "running"
        : state
          ? state.ok
            ? "done"
            : `failed: ${state.message}`
          : item.consent && !quickTicks.has(quickKey(item))
            ? "waiting for your consent"
            : "waiting";
    const row = el(
      "li",
      { className: "quick-line" },
      el("span", { className: "setting-name", textContent: item.title }),
      el("span", {
        className: "setting-desc",
        textContent: ` ${item.kind === "book" ? `${item.size_mb || 0} MB` : "size read when it downloads"} · ${line}`,
      }),
      out,
    );
    if (item.consent) {
      const tick = el("input", { type: "checkbox", checked: quickTicks.has(quickKey(item)) });
      tick.addEventListener("change", () => {
        if (tick.checked) quickTicks.add(quickKey(item));
        else quickTicks.delete(quickKey(item));
        renderQuickInstaller();
      });
      row.append(el("label", { className: "setting" }, tick, el("span", { className: "setting-desc", textContent: ` ${item.consent}` })));
    }
    list.append(row);
  }
  const settings = quickQueue.settings || {};
  const docsWith = el("input", { type: "checkbox", checked: !!settings.docs_with_app });
  docsWith.addEventListener("change", () => {
    postJSON("/admin/queue", { action: "settings", docs_with_app: docsWith.checked, metered: !!settings.metered })
      .then((data) => {
        quickQueue = quickState(data);
        renderInventory();
      });
  });
  // A consent waits for its own tick, not the whole queue: the other items install now and it stays.
  const runnable = quickQueue.items.some((item) => !item.consent || quickTicks.has(quickKey(item)));
  const install = el("button", {
    type: "button",
    className: "action-btn primary",
    textContent: quickQueue.running ? "Installing…" : "Install queued",
    disabled: quickQueue.running || !quickQueue.items.length || !runnable,
  });
  install.addEventListener("click", () => {
    install.disabled = true;
    AW.setBusy(install, true);
    const ticks = {};
    for (const item of quickQueue.items) if (quickTicks.has(quickKey(item))) ticks[quickKey(item)] = true;
    postJSON("/admin/queue", { action: "install", ticks })
      .then((data) => {
        quickQueue = quickState(data);
        renderInventory();
        pollQuick();
      })
      .catch((error) => {
        say(error.message, false, document.getElementById("quick-installer"));
        install.disabled = false;
        AW.setBusy(install, false);
      });
  });
  AW.redrawIfChanged(box, JSON.stringify([quickQueue]), () => [
    el("h3", { textContent: "Quick installer" }),
    el("p", {
      className: "setting-desc",
      textContent:
        "Add apps and their known docs from the list, then press Install queued. Apps and add-ons go first, then the books, each as its own request.",
    }),
    el(
      "label",
      { className: "setting" },
      docsWith,
      el("span", { className: "setting-name", textContent: " Selecting an app also selects its docs" }),
    ),
    quickQueue.items.length
      ? el(
          "div",
          {},
          el("p", {
            className: "setting-desc",
            textContent: `${quickQueue.items.length} selected; ${known} MB of books known before download.`,
          }),
          list,
        )
      : el("p", { className: "setting-desc", textContent: "Nothing is in the queue." }),
    el("div", { className: "library-buttons" }, install),
  ]);
}
function pollQuick() {
  if (quickBusy) return;
  quickBusy = true;
  getJSON("/admin/queue")
    .then((data) => {
      quickQueue = quickState(data);
      renderInventory();
      if (data.running) setTimeout(pollQuick, 3000);
    })
    .catch(() => {})
    .finally(() => {
      quickBusy = false;
    });
}
getJSON("/admin/queue")
  .then((data) => {
    quickQueue = quickState(data);
    renderInventory();
    if (data.running) pollQuick();
  })
  .catch(() => {});

function renderInventory() {
  const list = document.getElementById("inv-list");
  if (!list || !AL.apps()) return;
  const q = document.getElementById("inv-q").value.trim().toLowerCase();
  const all = inventoryRows();
  renderQuickInstaller();
  const manifests = AL.apps();
  const want = (row) =>
    invShow === "all" ||
    row.state === invShow ||
    (invShow === "available" && row.state === "fetching") ||
    (invShow === "not-installed" && ["available", "fetching", "unknown"].includes(row.state));
  const shown = all.filter(
    (row) =>
      want(row) &&
      (!q || `${row.name} ${INV_KIND[row.kind]}`.toLowerCase().includes(q)),
  );
  list.replaceChildren(
    ...shown.map((row) => {
      const m = manifests.find((x) => x.id === row.id);
      // Only an app, add-on or web add-on that is not here gets the queue's buttons: the app's own, then
      // one per known doc (with its size) on the same line. Installed and built-in lines have none.
      const canQueue =
        !row.group &&
        ["app", "addon", "local"].includes(row.kind) &&
        row.state !== "installed" &&
        row.state !== "builtin";
      const actions = canQueue
        ? el(
            "span",
            { className: "inv-actions" },
            quickAddButton(
              { kind: quickKind(row), id: row.id, title: row.name },
              "Add to queue",
              row.name,
              (map) => {
                if (quickQueue.settings.docs_with_app)
                  quickAddDocs(map, docsOf(m));
              },
            ),
            ...docsOf(m).map((doc) =>
              quickAddButton(
                quickDocItem(doc),
                `${doc.title} (${doc.size_mb} MB): add to queue`,
                `${doc.title} (${doc.size_mb} MB)`,
                (map) => {
                  if (docState(doc).kiwixReady === false)
                    map.set("addon:wiki", {
                      kind: "addon",
                      id: "wiki",
                      title: "Kiwix",
                    });
                },
                "docs",
              ),
            ),
          )
        : null;
      return el(
        "li",
        { className: "inv-row" },
        el("a", { className: "inv-name", href: row.href, textContent: row.name }),
        el("span", {
          className: "inv-kind",
          textContent: INV_KIND[row.kind] || row.kind,
        }),
        actions,
        el(
          "span",
          { className: "inv-facts" },
          ...row.facts.map((t) =>
            el("span", { className: "inv-fact", textContent: t }),
          ),
          ...docsFacts({ docs: row.docs }).map((t) =>
            el("span", { className: "inv-fact", textContent: t }),
          ),
          ...row.attention.map((t) =>
            el("span", { className: "inv-fact bad", textContent: t }),
          ),
        ),
      );
    }),
  );
  document.getElementById("inv-note").textContent = shown.length
    ? `${shown.length} of ${all.length} shown.`
    : "Nothing matches.";
  fillHeadBlocks();
  document.querySelectorAll("[data-inv]").forEach((b) => {
    b.classList.toggle("active", b.dataset.inv === invShow);
    b.setAttribute("aria-pressed", String(b.dataset.inv === invShow));
  });
}
document.querySelectorAll("[data-inv]").forEach((b) =>
  b.addEventListener("click", () => {
    invShow = b.dataset.inv;
    renderInventory();
  }),
);
document.getElementById("inv-q").addEventListener("input", renderInventory);
AL.onBuild(renderInventory);
renderInventory(); // the menu may have been built before this script ran

// --- Housecall doctor -------------------------------------------------------------------
// A card image, a card in a reader, a folder, or this box's own files: the root helper reads it and writes
// control/housecall.json; this page shows the last report and can ask for another. Nothing is written to the
// target. It does not load on page open: the examination can be long, and the report is there when it is asked for.
const hc = {
  target: document.getElementById("housecall-target"),
  path: document.getElementById("housecall-path"),
  pathLabel: document.getElementById("housecall-path-label"),
  imageFirst: document.getElementById("housecall-image-first"),
  imageFirstLabel: document.getElementById("housecall-image-first-label"),
  imagePath: document.getElementById("housecall-image-first-path"),
  imagePathLabel: document.getElementById("housecall-image-first-path-label"),
  onOwnCard: document.getElementById("housecall-on-own-card"),
  onOwnCardLabel: document.getElementById("housecall-on-own-card-label"),
  manifest: document.getElementById("housecall-manifest"),
  manifestLabel: document.getElementById("housecall-manifest-label"),
  peerName: document.getElementById("housecall-peer-name"),
  peerHost: document.getElementById("housecall-peer-host"),
  peerUser: document.getElementById("housecall-peer-user"),
  peerPort: document.getElementById("housecall-peer-port"),
  pair: document.getElementById("housecall-pair"),
  pairNote: document.getElementById("housecall-pair-note"),
  dpkg: document.getElementById("housecall-dpkg"),
  git: document.getElementById("housecall-git"),
  scan: document.getElementById("housecall-scan"),
  stop: document.getElementById("housecall-stop"),
  note: document.getElementById("housecall-note"),
  when: document.getElementById("housecall-when"),
  findings: document.getElementById("housecall-findings"),
};
function hcPathState() {
  if (!hc.target) return;
  const whole = hc.target.value === "this-card" || hc.target.value === "card";
  const peer = hc.target.value === "peer";
  hc.path.disabled = whole;
  hc.pathLabel.hidden = whole; // this box's own files: there is no path to give
  hc.path.placeholder =
    { image: "/path/to/card.img", device: "/dev/sda", root: "/mnt/card", peer: "the other box's name" }[
      hc.target.value
    ] || "";
  const card = hc.target.value === "device";
  const first = card && hc.imageFirst.checked;
  hc.imageFirstLabel.hidden = !card;
  hc.imagePathLabel.hidden = !first;
  hc.onOwnCardLabel.hidden = !first;
  hc.imagePath.disabled = !first;
  hc.onOwnCard.disabled = !first;
  hc.manifestLabel.hidden = whole || peer;
  hc.manifest.disabled = whole || peer;
  hc.dpkg.disabled = peer || hc.target.value === "card";
  hc.git.disabled = peer || hc.target.value === "card";
}
function hcRender(report) {
  if (!report) return;
  hc.when.textContent = report.at ? new Date(report.at * 1000).toLocaleString() : "";
  const rows = (report.findings || []).map((f, i) => {
    const controls = (f.actions || [])
      .filter((a) => a.choice === "housecall-restore" || String(a.choice).startsWith("housecall-unpair:"))
      .map((a) =>
        el("button", {
          type: "button",
          className: "action-btn",
          dataset: { wait: `housecall:${f.id || i}:${a.choice}` },
          textContent: said(a.label),
          onclick: (event) =>
            String(a.choice).startsWith("housecall-unpair:")
              ? hcUnpair(a, event.currentTarget)
              : hcRestore(a, event.currentTarget),
        }),
      );
    return findingRow({
      id: `housecall-${i}`,
      state: f.status,
      title: said(f.title),
      detail: said(f.summary),
      why: said(f.why),
      notes: (f.notes || []).map(said),
      evidence: f.evidence || [],
      commands: f.commands || [],
      controls,
    });
  });
  hc.findings.replaceChildren(...rows);
}
// A damaged file's Restore button asks first, then the root helper puts it back; the report is drawn again.
async function hcRestore(act, button) {
  if (act.confirm && !(await AW.confirmHere(said(act.confirm), { anchor: button, label: said(act.label) }))) return;
  hc.note.hidden = false;
  hc.note.textContent = "Restoring…";
  try {
    await postJSON("/admin/housecall", { action: "restore", path: act.path, kind: act.kind });
    const data = await getJSON("/admin/housecall");
    if (data && data.report) hcRender(data.report);
    hc.note.hidden = true;
  } catch (err) {
    hc.note.textContent = err && err.message ? err.message : "The file could not be restored.";
  }
}
// Remove a paired box: the entry and the files this box made for it; the other box's line is the owner's to remove.
// The root helper does it, so its own answer (removed, or no such box) replaces the note when it comes.
async function hcUnpair(act, button) {
  const name = String(act.choice).slice("housecall-unpair:".length);
  if (act.confirm && !(await AW.confirmHere(said(act.confirm), { anchor: button, label: said(act.label) }))) return;
  hc.note.hidden = false;
  hc.note.textContent = "Removing the pairing…";
  try {
    waitingFor = { id: (await postJSON("/admin/housecall", { action: "unpair", name })).id, at: hc.note };
    loadBox();
  } catch (err) {
    hc.note.textContent = err && err.message ? err.message : "The pairing could not be removed.";
  }
}
// The examination runs in a unit of its own and can take half an hour or more (an image took 32.5 min on the Pi):
// its running report is shown, with Stop, until the finished one replaces it.
async function hcWait(previous) {
  for (let polls = 0; ; polls++) {
    await new Promise((resolve) => setTimeout(resolve, polls ? 5000 : 1500));
    const data = await getJSON("/admin/housecall");
    const report = data && data.report;
    if (!report || (report.at || 0) < previous) continue;
    hcRender(report);
    hc.stop.hidden = !report.running;
    hc.scan.disabled = Boolean(report.running);
    if (!report.running) {
      hc.note.hidden = true;
      return;
    }
    hc.note.textContent = "Examining, in the background. Its report shows here when it ends.";
  }
}
if (hc.scan) {
  hc.target.addEventListener("change", hcPathState);
  hc.imageFirst.addEventListener("change", hcPathState);
  hcPathState();
  hc.scan.addEventListener("click", async () => {
    const body = {
      action: "scan",
      target: hc.target.value,
      path: hc.path.value.trim(),
      dpkg: !hc.dpkg.disabled && hc.dpkg.checked,
      git_tree: !hc.git.disabled && hc.git.checked,
      manifest: hc.manifest.disabled ? "" : hc.manifest.value.trim(),
    };
    if (body.target === "device" && hc.imageFirst.checked) {
      body.image_first = hc.imagePath.value.trim();
      body.on_own_card = hc.onOwnCard.checked;
      if (!body.image_first) {
        hc.note.hidden = false;
        hc.note.textContent = "Give the file the card is imaged to.";
        return;
      }
    }
    if (body.target !== "this-card" && body.target !== "card" && !body.path) {
      hc.note.hidden = false;
      hc.note.textContent = "Give the path the doctor examines.";
      return;
    }
    let previous = 0;
    try {
      const before = await getJSON("/admin/housecall");
      previous = (before && before.report && before.report.at) || 0;
    } catch (err) {
      previous = 0;
    }
    hc.note.hidden = false;
    hc.note.textContent = "Examining…";
    try {
      await postJSON("/admin/housecall", body);
      await hcWait(previous);
    } catch (err) {
      hc.note.textContent = err && err.message ? err.message : "The doctor could not start.";
      hc.scan.disabled = false;
      hc.stop.hidden = true;
    }
  });
  hc.pair.addEventListener("click", async () => {
    hc.pairNote.hidden = false;
    hc.pairNote.textContent = "Pairing…";
    try {
      // The root helper makes the key and scans the host, so its own answer (the line to paste, or why not)
      // replaces the note when it comes.
      waitingFor = {
        id: (
          await postJSON("/admin/housecall", {
            action: "pair",
            name: hc.peerName.value.trim(),
            host: hc.peerHost.value.trim(),
            user: hc.peerUser.value.trim() || "root",
            port: Number(hc.peerPort.value) || 22,
          })
        ).id,
        at: hc.pairNote,
      };
      loadBox();
    } catch (err) {
      hc.pairNote.textContent = err && err.message ? err.message : "The box could not be paired.";
    }
  });
  hc.stop.addEventListener("click", async () => {
    try {
      await postJSON("/admin/housecall", { action: "stop" });
    } catch (err) {
      hc.note.hidden = false;
      hc.note.textContent = err && err.message ? err.message : "The doctor could not be stopped.";
    }
  });
}
