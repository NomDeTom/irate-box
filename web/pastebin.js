// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 NomDeTom
// The Notepad page's Paste bin mode: a toggle at the top switches between the shared
// notepad and expiring, read-only paste links. #paste opens the create form, and
// #paste=<id> opens that paste's read-only view.
(() => {
  const title = document.getElementById("page-title");
  const heading = document.getElementById("page-heading");
  const subtitle = document.getElementById("page-subtitle");
  const noteButton = document.getElementById("mode-notepad");
  const pasteButton = document.getElementById("mode-pastebin");
  const noteMode = document.getElementById("notepad-mode");
  const pasteMode = document.getElementById("pastebin-mode");
  const createView = document.getElementById("paste-create");
  const readView = document.getElementById("paste-read");
  const pasteText = document.getElementById("paste-text");
  const createButton = document.getElementById("paste-create-btn");
  const createState = document.getElementById("paste-state");
  const meta = document.getElementById("paste-meta");
  const urlLine = document.getElementById("paste-url");
  const copyButton = document.getElementById("paste-copy");
  const copyLinkButton = document.getElementById("paste-copy-link");
  const newButton = document.getElementById("paste-new");
  const copyState = document.getElementById("paste-copy-state");
  const pasteBody = document.getElementById("paste-body");
  const message = document.getElementById("paste-message");
  if (!noteButton || !pasteButton) return;

  const ID_RE = /^[A-Za-z0-9_-]{1,64}$/;
  // TODO(i18n): the page title, heading and subtitle set from script need catalogue IDs.
  const WORDS = {
    notepad: {
      title: "Notepad · Hub",
      heading: "📝 Notepad",
      subtitle: "A shared page of words for everyone on the box. Everyone who can open this page sees and can change it.",
    },
    pastebin: {
      title: "Paste bin · Hub",
      heading: "📋 Paste bin",
      subtitle: "Share a config, a log or a command. Each paste gets its own link that expires after a time.",
    },
  };
  let loadSeq = 0;
  let creating = false;

  // TODO(i18n): the expiry duration units and expiry line are built from script.
  const uptime = (seconds) => {
    const total = Math.max(0, Math.round(Number(seconds) || 0));
    const hours = Math.floor(total / 3600);
    const minutes = Math.floor((total % 3600) / 60);
    if (hours && minutes) return `${hours} h ${minutes} m`;
    if (hours) return `${hours} h`;
    if (minutes) return `${minutes} m`;
    return `${total} s`;
  };

  const setMessage = (text) => {
    message.textContent = text || "";
    message.hidden = !text;
  };

  function hashTarget() {
    const hash = location.hash || "";
    if (hash === "#paste" || hash === "#pastebin") return { paste: true, id: "" };
    if (hash.startsWith("#paste=")) {
      let id = hash.slice("#paste=".length);
      try {
        id = decodeURIComponent(id);
      } catch (_) {
        /* an invalid escape is simply not a paste id */
      }
      return { paste: true, id };
    }
    return { paste: false, id: "" };
  }

  function setMode(paste) {
    noteButton.classList.toggle("selected", !paste);
    pasteButton.classList.toggle("selected", paste);
    noteButton.setAttribute("aria-checked", String(!paste));
    pasteButton.setAttribute("aria-checked", String(paste));
    noteMode.hidden = paste;
    pasteMode.hidden = !paste;
    const words = WORDS[paste ? "pastebin" : "notepad"];
    title.textContent = words.title;
    heading.textContent = words.heading;
    subtitle.textContent = words.subtitle;
  }

  function updateCreate() {
    const ready = !!pasteText.value.trim();
    createButton.disabled = creating || !ready;
    if (!creating) {
      // TODO(i18n): the create-form status messages set from script need catalogue IDs.
      createState.textContent = ready
        ? "Paste bin: create a link to share text."
        : "Type some text to create a link.";
    }
  }

  function showCreate() {
    readView.hidden = true;
    createView.hidden = false;
    setMessage("");
    meta.textContent = "";
    urlLine.textContent = "";
    copyState.textContent = "";
    pasteBody.textContent = "";
    updateCreate();
  }

  function showRead() {
    createView.hidden = true;
    readView.hidden = false;
    setMessage("");
    copyState.textContent = "";
  }

  function showError(text) {
    createView.hidden = true;
    readView.hidden = true;
    setMessage(text);
  }

  async function loadPaste(id) {
    const seq = ++loadSeq;
    showRead();
    if (!ID_RE.test(id)) {
      // TODO(i18n): the missing/invalid paste message set from script needs a catalogue ID.
      showError("Paste not found. It has expired or was removed.");
      return;
    }
    // TODO(i18n): the reading status set from script needs a catalogue ID.
    meta.textContent = "Reading the paste…";
    urlLine.textContent = "";
    pasteBody.textContent = "";
    try {
      const response = await fetch(`/api/v2/pastebin/${encodeURIComponent(id)}`);
      const data = await response.json().catch(() => ({}));
      if (seq !== loadSeq) return;
      if (!response.ok) {
        // TODO(i18n): the read-failure message set from script needs a catalogue ID.
        showError(typeof data.error === "string" ? data.error : `Could not read the paste (${response.status}).`);
        return;
      }
      const ttlHours = Math.round((Number(data.ttl) || 0) / 3600);
      // TODO(i18n): the expiry line set from script needs catalogue IDs and plural rules.
      meta.textContent = `Expires in ${uptime(data.expires_in)} of box uptime · Kept for ${ttlHours} ${ttlHours === 1 ? "hour" : "hours"} of powered-on time.`;
      const link = document.createElement("a");
      link.href = `/notepad.html#paste=${encodeURIComponent(id)}`;
      link.textContent = new URL(link.getAttribute("href"), location.origin).href;
      urlLine.replaceChildren(link);
      pasteBody.textContent = typeof data.text === "string" ? data.text : "";
    } catch (error) {
      // TODO(i18n): the no-answer message set from script needs a catalogue ID.
      if (seq === loadSeq) showError(`The box did not answer: ${error.message}`);
    }
  }

  function apply() {
    const target = hashTarget();
    setMode(target.paste);
    if (!target.paste) {
      loadSeq++;
      setMessage("");
      return;
    }
    if (target.id) loadPaste(target.id);
    else {
      loadSeq++;
      showCreate();
    }
  }

  async function createPaste() {
    if (creating || !pasteText.value.trim()) {
      updateCreate();
      return;
    }
    creating = true;
    createButton.disabled = true;
    // TODO(i18n): the creating status set from script needs a catalogue ID.
    createState.textContent = "Creating the link…";
    try {
      const response = await fetch("/api/v2/pastebin/", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: pasteText.value }),
      });
      const data = await response.json().catch(() => ({}));
      // TODO(i18n): the create-failure messages set from script need catalogue IDs.
      if (!response.ok) throw new Error(typeof data.error === "string" ? data.error : `the box answered ${response.status}`);
      if (typeof data.id !== "string" || !ID_RE.test(data.id)) throw new Error("the box did not return a paste link");
      pasteText.value = "";
      creating = false;
      updateCreate();
      location.hash = `paste=${encodeURIComponent(data.id)}`;
    } catch (error) {
      creating = false;
      updateCreate();
      // TODO(i18n): the not-created message set from script needs a catalogue ID.
      createState.textContent = `Not created: ${error.message}`;
    }
  }

  async function copyText(text, node) {
    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      try {
        await navigator.clipboard.writeText(text);
        return true;
      } catch (_) {
        /* plain HTTP: fall through to selecting the text */
      }
    }
    try {
      const selection = window.getSelection ? window.getSelection() : null;
      if (node && selection && document.createRange) {
        const range = document.createRange();
        range.selectNodeContents(node);
        selection.removeAllRanges();
        selection.addRange(range);
      }
      const ok = typeof document.execCommand === "function" && document.execCommand("copy");
      if (node && selection) selection.removeAllRanges();
      return !!ok;
    } catch (_) {
      return false;
    }
  }

  noteButton.addEventListener("click", () => {
    if (location.hash === "#notepad" || !location.hash) apply();
    else location.hash = "notepad";
  });
  pasteButton.addEventListener("click", () => {
    if (location.hash === "#paste") apply();
    else location.hash = "paste";
  });
  pasteText.addEventListener("input", updateCreate);
  createButton.addEventListener("click", createPaste);
  newButton.addEventListener("click", () => {
    location.hash = "paste";
  });
  copyButton.addEventListener("click", async () => {
    const ok = await copyText(pasteBody.textContent, pasteBody);
    // TODO(i18n): the copy result messages set from script need catalogue IDs.
    copyState.textContent = ok ? "Copied." : "Could not copy. Select the text and copy it.";
  });
  copyLinkButton.addEventListener("click", async () => {
    const link = urlLine.querySelector("a");
    if (!link) {
      // TODO(i18n): the copy-link failure message set from script needs a catalogue ID.
      copyState.textContent = "Could not copy the link.";
      return;
    }
    const ok = await copyText(link.href, link);
    // TODO(i18n): the copy-link result messages set from script need catalogue IDs.
    copyState.textContent = ok ? "Link copied." : "Could not copy the link.";
  });
  window.addEventListener("hashchange", apply);
  apply();
})();
