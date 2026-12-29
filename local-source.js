(() => {
  "use strict";
  // The model and example stay on the user's computer. Only explicit copy clicks touch the clipboard.
  const notice = document.getElementById("notice");
  let release;
  function announce(text) {
    clearTimeout(release);
    notice.textContent = text;
    release = setTimeout(() => { notice.textContent = ""; }, 2600);
  }
  for (const button of document.querySelectorAll("button[data-copy]")) {
    const target = document.getElementById(button.dataset.copy);
    if (!target) continue;
    button.hidden = false;
    button.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(target.textContent.trim());
        announce(button.dataset.copy === "digest" ? "SHA-256 copied" : "Question copied");
      } catch {
        const range = document.createRange();
        range.selectNodeContents(target);
        const selection = window.getSelection();
        if (selection) {
          selection.removeAllRanges();
          selection.addRange(range);
        }
        announce("Use your device’s Copy command to copy the selection.");
      }
    });
  }
})();
