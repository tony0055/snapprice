const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const studio = require("../static/js/studio.js");
const { safeURL, workflowReady, makePayload, makeFollowupPayload, makeSnapshotPayload, summarizeSources, sourceCounts, sourceExclusion,
  reportOutcome, budgetText, suggestWorkflow, modelGroups, connectState, normalizeSiteInput, pollDelay, unitPriceText, WORKFLOWS, LIMITS, createStudio } = studio;

/* ---------- a small DOM built from the shipping template ---------- */
const VOID = new Set(["input", "img", "br", "meta", "link", "source", "hr", "use"]);
class El {
  constructor(tag, attrs = {}) {
    this.tagName = tag.toUpperCase();
    this.attrs = new Map(Object.entries(attrs));
    this.children = [];
    this.parent = null;
    this.listeners = {};
    this.style = {};
    this.value = attrs.value || "";
    this.dataset = new Proxy({}, {
      get: (_, k) => this.attrs.get("data-" + String(k).replace(/[A-Z]/g, (c) => "-" + c.toLowerCase())),
      set: (_, k, v) => { this.attrs.set("data-" + String(k).replace(/[A-Z]/g, (c) => "-" + c.toLowerCase()), String(v)); return true; },
      has: (_, k) => this.attrs.has("data-" + String(k).replace(/[A-Z]/g, (c) => "-" + c.toLowerCase())),
    });
  }
  get id() { return this.attrs.get("id") || ""; } set id(v) { this.attrs.set("id", v); }
  get className() { return this.attrs.get("class") || ""; } set className(v) { this.attrs.set("class", v); }
  get classList() { const el = this; return { contains: (c) => el.className.split(/\s+/).includes(c) }; }
  flag(name, on) { if (on) this.attrs.set(name, ""); else this.attrs.delete(name); }
  get hidden() { return this.attrs.has("hidden"); } set hidden(v) { this.flag("hidden", v); }
  get disabled() { return this.attrs.has("disabled"); } set disabled(v) { this.flag("disabled", v); }
  get open() { return this.attrs.has("open"); } set open(v) { this.flag("open", v); }
  get href() { return this.attrs.get("href") || ""; } set href(v) { this.attrs.set("href", v); }
  get tabIndex() { return Number(this.attrs.get("tabindex") ?? 0); } set tabIndex(v) { this.attrs.set("tabindex", String(v)); }
  setAttribute(k, v) { this.attrs.set(k, String(v)); }
  getAttribute(k) { return this.attrs.has(k) ? this.attrs.get(k) : null; }
  removeAttribute(k) { this.attrs.delete(k); }
  hasAttribute(k) { return this.attrs.has(k); }
  toggleAttribute(k, on) { this.flag(k, on ?? !this.attrs.has(k)); }
  adopt(n) { if (typeof n === "string") n = new Text(n); n.parent?.children.splice(n.parent.children.indexOf(n), 1); n.parent = this; return n; }
  append(...nodes) { nodes.forEach((n) => this.children.push(this.adopt(n))); }
  prepend(...nodes) { this.children.unshift(...nodes.map((n) => this.adopt(n))); }
  replaceChildren(...nodes) { this.children.forEach((c) => { c.parent = null; }); this.children = []; this.append(...nodes); }
  remove() { if (this.parent) { this.parent.children.splice(this.parent.children.indexOf(this), 1); this.parent = null; } }
  replaceWith(n) { const p = this.parent; const i = p.children.indexOf(this); this.remove(); p.children.splice(i, 0, p.adopt(n)); }
  get textContent() { return this.children.map((c) => c.textContent).join(""); }
  set textContent(v) { this.replaceChildren(...(v === "" ? [] : [new Text(String(v))])); }
  addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); }
  removeEventListener(type, fn) { this.listeners[type] = (this.listeners[type] || []).filter((f) => f !== fn); }
  dispatch(type, extra = {}) {
    const event = { type, target: this, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; }, ...extra };
    for (let el = this; el; el = el.parent) for (const fn of [...(el.listeners[type] || [])]) fn.call(el, event);
    return event;
  }
  click() { return this.dispatch("click", { detail: 1 }); }
  showModal() { this.open = true; }
  close() { if (!this.open) return; this.open = false; this.dispatch("close"); }
  focus() { root.activeElement = this; }
  get isConnected() { let el = this; while (el.parent) el = el.parent; return el === root.body; }
  *walk() { for (const c of this.children) if (c instanceof El) { yield c; yield* c.walk(); } }
  matches(compound) {
    const m = compound.match(/^([a-z0-9]+)?((?:[#.][\w-]+)*)((?:\[[^\]]+\])*)$/i);
    if (!m) throw new Error("unsupported selector " + compound);
    if (m[1] && this.tagName !== m[1].toUpperCase()) return false;
    for (const part of m[2].match(/[#.][\w-]+/g) || []) {
      if (part[0] === "#" && this.id !== part.slice(1)) return false;
      if (part[0] === "." && !this.className.split(/\s+/).includes(part.slice(1))) return false;
    }
    for (const attr of m[3].match(/\[[^\]]+\]/g) || []) {
      const [, key, value] = attr.match(/^\[([\w-]+)(?:="([^"]*)")?\]$/);
      if (!this.attrs.has(key) || (value !== undefined && this.attrs.get(key) !== value)) return false;
    }
    return true;
  }
  querySelectorAll(selector) {
    const parts = selector.trim().split(/\s+/);
    return [...this.walk()].filter((el) => {
      if (!el.matches(parts.at(-1))) return false;
      let cursor = el.parent, i = parts.length - 2;
      while (i >= 0 && cursor && cursor !== this.parent) { if (cursor.matches(parts[i])) i -= 1; cursor = cursor.parent; }
      return i < 0;
    });
  }
  querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }
  closest(selector) { for (let el = this; el; el = el.parent) if (el instanceof El && el.matches(selector)) return el; return null; }
  contains(n) { for (let el = n; el; el = el.parent) if (el === this) return true; return false; }
}
class Text { constructor(t) { this.textContent = t; this.parent = null; } }
let root;
function parseTemplate(file) {
  const source = fs.readFileSync(file, "utf8")
    .replace(/\{#[\s\S]*?#\}/g, "")
    .replace(/\{%[\s\S]*?%\}/g, "")
    .replace(/\{\{[\s\S]*?\}\}/g, "x");
  const body = new El("body");
  const stack = [body];
  for (const m of source.matchAll(/<!--[\s\S]*?-->|<(\/?)([a-zA-Z][\w-]*)((?:[^>"']|"[^"]*"|'[^']*')*)>|([^<]+)/g)) {
    if (m[4]) { if (m[4].trim()) stack.at(-1).append(m[4]); continue; }
    if (!m[2]) continue;
    const tag = m[2].toLowerCase();
    if (m[1]) { while (stack.length > 1 && stack.pop().tagName !== tag.toUpperCase()); continue; }
    const attrs = {};
    for (const a of m[3].matchAll(/([\w:-]+)(?:="([^"]*)")?/g)) attrs[a[1]] = a[2] ?? "";
    const el = new El(tag, attrs);
    stack.at(-1).append(el);
    if (!VOID.has(tag) && !m[3].trim().endsWith("/")) stack.push(el);
  }
  return body;
}
function makeDocument() {
  const body = parseTemplate(path.join(__dirname, "..", "templates", "studio.html"));
  root = {
    body, activeElement: null,
    getElementById: (id) => body.querySelector("#" + id),
    querySelectorAll: (s) => body.querySelectorAll(s),
    querySelector: (s) => body.querySelector(s),
    createElement: (tag) => new El(tag),
    createTextNode: (t) => new Text(t),
  };
  return root;
}

/* ---------- deterministic environment ---------- */
const reply = (data, status = 200) => ({ ok: status < 400, status, json: async () => (status < 400 ? { status: "success", data } : data) });
const failReply = (status, code, message = "error") => ({ ok: false, status, json: async () => ({ status: "error", code, message }) });
const flush = async (n = 12) => { for (let i = 0; i < n; i += 1) await new Promise((r) => setImmediate(r)); };
const PROVIDERS = { providers: [{ id: "danawa", configured: true, capabilities: ["discover", "compare"] }, { id: "youtube", configured: true, capabilities: ["reviews"] }] };
const READY = { connected: true, browsers: [{ id: "b1", name: "회사 크롬" }], selected_browser: "b1", checked_at: "2026-12-06T00:00:00Z", error: null };
const NOT_CONNECTED = { connected: false, browsers: [], selected_browser: null, checked_at: null, error: "not_connected" };

function boot({ routes = {}, search = "", hash = "", hidden = false, storage = {}, motion, browser } = {}) {
  const document = makeDocument();
  const calls = [];
  const timers = [];
  let clock = 1_000_000, nextId = 1;
  const handlers = {};
  const store = new Map(Object.entries(storage));
  const location = { pathname: "/", search, hash, origin: "http://127.0.0.1" };
  const setURL = (url) => { const u = new URL(url, "http://127.0.0.1"); location.search = u.search; location.hash = u.hash; };
  const env = {
    document,
    fetch: (url, options = {}) => {
      const method = options.method || "GET";
      calls.push({ method, url, body: options.body ? JSON.parse(options.body) : undefined, headers: options.headers });
      const key = method + " " + url;
      const handler = routes[key] ?? routes[url] ?? (url.startsWith("/api/research/runs/") ? routes["GET /api/research/runs/*"] : undefined);
      if (handler === undefined) return Promise.reject(new Error("unexpected request " + key));
      const result = typeof handler === "function" ? handler({ url, method, options, calls }) : handler;
      return Promise.resolve(result).then((value) => {
        if (value === "hang") {
          return new Promise((_, reject) => options.signal.addEventListener("abort", () => reject(Object.assign(new Error("aborted"), { name: "AbortError" }))));
        }
        if (value === "offline") throw new TypeError("Failed to fetch");
        return value;
      });
    },
    setTimeout: (fn, ms) => { const id = nextId++; timers.push({ id, at: clock + ms, fn }); return id; },
    clearTimeout: (id) => { const i = timers.findIndex((t) => t.id === id); if (i >= 0) timers.splice(i, 1); },
    now: () => clock,
    location,
    history: { pushState: (_, __, url) => setURL(url), replaceState: (_, __, url) => setURL(url) },
    storage: { getItem: (k) => (store.has(k) ? store.get(k) : null), setItem: (k, v) => store.set(k, v) },
    live: new El("div"),
    motion: motion || { presets: require("../static/js/studio-motion.js").presets, applyPreset: require("../static/js/studio-motion.js").applyPreset, reportPresented: () => null },
    shell: { connection: (s) => { env.shellStatus = s; } },
    browser: browser || require("../static/js/browser-detect.js").detect({ userAgent: "Mozilla/5.0 (Macintosh) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36" }),
    stores: require("../static/js/browser-detect.js").STORES,
    clipboard: { writeText: async () => {} },
    liquid: false,
    isHidden: () => env.hidden,
    hidden,
    onVisibility: (fn) => { handlers.visibility = fn; },
    onPopState: (fn) => { handlers.popstate = fn; },
    onHashChange: (fn) => { handlers.hashchange = fn; },
    onPageHide: (fn) => { handlers.pagehide = fn; },
  };
  async function advance(ms) {
    const until = clock + ms;
    for (;;) {
      timers.sort((a, b) => a.at - b.at);
      const due = timers[0];
      if (!due || due.at > until) break;
      timers.shift();
      clock = due.at;
      due.fn();
      await flush();
    }
    clock = until;
    await flush();
  }
  const app = createStudio(env);
  const $ = (id) => document.getElementById(id);
  return { app, env, $, calls, timers, advance, handlers, store, location, document };
}
const baseRoutes = (extra = {}) => ({
  "/api/bootstrap": reply({ csrf_token: "csrf-1" }),
  "/api/research/providers": reply(PROVIDERS),
  "GET /api/research/runs": reply({ runs: [] }),
  "/api/handlus/status": reply(NOT_CONNECTED),
  ...extra,
});
const texts = (el) => el.textContent;

/* ---------- pure contracts ---------- */
test("source links reject executable schemes and embedded credentials", () => {
  for (const url of ["javascript:alert(1)", "data:text/html,test", "https://user:secret@example.com", "/relative", "not-a-url", "ftp://example.com/a"]) assert.equal(safeURL(url), null, url);
  assert.equal(safeURL("https://www.youtube.com/watch?v=abc"), "https://www.youtube.com/watch?v=abc");
});

test("a configured summarizer alone cannot enable a shopping workflow; only the selected capability does", () => {
  assert.equal(workflowReady([{ configured: true, capabilities: ["summarize"] }, { configured: false, capabilities: ["discover"] }], "discover"), false);
  const providers = [{ configured: true, capabilities: ["reviews", "compare"] }];
  assert.equal(workflowReady(providers, "discover"), false);
  assert.equal(workflowReady(providers, "reviews"), true);
  assert.equal(workflowReady(providers, "compare"), true);
});

test("payloads keep the real parent id, workflow and an explicit zero cap; invalid caps and questions never reach the API", () => {
  assert.deepEqual(makePayload("  안경을 쓰고\n쓸 헤드폰  ", "0", "compare", "run-42"), { query: "안경을 쓰고 쓸 헤드폰", budget_krw: 0, workflow: "compare", parent_run_id: "run-42" });
  assert.deepEqual(makePayload("헤드폰", "", "discover"), { query: "헤드폰", workflow: "discover" });
  assert.deepEqual(makePayload("헤드폰", "", "discover", { priorities: " 접이식, 무게 " }), { query: "헤드폰", workflow: "discover", priorities: "접이식, 무게" });
  for (const budget of ["-1", "1.4", "100000001", "NaN"]) assert.throws(() => makePayload("헤드폰", budget, "discover"), (e) => e.field === "budget");
  assert.throws(() => makePayload("  ", "", "discover"), (e) => e.field === "query");
  assert.throws(() => makePayload("a".repeat(1001), "", "discover"), (e) => e.field === "query");
  assert.throws(() => makePayload("헤드폰", "", "summarize"), (e) => e.field === "workflow");
});

test("three scope paths: new, fresh follow-up without the old cap, and a saved-list snapshot", () => {
  const fresh = makeFollowupPayload("5만원 이하로 바꿔줘", "compare", "original-100000");
  assert.deepEqual(fresh, { query: "5만원 이하로 바꿔줘", workflow: "compare", parent_run_id: "original-100000" });
  assert.equal(Object.hasOwn(fresh, "budget_krw"), false);
  assert.deepEqual(makeSnapshotPayload("이 중에서 5만 원 이하만", "compare", "r1", "50000"), { query: "이 중에서 5만 원 이하만", workflow: "compare", budget_krw: 50000, scope: "parent_snapshot", parent_run_id: "r1" });
  assert.throws(() => makeSnapshotPayload("영상만", "reviews", "r1"), (e) => e.field === "workflow");
});

test("the reviews mode says metadata only, and wording picks a mode that a manual choice later overrides", () => {
  assert.match(WORKFLOWS.reviews.help, /제목, 설명, 채널, 게시일/);
  assert.match(WORKFLOWS.reviews.help, /영상을 보거나 내용을 분석하지는 않아요/);
  assert.deepEqual(Object.keys(WORKFLOWS), ["discover", "compare", "reviews"]);
  assert.equal(suggestWorkflow("후기 영상 모아줘"), "reviews");
  assert.equal(suggestWorkflow("WH-1000XM5랑 WH-CH720N 비교해줘"), "compare");
  assert.equal(suggestWorkflow("에어팟과 갤럭시 버즈 중에 뭐가 나아?"), "compare");
  assert.equal(suggestWorkflow("출퇴근용 헤드폰 찾아줘"), "discover");
});

test("source counts prefer the server's deduplicated counts and keep the server's exclusion reason", () => {
  const rejected = { id: "coupang-7", excluded: true, exclusion_reason: "요청한 헤드폰이 아닌 이어폰이에요." };
  assert.deepEqual(summarizeSources([{ id: "coupang-1" }, rejected]), { used: 1, excluded: 1, collected: 2 });
  assert.deepEqual(sourceCounts({ source_counts: { collected: 9, used: 7, excluded: 2 }, sources: [{}] }), { used: 7, excluded: 2, collected: 9 });
  assert.deepEqual(sourceExclusion(rejected), { label: "후보에서 제외", reason: "요청한 헤드폰이 아닌 이어폰이에요." });
  assert.equal(sourceExclusion({ id: "coupang-1" }), null);
});

test("empty, partial-empty and unavailable are different outcomes, old reports included", () => {
  assert.equal(reportOutcome({ status: "completed", report: { outcome: "usable", candidates: [{}] } }), "usable");
  assert.equal(reportOutcome({ status: "completed", report: { outcome: "empty", empty: true, partial: false, candidates: [] } }), "empty");
  assert.equal(reportOutcome({ status: "completed", report: { outcome: "partial", empty: true, partial: true, candidates: [] } }), "partial-empty");
  assert.equal(reportOutcome({ status: "failed", report: { outcome: "unavailable", empty: false, partial: true, candidates: [] } }), "unavailable");
  assert.equal(reportOutcome({ status: "failed", report: null }), "unavailable");
  assert.equal(reportOutcome({ status: "completed", report: { candidates: [], provider_errors: [{ code: "blocked" }] } }), "partial-empty");
  assert.equal(reportOutcome({ status: "completed", report: { candidates: [{}], provider_errors: [{ code: "blocked" }] } }), "partial");
  assert.equal(reportOutcome({ status: "completed", report: { candidates: [] } }), "empty");
});

test("caps read as 상한 없음 for explicit zero or none, and unit prices only print with a known unit", () => {
  assert.equal(budgetText({ effective_budget_krw: 0 }), "상한 없음");
  assert.equal(budgetText({ query_plan: { effective_budget_krw: 150000, budget_origin: "question" } }), "예산 150,000원 이하, 질문에서 읽음");
  assert.equal(unitPriceText({ numerator_krw: 8000, denominator: 12, unit: "each" }), "개당 약 667원");
  assert.equal(unitPriceText({ numerator_krw: 8000, denominator: 0, unit: "each" }), null);
  assert.equal(unitPriceText({ numerator_krw: 8000, denominator: 3, unit: "kg" }), null);
});

test("same-model groups need two real candidates and visible tokens; the client never invents a group", () => {
  const report = { candidates: [{ id: "a" }, { id: "b" }, { id: "c" }], model_groups: [{ candidate_ids: ["a", "b", "zz"], tokens: ["WH-CH720N", "화이트"] }, { candidate_ids: ["c"], tokens: ["X"] }, { candidate_ids: ["a", "c"], tokens: [] }] };
  assert.deepEqual(modelGroups(report), [{ tokens: ["WH-CH720N", "화이트"], members: ["a", "b"] }]);
  assert.deepEqual(modelGroups({ candidates: [{ id: "a" }, { id: "b" }] }), []);
});

test("connect steps come from the status endpoint and an expired or quota state is never ready", () => {
  assert.deepEqual(connectState(null), { install: "unknown", signin: "unknown", allow: "unknown", browser: "unknown", ready: false });
  assert.equal(connectState(NOT_CONNECTED).allow, "todo");
  assert.deepEqual(connectState({ connected: true, browsers: [], selected_browser: null, error: null }), { install: "todo", signin: "done", allow: "done", browser: "unknown", ready: false });
  assert.equal(connectState(READY).ready, true);
  assert.equal(connectState({ ...READY, error: "quota" }).ready, false);
  assert.equal(connectState({ ...READY, error: "expired" }).allow, "todo");
});

test("added sites must be public https or http addresses without credentials", () => {
  assert.deepEqual(normalizeSiteInput("www.lotteon.com"), { kind: "site", value: "lotteon.com", host: "lotteon.com" });
  assert.equal(normalizeSiteInput("https://www.11st.co.kr/products/123").kind, "url");
  for (const bad of ["", "javascript:alert(1)", "https://u:p@shop.com", "localhost"]) assert.throws(() => normalizeSiteInput(bad));
  assert.equal(pollDelay(1), LIMITS.pollMin);
  assert.equal(pollDelay(99), LIMITS.pollMax);
});

/* ---------- the controller against the shipping markup ---------- */
test("a fresh visit bootstraps once before the provider, history and connection reads, and the submit waits for providers", async () => {
  let release;
  const t = boot({ routes: baseRoutes({ "/api/bootstrap": () => new Promise((r) => { release = () => r(reply({ csrf_token: "c" })); }) }) });
  const started = t.app.start();
  await flush();
  assert.deepEqual(t.calls.map((c) => c.url), ["/api/bootstrap"]);
  assert.equal(t.$("run-button").disabled, true);
  release();
  await started;
  assert.deepEqual(t.calls.map((c) => c.url).sort(), ["/api/bootstrap", "/api/handlus/status", "/api/research/providers", "/api/research/runs"].sort());
  assert.equal(t.calls.filter((c) => c.url === "/api/bootstrap").length, 1);
  assert.equal(t.$("run-button").disabled, false);
  assert.equal(t.$("history-empty").hidden, false);
  assert.equal(t.$("history-loading").hidden, true);
});

test("a failed bootstrap shows a retry and never a guessed empty history; the retry bootstraps again", async () => {
  let first = true;
  const t = boot({ routes: baseRoutes({ "/api/bootstrap": () => (first ? ((first = false), "offline") : reply({ csrf_token: "c" })) }) });
  await t.app.start();
  assert.equal(t.$("history-empty").hidden, true);
  assert.equal(t.$("history-error").hidden, false);
  assert.equal(t.$("run-button").disabled, true);
  t.$("history-retry").click();
  await flush();
  assert.equal(t.calls.filter((c) => c.url === "/api/bootstrap").length, 2);
  assert.equal(t.$("history-error").hidden, true);
});

test("a failed history read offers a retry, not an empty list", async () => {
  const t = boot({ routes: baseRoutes({ "GET /api/research/runs": failReply(500, "upstream_error") }) });
  await t.app.start();
  assert.equal(t.$("history-empty").hidden, true);
  assert.equal(t.$("history-error").hidden, false);
});

test("mode switches replace one explanation and keep arrow, Home and End keys", async () => {
  const t = boot({ routes: baseRoutes() });
  await t.app.start();
  const reviews = t.$("mode-group").querySelector('[data-workflow="reviews"]');
  reviews.click();
  assert.equal(t.$("mode-help").textContent, WORKFLOWS.reviews.help);
  assert.equal(reviews.getAttribute("aria-checked"), "true");
  assert.equal(reviews.tabIndex, 0);
  for (const [key, next] of [["ArrowRight", "discover"], ["ArrowLeft", "reviews"], ["Home", "discover"], ["End", "reviews"], ["ArrowUp", "compare"]]) {
    const event = t.$("mode-group").dispatch("keydown", { key });
    assert.equal(event.defaultPrevented, true);
    assert.equal(t.app.state.workflow, next);
    assert.equal(t.document.activeElement.dataset.workflow, next);
    assert.equal(t.$("mode-summary").textContent, WORKFLOWS[next].label);
  }
  t.$("research-query").value = "후기 영상만 모아줘";
  t.$("research-query").dispatch("input");
  assert.equal(t.app.state.workflow, "compare", "a manual choice wins over wording");
});

test("an invalid question or cap shows the cause at the field and sends no POST", async () => {
  const t = boot({ routes: baseRoutes() });
  await t.app.start();
  t.$("research-form").dispatch("submit");
  assert.equal(t.$("query-error").hidden, false);
  assert.equal(t.$("research-query").getAttribute("aria-invalid"), "true");
  t.$("research-query").value = "헤드폰";
  t.$("budget").value = "1.5";
  t.$("research-form").dispatch("submit");
  assert.equal(t.$("budget-error").hidden, false);
  assert.equal(t.$("settings").open, true);
  assert.equal(t.calls.filter((c) => c.method === "POST").length, 0);
});

test("without a connection the question runs at once on the server path; the first-visit dialog never holds it", async () => {
  const run = { run_id: "r9", status: "queued", query: "헤드폰", workflow: "discover", stages: [{ id: "plan", status: "pending" }] };
  const t = boot({ routes: baseRoutes({ "POST /api/research/runs": reply(run, 202) }) });
  await t.app.start();
  assert.equal(t.$("connect").open, true, "a first plain visit opens the connect dialog");
  assert.equal(t.document.activeElement, t.$("connect-title"));
  assert.equal(t.$("allow-link").getAttribute("href"), "/connect/handlus/start");
  assert.match(t.$("install-actions").textContent, /크롬에 확장 추가하기/);
  assert.equal(t.$("state-allow").textContent, "할 차례");
  t.$("connect-skip").click();
  assert.equal(t.$("connect").open, false);
  assert.equal(t.store.get("sp-onboarding-v1"), '"dismissed"');
  assert.equal(t.document.activeElement, t.$("research-query"));
  assert.equal(t.$("connect-hint").hidden, false, "later the hero shows the one quiet connect line");
  t.$("research-query").value = "헤드폰";
  t.$("research-form").dispatch("submit");
  await flush();
  const posts = t.calls.filter((c) => c.method === "POST");
  assert.equal(posts.length, 1);
  assert.deepEqual(posts[0].body, { query: "헤드폰", workflow: "discover" });
  assert.equal(posts[0].headers["X-CSRF-Token"], "csrf-1");
  assert.equal(t.$("connect").open, false);
  assert.equal(t.location.search, "?run=r9");
  assert.equal(t.$("workspace").hidden, false);
  assert.equal(t.$("research").hidden, true);
});

test("a connected visitor with a chosen browser gets no dialog and no hint, submits straight away, and the nav pill learns the browser", async () => {
  const t = boot({ routes: baseRoutes({ "/api/handlus/status": reply(READY), "POST /api/research/runs": reply({ run_id: "r1", status: "queued", stages: [] }, 202) }) });
  await t.app.start();
  assert.equal(t.env.shellStatus.selected_browser, "b1");
  assert.equal(t.$("connect").open, false);
  assert.equal(t.$("connect-hint").hidden, true);
  t.$("research-query").value = "모니터";
  t.$("research-form").dispatch("submit");
  await flush();
  assert.equal(t.calls.filter((c) => c.method === "POST").length, 1);
});

test("the dialog opens by itself only once and never over a run, a draft or the history drawer", async () => {
  const seen = boot({ routes: baseRoutes(), storage: { "sp-onboarding-v1": '"dismissed"' } });
  await seen.app.start();
  assert.equal(seen.$("connect").open, false);
  assert.equal(seen.$("connect-hint").hidden, false);
  const run = boot({ routes: baseRoutes({ "GET /api/research/runs/*": reply({ run_id: "r1", status: "running", query: "q", stages: [] }) }), search: "?run=r1" });
  await run.app.start();
  await flush();
  assert.equal(run.$("connect").open, false);
  const draft = boot({ routes: baseRoutes(), search: "?draft=commute-headphones" });
  await draft.app.start();
  assert.equal(draft.$("connect").open, false);
  assert.equal(draft.document.activeElement, draft.$("research-query"));
  const drawer = boot({ routes: baseRoutes(), search: "?history=open" });
  await drawer.app.start();
  assert.equal(drawer.$("connect").open, false);
  const unknown = boot({ routes: baseRoutes({ "/api/handlus/status": "offline" }), storage: { "sp-onboarding-v1": '"dismissed"' } });
  await unknown.app.start();
  assert.equal(unknown.$("connect-hint").hidden, true, "an unread status is unknown, never shown as not connected");
});

test("the hint link and the nav pill reopen the dialog; the close button and Escape return focus to the trigger", async () => {
  const t = boot({ routes: baseRoutes(), storage: { "sp-onboarding-v1": '"dismissed"' } });
  await t.app.start();
  t.$("connect-hint-open").focus();
  t.$("connect-hint-open").click();
  assert.equal(t.$("connect").open, true);
  assert.equal(t.document.activeElement, t.$("connect-title"));
  t.$("connect-close").click();
  assert.equal(t.$("connect").open, false);
  assert.equal(t.document.activeElement, t.$("connect-hint-open"));
  // The nav pill is a link to /#connect: the hash opens the dialog and leaves the address so the next click works again.
  // The pill lives in base.html, outside this template: from no focused trigger, focus falls back to the question.
  t.document.activeElement = t.document.body;
  t.location.hash = "#connect";
  t.handlers.hashchange();
  assert.equal(t.$("connect").open, true);
  assert.equal(t.location.hash, "#research");
  t.$("connect").close(); // what the browser does on Escape
  assert.equal(t.$("connect").open, false);
  assert.equal(t.document.activeElement, t.$("research-query"));
});

test("a ready browser shows the finish button; finishing stores the dialog as completed", async () => {
  const t = boot({ routes: baseRoutes({ "/api/handlus/status": reply(READY) }) });
  await t.app.start();
  t.app.openConnect();
  assert.equal(t.$("connect-continue").hidden, false);
  assert.equal(t.$("allow-link").hidden, true);
  assert.match(t.$("connect-message").textContent, /회사 크롬로 조사할 준비가 됐어요/);
  t.$("connect-continue").click();
  assert.equal(t.$("connect").open, false);
  assert.equal(t.store.get("sp-onboarding-v1"), '"completed"');
});

test("the connect panel picks a browser through the contract endpoint and handles a missing status endpoint", async () => {
  const listed = { connected: true, browsers: [{ id: "b1", name: "집 웨일" }, { id: "b2", name: "회사 크롬" }], selected_browser: null, checked_at: null, error: null };
  const t = boot({ routes: baseRoutes({ "/api/handlus/status": reply(listed), "POST /api/handlus/browser": ({ options }) => reply({ ...listed, selected_browser: JSON.parse(options.body).browser_id }) }) });
  await t.app.start();
  t.app.openConnect();
  const choices = t.$("browser-choices").querySelectorAll("button");
  assert.equal(choices.length, 2);
  assert.equal(t.$("state-signin").textContent, "됐어요");
  choices[1].click();
  await flush();
  const post = t.calls.find((c) => c.url === "/api/handlus/browser");
  assert.deepEqual(post.body, { browser_id: "b2" });
  assert.equal(post.headers["X-CSRF-Token"], "csrf-1");
  assert.equal(t.$("state-browser").textContent, "됐어요");

  const missing = boot({ routes: baseRoutes({ "/api/handlus/status": failReply(404, "http_error") }) });
  await missing.app.start();
  missing.app.openConnect();
  await flush();
  assert.match(missing.$("connect-message").textContent, /확인하지 못했어요/);
  assert.equal(missing.$("connect-skip").hidden, false);
  assert.equal(missing.$("connect-skip").textContent, "나중에 할게요");
});

test("install guidance follows the current browser and phones get the server path", async () => {
  const detect = require("../static/js/browser-detect.js").detect;
  const whale = boot({ routes: baseRoutes(), browser: detect({ userAgent: "Mozilla/5.0 (Macintosh) Chrome/130.0.0.0 Whale/4.29 Safari/537.36" }) });
  await whale.app.start();
  whale.app.openConnect();
  assert.match(whale.$("install-actions").textContent, /웨일에 확장 추가하기/);
  assert.equal(whale.$("other-browser-list").querySelectorAll("a").length, 3);
  const phone = boot({ routes: baseRoutes(), browser: detect({ userAgent: "Mozilla/5.0 (iPhone; CPU iPhone OS 18_2 like Mac OS X) Mobile/15E148 Safari/604.1" }) });
  await phone.app.start();
  phone.app.openConnect();
  assert.match(phone.$("install-copy").textContent, /컴퓨터 브라우저에서 동작해요/);
  assert.match(phone.$("install-actions").textContent, /서버로 바로 조사하기/);
});

test("the callback's connect result reopens the dialog with its message and cleans the address", async () => {
  const t = boot({ routes: baseRoutes(), search: "?connect_error=denied", hash: "#research", storage: { "sp-onboarding-v1": '"dismissed"' } });
  await t.app.start();
  assert.equal(t.$("connect").open, true);
  assert.match(t.$("connect-message").textContent, /허용을 취소했어요/);
  assert.equal(t.location.search, "");
});

test("an interrupted POST is never replayed: the visitor checks history first", async () => {
  const t = boot({ routes: baseRoutes({ "POST /api/research/runs": "hang" }), storage: { "sp-onboarding-v1": '"dismissed"' } });
  await t.app.start();
  t.$("research-query").value = "헤드폰";
  t.$("research-form").dispatch("submit");
  await flush();
  assert.equal(t.$("run-button").getAttribute("aria-busy"), "true");
  assert.equal(t.$("run-label").textContent, "요청 중");
  await t.advance(LIMITS.post);
  assert.equal(t.calls.filter((c) => c.method === "POST").length, 1);
  assert.match(t.$("form-error").textContent, /기록을 먼저 확인/);
  const check = t.$("form-error").querySelector("button");
  assert.equal(check.textContent, "내 기록 확인");
  check.click();
  await flush();
  assert.equal(t.calls.filter((c) => c.method === "POST").length, 1);
  assert.equal(t.calls.filter((c) => c.url === "/api/research/runs" && c.method === "GET").length, 2);
  assert.equal(t.$("run-button").disabled, false);
});

test("an inline deployment waits for the run inside the POST, then still never replays it", async () => {
  const routes = baseRoutes({ "/api/research/providers": reply({ ...PROVIDERS, run_mode: "inline" }), "POST /api/research/runs": "hang" });
  const t = boot({ routes, storage: { "sp-onboarding-v1": '"dismissed"' } });
  await t.app.start();
  t.$("research-query").value = "헤드폰";
  t.$("research-form").dispatch("submit");
  await flush();
  await t.advance(LIMITS.post);
  assert.equal(t.$("form-error").hidden, true);
  assert.equal(t.$("run-label").textContent, "요청 중");
  await t.advance(LIMITS.postInline - LIMITS.post);
  assert.match(t.$("form-error").textContent, /기록을 먼저 확인/);
  assert.equal(t.calls.filter((c) => c.method === "POST").length, 1);
  assert.ok(LIMITS.postInline < 60000, "the client gives up before the 60 s function limit");
});

const usableRun = (overrides = {}) => ({
  run_id: "r2", status: "completed", query: "헤드폰", workflow: "discover", budget_krw: 0, created_at: "2026-12-06T05:00:00Z",
  stages: [{ id: "plan", status: "completed" }, { id: "discover", status: "completed" }],
  report: {
    report_version: 2, outcome: "usable", empty: false, partial: false, effective_budget_krw: 0, query_plan: { effective_budget_krw: 0 },
    findings: [{ text: "제목에 접이식이라고 적혀 있어요.", fact_ids: ["f1"], source_ids: ["s1"] }],
    source_counts: { collected: 4, used: 3, excluded: 1 },
    model_groups: [{ candidate_ids: ["a", "b"], tokens: ["W800BT SE", "화이트"] }],
    sites: [{ site: "coupang", label: "쿠팡", listings: 1, state: "done", origin: "catalog", retrieved_via: "user_browser" }, { site: "lotteon", label: "롯데ON", listings: 0, state: "needs_user_action", origin: "discovered" }],
    candidates: [
      { id: "a", name: "긴 이름의 에디파이어 W800BT SE 화이트 무선 헤드폰", price_krw: 61900, price_basis: "listing_display", observed_at: "2026-12-06T05:00:00Z", affiliate: true, url: "https://www.coupang.com/vp/products/1", source_ids: ["s1", "w1"],
        unit_price: null, reason: "요청 조건에 해당하는 표기가 있어요: 접이식.",
        condition_cells: [{ criterion: "접이식", level: "prefer", state: "stated", field: "title", quote: "접이식", source_ids: ["s1"] }, { criterion: "가벼운 무게", level: "must", state: "stated", field: "quotes", quote: "무게는 235g으로 가벼운 편이에요.", source_ids: ["w1"] }] },
      { id: "b", name: "에디파이어 W800BT SE 화이트", price_krw: 63000, price_basis: "comparison_minimum", source_ids: ["s2"], condition_cells: [{ criterion: "접이식", level: "prefer", state: "unknown", field: null, quote: null, source_ids: [] }] },
    ],
    rejected_candidates: [{ id: "x", name: "골전도 이어폰", exclusion_reason: "요청한 품목·모델이 아니에요." }],
    sources: [
      { id: "s1", evidence_kind: "shopping_listing", site: "coupang", provider: "handlus", title: "에디파이어 W800BT SE 접이식", url: "https://www.coupang.com/vp/products/1", retrieved_via: "user_browser", affiliate: true, observed_at: "2026-12-06T05:00:00Z" },
      { id: "s2", evidence_kind: "shopping_listing", provider: "danawa", title: "에디파이어 W800BT SE", url: "https://prod.danawa.com/info/?pcode=1", observed_at: "2026-12-06T05:00:00Z" },
      { id: "w1", evidence_kind: "web_page", site: "example-review.kr", title: "W800BT SE 한 달 사용기", url: "https://example-review.kr/w800", quotes: ["무게는 235g으로 가벼운 편이에요."], observed_at: "2026-12-06T05:00:00Z" },
      { id: "x1", evidence_kind: "shopping_listing", provider: "danawa", title: "골전도 이어폰", url: "javascript:alert(1)", excluded: true, exclusion_reason: "요청 품목과 일치하지 않아요." },
    ],
    provider_errors: [],
  },
  ...overrides,
});

test("a usable report separates identity, price and source, shows 상한 없음, web quotes beside the cell and disclosure beside the link", async () => {
  const t = boot({ routes: baseRoutes({ "GET /api/research/runs/*": reply(usableRun()) }), search: "?run=r2" });
  await t.app.start();
  await flush();
  const report = t.$("report");
  assert.equal(report.hidden, false);
  assert.equal(report.querySelector("#rp-title").textContent, "헤드폰");
  assert.ok(report.querySelectorAll(".rp-scope li").some((li) => li.textContent === "상한 없음"));
  assert.ok(report.querySelectorAll(".rp-scope li").some((li) => li.textContent === "내 브라우저에서 읽은 자료"));
  const lead = report.querySelector(".rp-finding--lead");
  assert.equal(lead.querySelector("a").getAttribute("href"), "#src-s1");
  const row = report.querySelector(".rp-group-rows").querySelectorAll("tr")[1];
  assert.equal(row.querySelector(".rp-name").textContent, "긴 이름의 에디파이어 W800BT SE 화이트 무선 헤드폰");
  assert.equal(row.querySelector(".rp-price").textContent, "61,900원");
  assert.ok(row.textContent.includes("판매 페이지 표시가"));
  const head = report.querySelector(".rp-group-head");
  assert.equal(head.querySelector(".rp-group-title").textContent, "같은 모델로 보이는 판매처");
  assert.deepEqual(head.querySelectorAll(".rp-token").map(texts), ["W800BT SE", "화이트"]);
  const weightCell = row.querySelectorAll("td").find((td) => td.dataset.label === "가벼운 무게");
  assert.equal(weightCell.querySelector(".rp-quote").textContent, "무게는 235g으로 가벼운 편이에요.");
  assert.equal(weightCell.querySelector(".rp-cite").getAttribute("href"), "#src-w1");
  assert.match(weightCell.querySelector(".rp-cite").textContent, /웹 문서, example-review\.kr/);
  assert.ok(report.querySelector("thead").textContent.includes("가벼운 무게, 필수"));
  const link = row.querySelector(".rp-link");
  assert.equal(link.rel, "noopener noreferrer");
  assert.equal(link.href, "https://www.coupang.com/vp/products/1");
  assert.equal(link.parent.children[link.parent.children.indexOf(link) + 1].className, "rp-disclosure");
  const web = report.querySelector("#src-w1");
  assert.equal(web.querySelector(".rp-quote").textContent, "무게는 235g으로 가벼운 편이에요.");
  assert.match(web.querySelector(".rp-meta").textContent, /example-review\.kr, 서버에서 읽음/);
  assert.match(report.querySelector("#src-s1 .rp-meta").textContent, /내 브라우저에서 읽음/);
  const excluded = report.querySelector("#src-x1");
  assert.equal(excluded.querySelector("a"), null, "unsafe URL is not linked");
  assert.ok(excluded.querySelectorAll(".rp-flag").some((f) => f.textContent === "후보에서 제외"));
  assert.ok(excluded.textContent.includes("요청 품목과 일치하지 않아요."));
  assert.equal(report.querySelector(".rp-counts").textContent, "자료 4개를 읽고 3개를 썼어요. 1개는 후보에서 제외했어요.");
  assert.ok(!report.textContent.includes("·"), "no middle dots in visible copy");
  assert.equal(report.querySelector(".rp-calc a").getAttribute("href"), "/docs/compare?run=r2");
  const sites = report.querySelectorAll(".rp-site");
  assert.deepEqual(sites.map((s) => s.querySelector(".rp-site__name").textContent), ["쿠팡", "롯데ON"]);
  assert.match(sites[1].textContent, /브라우저에서 확인이 필요해요/);
  assert.match(sites[1].textContent, /웹 검색으로 찾음/);
});

test("excluding a site and adding one are kept for the owner and shown in the composer settings", async () => {
  const t = boot({ routes: baseRoutes({ "GET /api/research/runs/*": reply(usableRun()) }), search: "?run=r2" });
  await t.app.start();
  await flush();
  t.$("report").querySelectorAll(".rp-site button")[0].click();
  assert.deepEqual(JSON.parse(t.store.get("snapprice.sites")).exclude, ["coupang"]);
  const input = t.$("report").querySelector("#rp-site-add");
  input.value = "www.lotteon.com/p/123";
  t.$("report").querySelector(".rp-site-add").dispatch("submit");
  assert.equal(JSON.parse(t.store.get("snapprice.sites")).add[0].host, "lotteon.com");
  assert.ok(t.$("site-list").textContent.includes("lotteon.com"));
  assert.ok(t.$("site-list").textContent.includes("다시 넣기"));
});

test("snapshot refinement posts parent_snapshot, and a fresh child sends no cap", async () => {
  const t = boot({ routes: baseRoutes({ "GET /api/research/runs/*": reply(usableRun()), "POST /api/research/runs": reply({ run_id: "r3", status: "queued", stages: [] }, 202) }), search: "?run=r2" });
  await t.app.start();
  await flush();
  const form = t.$("report").querySelector(".rp-refine");
  t.$("report").querySelector("#refine-query").value = "5만 원 이하만";
  form.dispatch("submit");
  await flush();
  assert.deepEqual(t.calls.filter((c) => c.method === "POST")[0].body, { query: "5만 원 이하만", workflow: "discover", scope: "parent_snapshot", parent_run_id: "r2" });
  const t2 = boot({ routes: baseRoutes({ "GET /api/research/runs/*": reply(usableRun()), "POST /api/research/runs": reply({ run_id: "r4", status: "queued", stages: [] }, 202) }), search: "?run=r2" });
  await t2.app.start();
  await flush();
  t2.$("report").querySelector("#refine-query").value = "가벼운 제품";
  t2.$("report").querySelectorAll(".rp-next__actions button").find((b) => b.textContent === "새로 찾아보기").click();
  await flush();
  assert.deepEqual(t2.calls.filter((c) => c.method === "POST")[0].body, { query: "가벼운 제품", workflow: "discover", parent_run_id: "r2" });
});

test("empty says nothing matched; unavailable says it could not look, names each cause and invents no product", async () => {
  const empty = usableRun({ report: { outcome: "empty", empty: true, partial: false, candidates: [], findings: [], sources: [], source_counts: { collected: 0, used: 0, excluded: 0 }, provider_errors: [] } });
  const t = boot({ routes: baseRoutes({ "GET /api/research/runs/*": reply(empty) }), search: "?run=r2" });
  await t.app.start();
  await flush();
  assert.match(t.$("report").textContent, /조건에 맞는 상품을 찾지 못했어요/);
  assert.equal(t.$("report").querySelector(".rp-table"), null);
  const unavailable = { run_id: "r3", status: "failed", query: "물", workflow: "discover", error: { code: "blocked", message: "상품 정보를 가져오지 못했어요." }, stages: [],
    report: { report_version: 2, outcome: "unavailable", partial: true, empty: false, candidates: [], sources: [], findings: [], provider_errors: [{ provider: "danawa", code: "blocked", stage: "discover" }, { provider: "kskill_coupang", code: "upstream_restricted", stage: "discover" }] } };
  const u = boot({ routes: baseRoutes({ "GET /api/research/runs/*": reply(unavailable) }), search: "?run=r3" });
  await u.app.start();
  await flush();
  const text = u.$("report").textContent;
  assert.match(text, /상품 정보를 가져오지 못했어요/);
  assert.match(text, /다나와, 상품 찾기: 사이트가 요청을 막았어요/);
  assert.match(text, /쿠팡, 상품 찾기: 제공처가 이용을 제한했어요/);
  assert.doesNotMatch(text, /조건에 맞는 상품을 찾지 못했어요/);
  assert.equal(u.$("report").querySelector(".rp-table"), null);
  assert.ok(u.$("report").querySelectorAll("button").some((b) => b.textContent === "내 브라우저 연결"));
  assert.ok(u.$("report").querySelectorAll("button").some((b) => b.textContent === "질문 고치기"));
});

test("a late response for an earlier run never replaces the run opened after it", async () => {
  const pending = {};
  const t = boot({ routes: baseRoutes({ "GET /api/research/runs/*": ({ url }) => new Promise((r) => { pending[url.split("/").pop()] = r; }) }) });
  await t.app.start();
  t.app.openRun("old");
  await flush();
  t.app.openRun("new");
  await flush();
  pending.new(reply(usableRun({ run_id: "new", query: "새 질문" })));
  await flush();
  pending.old(reply(usableRun({ run_id: "old", query: "예전 질문" })));
  await flush();
  assert.equal(t.$("report").querySelector("#rp-title").textContent, "새 질문");
  assert.equal(t.app.state.run.run_id, "new");
});

test("404 is one missing-record message; an offline read keeps a retry instead", async () => {
  const t = boot({ routes: baseRoutes({ "GET /api/research/runs/*": failReply(404, "not_found") }), search: "?run=gone" });
  await t.app.start();
  await flush();
  assert.equal(t.$("report").querySelector("#rp-title").textContent, "조사를 찾을 수 없어요");
  const off = boot({ routes: baseRoutes({ "GET /api/research/runs/*": "offline" }), search: "?run=r2" });
  await off.app.start();
  await flush();
  assert.equal(off.$("run-title").textContent, "조사를 불러오지 못했어요");
  assert.ok(off.$("run-message").querySelectorAll("button").some((b) => b.textContent === "다시 불러오기"));
  assert.equal(off.$("report").hidden, true);
});

test("watching polls one read at a time with backoff, pauses while hidden and stops at the 180 s wall clock", async () => {
  let reads = 0, inflight = 0, most = 0;
  const running = { run_id: "r5", status: "running", query: "헤드폰", workflow: "discover", stages: [{ id: "browser", status: "running", label: "내 브라우저로 읽기" }],
    progress: { sites: [{ site: "coupang", label: "쿠팡", state: "reading" }, { site: "naver", label: "네이버 쇼핑", state: "needs_user_action" }, { site: "danawa", label: "다나와", state: "done", listings: 12 }] } };
  const t = boot({ routes: baseRoutes({ "GET /api/research/runs/*": async () => { reads += 1; inflight += 1; most = Math.max(most, inflight); await flush(1); inflight -= 1; return reply(running); } }), search: "?run=r5" });
  await t.app.start();
  await flush();
  assert.equal(t.$("run-progress").hidden, false);
  assert.deepEqual(t.$("run-sites").querySelectorAll(".st-sitelive__state").map(texts), ["읽는 중", "브라우저에서 확인이 필요해요", "12개 찾음"]);
  assert.equal(t.$("run-flow").querySelector('[data-flow="research"]').getAttribute("aria-current"), "step");
  const afterOpen = reads;
  await t.advance(LIMITS.pollMin);
  assert.equal(reads, afterOpen + 1);
  t.env.hidden = true;
  t.handlers.visibility();
  const atHide = reads;
  await t.advance(60000);
  assert.equal(reads, atHide, "no background polling while hidden");
  t.env.hidden = false;
  t.handlers.visibility();
  await flush();
  assert.equal(reads, atHide + 1, "one read on return");
  await t.advance(LIMITS.watch);
  assert.match(t.$("run-message").textContent, /예상보다 오래 걸려요/);
  const atDeadline = reads;
  await t.advance(30000);
  assert.equal(reads, atDeadline);
  assert.equal(most, 1);
  t.$("run-message").querySelector("button").click();
  await flush();
  assert.equal(reads, atDeadline + 1);
});

test("delete hides the row for six seconds with undo; undo sends nothing and a failed delete restores only that row", async () => {
  const runs = [{ run_id: "a", query: "첫 질문", status: "completed", created_at: "2026-12-06T01:00:00Z" }, { run_id: "b", query: "둘째 질문", status: "completed", created_at: "2026-12-06T02:00:00Z", parent_run_id: "a" }];
  let deleteReply = reply({ deleted: true });
  const t = boot({ routes: baseRoutes({ "GET /api/research/runs": reply({ runs }), "DELETE /api/research/runs/a": () => deleteReply, "DELETE /api/research/runs/b": () => failReply(500, "upstream_error", "잠시 뒤 다시 시도해 주세요.") }) });
  await t.app.start();
  assert.match(t.$("history-list").textContent, /이전 조사에서 이어짐/);
  const rowA = t.$("history-list").querySelector('[data-run-id="a"]');
  rowA.querySelector(".st-row__delete").click();
  assert.equal(t.$("toast").hidden, false);
  assert.equal(rowA.hidden, true);
  await t.advance(LIMITS.undo - 1);
  t.$("toast-undo").click();
  await t.advance(LIMITS.undo);
  assert.equal(t.calls.filter((c) => c.method === "DELETE").length, 0);
  assert.equal(t.$("history-list").querySelectorAll(".st-row").length, 2);
  t.$("history-list").querySelector('[data-run-id="b"] .st-row__delete').click();
  await t.advance(LIMITS.undo);
  assert.equal(t.calls.filter((c) => c.method === "DELETE").length, 1);
  const rowB = t.$("history-list").querySelector('[data-run-id="b"]');
  assert.equal(rowB.hidden, false);
  assert.match(rowB.textContent, /기록을 지우지 못했어요/);
  assert.equal(t.$("history-list").querySelector('[data-run-id="a"]').hidden, false);
  t.$("history-list").querySelector('[data-run-id="a"] .st-row__delete').click();
  await t.advance(LIMITS.undo);
  assert.equal(t.$("history-list").querySelector('[data-run-id="a"]'), null);
});

test("leaving the page inside the undo window cancels the unsent delete", async () => {
  const runs = [{ run_id: "a", query: "첫 질문", status: "completed", created_at: "2026-12-06T01:00:00Z" }];
  const t = boot({ routes: baseRoutes({ "GET /api/research/runs": reply({ runs }) }) });
  await t.app.start();
  t.$("history-list").querySelector(".st-row__delete").click();
  t.handlers.pagehide();
  await t.advance(LIMITS.undo * 2);
  assert.equal(t.calls.filter((c) => c.method === "DELETE").length, 0);
});

test("reopening from history restores the question and mode after the async read, and presents the report once", async () => {
  let release;
  const presented = [];
  const runs = [{ run_id: "saved", query: "저장된 질문", workflow: "reviews", status: "completed", created_at: "2026-10-08T00:00:00Z" }];
  const saved = { run_id: "saved", query: "저장된 질문", workflow: "reviews", status: "completed", stages: [], report: { outcome: "usable", candidates: [], findings: [{ text: "영상 2개를 모았어요.", source_ids: [] }], sources: [] } };
  const motion = { presets: {}, applyPreset: () => false, reportPresented: (el) => presented.push(el) };
  const t = boot({ motion, routes: baseRoutes({ "GET /api/research/runs": reply({ runs }), "GET /api/research/runs/*": () => new Promise((r) => { release = () => r(reply(saved)); }) }) });
  await t.app.start();
  t.$("history-list").querySelector(".st-row__open").click();
  await flush();
  assert.equal(presented.length, 0, "nothing changes before the read resolves");
  assert.equal(t.location.search, "?run=saved");
  release();
  await flush();
  assert.equal(t.$("research-query").value, "저장된 질문");
  assert.equal(t.$("mode-group").querySelector('[data-workflow="reviews"]').getAttribute("aria-checked"), "true");
  assert.equal(presented.length, 1);
  t.app.renderRun(saved);
  assert.equal(presented.length, 1, "re-rendering the same report does not replay its arrival");
  assert.equal(t.$("history-list").querySelector('[data-run-id="saved"]').getAttribute("aria-current"), "true");
  assert.ok(t.$("report").querySelectorAll("button").some((b) => b.textContent === "이어서 조사하기"));
});

test("?history=open opens the drawer once, child runs sit under their parent, and closing returns focus to the hamburger", async () => {
  const runs = [
    { run_id: "b", query: "둘째 질문", status: "running", created_at: "2026-12-06T02:00:00Z", parent_run_id: "a" },
    { run_id: "a", query: "첫 질문", status: "completed", created_at: "2026-12-06T01:00:00Z" },
    { run_id: "c", query: "셋째 질문", status: "failed", created_at: "2026-12-06T03:00:00Z" },
  ];
  const t = boot({ routes: baseRoutes({ "GET /api/research/runs": reply({ runs }) }), search: "?history=open" });
  await t.app.start();
  assert.equal(t.$("history").open, true);
  assert.equal(t.location.search, "", "the flag leaves the address");
  assert.equal(t.$("history-toggle").getAttribute("aria-expanded"), "true");
  const rail = t.$("history-list").querySelectorAll(".st-row").map((r) => [r.dataset.runId, r.dataset.depth, r.dataset.status]);
  assert.deepEqual(rail, [["a", "0", "done"], ["b", "1", "active"], ["c", "0", "failed"]]);
  assert.match(t.$("history-list").querySelector('[data-run-id="c"]').textContent, /실패/);
  t.$("history-close").click();
  assert.equal(t.$("history").open, false);
  assert.equal(t.document.activeElement, t.$("history-toggle"));
  assert.equal(t.$("history-toggle").getAttribute("aria-expanded"), "false");
  t.$("history-toggle").click();
  assert.equal(t.$("history").open, true);
  t.$("history-new").click();
  assert.equal(t.$("history").open, false);
  assert.equal(t.document.activeElement, t.$("research-query"), "새 질문 lands in the composer, not on the hamburger");
});

test("back to the studio address leaves the report and restores the composer", async () => {
  const t = boot({ routes: baseRoutes({ "GET /api/research/runs/*": reply(usableRun()) }), search: "?run=r2" });
  await t.app.start();
  await flush();
  assert.equal(t.$("research").hidden, true);
  t.location.search = "";
  t.handlers.popstate();
  assert.equal(t.$("research").hidden, false);
  assert.equal(t.$("workspace").hidden, true);
  assert.ok(t.document.querySelectorAll("[data-marketing]").every((el) => !el.hidden));
});

test("the submit stands alone after the settings; the example report sits only in the closing band, beside its CTA", () => {
  const body = makeDocument().body;
  const actions = body.querySelector(".st-form__actions");
  // 조사하기 leads its own group; only its status notes follow it below, never a link or control beside it.
  assert.deepEqual(actions.children.filter((c) => c instanceof El).map((c) => c.id), ["run-button", "connect-hint", "run-reason", "form-error"]);
  assert.equal(actions.querySelector("#sample-link"), null, "no example link in the submit group");
  const form = body.querySelector("#research-form").children.filter((c) => c instanceof El);
  assert.ok(form.indexOf(body.querySelector("#settings")) < form.indexOf(actions));
  assert.equal(body.querySelector("#research").querySelector("#sample-link"), null, "the hero carries no example link");
  const pair = body.querySelector("#closing").querySelector(".st-close__actions").children.filter((c) => c instanceof El);
  assert.deepEqual(pair.map((c) => c.id), ["closing-cta", "sample-link"]);
  assert.equal(pair[1].getAttribute("href"), "/examples/commute-headphones");
  assert.ok(pair[1].classList.contains("button--secondary") && !pair[1].classList.contains("button--primary"), "one accent stays on 조사하기");
  const html = fs.readFileSync(path.join(__dirname, "..", "templates", "studio.html"), "utf8").replace(/\{[{%#][\s\S]*?[}%#]\}/g, "");
  assert.doesNotMatch(html.replace(/<[^>]+>/g, " "), /·/, "no middle dots in visible studio copy");
});
