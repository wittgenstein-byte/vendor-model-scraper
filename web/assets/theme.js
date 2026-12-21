(() => {
  const themeKey = "model-ledger.theme";
  const accentKey = "model-ledger.accent";
  const root = document.documentElement;
  const system = matchMedia("(prefers-color-scheme: dark)");
  const modes = ["system", "light", "dark"];
  let preference = "system";
  let accent = "";
  try {
    const stored = localStorage.getItem(themeKey);
    if (modes.includes(stored)) preference = stored;
    const storedAccent = localStorage.getItem(accentKey);
    if (/^#[0-9a-f]{6}$/i.test(storedAccent)) accent = storedAccent;
  } catch {
    // A restricted browser can still change the theme for this page.
  }

  function applyTheme() {
    root.dataset.theme =
      preference === "system" ? (system.matches ? "dark" : "light") : preference;
  }

  function applyAccent() {
    root.toggleAttribute("data-custom-accent", Boolean(accent));
    if (!accent) {
      root.style.removeProperty("--user-accent");
      root.style.removeProperty("--user-accent-ink");
      return;
    }
    const [r, g, b] = accent.slice(1).match(/../g).map((hex) => {
      const channel = parseInt(hex, 16) / 255;
      return channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4;
    });
    const luminance = 0.2126 * r + 0.7152 * g + 0.0722 * b;
    root.style.setProperty("--user-accent", accent);
    root.style.setProperty("--user-accent-ink", luminance >= 0.179 ? "#000" : "#fff");
  }

  function savePreference(key, value) {
    try {
      if (value) localStorage.setItem(key, value);
      else localStorage.removeItem(key);
    } catch {
      // Preferences still apply to the current page when storage is unavailable.
    }
  }

  applyTheme();
  applyAccent();
  document.addEventListener("DOMContentLoaded", () => {
    const switcher = document.getElementById("theme");
    const trigger = switcher.querySelector("summary");
    const options = switcher.querySelectorAll("button[data-theme-option]");
    const picker = switcher.querySelector("#theme-accent");
    const reset = switcher.querySelector("#reset-theme-accent");

    function updatePicker() {
      picker.value = accent || getComputedStyle(root).getPropertyValue("--accent-fill").trim();
      reset.disabled = !accent;
    }

    picker.addEventListener("input", () => {
      accent = picker.value;
      applyAccent();
      reset.disabled = false;
    });
    picker.addEventListener("change", () => savePreference(accentKey, accent));
    reset.addEventListener("click", () => {
      accent = "";
      applyAccent();
      savePreference(accentKey, accent);
      updatePicker();
      picker.focus();
    });
    system.addEventListener("change", () => {
      applyTheme();
      updatePicker();
    });
    updatePicker();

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
        updatePicker();
        switcher.open = false;
        trigger.focus();
        savePreference(themeKey, preference);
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
