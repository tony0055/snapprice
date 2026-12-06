"use strict";
/* Optional presentation for the studio. No network and no research lifecycle: it fills presets and cross-fades a
   newly arrived report. Every gate (reduced motion, hidden tab, keyboard use) means the native state shows at once. */
(() => {
  const presets = Object.freeze({
    "commute-headphones": { query: "출퇴근길에 쓸 헤드폰을 찾고 있어요. 15만 원 안에서 오래 써도 편한 게 좋아요.", budget: "", workflow: "discover" },
    "small-desk-monitor": { query: "책상이 좁은 방에서 쓸 27인치 모니터를 찾고 있어요. USB-C로 노트북을 연결할 수 있으면 좋아요.", budget: "300000", workflow: "discover" },
    "office-water": { query: "사무실에 둘 생수를 찾고 있어요. 2리터 묶음으로 개당 가격이 낮은 게 좋아요.", budget: "10000", workflow: "discover" },
  });

  // Fills the composer and moves focus there; it never submits.
  function applyPreset(preset, { query, budget, workflow, notify, focus }) {
    const value = typeof preset === "string" ? presets[preset] : preset;
    if (!value || typeof value.query !== "string") return false;
    query.value = value.query;
    budget.value = value.budget ?? "";
    workflow.value = value.workflow || "discover";
    notify?.();
    focus?.();
    return true;
  }

  // At most one cross-fade is alive; a newer one cancels the older, and only opacity moves.
  function createPresenter({ enabled }) {
    let current = null;
    function cancel() { current?.cancel(); current = null; }
    function present(element, { keyboard = false } = {}) {
      cancel();
      if (!element?.animate || keyboard || !enabled()) return null;
      const animation = element.animate([{ opacity: 0.4 }, { opacity: 1 }], { duration: 220, easing: "cubic-bezier(0.33, 1, 0.68, 1)" });
      current = animation;
      const done = () => { if (current === animation) current = null; };
      animation.finished?.then(done, done);
      return animation;
    }
    return { present, cancel, active: () => current };
  }

  // Closed-state heights of the hero: the opened settings body is taken out, so opening it never moves the layout.
  // Split (from 1024 px): the content is the card. Stacked: the title block, a gap, then the card.
  function heroRest({ composer, body, open, head, gap, split }) {
    const card = composer - (open ? body : 0);
    return { card, hero: split ? card : head + gap + card };
  }

  if (typeof module !== "undefined" && module.exports) { module.exports = { presets, applyPreset, createPresenter, heroRest }; return; }

  const reduce = matchMedia("(prefers-reduced-motion: reduce)");
  let keyboard = false;
  document.addEventListener("keydown", () => { keyboard = true; }, true);
  document.addEventListener("pointerdown", () => { keyboard = false; }, true);
  const presenter = createPresenter({ enabled: () => !reduce.matches && !document.hidden });
  const stop = () => presenter.cancel();
  reduce.addEventListener("change", stop);
  document.addEventListener("visibilitychange", () => { if (document.hidden) stop(); });
  addEventListener("pagehide", stop);
  // Writes the rest heights the hero CSS anchors to (studio.css, .st-hero[data-rest]).
  function holdHero() {
    const hero = document.getElementById("research");
    const composer = hero?.querySelector(".st-composer");
    const head = hero?.querySelector(".st-hero__head");
    const settings = document.getElementById("settings");
    const body = settings?.querySelector(".st-settings__body");
    if (!composer || !head || !body || typeof ResizeObserver !== "function") return;
    const split = matchMedia("(min-width: 1024px)");
    const measure = () => {
      if (hero.hidden || !composer.offsetHeight) return;
      const rest = heroRest({
        composer: composer.offsetHeight, body: body.offsetHeight, open: settings.open, head: head.offsetHeight,
        gap: Number.parseFloat(getComputedStyle(hero).rowGap) || 0, split: split.matches,
      });
      hero.style.setProperty("--st-card-rest", `${rest.card}px`);
      hero.style.setProperty("--st-hero-rest", `${rest.hero}px`);
      hero.setAttribute("data-rest", "");
    };
    const observer = new ResizeObserver(measure);
    [composer, head].forEach((el) => observer.observe(el));
    split.addEventListener("change", measure);
    measure();
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", holdHero, { once: true });
  else holdHero();

  globalThis.StudioMotion = {
    presets,
    applyPreset,
    isKeyboard: () => keyboard,
    reportPresented: (element) => presenter.present(element, { keyboard }),
  };
})();
