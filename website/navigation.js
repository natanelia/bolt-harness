(() => {
  "use strict";
  const menu = document.querySelector(".menu-toggle");
  const nav = document.getElementById("nav");
  function setNavigation(open) {
    if (menu.getAttribute("aria-expanded") === String(open)) return;
    menu.setAttribute("aria-expanded", String(open));
    menu.setAttribute("aria-label", open ? "Close navigation" : "Open navigation");
    menu.querySelector("path").setAttribute("d", open ? "M5 5L19 19M19 5L5 19" : "M3 7h18M3 17h18");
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

  menu.hidden = false;
})();
