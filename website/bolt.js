"use strict";

const byId = id => document.getElementById(id);

const menu = document.querySelector(".menu-toggle");
const nav = byId("nav");
function setNavigation(open) {
  if (menu.getAttribute("aria-expanded") === String(open)) return;
  menu.setAttribute("aria-expanded", String(open));
  menu.setAttribute("aria-label", open ? "Close navigation" : "Open navigation");
  menu.querySelector("use").setAttribute("href", open ? "#cross" : "#menu");
}
menu.addEventListener("click", event => {
  const open = menu.getAttribute("aria-expanded") !== "true";
  setNavigation(open);
  if (open && event.detail === 0) nav.querySelector("a").focus();
});
document.addEventListener("click", e => {
  if (!menu.contains(e.target)) setNavigation(false);
});
document.addEventListener("focusin", e => {
  if (!nav.contains(e.target) && !menu.contains(e.target)) setNavigation(false);
});
document.addEventListener("keydown", e => {
  if (e.key === "Escape" && menu.getAttribute("aria-expanded") === "true") {
    setNavigation(false);
    menu.focus();
  }
});

/* Fixed examples and unified diffs from tests/fixtures/lanes. This small
   simulation never executes a patch or calls a model. */
const examples = [
  { label: "Remove B and preserve A → C",
    links: [["A","B"],["A","C"],["B","A"]], removed: ["B"],
    expected: [["A","C"]] },
  { label: "Remove nothing",
    links: [["A","B"],["A","C"],["B","A"]], removed: [],
    expected: [["A","B"],["A","C"],["B","A"]] },
  { label: "Outgoing link and self-loop",
    links: [["B","B"],["B","C"]], removed: ["B"],
    expected: [] },
  { label: "Remove several lanes",
    links: [["west","east"],["north","west"],["south","north"],["south","south"]], removed: ["west","east"],
    expected: [["south","north"],["south","south"]] },
  { label: "Preserve order and duplicates",
    links: [["C","A"],["A","C"],["A","B"],["C","A"]], removed: ["B","B"],
    expected: [["C","A"],["A","C"],["C","A"]] },
  { label: "Empty map",
    links: [], removed: ["B"],
    expected: [] }
];
const patches = {
  clear: `--- a/graph.py
+++ b/graph.py
@@ -4,4 +4,4 @@
 def remove_lanes(links, removed):
     """Keep the remaining connections in order. Preserve the previous snapshot."""
     gone = set(removed)
-    return [edge for edge in links if edge[0] not in gone]
+    return []
`,
  mutate: `--- a/graph.py
+++ b/graph.py
@@ -4,4 +4,5 @@
 def remove_lanes(links, removed):
     """Keep the remaining connections in order. Preserve the previous snapshot."""
     gone = set(removed)
-    return [edge for edge in links if edge[0] not in gone]
+    links[:] = [edge for edge in links if edge[0] not in gone and edge[1] not in gone]
+    return links
`,
  correct: `--- a/graph.py
+++ b/graph.py
@@ -4,4 +4,4 @@
 def remove_lanes(links, removed):
     """Keep the remaining connections in order. Preserve the previous snapshot."""
     gone = set(removed)
-    return [edge for edge in links if edge[0] not in gone]
+    return [edge for edge in links if edge[0] not in gone and edge[1] not in gone]
`
};
const explanations = {
  clear: "Clearing every link removes B, but it also deletes the valid connection from A to C.",
  mutate: "The result looks right. Editing the list in place also changes the original map.",
  correct: "Filtering both ends leaves only A → C. The original map still has all three links."
};

function inspectExample({ label, links, removed, expected }, variant) {
  const kept = variant === "clear" ? [] :
    links.filter(([from, to]) => !removed.includes(from) && !removed.includes(to));
  const correctLinks = JSON.stringify(kept) === JSON.stringify(expected);
  const changedInput = variant === "mutate" && kept.length !== links.length;
  const returned = kept.map(pair => pair.join("\u00a0→\u00a0")).join(", ") || "No links";
  const preserved = changedInput ? "Original map changed." : "Original intact.";
  const error = "Expected " + expected.map(pair => pair.join("\u00a0→\u00a0")).join(", ") + ".";
  const detail = returned + ". " + (correctLinks ? preserved : error);
  const pass = correctLinks && !changedInput;

  const row = document.createElement("tr");
  const heading = document.createElement("th");
  heading.scope = "row";
  heading.textContent = label;
  row.append(heading);
  row.insertCell().textContent = pass ? "Pass" : "Fail";
  row.insertCell().textContent = detail;
  row.classList.toggle("failed", !pass);
  return row;
}

// Keep each option intact when long commands wrap on narrow screens.
function showCommand(id, command) {
  const pieces = command.split(/(--[a-z-]+)/g).map((text, index) => {
    if (index % 2 === 0) return text;
    const option = document.createElement("span");
    option.textContent = text;
    return option;
  });
  byId(id).replaceChildren(...pieces);
}

function comparePatches() {
  const choice = document.querySelector("[name=patch-choice]:checked").value;
  const rows = examples.map(example => inspectExample(example, choice));
  const passed = rows.filter(row => !row.classList.contains("failed")).length;
  const verified = passed === rows.length;
  const additions = patches[choice].trimEnd().split("\n").filter(line => line.startsWith("+ "));
  byId("workspace").dataset.variant = choice;
  byId("added").replaceChildren(...additions.map((addition, index) => {
    const line = document.createElement("span");
    line.textContent = addition + (index < additions.length - 1 ? "\n" : "");
    return line;
  }));
  byId("cases").replaceChildren(...rows);
  showCommand("replay", "./bh check --base tests/fixtures/lanes --file graph.py " +
    "--contract tests/fixtures/lanes/acceptance.json --patch tests/fixtures/lanes/" + choice + ".patch --timeout 180");
  byId("verdict").querySelector("span").textContent =
    (verified ? "Verified" : "Rejected") + " · " + passed + " of " + rows.length + " passed";
  byId("verdict").querySelector("use").setAttribute("href", verified ? "#check" : "#cross");
  byId("reason").textContent = explanations[choice];
}
document.querySelector(".variants").addEventListener("change", comparePatches);

function updateShell() {
  const windows = document.querySelector("[name=shell]:checked").value === "windows";
  const bh = windows ? ".\\bh.exe" : "./bh";
  byId("doctor").textContent = bh + " doctor";
  showCommand("read", bh + " read graph.py --base tests/fixtures/lanes --lines 4-7");
  byId("login").textContent = bh + " login";
  byId("start").textContent = bh;
}
document.querySelector(".shells").addEventListener("change", updateShell);
// Render before the hero image loads. History navigation can restore radios.
comparePatches();
updateShell();
showCommand("build", byId("build").textContent);
window.addEventListener("pageshow", () => {
  if (byId("workspace").dataset.variant !== document.querySelector("[name=patch-choice]:checked").value) {
    comparePatches();
  }
  updateShell();
});

const manual = byId("copy-manually");
async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    // file:// and restricted browsers may not expose the Clipboard API.
    const field = manual.querySelector("textarea");
    field.value = text;
    if (typeof manual.showModal === "function") manual.showModal();
    else manual.setAttribute("open", "");
    field.focus();
    field.select();
    return false;
  }
}

for (const button of document.querySelectorAll("[data-copy]")) {
  const use = button.querySelector("use");
  const label = button.querySelector("span");
  const initial = label.textContent;
  let timer;
  function reset() {
    clearTimeout(timer);
    delete button.dataset.status;
    use.setAttribute("href", "#copy");
    label.textContent = initial;
  }
  button.addEventListener("click", async () => {
    reset();
    const id = button.dataset.copy;
    const text = id === "patch" ? patches[byId("workspace").dataset.variant] : byId(id).textContent;
    byId("notification").textContent = "";
    if (await copyText(text)) {
      button.dataset.status = "success";
      use.setAttribute("href", "#check");
      label.textContent = "Copied";
      byId("notification").textContent = "Copied to clipboard";
      timer = setTimeout(reset, 1600);
    }
  });
  document.addEventListener("change", reset);
}

// Keep the download list in the document if scripting or native dialogs
// are unavailable. Deep links from the measurement page work either way.
const downloads = byId("download");
const picker = document.createElement("dialog");
if (typeof picker.showModal === "function") {
  picker.className = "picker";
  picker.setAttribute("aria-labelledby", "download-heading");
  downloads.before(picker);
  picker.append(downloads);
  for (const link of document.querySelectorAll('a[href="#download"]')) {
    link.setAttribute("aria-haspopup", "dialog");
    link.addEventListener("click", event => {
      if (event.shiftKey || event.altKey || event.ctrlKey || event.metaKey) return;
      event.preventDefault();
      picker.showModal();
    });
  }
  for (const dialog of [picker, manual]) {
    dialog.addEventListener("click", event => {
      if (event.target !== dialog) return;
      const rect = dialog.getBoundingClientRect();
      if (event.clientX < rect.left || event.clientX > rect.right ||
          event.clientY < rect.top || event.clientY > rect.bottom) dialog.close();
    });
  }
  downloads.querySelector('a[href="#quickstart"]').addEventListener("click", () => picker.close());
  picker.addEventListener("close", () => {
    if (location.hash === "#download") {
      history.replaceState(history.state, "", location.href.split("#")[0]);
    }
  });
}
document.querySelector('a[href="#guest"]').addEventListener("click", () => {
  byId("guest").open = true;
});
function handleAnchor() {
  if (picker.isConnected && !picker.open && location.hash === "#download") picker.showModal();
  if (picker.open && location.hash !== "#download") picker.close();
  if (location.hash === "#guest") byId("guest").open = true;
}
window.addEventListener("hashchange", handleAnchor);
handleAnchor();
