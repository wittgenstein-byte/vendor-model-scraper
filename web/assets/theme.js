(() => {
  const key = "model-ledger.theme";
  const system = matchMedia("(prefers-color-scheme: dark)");
  const modes = ["system", "light", "dark"];
  let preference = "system";
  try {
    const stored = localStorage.getItem(key);
    if (modes.includes(stored)) preference = stored;
  } catch {
    // A restricted browser can still change the theme for this page.
  }

  function applyTheme() {
    document.documentElement.dataset.theme =
      preference === "system" ? (system.matches ? "dark" : "light") : preference;
  }

  applyTheme();
  system.addEventListener("change", applyTheme);
  document.addEventListener("DOMContentLoaded", () => {
    const switcher = document.getElementById("theme");
    const trigger = switcher.querySelector("summary");
    const options = switcher.querySelectorAll("button[data-theme-option]");

    function updateControl() {
      switcher.dataset.mode = preference;
      for (const option of options) {
        const selected = option.dataset.themeOption === preference;
        option.setAttribute("aria-pressed", selected);
        if (selected) trigger.title = option.textContent;
      }
    }

    updateControl();
    for (const option of options) {
      option.addEventListener("click", () => {
        preference = option.dataset.themeOption;
        applyTheme();
        updateControl();
        switcher.open = false;
        trigger.focus();
        try {
          localStorage.setItem(key, preference);
        } catch {
          // The current theme still applies when storage is unavailable.
        }
      });
    }

    switcher.addEventListener("keydown", (event) => {
      if (event.key !== "Escape" || !switcher.open) return;
      event.preventDefault();
      switcher.open = false;
      trigger.focus();
    });
    document.addEventListener("click", (event) => {
      if (switcher.open && !switcher.contains(event.target)) switcher.open = false;
    });
  }, { once: true });
})();
