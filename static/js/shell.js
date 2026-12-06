"use strict";
/* Shared shell behaviour (DESIGN.md section 6): small-width menu, docs drawer, "이 페이지에서" tracking and the
   stepped story. Every part is optional: a page without the markup skips it, and without JavaScript the markup
   already works as plain links and a static list. */
(() => {
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");

  /* Nav connection pill: the studio reports the Handlus status; other pages repaint the last copy from this tab and
     never ask Handlus themselves, because each status check can spend the visitor's weekly MCP requests. */
  const CONNECTION_KEY = "snapprice.connection";
  function paintConnection(status) {
    const pill = document.getElementById("sp-conn");
    if (!pill) return;
    const browsers = Array.isArray(status?.browsers) ? status.browsers : [];
    const picked = status?.connected && !status.error ? browsers.find((b) => b.id === status.selected_browser) : null;
    pill.dataset.state = picked ? "connected" : "idle";
    pill.querySelector(".sp-conn__label").textContent = picked ? picked.name : "브라우저 연결";
    pill.setAttribute("aria-label", picked ? `내 브라우저 연결됨, ${picked.name}` : "내 브라우저 연결하기");
    pill.title = picked ? `${picked.name}로 조사해요` : "내 브라우저 연결하기";
    pill.hidden = false;
  }
  globalThis.SnapPriceShell = {
    connection(status) {
      const copy = { connected: Boolean(status?.connected), error: status?.error ?? null, selected_browser: status?.selected_browser ?? null,
        browsers: (Array.isArray(status?.browsers) ? status.browsers : []).slice(0, 10).map((b) => ({ id: String(b.id), name: String(b.name) })) };
      try { sessionStorage.setItem(CONNECTION_KEY, JSON.stringify(copy)); } catch { /* storage blocked: this page still shows it */ }
      paintConnection(copy);
    },
  };
  function connection() {
    let cached = null;
    try { cached = JSON.parse(sessionStorage.getItem(CONNECTION_KEY)); } catch { cached = null; }
    paintConnection(cached);
  }

  function disclosure({ button, panel, onOpen, onClose, modal = false }) {
    let returnTo = null;
    const isOpen = () => panel.hasAttribute("data-open");
    const outside = (event) => { if (!panel.contains(event.target) && !button.contains(event.target)) close(false); };
    const keys = (event) => { if (event.key === "Escape") { event.preventDefault(); close(true); } };
    function open() {
      if (isOpen()) return;
      returnTo = document.activeElement;
      panel.setAttribute("data-open", "");
      button.setAttribute("aria-expanded", "true");
      document.addEventListener("keydown", keys);
      if (!modal) document.addEventListener("pointerdown", outside);
      onOpen?.();
    }
    function close(restore) {
      if (!isOpen()) return;
      panel.removeAttribute("data-open");
      button.setAttribute("aria-expanded", "false");
      document.removeEventListener("keydown", keys);
      document.removeEventListener("pointerdown", outside);
      onClose?.();
      if (restore) (returnTo && document.contains(returnTo) ? returnTo : button).focus();
    }
    button.addEventListener("click", () => (isOpen() ? close(true) : open()));
    return { open, close, isOpen };
  }

  function menu() {
    const button = document.querySelector(".sp-menu-button");
    const panel = document.getElementById("sp-menu");
    if (!button || !panel) return;
    const control = disclosure({ button, panel, onOpen: () => panel.querySelector("a, button")?.focus() });
    const wide = matchMedia("(min-width: 760px)");
    wide.addEventListener("change", () => { if (wide.matches) control.close(false); });
  }

  function drawer() {
    const button = document.querySelector(".sp-docs__drawer-button");
    const panel = document.querySelector(".sp-docs__nav");
    const scrim = document.querySelector(".sp-docs__scrim");
    if (!button || !panel) return;
    const background = [document.querySelector(".sp-docs__main"), document.querySelector(".sp-top"), document.querySelector(".sp-foot")].filter(Boolean);
    const narrow = matchMedia("(max-width: 899px)");
    const sync = () => {
      if (narrow.matches && !panel.hasAttribute("data-open")) { panel.setAttribute("aria-hidden", "true"); panel.inert = true; }
      else { panel.removeAttribute("aria-hidden"); panel.inert = false; }
    };
    const control = disclosure({
      button, panel, modal: true,
      onOpen() {
        sync(); scrim?.setAttribute("data-open", "");
        background.forEach((el) => { el.inert = true; });
        document.documentElement.style.overflow = "hidden";
        (panel.querySelector('[aria-current="page"]') || panel.querySelector("a, button"))?.focus();
      },
      onClose() {
        scrim?.removeAttribute("data-open");
        background.forEach((el) => { el.inert = false; });
        document.documentElement.style.overflow = "";
        sync();
      },
    });
    scrim?.addEventListener("click", () => control.close(true));
    panel.querySelector(".sp-docs__close")?.addEventListener("click", () => control.close(true));
    panel.addEventListener("click", (event) => { if (event.target.closest("a")) control.close(false); });
    narrow.addEventListener("change", () => { control.close(false); sync(); });
    sync();
  }

  function toc() {
    const links = [...document.querySelectorAll(".sp-docs__toc-link")];
    if (!links.length) return;
    const ids = [...new Set(links.map((a) => decodeURIComponent(a.hash.slice(1))))];
    const headings = ids.map((id) => document.getElementById(id)).filter(Boolean);
    const mark = (id) => links.forEach((a) => {
      if (decodeURIComponent(a.hash.slice(1)) === id) a.setAttribute("aria-current", "location");
      else a.removeAttribute("aria-current");
    });
    links.forEach((a) => a.addEventListener("click", () => {
      const target = document.getElementById(decodeURIComponent(a.hash.slice(1)));
      if (!target) return;
      if (!target.hasAttribute("tabindex")) target.setAttribute("tabindex", "-1");
      requestAnimationFrame(() => target.focus({ preventScroll: true }));
      mark(target.id);
    }));
    const visible = new Map();
    const observer = new IntersectionObserver((entries) => {
      entries.forEach((entry) => visible.set(entry.target.id, entry.isIntersecting));
      const first = headings.find((h) => visible.get(h.id));
      if (first) mark(first.id);
      else {
        const above = headings.filter((h) => h.getBoundingClientRect().top < 0).pop();
        if (above) mark(above.id);
      }
    }, { rootMargin: "-72px 0px -55% 0px" });
    headings.forEach((h) => observer.observe(h));
  }

  function story(root) {
    const steps = [...root.querySelectorAll(".sp-story__step")];
    const plates = [...root.querySelectorAll(".sp-story__plate")];
    if (!steps.length) return;
    let index = Math.max(0, steps.findIndex((s) => s.getAttribute("aria-current") === "step"));
    let pinnedUntil = 0;
    function select(next) {
      index = next;
      steps.forEach((step, i) => {
        if (i === next) step.setAttribute("aria-current", "step");
        else step.removeAttribute("aria-current");
      });
      const id = steps[next].getAttribute("aria-controls");
      plates.forEach((plate) => plate.toggleAttribute("data-active", plate.id === id));
    }
    select(index);
    steps.forEach((step, i) => step.addEventListener("click", () => { pinnedUntil = performance.now() + 800; select(i); }));
    root.addEventListener("keydown", (event) => {
      const at = steps.indexOf(document.activeElement);
      if (at < 0) return;
      const to = { ArrowDown: at + 1, ArrowRight: at + 1, ArrowUp: at - 1, ArrowLeft: at - 1, Home: 0, End: steps.length - 1 }[event.key];
      if (to === undefined) return;
      event.preventDefault();
      const next = (to + steps.length) % steps.length;
      steps[next].focus({ preventScroll: reduced.matches });
      pinnedUntil = performance.now() + 800;
      select(next);
    });
    const wide = matchMedia("(min-width: 900px)");
    const observer = new IntersectionObserver((entries) => {
      if (!wide.matches || performance.now() < pinnedUntil) return;
      const hit = entries.filter((e) => e.isIntersecting).map((e) => steps.indexOf(e.target)).sort((a, b) => a - b)[0];
      if (hit !== undefined && hit !== index) select(hit);
    }, { rootMargin: "-45% 0px -45% 0px" });
    steps.forEach((step) => observer.observe(step));
  }

  function init() {
    connection();
    menu();
    drawer();
    toc();
    document.querySelectorAll("[data-sp-story]").forEach(story);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
