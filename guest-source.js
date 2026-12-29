"use strict";
(() => {
  const get = document.getElementById("get");
  const note = document.getElementById("note");
  const ready = document.getElementById("ready");
  const label = get.textContent;
  if (!window.isSecureContext || typeof crypto === "undefined" || !crypto.subtle ||
      typeof AbortController !== "function" || typeof fetch !== "function") {
    note.textContent = "Use the manual download below in this browser.";
    return;
  }
  get.hidden = false;
  let active, url;
  async function sum(buf) {
    const digest = await crypto.subtle.digest("SHA-256",buf);
    return Array.from(new Uint8Array(digest),v=>v.toString(16).padStart(2,"0")).join("");
  }
  get.addEventListener("click", async () => {
    if (url) return ready.click();
    if (active) return active.abort();
    active = new AbortController();
    const {signal} = active;
    get.textContent = "Cancel download";
    try {
      const archive = new Uint8Array(guest.bytes);
      let offset = 0;
      for (const [index,part] of guest.parts.entries()) {
        note.textContent = "Getting part " + (index+1) + " of " + guest.parts.length + "…";
        const res = await fetch(part.url, {mode:"same-origin", redirect:"error",signal});
        if (!res.ok) throw new Error();
        const bytes = await res.arrayBuffer();
        if (bytes.byteLength!==part.size || await sum(bytes)!==part.sha256) throw new Error();
        archive.set(new Uint8Array(bytes),offset);
        offset += bytes.byteLength;
      }
      note.textContent = "Checking the complete archive…";
      if (offset!==guest.bytes || await sum(archive)!==guest.sha256) throw new Error();
      if (signal.aborted) throw new Error();
      url = URL.createObjectURL(new Blob([archive],{type:guest.name.endsWith(".zip") ? "application/zip" : "application/gzip"}));
      ready.href = url;
      ready.download = guest.name;
      ready.hidden = false;
      note.textContent = "SHA-256 matched. If prompted, choose where to save the file.";
      get.hidden = true;
      ready.click();
    } catch {
      note.textContent = signal.aborted ? "Download cancelled." : "Download or verification failed. Retry or use the parts below.";
    } finally {
      active=null;
      get.textContent=label;
    }
  });
})();
