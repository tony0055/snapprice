"use strict";
/* Loaded synchronously in <head> (the CSP forbids inline scripts) so the theme is set before first paint.
   Contract shared with the Director preset: html[data-theme] + localStorage "pf-theme" ("light" | "dark").
   No stored value means "follow the system"; the theme control offers it as 자동. */
(() => {
  const root = document.documentElement;
  root.dataset.js = "";
  const media = matchMedia("(prefers-color-scheme: dark)");
  const read = (key) => { try { return localStorage.getItem(key); } catch { return null; } };
  const write = (key, value) => { try { value == null ? localStorage.removeItem(key) : localStorage.setItem(key, value); } catch { /* storage blocked: the choice still applies to this page */ } };
  // One-time migration from the old per-page selector ("snapprice.theme": light | dark | system).
  const legacy = read("snapprice.theme");
  if (legacy !== null) { if ((legacy === "light" || legacy === "dark") && read("pf-theme") === null) write("pf-theme", legacy); write("snapprice.theme", null); }
  let session = null;
  const stored = () => { const value = session ?? read("pf-theme"); return value === "light" || value === "dark" ? value : null; };
  const current = () => stored() || (media.matches ? "dark" : "light");
  function paint() {
    const theme = current();
    const choice = stored() || "system";
    root.dataset.theme = theme;
    root.style.colorScheme = theme;
    document.querySelectorAll("[data-pf-theme]").forEach((item) => {
      const on = item.dataset.pfTheme === choice;
      item.setAttribute("aria-checked", String(on));
      item.tabIndex = on ? 0 : -1;
    });
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.content = getComputedStyle(root).getPropertyValue("--sp-ground").trim() || (theme === "dark" ? "#131619" : "#F7F6F4");
  }
  paint();
  media.addEventListener?.("change", () => { if (!stored()) paint(); });
  window.addEventListener("storage", (event) => { if (event.key === "pf-theme") { session = null; paint(); } });
  function set(value) {
    const next = value === "light" || value === "dark" ? value : null;
    session = next ?? "system";
    write("pf-theme", next);
    paint();
  }
  globalThis.PFTheme = { current, set };
  const labels = { system: "기기 설정에 맞춰 화면 밝기를 바꿔요.", light: "밝은 화면으로 바꿨어요.", dark: "어두운 화면으로 바꿨어요." };
  document.addEventListener("DOMContentLoaded", () => {
    paint();
    const choose = (item) => {
      if (!item || (stored() || "system") === item.dataset.pfTheme) return;
      set(item.dataset.pfTheme);
      const live = document.getElementById("sp-live");
      if (live) live.textContent = labels[item.dataset.pfTheme] || "";
    };
    document.querySelectorAll("[data-pf-theme]").forEach((item) => item.addEventListener("click", () => choose(item)));
    document.querySelectorAll(".sp-theme").forEach((group) => group.addEventListener("liquid-change", (event) => choose(event.detail.item)));
  });
})();
