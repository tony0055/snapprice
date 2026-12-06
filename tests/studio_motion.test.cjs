const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
const { presets, applyPreset, createPresenter, heroRest } = require("../static/js/studio-motion.js");
const { makePayload } = require("../static/js/studio.js");

/* The workflow selector's indicator is the vendored Director liquid lens; run the shipped file against fake geometry. */
function liquidHarness({ widths = [96, 120, 96], groupWidth, rect } = {}) {
  let raf = 0, resized = null;
  const log = [];
  const listeners = {};
  class Item {
    constructor(i, left, width) { this.i = i; this.offsetLeft = left; this.offsetTop = 4; this.offsetWidth = width; this.offsetHeight = width ? 40 : 0; this.attrs = new Map([["aria-checked", i === 0 ? "true" : "false"]]); this.parentElement = group; this.disabled = false; this.tabIndex = i === 0 ? 0 : -1; }
    getAttribute(k) { return this.attrs.has(k) ? this.attrs.get(k) : null; }
    setAttribute(k, v) { this.attrs.set(k, String(v)); }
    hasAttribute(k) { return this.attrs.has(k); }
    toggleAttribute(k, on) { on ? this.attrs.set(k, "") : this.attrs.delete(k); }
    closest() { return this; }
    focus() { context.document.activeElement = this; }
  }
  const lens = { className: "", hidden: false, offsetWidth: 0, values: {}, style: { setProperty: (k, v) => { lens.values[k] = v; } }, setAttribute() {} };
  const group = {
    attrs: new Map(), clientLeft: 0, offsetHeight: 48,
    setAttribute(k, v) { log.push(["set", k]); this.attrs.set(k, String(v)); },
    removeAttribute(k) { log.push(["remove", k]); this.attrs.delete(k); },
    matches: () => true,
    prepend() {},
    querySelectorAll: () => items,
    addEventListener: (type, fn) => { (listeners[type] ||= []).push(fn); },
    dispatchEvent: (event) => { log.push(["event", event.type, event.detail.index]); },
    setPointerCapture() {},
    getBoundingClientRect: () => rect || { left: 0, width: groupWidth ?? widths.reduce((a, b) => a + b, 0) },
  };
  let left = 0;
  const items = widths.map((w, i) => { const item = new Item(i, left, w); left += w; return item; });
  group.offsetWidth = groupWidth ?? left;
  const context = {
    document: { readyState: "complete", activeElement: null, createElement: () => lens, querySelectorAll: () => [group] },
    window: {},
    CustomEvent: class { constructor(type, init) { this.type = type; this.detail = init.detail; } },
    getComputedStyle: () => ({ direction: "ltr" }),
    ResizeObserver: class { constructor(fn) { resized = fn; } observe() {} },
    MutationObserver: class { observe() {} },
    requestAnimationFrame: () => { raf += 1; return raf; },
  };
  context.window = context;
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, "..", "static", "vendor", "director-pds", "liquid-glass.js"), "utf8"), context);
  const fire = (type, event) => (listeners[type] || []).forEach((fn) => fn({ button: 0, pointerId: 1, preventDefault() {}, ...event }));
  const x = () => Number.parseFloat(lens.values["--lens-x"]);
  return { items, lens, group, fire, x, log, raf: () => raf, document: context.document, resize: () => resized() };
}

test("each preset fills a valid draft and focuses the question without running it", () => {
  for (const key of Object.keys(presets)) {
    const query = {}, budget = {}, workflow = {};
    let notified = 0, focused = 0;
    assert.equal(applyPreset(key, { query, budget, workflow, notify: () => notified++, focus: () => focused++ }), true);
    assert.equal(workflow.value, "discover");
    assert.equal(notified, 1);
    assert.equal(focused, 1);
    const payload = makePayload(query.value, budget.value, workflow.value);
    assert.equal(payload.budget_krw, presets[key].budget === "" ? undefined : Number(presets[key].budget));
    assert.equal(Object.hasOwn(payload, "parent_run_id"), false);
  }
  assert.equal(applyPreset("unknown", {}), false);
});

test("pointer extremes keep the liquid lens finite and inside the track", () => {
  const h = liquidHarness();
  const minX = 0, maxX = h.items.at(-1).offsetLeft + h.items.at(-1).offsetWidth;
  h.fire("pointerdown", { target: h.items[1], clientX: 150 });
  for (const clientX of [-10000, 10000, -1e9, 1e9, 0]) {
    h.fire("pointermove", { clientX });
    const width = Number.parseFloat(h.lens.values["--lens-w"]);
    assert.ok(Number.isFinite(h.x()), "x is finite at " + clientX);
    assert.ok(h.x() >= minX && h.x() + width <= maxX, `lens ${h.x()}+${width} stays in [${minX}, ${maxX}]`);
  }
});

// The selector sits in the closed settings disclosure, so it starts at zero size. The vendored lens then writes a
// non-finite --lens-bar-ratio; the guard that matters is a finite position and a full repaint once it has a size.
test("zero-size geometry keeps the lens position finite and repaints once the selector has a size", () => {
  const h = liquidHarness({ widths: [0, 0, 0], groupWidth: 0, rect: { left: 0, width: 0 } });
  h.fire("pointerdown", { target: h.items[0], clientX: 0 });
  for (const clientX of [-10000, 10000]) h.fire("pointermove", { clientX });
  h.fire("pointerup", { clientX: 10000 });
  for (const key of ["--lens-x", "--lens-y", "--lens-w", "--lens-h"]) assert.ok(Number.isFinite(Number.parseFloat(h.lens.values[key])), key + " " + h.lens.values[key]);
  let left = 0;
  h.items.forEach((item, i) => { item.offsetLeft = left; item.offsetWidth = [96, 120, 96][i]; item.offsetHeight = 40; left += item.offsetWidth; });
  h.group.offsetWidth = left;
  h.resize();
  for (const [key, value] of Object.entries(h.lens.values)) assert.ok(Number.isFinite(Number.parseFloat(value)), key + " " + value);
  assert.equal(h.x(), h.items.find((i) => i.getAttribute("aria-checked") === "true").offsetLeft);
});

test("a reversed drag settles on the latest target, not the first", () => {
  const h = liquidHarness();
  h.fire("pointerdown", { target: h.items[0], clientX: 40 });
  h.fire("pointermove", { clientX: 290 });
  h.fire("pointermove", { clientX: 160 });
  h.fire("pointermove", { clientX: 20 });
  h.fire("pointermove", { clientX: 150 });
  h.fire("pointerup", { clientX: 150 });
  assert.equal(h.items[1].getAttribute("aria-checked"), "true");
  assert.equal(h.items[0].getAttribute("aria-checked"), "false");
  assert.equal(h.x(), h.items[1].offsetLeft);
  assert.equal(h.group.attrs.has("data-liquid-state"), false, "the lens rests after release");
  assert.deepEqual(h.log.filter((e) => e[0] === "event"), [["event", "liquid-change", 1]], "one change event for the final choice");
});

test("keyboard selection jumps without motion and announces the change", () => {
  const h = liquidHarness();
  h.items[0].focus();
  h.fire("keydown", { key: "End" });
  assert.equal(h.items[2].getAttribute("aria-checked"), "true");
  assert.equal(h.document.activeElement, h.items[2]);
  const instant = h.log.findIndex((e) => e[0] === "set" && e[1] === "data-liquid-instant");
  assert.ok(instant >= 0, "placed instantly");
  assert.ok(h.log.slice(instant).some((e) => e[0] === "remove" && e[1] === "data-liquid-instant"));
  assert.equal(h.x(), h.items[2].offsetLeft);
});

test("rapid pointer events and report arrivals schedule no animation frames and leave no transforms", () => {
  const h = liquidHarness();
  h.fire("pointerdown", { target: h.items[0], clientX: 10 });
  for (let i = 0; i < 300; i += 1) h.fire("pointermove", { clientX: (i * 37) % 400 });
  h.fire("pointerup", { clientX: 10 });
  assert.equal(h.raf(), 0);
  const animations = [];
  const element = {
    style: {},
    animate(frames, options) {
      const a = { frames, options, cancelled: false, cancel() { this.cancelled = true; }, finished: new Promise(() => {}) };
      animations.push(a);
      return a;
    },
  };
  const presenter = createPresenter({ enabled: () => true });
  for (let i = 0; i < 50; i += 1) presenter.present(element);
  assert.equal(animations.filter((a) => !a.cancelled).length, 1, "at most one live cross-fade");
  assert.equal(presenter.active(), animations.at(-1));
  assert.ok(animations.every((a) => a.frames.every((f) => Object.keys(f).join() === "opacity")), "only opacity moves");
  assert.deepEqual(element.style, {}, "no residual inline transform, visibility or pointer gate");
});

test("reduced motion, a hidden tab or keyboard use show the report at once, and stopping cancels the live fade", () => {
  let calls = 0;
  const element = { animate() { calls += 1; return { cancel() { this.cancelled = true; }, finished: new Promise(() => {}) }; } };
  let enabled = false;
  const presenter = createPresenter({ enabled: () => enabled });
  assert.equal(presenter.present(element), null);
  enabled = true;
  assert.equal(presenter.present(element, { keyboard: true }), null);
  assert.equal(calls, 0);
  const live = presenter.present(element);
  presenter.cancel();
  assert.equal(live.cancelled, true);
  assert.equal(presenter.active(), null);
  assert.equal(presenter.present({}), null, "an element without animate is shown as is");
});

test("a finished arrival clears itself so later arrivals are independent", async () => {
  let resolve;
  const element = { animate: () => ({ cancel() {}, finished: new Promise((r) => { resolve = r; }) }) };
  const presenter = createPresenter({ enabled: () => true });
  presenter.present(element);
  resolve();
  await new Promise((r) => setImmediate(r));
  assert.equal(presenter.active(), null);
});

test("the hero rest height leaves out the opened settings body so opening it never moves the layout", () => {
  const base = { composer: 900, body: 420, head: 200, gap: 40 };
  assert.deepEqual(heroRest({ ...base, open: true, split: true }), { card: 480, hero: 480 });
  assert.deepEqual(heroRest({ ...base, composer: 480, open: false, split: true }), { card: 480, hero: 480 });
  assert.deepEqual(heroRest({ ...base, open: true, split: false }), { card: 480, hero: 720 });
});
