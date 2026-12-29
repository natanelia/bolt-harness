(() => {
  "use strict";

  // Keep the artwork visible at the top. Scrolling adds a contrast layer under the same links.
  const header = document.querySelector(".site-header");
  const background = () => header.classList.toggle("raised", window.scrollY > 24);
  background();
  window.addEventListener("scroll", background, {passive: true});

  // Only real release links in the platform list can become the primary download.
  const links = Array.from(document.querySelectorAll(".systems a[data-os][download]"));
  const button = document.getElementById("choose");
  const primary = document.getElementById("download-now");
  const menu = document.getElementById("platform-list");
  const group = primary.parentElement;
  const platform = navigator.userAgentData?.platform || navigator.platform || "";
  const device = /Android|iPhone|iPad|iPod/.test(navigator.userAgent) ||
    (/Mac/.test(platform) && navigator.maxTouchPoints > 1);
  const os = /mac/i.test(platform) ? "macOS" : /win/i.test(platform) ? "Windows" :
    /linux/i.test(platform) ? "Linux" : null;

  function selectPlatform(link) {
    const system = link.dataset.os;
    const chip = link.textContent.trim();
    primary.href = link.getAttribute("href");
    primary.setAttribute("download", "");
    primary.setAttribute("aria-label", "Download Bolt for " + system + " · " + chip);
    primary.title = system + " · " + chip;
    document.querySelector("#preview-build span").textContent = " · " + chip;
    primary.querySelector("span").textContent = "Download for " + system;
    primary.querySelector("svg").classList.add("plat");
    primary.querySelector("use").setAttribute("href", "#" + system.toLowerCase());
  }
  const matches = links.filter(link => link.dataset.os === os);
  // User-Agent Client Hints often strip the architecture from the OS name.
  const arm = /arm64|aarch64/i.test([platform, navigator.platform, navigator.userAgent].join(" "));
  if (!device && matches.length) {
    selectPlatform(matches.find(link => arm === /arm64/i.test(link.textContent)) || matches[0]);
  } else {
    primary.querySelector("span").textContent = "Downloads";
  }
  const choices = links.map(link => {
    const item = link.cloneNode(false);
    const icon = link.parentElement.querySelector("h3 svg").cloneNode(true);
    const chip = document.createElement("span");
    chip.textContent = link.textContent.trim();
    item.append(icon, link.dataset.os, chip);
    menu.append(item);
    return item;
  });
  function showList(open, focus = false) {
    button.setAttribute("aria-expanded", String(open));
    menu.hidden = !open;
    if (open && focus) choices[0].focus();
  }
  button.hidden = false;
  button.addEventListener("click", event => showList(menu.hidden, event.detail === 0));
  group.addEventListener("keydown", event => {
    if (event.key === "Escape" && !menu.hidden) {
      event.preventDefault();
      showList(false);
      button.focus();
    } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const n = choices.length;
      const selected = choices.indexOf(document.activeElement);
      showList(true);
      const next = event.key === "ArrowDown" ? selected + 1 : (selected < 0 ? n : selected) - 1;
      choices[(n + next) % n].focus();
    }
  });
  menu.addEventListener("click", event => {
    const item = event.target.closest("a");
    if (item) {
      selectPlatform(item);
      showList(false);
      button.focus({preventScroll:true});
    }
  });
  for (const event of ["click", "focusin"]) {
    document.addEventListener(event, e => {
      if (!group.contains(e.target)) showList(false);
    });
  }

  // Assemble one valid TUI command from known fields and the sample repair.
  // This preview never reads the visitor's terminal, clipboard or preferences.
  const preview = document.querySelector(".bar-preview");
  function showBar() {
    const fields = Array.from(preview.querySelectorAll("input:checked"));
    preview.querySelector("#bar-command").textContent =
      ["/statusline", "provider", ...fields.map(field => field.value)].join(" ");
    preview.querySelector("output").value =
      ["Local", ...fields.map(field => field.dataset.sample)].join(" · ");
  }
  preview.addEventListener("change", showBar);
  showBar();
  preview.hidden = false;

  // Plain links and visible panels still work without JavaScript.
  function wireTabs(list, initial, onSelect) {
    const tabs = Array.from(list.children);
    const panels = tabs.map(tab => document.querySelector(tab.hash));
    list.setAttribute("role", "tablist");
    function select(index, focus = false) {
      tabs.forEach((tab, i) => {
        tab.setAttribute("aria-selected", String(i === index));
        tab.tabIndex = i === index ? 0 : -1;
        panels[i].hidden = i !== index;
      });
      onSelect?.(panels[index]);
      if (focus) {
        tabs[index].focus({preventScroll: true});
        list.scrollIntoView({block: "nearest"});
      }
    }
    tabs.forEach((tab, index) => {
      tab.setAttribute("role", "tab");
      tab.setAttribute("aria-controls", panels[index].id);
      panels[index].setAttribute("role", "tabpanel");
      panels[index].setAttribute("aria-labelledby", tab.id);
      panels[index].tabIndex = 0;
      tab.addEventListener("click", event => {
        if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
        event.preventDefault();
        select(index);
      });
    });
    list.addEventListener("keydown", event => {
      const active = tabs.indexOf(event.target);
      if (active < 0 || event.metaKey || event.ctrlKey || event.altKey) return;
      const count = tabs.length;
      const previous = (active + count - 1) % count;
      const next = (active + 1) % count;
      const positions = {ArrowLeft:previous, ArrowRight:next, Home:0, End:count-1, " ":active};
      if (list.getAttribute("aria-orientation") === "vertical") {
        positions.ArrowUp = previous;
        positions.ArrowDown = next;
      }
      if (Object.hasOwn(positions, event.key)) {
        event.preventDefault();
        select(positions[event.key], true);
      }
    });
    function visit() {
      const index = tabs.findIndex(tab => tab.hash === location.hash);
      if (index >= 0) {
        select(index);
        list.scrollIntoView({block: "nearest"});
      }
    }
    select(initial);
    visit();
    window.addEventListener("hashchange", visit);
    return select;
  }

  const steps = document.querySelector(".stops");
  const narrow = matchMedia("(max-width: 820px)");
  const direction = () => steps.setAttribute("aria-orientation", narrow.matches ? "horizontal" : "vertical");
  direction();
  narrow.addEventListener?.("change", direction);
  const example = wireTabs(steps, 0, panel => {
    document.querySelector(".t-bar span").textContent = "~/" + panel.dataset.project;
  });
  document.querySelectorAll(".advance").forEach(next => {
    next.hidden = false;
    next.addEventListener("click", () => example(Number(next.dataset.next), true));
  });
  document.querySelector(".sample").addEventListener("click", () => example(0));
  wireTabs(document.querySelector(".screen-tabs"), 1);
  function visitTools() {
    if (location.hash === "#tools") document.getElementById("tools").open = true;
  }
  visitTools();
  window.addEventListener("hashchange", visitTools);
})();

function showBedrockHelp() {
  if (location.hash === "#bedrock") document.getElementById("bedrock").open = true;
}
showBedrockHelp();
window.addEventListener("hashchange", showBedrockHelp);
