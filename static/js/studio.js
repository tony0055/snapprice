"use strict";
/* Studio (/): composer, Handlus connect step, run watching, report R1-R4 and owner history.
   Pure helpers are exported for Node tests; createStudio(env) owns the DOM and every request. External text only
   ever reaches the page through textContent, and links pass safeURL. */
(() => {
  const WORKFLOWS = Object.freeze({
    discover: { label: "상품 찾기", help: "조건에 맞는 상품을 찾아 후보마다 맞는 조건과 아직 모르는 조건을 나눠 보여줘요." },
    compare: { label: "두 제품 비교", help: "두 제품 이름을 함께 적으면 같은 기준으로 가격과 조건을 나란히 놓아요." },
    reviews: { label: "후기 영상", help: "유튜브 후기 영상의 제목, 설명, 채널, 게시일을 모아요. 영상을 보거나 내용을 분석하지는 않아요." },
  });
  // postInline: a serverless deployment (run_mode "inline") answers the POST only after the run finishes, under its 60 s function limit.
  const LIMITS = Object.freeze({ pollMin: 2000, pollMax: 5000, watch: 180000, get: 10000, post: 20000, postInline: 58000, undo: 6000 });
  const STATUS = { queued: "대기 중", running: "조사 중", completed: "완료", failed: "조사하지 못함" };
  // History rail: three visible states, each with its own dot.
  const RAIL = { queued: ["active", "진행 중"], running: ["active", "진행 중"], completed: ["done", "완료"], failed: ["failed", "실패"] };
  const STAGE = { plan: "질문 읽기", browser: "내 브라우저로 읽기", discover: "상품 찾기", compare: "후보 찾기", reviews: "후기 영상 찾기", web: "웹 문서 읽기", synthesize: "근거 정리" };
  const STAGE_STATE = { pending: "대기", running: "진행 중", completed: "끝남", failed: "실패", skipped: "건너뜀" };
  const CAUSE = {
    blocked: "사이트가 요청을 막았어요.", upstream_restricted: "제공처가 이용을 제한했어요.", quota: "사용량 한도에 닿았어요.",
    timeout: "시간 안에 답이 오지 않았어요.", invalid_response: "받은 내용을 읽지 못했어요.", unavailable: "지금은 연결할 수 없어요.",
    needs_user_action: "브라우저에서 확인이 필요해요.", not_connected: "내 브라우저가 연결되어 있지 않아요.", expired: "브라우저 연결이 만료됐어요.",
  };
  const CONDITION = { stated: "적혀 있어요", contradicted: "다르게 적혀 있어요", unknown: "확인할 자료가 없어요" };
  const SITE_STATE = { pending: "대기", reading: "읽는 중", done: "끝남", needs_user_action: "브라우저에서 확인이 필요해요", failed: "읽지 못했어요", skipped: "건너뜀" };
  const ORIGIN = { catalog: "질문에 맞춰 고름", discovered: "웹 검색으로 찾음", visitor: "직접 추가" };
  const BASIS = { listing_display: "판매 페이지 표시가", comparison_minimum: "가격 비교 최저가", display_before_shipping: "배송비 빼고" };
  const UNIT = { each: "개당", "100ml": "100ml당", "100g": "100g당" };
  const PROVIDER = { kskill_coupang: "쿠팡", coupang: "쿠팡", danawa: "다나와", naver_shopping: "네이버 쇼핑", youtube: "유튜브", web_evidence: "웹 문서", handlus: "내 브라우저", gemini: "Gemini" };
  // Set when the connect dialog closes for the first time (dismissed or completed); it never opens by itself again.
  const ONBOARDING_KEY = "sp-onboarding-v1";
  const CONNECT_ERROR = {
    denied: "허용을 취소했어요. 원하면 다시 허용할 수 있어요.",
    invalid_state: "연결 요청이 만료됐어요. 다시 허용해 주세요.",
    not_connected: "세션을 다시 불러온 뒤 허용해 주세요.",
    expired: "연결이 만료됐어요. 허용하러 가기를 다시 눌러 주세요.",
    quota: "이번 주 Handlus 사용량을 모두 썼어요. 서버로 조사를 이어갈 수 있어요.",
    unavailable: "Handlus 연결 상태를 확인하지 못했어요. 잠시 뒤 다시 확인해 주세요.",
  };

  const tidy = (text) => String(text ?? "").replace(/\s*·\s*/g, ", ");
  const formatKRW = (value) => new Intl.NumberFormat("ko-KR").format(value) + "원";
  function formatWhen(iso, withTime = false) {
    const date = new Date(iso);
    if (!iso || Number.isNaN(date.getTime())) return null;
    const options = { timeZone: "Asia/Seoul", month: "long", day: "numeric", ...(withTime ? { hour: "numeric", minute: "2-digit" } : {}) };
    return new Intl.DateTimeFormat("ko-KR", options).format(date);
  }
  function safeURL(value) {
    try {
      const url = new URL(value);
      return (url.protocol === "https:" || url.protocol === "http:") && !url.username && !url.password ? url.href : null;
    } catch { return null; }
  }
  const workflowReady = (providers, workflow) => providers.some((p) => p.configured && Array.isArray(p.capabilities) && p.capabilities.includes(workflow));

  function suggestWorkflow(text) {
    const value = String(text || "");
    if (/(후기|리뷰)\s*영상|유튜브/i.test(value)) return "reviews";
    const comparing = /비교|\bvs\b|versus|중에\s*(?:어느|뭐)|어느\s*(?:게|쪽)|뭐가\s*(?:더\s*)?나/i.test(value);
    const models = value.match(/[A-Za-z]+[-\s]?\d+[A-Za-z0-9-]*/g) || [];
    const pair = /\S+\s*(?:\bvs\b|와|과|랑|하고)\s+\S+/i.test(value);
    return comparing && (models.length >= 2 || pair) ? "compare" : "discover";
  }

  function makePayload(query, budget, workflow, options = {}) {
    const opts = typeof options === "string" ? { parent: options } : options || {};
    const clean = String(query ?? "").trim().replace(/[\r\n\t]+/g, " ");
    if (!clean || clean.length > 1000) throw Object.assign(new Error("찾는 제품과 조건을 1,000자 안으로 적어 주세요."), { field: "query" });
    if (!WORKFLOWS[workflow]) throw Object.assign(new Error("조사 방식을 골라 주세요."), { field: "workflow" });
    const data = { query: clean, workflow };
    if (budget !== "" && budget != null) {
      const amount = Number(budget);
      if (!Number.isInteger(amount) || amount < 0 || amount > 100000000) throw Object.assign(new Error("예산은 0원부터 1억 원까지 정수로 적어 주세요."), { field: "budget" });
      data.budget_krw = amount;
    }
    const priorities = String(opts.priorities ?? "").trim();
    if (priorities) data.priorities = priorities.slice(0, 300);
    if (opts.scope === "parent_snapshot") data.scope = "parent_snapshot";
    if (opts.parent) data.parent_run_id = opts.parent;
    if (opts.sites && (opts.sites.add?.length || opts.sites.exclude?.length)) data.sites = { add: [...opts.sites.add], exclude: [...opts.sites.exclude] };
    return data;
  }
  // A fresh follow-up never resends the old form budget, so the new question can lower the inherited cap.
  const makeFollowupPayload = (query, workflow, parent) => makePayload(query, "", workflow, { parent });
  function makeSnapshotPayload(query, workflow, parent, budget = "") {
    if (workflow !== "discover" && workflow !== "compare") throw Object.assign(new Error("저장한 후보 좁히기는 상품 조사에서만 할 수 있어요."), { field: "workflow" });
    return makePayload(query, budget, workflow, { parent, scope: "parent_snapshot" });
  }

  function summarizeSources(sources) {
    const excluded = sources.filter((s) => s.excluded === true).length;
    return { used: sources.length - excluded, excluded, collected: sources.length };
  }
  function sourceCounts(report) {
    const c = report?.source_counts;
    if (c && Number.isInteger(c.collected) && Number.isInteger(c.used) && Number.isInteger(c.excluded)) return { used: c.used, excluded: c.excluded, collected: c.collected };
    return summarizeSources(report?.sources || []);
  }
  const sourceExclusion = (s) => (s.excluded === true ? { label: "후보에서 제외", reason: tidy(s.exclusion_reason) || "서버가 후보에서 제외한 자료예요." } : null);

  function reportOutcome(run) {
    const report = run?.report;
    if (run?.status === "failed" && (!report || !(report.candidates || []).length)) return "unavailable";
    if (!report) return null;
    const outcome = report.outcome;
    if (outcome === "unavailable") return "unavailable";
    if ((outcome === "empty" || report.empty === true) && (report.partial === true || outcome === "partial")) return "partial-empty";
    if (outcome === "empty" || outcome === "partial" || outcome === "usable") return outcome;
    const candidates = (report.candidates || []).length;
    if (!candidates) return (report.provider_errors || []).length ? "partial-empty" : "empty";
    return (report.provider_errors || []).length || report.partial === true ? "partial" : "usable";
  }

  function budgetText(report, run) {
    const value = report?.effective_budget_krw ?? report?.query_plan?.effective_budget_krw ?? run?.budget_krw;
    if (value == null || value === 0) return "상한 없음";
    return "예산 " + formatKRW(value) + " 이하" + (report?.query_plan?.budget_origin === "question" ? ", 질문에서 읽음" : "");
  }

  const viaOf = (s) => (s?.retrieved_via === "user_browser" ? "user_browser" : "server");
  function researchPath(report) {
    if (report?.scope === "parent_snapshot") return "snapshot";
    return (report?.sources || []).some((s) => viaOf(s) === "user_browser") ? "user_browser" : "server";
  }
  const siteLabel = (s) => tidy(s?.site_label || s?.label || PROVIDER[s?.provider] || s?.site || s?.provider || "이름 없는 사이트");

  // Per-site rows come from the server (report.sites, run.progress.sites or a stage's sites); without them the
  // report's own listing sources are counted, never guessed.
  function siteRows(run) {
    const raw = run?.report?.sites || run?.progress?.sites || (run?.stages || []).flatMap((s) => s.sites || []);
    if (Array.isArray(raw) && raw.length) {
      return raw.filter((r) => r && (r.site || r.label)).map((r) => ({
        id: String(r.site || r.label), label: siteLabel(r), state: SITE_STATE[r.state] ? r.state : null,
        listings: Number.isInteger(r.listings) ? r.listings : null, origin: ORIGIN[r.origin] ? r.origin : null, via: r.retrieved_via === "user_browser" ? "user_browser" : r.retrieved_via ? "server" : null,
      }));
    }
    const counts = new Map();
    for (const s of run?.report?.sources || []) {
      if (s.evidence_kind !== "shopping_listing" || s.excluded) continue;
      const key = s.site || s.provider || "unknown";
      const row = counts.get(key) || { id: key, label: siteLabel(s), state: "done", listings: 0, origin: null, via: viaOf(s) };
      row.listings += 1;
      counts.set(key, row);
    }
    return [...counts.values()];
  }

  // Groups are a server claim (exact model code and variant tokens); the client only validates and displays them.
  function modelGroups(report) {
    const ids = new Set((report?.candidates || []).map((c) => c.id));
    const used = new Set();
    return (Array.isArray(report?.model_groups) ? report.model_groups : []).flatMap((g) => {
      const members = (g?.candidate_ids || []).filter((id) => ids.has(id) && !used.has(id));
      const tokens = (g?.tokens || []).filter((t) => typeof t === "string" && t.trim());
      if (members.length < 2 || !tokens.length) return [];
      members.forEach((id) => used.add(id));
      return [{ tokens, members }];
    });
  }

  function unitPriceText(unit) {
    if (!unit || !Number.isInteger(unit.numerator_krw) || !Number.isInteger(unit.denominator) || unit.denominator <= 0 || !UNIT[unit.unit]) return null;
    return UNIT[unit.unit] + " 약 " + formatKRW(Math.round(unit.numerator_krw / unit.denominator));
  }

  function connectState(status) {
    if (!status) return { install: "unknown", signin: "unknown", allow: "unknown", browser: "unknown", ready: false };
    const connected = status.connected === true && status.error !== "expired";
    const browsers = Array.isArray(status.browsers) ? status.browsers : [];
    const selected = browsers.some((b) => b.id === status.selected_browser);
    return {
      install: browsers.length ? "done" : connected && !status.error ? "todo" : "unknown",
      signin: connected ? "done" : "todo",
      allow: connected ? "done" : "todo",
      browser: selected ? "done" : connected && browsers.length ? "todo" : "unknown",
      ready: connected && selected && !status.error,
    };
  }

  function normalizeSiteInput(text) {
    const value = String(text || "").trim();
    if (!value) throw new Error("사이트 주소나 상품 주소를 적어 주세요.");
    const withScheme = /^[a-z][a-z0-9+.-]*:/i.test(value) ? value : "https://" + value;
    const safe = safeURL(withScheme);
    const url = safe && new URL(safe);
    if (!url || !/^[a-z0-9.-]+\.[a-z]{2,}$/i.test(url.hostname)) throw new Error("https://로 시작하는 사이트 주소를 적어 주세요.");
    const host = url.hostname.replace(/^www\./, "");
    return url.pathname.length > 1 || url.search ? { kind: "url", value: url.href, host } : { kind: "site", value: host, host };
  }

  const pollDelay = (attempt) => Math.min(LIMITS.pollMax, LIMITS.pollMin + Math.max(0, attempt - 1) * 500);

  function createStudio(env) {
    const { document: doc } = env;
    const $ = (id) => {
      const el = doc.getElementById(id);
      if (!el) throw new Error("studio markup is missing #" + id);
      return el;
    };
    const node = (tag, cls, text) => {
      const n = doc.createElement(tag);
      if (cls) n.className = cls;
      if (text != null) n.textContent = String(text);
      return n;
    };
    const button = (label, cls = "button button--secondary") => { const b = node("button", cls, label); b.type = "button"; return b; };
    const announce = (message) => { env.live && (env.live.textContent = message); };
    const motion = env.motion || null;
    const read = (key, fallback) => { try { const v = env.storage?.getItem(key); return v == null ? fallback : JSON.parse(v); } catch { return fallback; } };
    const write = (key, value) => { try { env.storage?.setItem(key, JSON.stringify(value)); } catch { /* storage blocked: the choice lasts for this page */ } };

    const state = {
      csrf: "", bootstrapTask: null, providers: [], providersMeta: {}, providersLoaded: false, providersError: null,
      busy: false, run: null, generation: 0, controller: null, timer: null, watch: null,
      history: [], pendingDelete: null, connection: null, connectionChecked: false, connectReturn: null,
      sites: (() => { const v = read("snapprice.sites", null); return { add: Array.isArray(v?.add) ? v.add.slice(0, 20) : [], exclude: Array.isArray(v?.exclude) ? v.exclude.slice(0, 40) : [] }; })(),
      workflow: "discover", workflowManual: false,
    };

    function failure(message, code, status) { return Object.assign(new Error(message), { code, status }); }
    async function ensureBootstrap() {
      if (state.csrf) return;
      if (!state.bootstrapTask) {
        state.bootstrapTask = api("/api/bootstrap", { boot: true })
          .then((data) => { if (!data?.csrf_token) throw failure("세션을 시작하지 못했어요.", "session", 0); state.csrf = data.csrf_token; })
          .finally(() => { state.bootstrapTask = null; });
      }
      return state.bootstrapTask;
    }
    async function api(path, { method = "GET", body, signal, timeout = LIMITS.get, boot = false, retried = false } = {}) {
      if (!boot) await ensureBootstrap();
      const controller = new AbortController();
      const relay = () => controller.abort();
      signal?.addEventListener?.("abort", relay, { once: true });
      let timedOut = false;
      const timer = env.setTimeout(() => { timedOut = true; controller.abort(); }, timeout);
      const headers = { Accept: "application/json" };
      if (method !== "GET") headers["X-CSRF-Token"] = state.csrf;
      if (body !== undefined) headers["Content-Type"] = "application/json";
      let response;
      try {
        response = await env.fetch(path, { method, headers, credentials: "same-origin", body: body === undefined ? undefined : JSON.stringify(body), signal: controller.signal });
      } catch (error) {
        if (timedOut) throw failure("서버가 제때 답하지 않았어요.", "timeout", 0);
        if (signal?.aborted || error?.name === "AbortError") throw Object.assign(new Error("aborted"), { name: "AbortError" });
        throw failure("서버에 연결하지 못했어요. 인터넷 연결을 확인해 주세요.", "network", 0);
      } finally {
        env.clearTimeout(timer);
        signal?.removeEventListener?.("abort", relay);
      }
      let payload;
      try { payload = await response.json(); } catch { throw failure(response.status === 404 ? "찾을 수 없어요." : "서버 응답을 읽지 못했어요.", response.status === 404 ? "not_found" : "bad_response", response.status); }
      const sessionLost = response.status === 401 || (response.status === 403 && payload?.code === "csrf");
      if (sessionLost && !boot && !retried) { state.csrf = ""; await ensureBootstrap(); return api(path, { method, body, signal, timeout, retried: true }); }
      if (!response.ok || payload?.status !== "success") throw failure(payload?.message || "요청을 처리하지 못했어요.", payload?.code, response.status);
      return payload.data;
    }

    /* ---------- composer ---------- */
    const modeButtons = () => [...$("mode-group").querySelectorAll("[data-workflow]")];
    function setWorkflow(workflow, { manual = false } = {}) {
      if (!WORKFLOWS[workflow]) return;
      state.workflow = workflow;
      if (manual) state.workflowManual = true;
      modeButtons().forEach((b) => {
        const on = b.dataset.workflow === workflow;
        if (b.getAttribute("aria-checked") !== String(on)) b.setAttribute("aria-checked", String(on));
        b.tabIndex = on ? 0 : -1;
      });
      $("mode-help").textContent = WORKFLOWS[workflow].help;
      $("mode-summary").textContent = WORKFLOWS[workflow].label;
      updateSubmit();
    }
    function setFlow(step) {
      $("run-flow").querySelectorAll("[data-flow]").forEach((li) => {
        if (li.dataset.flow === step) li.setAttribute("aria-current", "step");
        else li.removeAttribute("aria-current");
      });
    }
    function fieldError(id, message, input) {
      $(id).textContent = message || "";
      $(id).hidden = !message;
      if (input) input.setAttribute("aria-invalid", String(Boolean(message)));
    }
    function updateSubmit() {
      const ready = workflowReady(state.providers, state.workflow);
      const run = $("run-button");
      run.disabled = state.busy || !state.providersLoaded || !ready;
      run.setAttribute("aria-busy", String(state.busy));
      $("run-label").textContent = state.busy ? "요청 중" : "조사하기";
      let reason = "";
      if (state.providersError) reason = "조사 도구 상태를 불러오지 못했어요.";
      else if (state.providersLoaded && !ready) reason = WORKFLOWS[state.workflow].label + "에 쓸 검색 도구가 이 서버에 없어요. 다른 조사 방식을 고르거나 묶음과 배송비 계산에서 직접 비교할 수 있어요.";
      $("run-reason").replaceChildren();
      if (reason) {
        $("run-reason").append(doc.createTextNode(reason + " "));
        if (state.providersError) {
          const retry = button("다시 확인");
          retry.addEventListener("click", () => loadProviders());
          $("run-reason").append(retry);
        } else {
          const link = node("a", "sp-link", "직접 비교하기");
          link.href = "/docs/compare";
          $("run-reason").append(link);
        }
      }
      $("run-reason").hidden = !reason;
    }
    function readForm() {
      fieldError("query-error", "", $("research-query"));
      fieldError("budget-error", "", $("budget"));
      try {
        const sites = state.providersMeta.site_preferences === true ? state.sites : null;
        return makePayload($("research-query").value, $("budget").value, state.workflow, { priorities: $("priorities").value, sites });
      } catch (error) {
        if (error.field === "budget") { $("settings").open = true; fieldError("budget-error", error.message, $("budget")); $("budget").focus(); }
        else { fieldError("query-error", error.message, $("research-query")); $("research-query").focus(); }
        return null;
      }
    }
    function submit() {
      if (state.busy) return;
      const payload = readForm();
      // The server reads through the visitor's browser when it is connected and falls back to the server path itself.
      if (payload) startRun(payload);
    }

    /* ---------- providers, connection, history ---------- */
    async function loadProviders() {
      try {
        const data = await api("/api/research/providers");
        state.providers = Array.isArray(data?.providers) ? data.providers : [];
        state.providersMeta = data && typeof data === "object" ? data : {};
        state.providersError = null;
      } catch (error) { state.providersError = error; }
      state.providersLoaded = true;
      updateSubmit();
      renderSiteSettings();
    }
    async function loadConnection() {
      try { state.connection = await api("/api/handlus/status"); }
      catch (error) { state.connection = { connected: false, browsers: [], selected_browser: null, checked_at: null, error: error.status === 401 ? "not_connected" : "unavailable" }; }
      state.connectionChecked = true;
      renderConnect();
      env.shell?.connection?.(state.connection);
    }

    /* The connect dialog (dialog#connect): opened once on a first plain visit, then from the nav pill (/#connect), the
       hint under the submit, a report's connect button, or the Handlus callback. Any close counts as seen. */
    function openConnect({ message = "", trigger = null } = {}) {
      const dialog = $("connect");
      if (message) $("connect-message").textContent = message;
      renderConnect();
      if (!dialog.open) { state.connectReturn = trigger || doc.activeElement; dialog.showModal(); }
      $("connect-title").focus();
      // not_connected is a real answer; only an unread or failed status is read again.
      const error = state.connection?.error;
      if (!state.connectionChecked || (error && error !== "not_connected")) loadConnection();
    }
    function closeConnect() { if ($("connect").open) $("connect").close(); }
    function connectClosed() {
      write(ONBOARDING_KEY, connectState(state.connection).ready ? "completed" : "dismissed");
      const back = state.connectReturn;
      state.connectReturn = null;
      if (back && back !== doc.body && back.isConnected) back.focus();
      else ($("research").hidden ? $("run-title") : $("research-query")).focus();
    }
    // First plain visit only: never over a run, a draft, the history drawer, or for a browser that is already ready.
    function shouldOnboard(params) {
      return read(ONBOARDING_KEY, null) == null && !params.get("run") && !params.get("draft") && !$("history").open
        && !state.busy && !state.run && !connectState(state.connection).ready;
    }
    function renderHint() {
      const status = state.connection;
      const known = state.connectionChecked && status && status.error !== "unavailable";
      $("connect-hint").hidden = !known || connectState(status).ready;
    }

    function renderInstall() {
      const found = env.browser || { id: "unknown", supported: false };
      const actions = $("install-actions");
      actions.replaceChildren();
      const link = (label, href, primary = false) => { const a = node("a", primary ? "button button--primary" : "button button--secondary", label); a.href = href; a.target = "_blank"; a.rel = "noopener noreferrer"; return a; };
      let copy;
      if (found.mobile) {
        copy = "Handlus는 컴퓨터 브라우저에서 동작해요. 지금은 서버로 조사해요. 컴퓨터에서 SnapPrice를 열면 내 브라우저로 조사할 수 있어요.";
        const now = button("서버로 바로 조사하기");
        now.addEventListener("click", skipConnect);
        const copyLink = button("주소 복사하기");
        copyLink.addEventListener("click", async () => {
          const url = env.location.origin + "/";
          try { await env.clipboard.writeText(url); $("connect-message").textContent = "주소를 복사했어요. 컴퓨터에서 열어 주세요."; }
          catch { $("connect-message").textContent = "복사하지 못했어요. 컴퓨터에서 " + url + " 주소를 열어 주세요."; }
        });
        actions.append(now, copyLink);
      } else if (found.id === "firefox" && found.update) {
        copy = "Handlus는 파이어폭스 140 이상에서 동작해요. 지금 버전은 " + found.version + "이라 먼저 업데이트가 필요해요.";
        actions.append(link("파이어폭스 업데이트 방법", "https://support.mozilla.org/kb/update-firefox-latest-release"));
      } else if (found.store === "safari") {
        copy = "Mac App Store에서 Handlus for Safari를 받아 한 번 연 뒤 사파리 설정의 확장 프로그램에서 Handlus를 켜요.";
        actions.append(link("Mac App Store에서 받기", found.url));
      } else if (found.supported) {
        copy = found.name + "에 Handlus 확장을 추가해요. 추가한 뒤 이 화면으로 돌아오면 바로 확인해요.";
        actions.append(link(found.name + "에 확장 추가하기", found.url));
      } else {
        copy = "Handlus는 크롬, 엣지, 웨일, 브레이브, 파이어폭스 140 이상, Mac의 사파리에서 동작해요. 쓰는 브라우저를 아래에서 골라 주세요.";
        $("other-browsers").open = true;
      }
      $("install-copy").textContent = copy;
      const stores = env.stores || {};
      const others = [
        ["크롬, 엣지, 웨일, 브레이브", "Chrome 웹 스토어에서 Handlus 추가하기", stores.chrome],
        ["파이어폭스 140 이상", "Firefox 부가 기능에서 Handlus 추가하기", stores.firefox],
        ["Mac의 사파리", "Mac App Store에서 Handlus for Safari 받기", stores.safari],
      ];
      $("other-browser-list").replaceChildren(...others.filter(([, , href]) => href).map(([who, label, href]) => {
        const li = node("li");
        li.append(node("span", "st-other__who", who));
        const a = node("a", "sp-link", label); a.href = href; a.target = "_blank"; a.rel = "noopener noreferrer";
        li.append(a);
        return li;
      }));
    }
    const STEP_LABEL = { done: "됐어요", todo: "할 차례", unknown: "확인 전" };
    function renderConnect() {
      renderInstall();
      const status = state.connection;
      const steps = connectState(status);
      for (const key of ["install", "signin", "allow", "browser"]) {
        const li = $("connect").querySelector(`[data-connect-step="${key}"]`);
        li.dataset.state = steps[key];
        $("state-" + key).textContent = STEP_LABEL[steps[key]];
      }
      if (status?.connected && !(status.browsers || []).length && !status.error) $("state-install").textContent = "확장이 보이지 않아요";
      const choices = $("browser-choices");
      choices.replaceChildren(...(status?.browsers || []).map((b) => {
        const item = button(b.name, "st-browser");
        item.setAttribute("role", "radio");
        item.setAttribute("aria-checked", String(b.id === status.selected_browser));
        item.addEventListener("click", () => chooseBrowser(b.id));
        return item;
      }));
      $("browser-copy").textContent = (status?.browsers || []).length ? "Handlus가 켜져 있는 브라우저예요. 조사에 쓸 브라우저를 골라 주세요." : "연결이 끝나면 Handlus가 켜져 있는 브라우저가 여기에 나와요.";
      const connected = steps.signin === "done";
      $("allow-link").hidden = connected;
      $("connect-disconnect").hidden = !status?.connected;
      $("connect-continue").hidden = !steps.ready;
      renderHint();
      if (status?.error && status.error !== "not_connected" && CONNECT_ERROR[status.error]) $("connect-message").textContent = CONNECT_ERROR[status.error];
      else if (steps.ready) $("connect-message").textContent = (status.browsers.find((b) => b.id === status.selected_browser)?.name || "브라우저") + "로 조사할 준비가 됐어요.";
    }
    async function chooseBrowser(id) {
      try { state.connection = await api("/api/handlus/browser", { method: "POST", body: { browser_id: id } }); }
      catch (error) { $("connect-message").textContent = error.message; }
      renderConnect();
      env.shell?.connection?.(state.connection);
    }
    async function disconnect() {
      try { state.connection = await api("/api/handlus/connection", { method: "DELETE" }); $("connect-message").textContent = "연결을 해제했어요."; }
      catch (error) { $("connect-message").textContent = error.message; }
      renderConnect();
      env.shell?.connection?.(state.connection);
    }
    function skipConnect() { closeConnect(); }

    function renderSiteSettings() {
      const list = $("site-list");
      const rows = [];
      for (const site of siteRows(state.run)) {
        const li = node("li", "st-site");
        li.append(node("span", "st-site__name", site.label));
        li.append(node("span", "st-site__count sp-num", site.listings == null ? (SITE_STATE[site.state] || "") : site.listings + "개"));
        const excluded = state.sites.exclude.includes(site.id);
        const toggle = button(excluded ? "다시 넣기" : "빼기", "button st-quiet");
        toggle.setAttribute("aria-label", site.label + (excluded ? " 다시 넣기" : " 다음 조사에서 빼기"));
        toggle.addEventListener("click", () => toggleExclude(site.id));
        li.append(toggle);
        rows.push(li);
      }
      for (const entry of state.sites.add) {
        const li = node("li", "st-site");
        li.append(node("span", "st-site__name", entry.host), node("span", "st-site__count", entry.kind === "url" ? "상품 주소" : "직접 추가"));
        const remove = button("빼기", "button st-quiet");
        remove.setAttribute("aria-label", entry.host + " 빼기");
        remove.addEventListener("click", () => { state.sites.add = state.sites.add.filter((e) => e.value !== entry.value); saveSites(); });
        li.append(remove);
        rows.push(li);
      }
      for (const id of state.sites.exclude.filter((id) => !siteRows(state.run).some((s) => s.id === id))) {
        const li = node("li", "st-site");
        li.append(node("span", "st-site__name", id), node("span", "st-site__count", "빼기로 함"));
        const back = button("다시 넣기", "button st-quiet");
        back.addEventListener("click", () => toggleExclude(id));
        li.append(back);
        rows.push(li);
      }
      list.replaceChildren(...rows);
      list.hidden = !rows.length;
      $("sites-help").textContent = state.run?.report ? "지난 조사에서 읽은 사이트와 찾은 상품 수예요. 다음 조사에서 뺄 사이트를 고르거나 사이트를 더할 수 있어요."
        : "질문에 맞는 사이트를 고른 뒤 웹 검색으로 찾은 판매처를 더해요.";
    }
    function saveSites() { write("snapprice.sites", state.sites); renderSiteSettings(); if (state.run?.report) renderReportSites(); }
    function toggleExclude(id) {
      state.sites.exclude = state.sites.exclude.includes(id) ? state.sites.exclude.filter((x) => x !== id) : [...state.sites.exclude, id];
      saveSites();
    }
    function addSite(input, errorId) {
      try {
        const entry = normalizeSiteInput(input.value);
        if (!state.sites.add.some((e) => e.value === entry.value)) state.sites.add = [...state.sites.add, entry].slice(-20);
        state.sites.exclude = state.sites.exclude.filter((x) => x !== entry.host);
        input.value = "";
        fieldError(errorId, "", input);
        saveSites();
        announce(entry.host + "도 다음 조사에서 볼게요.");
      } catch (error) { fieldError(errorId, error.message, input); input.focus(); }
    }

    /* ---------- history drawer ---------- */
    // A modal <dialog>: the browser keeps focus inside, makes the page inert and closes it on Escape.
    let historyRestore = true;
    function openHistory() {
      const drawer = $("history");
      if (!drawer.open) drawer.showModal();
      $("history-toggle").setAttribute("aria-expanded", "true");
      $("history-title").focus();
    }
    function closeHistory({ restore = true } = {}) {
      historyRestore = restore;
      $("history").close();
    }
    function historyClosed() {
      $("history-toggle").setAttribute("aria-expanded", "false");
      if (historyRestore) $("history-toggle").focus();
      historyRestore = true;
    }

    /* ---------- history ---------- */
    async function loadHistory() {
      $("history-body").setAttribute("aria-busy", "true");
      try {
        const data = await api("/api/research/runs");
        state.history = Array.isArray(data?.runs) ? data.runs : [];
        $("history-error").hidden = true;
        renderHistory();
      } catch (error) {
        $("history-loading").hidden = true;
        $("history-error-text").textContent = "기록을 불러오지 못했어요.";
        $("history-error").hidden = false;
      } finally { $("history-body").setAttribute("aria-busy", "false"); }
    }
    function renderHistory() {
      $("history-loading").hidden = true;
      const hiddenId = state.pendingDelete?.run.run_id;
      const rows = state.history.filter((r) => r.run_id !== hiddenId);
      $("history-empty").hidden = rows.length > 0;
      $("history-list").hidden = !rows.length;
      // Follow-up runs sit indented under the run they continue; an orphan (its parent is gone) stays at the top level.
      const ids = new Set(rows.map((r) => r.run_id));
      const children = new Map();
      const roots = [];
      rows.forEach((run) => {
        if (run.parent_run_id && ids.has(run.parent_run_id)) {
          if (!children.has(run.parent_run_id)) children.set(run.parent_run_id, []);
          children.get(run.parent_run_id).push(run);
        } else roots.push(run);
      });
      const ordered = [];
      const placed = new Set();
      const place = (run, depth) => {
        if (placed.has(run.run_id)) return;
        placed.add(run.run_id);
        ordered.push([run, depth]);
        (children.get(run.run_id) || []).forEach((child) => place(child, depth + 1));
      };
      roots.forEach((run) => place(run, 0));
      rows.forEach((run) => place(run, 0));
      $("history-list").replaceChildren(...ordered.map(([run, depth]) => {
        const li = node("li", "st-row");
        li.dataset.runId = run.run_id;
        const [dot, label] = RAIL[run.status] || ["active", STATUS[run.status] || run.status];
        li.dataset.status = dot;
        li.dataset.depth = String(Math.min(depth, 3));
        const marker = node("span", "st-row__dot");
        marker.setAttribute("aria-hidden", "true");
        li.append(marker);
        const open = node("a", "st-row__open");
        open.href = "/?run=" + encodeURIComponent(run.run_id) + "#research";
        open.append(node("span", "st-row__question", run.query));
        const when = formatWhen(run.updated_at || run.created_at, true);
        const orphan = run.parent_run_id && !ids.has(run.parent_run_id);
        open.append(node("span", "st-row__meta", [label, when, orphan ? "이전 조사에서 이어짐" : null].filter(Boolean).join(", ")));
        if (depth > 0) open.append(node("span", "sr-only", "이전 조사에서 이어짐"));
        open.addEventListener("click", (event) => { event.preventDefault(); closeHistory(); openRun(run.run_id, { push: true }); });
        li.append(open);
        if (run.status === "completed" || run.status === "failed") {
          const remove = button("", "button st-icon st-row__delete");
          remove.setAttribute("aria-label", "기록 지우기: " + run.query);
          remove.title = "기록 지우기";
          remove.append(icon("trash"));
          remove.addEventListener("click", () => deleteRun(run, li));
          li.append(remove);
        }
        if (state.run?.run_id === run.run_id) { li.setAttribute("aria-current", "true"); open.setAttribute("aria-current", "page"); }
        return li;
      }));
    }
    function icon(name) {
      const ns = "http://www.w3.org/2000/svg";
      const svg = doc.createElementNS ? doc.createElementNS(ns, "svg") : doc.createElement("svg");
      svg.setAttribute("class", "icon");
      svg.setAttribute("aria-hidden", "true");
      const use = doc.createElementNS ? doc.createElementNS(ns, "use") : doc.createElement("use");
      use.setAttribute("href", (env.iconSprite || "/static/vendor/director-pds/icons.svg") + "#icon-" + name);
      svg.append(use);
      return svg;
    }
    function hideToast() { $("toast").hidden = true; $("toast-text").textContent = ""; }
    function deleteRun(run, row) {
      if (state.pendingDelete) commitDelete(state.pendingDelete);
      const pending = { run, timer: null, sent: false };
      state.pendingDelete = pending;
      row.hidden = true;
      const next = [...$("history-list").querySelectorAll(".st-row")].find((r) => !r.hidden);
      (next?.querySelector(".st-row__open") || $("history-title")).focus();
      $("toast-text").textContent = "기록을 지웠어요.";
      $("toast").hidden = false;
      announce("조사 기록을 지웠어요. 6초 안에 되돌릴 수 있어요.");
      pending.timer = env.setTimeout(() => commitDelete(pending), LIMITS.undo);
    }
    function undoDelete() {
      const pending = state.pendingDelete;
      if (!pending || pending.sent) return;
      env.clearTimeout(pending.timer);
      state.pendingDelete = null;
      hideToast();
      renderHistory();
      announce("기록을 되돌렸어요.");
      $("history-list").querySelector(`[data-run-id="${CSS_escape(pending.run.run_id)}"] .st-row__open`)?.focus();
    }
    async function commitDelete(pending) {
      if (pending.sent) return;
      pending.sent = true;
      env.clearTimeout(pending.timer);
      hideToast();
      try {
        await api("/api/research/runs/" + encodeURIComponent(pending.run.run_id), { method: "DELETE" });
        if (state.pendingDelete === pending) state.pendingDelete = null;
        state.history = state.history.filter((r) => r.run_id !== pending.run.run_id);
        if (state.run?.run_id === pending.run.run_id) newQuestion({ push: false, focus: false });
        renderHistory();
      } catch (error) {
        if (state.pendingDelete === pending) state.pendingDelete = null;
        if (error.status === 404) { state.history = state.history.filter((r) => r.run_id !== pending.run.run_id); renderHistory(); return; }
        if (error.status === 409 || error.code === "network" || error.code === "timeout") { await loadHistory(); }
        else renderHistory();
        const row = $("history-list").querySelector(`[data-run-id="${CSS_escape(pending.run.run_id)}"]`);
        const still = state.history.some((r) => r.run_id === pending.run.run_id);
        const message = node("p", "st-field-error", still ? "기록을 지우지 못했어요. " + error.message : "지운 결과를 확인했어요.");
        message.setAttribute("role", "alert");
        (row || $("history-list")).append(message);
      }
    }
    const CSS_escape = (value) => String(value).replace(/["\\]/g, "\\$&");

    /* ---------- runs ---------- */
    function endWatching() {
      state.generation += 1;
      env.clearTimeout(state.timer);
      state.timer = null;
      state.controller?.abort();
      state.controller = null;
      state.watch = null;
      return state.generation;
    }
    function showWorkspace(on) {
      $("workspace").hidden = !on;
      $("research").hidden = on;
      doc.querySelectorAll("[data-marketing]").forEach((el) => { el.hidden = on; });
    }
    function newQuestion({ push = true, focus = true, query } = {}) {
      endWatching();
      state.run = null;
      showWorkspace(false);
      $("report").hidden = true;
      $("report").replaceChildren();
      $("run-progress").hidden = true;
      setFlow("ask");
      if (query != null) $("research-query").value = query;
      navigate(env.location.pathname + "#research", push);
      renderHistory();
      renderSiteSettings();
      if (focus) $("research-query").focus();
    }
    function navigate(url, push) {
      if (push && env.history.pushState) env.history.pushState(null, "", url);
      else env.history.replaceState(null, "", url);
    }
    const runURL = (id) => env.location.pathname + "?run=" + encodeURIComponent(id) + "#research";

    async function startRun(payload) {
      if (state.busy) return;
      const generation = endWatching();
      state.busy = true;
      $("form-error").hidden = true;
      updateSubmit();
      try {
        const timeout = state.providersMeta.run_mode === "inline" ? LIMITS.postInline : LIMITS.post;
        const run = await api("/api/research/runs", { method: "POST", body: payload, timeout });
        if (generation !== state.generation) return;
        state.busy = false;
        navigate(runURL(run.run_id), true);
        renderRun(run, generation);
        announce("조사를 시작했어요.");
        $("run-title").focus();
        loadHistory();
        if (run.status === "queued" || run.status === "running") watchRun(run.run_id, generation);
      } catch (error) {
        if (generation !== state.generation) return;
        state.busy = false;
        renderSubmitFailure(error);
      } finally {
        if (generation === state.generation) { state.busy = false; updateSubmit(); }
      }
    }
    function renderSubmitFailure(error) {
      const box = $("form-error");
      box.replaceChildren();
      if (error.code === "timeout" || error.code === "network") {
        // The research POST is not idempotent: never replay it, look at the owner's records instead.
        box.append(doc.createTextNode("요청이 서버에 닿았는지 확인하지 못했어요. 같은 조사가 두 번 시작되지 않도록 기록을 먼저 확인해 주세요. "));
        const check = button("내 기록 확인");
        check.addEventListener("click", async () => { await loadHistory(); openHistory(); });
        box.append(check);
      } else box.textContent = error.message;
      box.hidden = false;
      announce(box.textContent);
    }

    function scheduleWatch(id, generation) {
      const watch = state.watch;
      if (!watch || watch.generation !== generation) return;
      if (env.now() - watch.startedAt >= LIMITS.watch) { showSlow(id, generation); return; }
      if (env.isHidden()) { watch.paused = true; return; }
      watch.attempt += 1;
      state.timer = env.setTimeout(() => poll(id, generation), pollDelay(watch.attempt));
    }
    function watchRun(id, generation) {
      state.watch = { id, generation, attempt: 0, startedAt: env.now(), paused: false };
      scheduleWatch(id, generation);
    }
    async function poll(id, generation) {
      state.timer = null;
      if (generation !== state.generation) return;
      if (env.now() - state.watch.startedAt >= LIMITS.watch) { showSlow(id, generation); return; }
      state.controller = new AbortController();
      try {
        const run = await api("/api/research/runs/" + encodeURIComponent(id), { signal: state.controller.signal });
        if (generation !== state.generation || run?.run_id !== id) return;
        renderRun(run, generation);
        if (run.status === "queued" || run.status === "running") scheduleWatch(id, generation);
        else { state.watch = null; loadHistory(); }
      } catch (error) {
        if (error.name === "AbortError" || generation !== state.generation) return;
        if (error.status === 404) { showMissing(); return; }
        showReconnect(id, generation, error);
      } finally { state.controller = null; }
    }
    function resumeButton(label, id, generation) {
      const resume = button(label);
      resume.addEventListener("click", () => {
        if (generation !== state.generation) return;
        $("run-message").textContent = "진행 상태를 다시 확인하고 있어요.";
        state.watch = { id, generation, attempt: 0, startedAt: env.now(), paused: false };
        poll(id, generation);
      }, { once: true });
      return resume;
    }
    function showSlow(id, generation) {
      state.watch = null;
      $("run-message").replaceChildren(doc.createTextNode("조사가 예상보다 오래 걸려요. 서버의 조사는 계속되니 원할 때 다시 확인해 주세요. "), resumeButton("상태 다시 확인", id, generation));
    }
    function showReconnect(id, generation, error) {
      const label = error.code === "network" ? "연결이 끊겼어요. 아래는 마지막으로 받은 상태예요. 서버의 조사는 계속될 수 있어요. " : error.message + " ";
      $("run-message").replaceChildren(doc.createTextNode(label), resumeButton("다시 연결", id, generation));
    }
    function showMissing() {
      endWatching();
      state.run = null;
      showWorkspace(true);
      $("run-progress").hidden = true;
      $("report").hidden = false;
      const box = section("rp-answer", "layout.claim-then-proof-strip", "조사를 찾을 수 없어요", "rp-title", "h1");
      box.append(node("p", "rp-lead", "지워졌거나, 보관 기간이 지났거나, 다른 브라우저에서 시작한 조사예요."));
      const again = button("새 질문 쓰기", "button button--primary");
      again.addEventListener("click", () => newQuestion());
      box.append(again);
      $("report").replaceChildren(box);
      renderHistory();
    }

    function renderStages(list, run) {
      list.replaceChildren(...(run.stages || []).map((stage) => {
        const li = node("li", "st-stage");
        li.dataset.status = stage.status;
        li.append(node("span", "st-stage__name", stage.label || STAGE[stage.id] || stage.id), node("span", "st-stage__state", STAGE_STATE[stage.status] || stage.status));
        if (stage.detail) li.append(node("span", "st-stage__detail", tidy(stage.detail)));
        return li;
      }));
    }
    function renderSiteProgress(run) {
      const rows = siteRows(run).filter(() => Array.isArray(run.progress?.sites) || (run.stages || []).some((s) => Array.isArray(s.sites)));
      $("run-sites").hidden = !rows.length;
      $("run-sites").replaceChildren(...rows.map((site) => {
        const li = node("li", "st-sitelive__row");
        li.dataset.state = site.state || "pending";
        li.append(node("span", "st-sitelive__name", site.label));
        const text = site.state === "done" && site.listings != null ? site.listings + "개 찾음" : SITE_STATE[site.state] || "대기";
        li.append(node("span", "st-sitelive__state", text));
        if (site.state === "needs_user_action") li.append(node("span", "st-sitelive__hint", "브라우저에서 이 사이트를 열어 확인을 마치면, 다시 조사할 때 함께 읽어요."));
        return li;
      }));
    }

    function renderRun(run, generation = state.generation) {
      if (generation !== state.generation) return;
      const fresh = state.run?.run_id !== run.run_id || (!state.run?.report && run.report);
      state.run = run;
      showWorkspace(true);
      const active = run.status === "queued" || run.status === "running";
      setFlow(active ? "research" : "report");
      $("run-progress").hidden = !active;
      if (active) {
        $("run-title").textContent = run.query ? "조사하고 있어요: " + run.query : "조사하고 있어요";
        renderStages($("run-stages"), run);
        renderSiteProgress(run);
        $("report").hidden = true;
      } else {
        $("run-message").replaceChildren();
        renderReport(run);
        $("report").hidden = false;
        if (fresh) motion?.reportPresented?.($("report"));
      }
      $("research-query").value = run.query || $("research-query").value;
      if (WORKFLOWS[run.workflow]) setWorkflow(run.workflow);
      renderHistory();
      renderSiteSettings();
    }

    /* ---------- report ---------- */
    function cite(id, label) { const a = node("a", "rp-cite", label); a.href = "#src-" + encodeURIComponent(id); return a; }
    function external(label, url, cls = "rp-link") {
      const safe = safeURL(url);
      if (!safe) return node("span", cls, label);
      const a = node("a", cls, label); a.href = safe; a.target = "_blank"; a.rel = "noopener noreferrer";
      return a;
    }
    function disclosureFor(item) {
      if (!item?.affiliate) return null;
      return node("p", "rp-disclosure", tidy(item.affiliate_disclosure) && !/쿠팡/.test(item.affiliate_disclosure || "") ? tidy(item.affiliate_disclosure) : "쿠팡 파트너스 링크예요. 구매하면 링크 제공자가 수수료를 받을 수 있어요.");
    }
    function section(cls, layout, title, titleId, level = "h2") {
      const s = node("section", cls);
      s.dataset.layout = layout;
      const h = node(level, level === "h1" ? "sp-title rp-title" : "sp-heading", title);
      h.id = titleId;
      s.setAttribute("aria-labelledby", titleId);
      s.append(h);
      return s;
    }

    function renderReport(run) {
      const report = run.report || { candidates: [], sources: [], provider_errors: [] };
      const outcome = reportOutcome(run);
      const parts = [renderAnswer(run, report, outcome)];
      if ((report.candidates || []).length) parts.push(renderCompare(run, report));
      if ((report.sources || []).length || siteRows(run).length) parts.push(renderSources(run, report));
      parts.push(renderNext(run, report, outcome));
      $("report").replaceChildren(...parts);
    }

    function errorList(report) {
      const errors = [...(report.provider_errors || []), ...(report.failures || [])];
      if (!errors.length) return null;
      const ul = node("ul", "rp-errors");
      errors.forEach((e) => {
        const where = [e.site_label || PROVIDER[e.provider] || e.site || e.provider, STAGE[e.stage]].filter(Boolean).join(", ");
        ul.append(node("li", "", (where ? where + ": " : "") + (CAUSE[e.code] || tidy(e.message) || "읽지 못했어요.")));
      });
      return ul;
    }
    function renderAnswer(run, report, outcome) {
      const s = section("rp-answer", "layout.claim-then-proof-strip", run.query || report.query || "조사 결과", "rp-title", "h1");
      if (report.scope === "parent_snapshot" && report.parent_query) s.append(node("p", "rp-parent", "처음 질문: " + report.parent_query));
      const scope = node("ul", "rp-scope");
      const path = researchPath(report);
      scope.append(node("li", "", budgetText(report, run)));
      scope.append(node("li", "", path === "user_browser" ? "내 브라우저에서 읽은 자료" : path === "snapshot" ? "저장한 후보에서 좁힘" : "서버에서 읽은 자료"));
      const when = formatWhen(run.updated_at || run.created_at, true);
      if (when) scope.append(node("li", "", when + " 조사"));
      s.append(scope);

      if (outcome === "usable" || outcome === "partial") {
        const ol = node("ol", "rp-findings");
        const findings = (report.findings || []).length ? report.findings : report.summary ? [{ text: report.summary, source_ids: [] }] : [];
        findings.forEach((f, i) => {
          const li = node("li", "rp-finding" + (i === 0 ? " rp-finding--lead" : ""));
          li.append(node("p", "", tidy(f.text)));
          (f.source_ids || []).slice(0, 2).forEach((id) => li.append(cite(id, "근거 보기")));
          ol.append(li);
        });
        if (findings.length) s.append(ol);
      }
      if (outcome === "partial") {
        const box = node("div", "rp-notice");
        box.append(node("p", "rp-notice__title", "확인한 후보부터 보여드려요."));
        const errors = errorList(report);
        if (errors) box.append(errors);
        s.append(box);
      }
      if (outcome === "empty" || outcome === "partial-empty" || outcome === "unavailable") {
        const box = node("div", "rp-notice");
        const excluded = (report.rejected_candidates || []).length || sourceCounts(report).excluded;
        const title = outcome === "unavailable" ? "상품 정보를 가져오지 못했어요."
          : outcome === "partial-empty" ? "일부 사이트를 읽지 못해서, 맞는 후보가 없다고 말할 수 없어요."
          : excluded ? "찾은 상품이 조건과 맞지 않아 모두 뺐어요." : "조건에 맞는 상품을 찾지 못했어요.";
        box.append(node("p", "rp-notice__title", title));
        if (outcome === "empty") box.append(node("p", "", excluded ? "제외한 이유는 아래 자료에서 볼 수 있어요. 조건을 조금 넓혀 다시 물어볼 수 있어요." : "검색 결과가 없었어요. 제품 종류를 더 넓은 말로 적어 보세요."));
        const errors = outcome === "empty" ? null : errorList(report);
        if (errors) box.append(errors);
        if (outcome === "unavailable") box.append(node("p", "", "다른 상품으로 바꿔 보여드리지 않았어요. 알고 있는 후보가 있다면 직접 비교할 수 있어요."));
        s.append(box);
      }
      if (path === "server" && !connectState(state.connection).ready) {
        const box = node("p", "rp-connect");
        box.append(doc.createTextNode("내 브라우저를 연결하면 쿠팡과 네이버 쇼핑 같은 판매처도 함께 읽어요. "));
        const open = button("내 브라우저 연결");
        open.addEventListener("click", () => { newQuestion({ push: true, focus: false, query: run.query }); openConnect(); });
        box.append(open);
        s.append(box);
      }
      if (report.parent_delta) {
        const d = report.parent_delta;
        const delta = node("p", "rp-delta", `남은 후보 ${(d.retained || []).length}개, 새 조건으로 뺀 후보 ${(d.excluded || []).length}개, 확인할 수 없는 후보 ${(d.unresolved || []).length}개예요. 가격은 처음 조사할 때 본 값이에요.`);
        s.append(delta);
      }
      if ((run.stages || []).length) {
        const details = node("details", "rp-stages");
        details.append(node("summary", "", "조사 단계"));
        const ol = node("ol", "st-stages");
        renderStages(ol, run);
        details.append(ol);
        s.append(details);
      }
      return s;
    }

    function criteriaOf(report) {
      const seen = new Map();
      (report.candidates || []).forEach((c) => (c.condition_cells || []).forEach((cell) => { if (!seen.has(cell.criterion)) seen.set(cell.criterion, cell.level); }));
      return [...seen.entries()];
    }
    function renderCompare(run, report) {
      const s = section("rp-compare", "layout.columns-compare", "후보별 조건", "rp-compare-title");
      const sources = new Map((report.sources || []).map((src) => [src.id, src]));
      const criteria = criteriaOf(report);
      const hasUnit = (report.candidates || []).some((c) => unitPriceText(c.unit_price));
      const wrap = node("div", "rp-table-wrap");
      wrap.setAttribute("role", "region");
      wrap.setAttribute("aria-labelledby", "rp-compare-title");
      wrap.tabIndex = 0;
      const table = node("table", "rp-table");
      const head = node("thead"), hr = node("tr");
      const headings = ["후보", "표시가", ...(hasUnit ? ["단위 가격"] : []), ...criteria.map(([c, level]) => (level === "must" ? c + ", 필수" : c)), "근거"];
      headings.forEach((label) => { const th = node("th", "", label); th.scope = "col"; hr.append(th); });
      head.append(hr);
      table.append(head);
      const byId = new Map((report.candidates || []).map((c) => [c.id, c]));
      const groups = modelGroups(report);
      const grouped = new Set(groups.flatMap((g) => g.members));
      for (const group of groups) {
        const body = node("tbody", "rp-group-rows");
        const tr = node("tr", "rp-group-head");
        const th = node("th");
        th.colSpan = headings.length;
        th.scope = "rowgroup";
        th.append(node("span", "rp-group-title", "같은 모델로 보이는 판매처"));
        const tokens = node("span", "rp-tokens");
        group.tokens.forEach((t) => tokens.append(node("span", "rp-token", t)));
        th.append(tokens);
        tr.append(th);
        body.append(tr);
        group.members.forEach((id) => body.append(candidateRow(byId.get(id), criteria, hasUnit, sources)));
        table.append(body);
      }
      const rest = node("tbody");
      (report.candidates || []).filter((c) => !grouped.has(c.id)).forEach((c) => rest.append(candidateRow(c, criteria, hasUnit, sources)));
      table.append(rest);
      wrap.append(table);
      s.append(wrap);

      const rejected = report.rejected_candidates || [];
      if (rejected.length) {
        const details = node("details", "rp-excluded");
        details.append(node("summary", "", `제외한 후보 ${rejected.length}개`));
        const ul = node("ul");
        rejected.forEach((c) => {
          const li = node("li");
          li.append(node("span", "rp-name", c.name || c.title), node("span", "rp-meta", tidy(c.exclusion_reason || c.reason) || "조건과 맞지 않아 뺐어요."));
          ul.append(li);
        });
        details.append(ul);
        s.append(details);
      }
      if (run.run_id && run.status === "completed") {
        const calc = node("a", "sp-link", "묶음과 배송비 계산");
        calc.href = "/docs/compare?run=" + encodeURIComponent(run.run_id);
        const p = node("p", "rp-calc");
        p.append(calc);
        s.append(p);
      }
      return s;
    }
    function candidateRow(c, criteria, hasUnit, sources) {
      const tr = node("tr");
      const own = (c.source_ids || []).map((id) => sources.get(id)).find((s) => s?.evidence_kind === "shopping_listing");
      const name = node("th");
      name.scope = "row";
      name.dataset.label = "후보";
      name.append(node("span", "rp-name", c.short_name || c.name || c.title));
      const facts = [c.maker, c.model].filter(Boolean).join(" ");
      if (facts && !(c.name || "").includes(facts)) name.append(node("span", "rp-meta", facts));
      const where = [siteLabel(own || c), viaOf(own) === "user_browser" ? "내 브라우저에서 읽음" : "서버에서 읽음"];
      name.append(node("span", "rp-meta", where.join(", ")));
      const extra = [c.rating != null ? "평점 " + c.rating : null, Number.isInteger(c.review_count) ? "리뷰 " + new Intl.NumberFormat("ko-KR").format(c.review_count) + "개" : null, Number.isInteger(c.shop_count) ? "판매처 " + c.shop_count + "곳" : null].filter(Boolean);
      if (extra.length) name.append(node("span", "rp-meta", extra.join(", ") + ", " + siteLabel(own || c) + " 표시"));
      if (c.reason) name.append(node("span", "rp-reason", tidy(c.reason)));
      tr.append(name);

      const price = node("td");
      price.dataset.label = "표시가";
      if (Number.isInteger(c.price_krw)) price.append(node("span", "rp-price sp-num", formatKRW(c.price_krw)));
      else price.append(node("span", "rp-state", "가격을 확인하지 못했어요"));
      const observed = formatWhen(c.observed_at || own?.observed_at, true);
      price.append(node("span", "rp-meta", [BASIS[c.price_basis] || "표시가", observed ? observed + " 기준" : null].filter(Boolean).join(", ")));
      tr.append(price);
      if (hasUnit) {
        const unit = node("td");
        unit.dataset.label = "단위 가격";
        const text = unitPriceText(c.unit_price);
        unit.append(node("span", text ? "sp-num" : "rp-state", text || "계산할 수 없어요"));
        tr.append(unit);
      }
      const cells = new Map((c.condition_cells || []).map((cell) => [cell.criterion, cell]));
      for (const [criterion] of criteria) {
        const td = node("td");
        td.dataset.label = criterion;
        const cell = cells.get(criterion) || { state: "unknown", source_ids: [] };
        const stateEl = node("span", "rp-state", CONDITION[cell.state] || CONDITION.unknown);
        stateEl.dataset.state = CONDITION[cell.state] ? cell.state : "unknown";
        td.append(stateEl);
        if (cell.quote) td.append(node("q", "rp-quote", cell.quote));
        (cell.source_ids || []).slice(0, 2).forEach((id) => {
          const src = sources.get(id);
          if (src) td.append(cite(id, src.evidence_kind === "web_page" ? "웹 문서, " + siteLabel(src) : "판매 페이지"));
        });
        tr.append(td);
      }
      const links = node("td");
      links.dataset.label = "근거";
      const url = c.url || own?.url;
      if (safeURL(url)) {
        links.append(external("판매 페이지 열기", url));
        const note = disclosureFor(c.affiliate ? c : own);
        if (note) links.append(note);
      }
      const refs = node("span", "rp-refs");
      (c.source_ids || []).slice(0, 3).forEach((id) => {
        const src = sources.get(id);
        if (src) refs.append(cite(id, src.evidence_kind === "web_page" ? "웹 문서" : src.evidence_kind === "video_metadata" ? "후기 영상" : "판매 페이지 기록"));
      });
      if (refs.children?.length !== 0) links.append(refs);
      tr.append(links);
      return tr;
    }

    function renderReportSites() {
      const holder = $("report").querySelector("[data-report-sites]");
      if (holder) holder.replaceWith(siteBlock(state.run));
    }
    function siteBlock(run) {
      const box = node("div", "rp-sites");
      box.dataset.reportSites = "";
      box.append(node("h3", "sp-subhead", "조사한 사이트"));
      const rows = siteRows(run);
      if (rows.length) {
        const ul = node("ul", "rp-site-list");
        rows.forEach((site) => {
          const li = node("li", "rp-site");
          li.dataset.state = site.state || "done";
          li.append(node("span", "rp-site__name", site.label));
          const facts = [site.listings != null ? "상품 " + site.listings + "개" : null, site.state && site.state !== "done" ? SITE_STATE[site.state] : null, ORIGIN[site.origin] || null].filter(Boolean);
          li.append(node("span", "rp-meta", facts.join(", ")));
          const excluded = state.sites.exclude.includes(site.id);
          const toggle = button(excluded ? "다시 넣기" : "다음 조사에서 빼기", "button st-quiet");
          toggle.setAttribute("aria-label", site.label + (excluded ? " 다시 넣기" : " 다음 조사에서 빼기"));
          toggle.addEventListener("click", () => toggleExclude(site.id));
          li.append(toggle);
          ul.append(li);
        });
        box.append(ul);
      }
      const form = node("form", "rp-site-add");
      form.noValidate = true;
      const label = node("label", "", "이 사이트도 보기");
      label.htmlFor = "rp-site-add";
      const input = node("input");
      input.id = "rp-site-add";
      input.type = "url";
      input.setAttribute("inputmode", "url");
      input.placeholder = "사이트 주소나 상품 주소";
      input.setAttribute("aria-describedby", "rp-site-add-error");
      const add = node("button", "button button--secondary", "추가하기");
      add.type = "submit";
      const error = node("p", "st-field-error");
      error.id = "rp-site-add-error";
      error.hidden = true;
      const row = node("div", "st-sites__row");
      row.append(input, add);
      form.append(label, row, error);
      form.addEventListener("submit", (event) => { event.preventDefault(); addSite(input, "rp-site-add-error"); });
      box.append(form);
      if (state.sites.add.length) box.append(node("p", "st-help", "다음 조사에서 더 볼 사이트: " + state.sites.add.map((e) => e.host).join(", ")));
      return box;
    }
    function renderSources(run, report) {
      const s = section("rp-sources", "layout.sources", "조사에 쓴 자료", "rp-sources-title");
      const counts = sourceCounts(report);
      s.append(node("p", "rp-counts", `자료 ${counts.collected}개를 읽고 ${counts.used}개를 썼어요. ${counts.excluded}개는 후보에서 제외했어요.`));
      s.append(siteBlock(run));
      const groups = [["shopping_listing", "판매 페이지"], ["web_page", "웹 문서"], ["video_metadata", "후기 영상"]];
      for (const [kind, title] of groups) {
        const items = (report.sources || []).filter((src) => src.evidence_kind === kind || (kind === "shopping_listing" && !src.evidence_kind));
        if (!items.length) continue;
        const group = node("div", "rp-group");
        group.append(node("h3", "sp-subhead", title));
        const ul = node("ul", "rp-list");
        items.forEach((src) => ul.append(sourceItem(src)));
        group.append(ul);
        s.append(group);
      }
      return s;
    }
    function sourceItem(src) {
      const li = node("li", "rp-source");
      li.id = "src-" + src.id;
      if (src.excluded) li.dataset.excluded = "";
      const title = node("p", "rp-source__title");
      title.append(external(src.title || siteLabel(src), src.url || src.watch_url));
      li.append(title);
      const meta = node("p", "rp-meta");
      const when = formatWhen(src.observed_at || src.published_at);
      const facts = src.evidence_kind === "video_metadata"
        ? [src.channel, when ? when + " 게시" : null]
        : [siteLabel(src), viaOf(src) === "user_browser" ? "내 브라우저에서 읽음" : "서버에서 읽음", when ? when + " 확인" : null];
      meta.textContent = facts.filter(Boolean).join(", ");
      li.append(meta);
      const exclusion = sourceExclusion(src);
      if (exclusion) { li.append(node("span", "rp-flag", exclusion.label), node("p", "rp-meta", exclusion.reason)); }
      if (src.evidence_kind === "web_page") {
        const quotes = (src.quotes || []).filter((q) => typeof q === "string").slice(0, 3);
        if (quotes.length) {
          const ul = node("ul", "rp-quotes");
          quotes.forEach((q) => { const item = node("li"); item.append(node("q", "rp-quote", q)); ul.append(item); });
          li.append(ul);
        } else li.append(node("p", "rp-meta", "조건과 관련된 문장을 찾지 못했어요."));
      }
      if (src.evidence_kind === "video_metadata") {
        const signal = (src.metadata_signals || [])[0];
        const p = node("p", "rp-signal", signal ? "제목과 설명에서 협찬 문구를 찾았어요. " : "제목과 설명에서 광고 표기를 찾지 못했어요.");
        if (signal?.quote) p.append(node("q", "rp-quote", signal.quote));
        li.append(p, node("p", "rp-meta", "영상 내용은 확인하지 않았어요."));
      }
      const note = disclosureFor(src);
      if (note && safeURL(src.url)) li.append(note);
      return li;
    }

    function renderNext(run, report, outcome) {
      const s = section("rp-next", "layout.single-dominant-action", "다음 결정", "rp-next-title");
      const reviewsOnly = run.workflow === "reviews";
      const listings = (report.candidates || []).some((c) => c.evidence_kind !== "video_metadata");
      if (run.status !== "completed" || outcome === "unavailable" || outcome === "empty" || outcome === "partial-empty") {
        const edit = button("질문 고치기", "button button--primary");
        edit.addEventListener("click", () => newQuestion({ query: run.query }));
        const calc = node("a", "sp-link", "직접 비교하기");
        calc.href = "/docs/compare";
        s.append(node("p", "", "질문을 고쳐 다시 조사하거나, 알고 있는 후보로 직접 비교할 수 있어요."));
        const row = node("div", "rp-next__actions");
        row.append(edit, calc);
        s.append(row);
        return s;
      }
      const form = node("form", "rp-refine");
      form.noValidate = true;
      const label = node("label", "", reviewsOnly || !listings ? "이어서 알아볼 것" : "새 조건");
      label.htmlFor = "refine-query";
      const input = node("textarea");
      input.id = "refine-query";
      input.rows = 2;
      input.maxLength = 1000;
      input.placeholder = reviewsOnly || !listings ? "예를 들어 이 중에서 통화 품질 이야기가 있는 영상" : "예를 들어 10만 원 이하만 남겨 줘";
      input.setAttribute("aria-describedby", "refine-error");
      const error = node("p", "st-field-error");
      error.id = "refine-error";
      error.hidden = true;
      const actions = node("div", "rp-next__actions");
      const primaryLabel = reviewsOnly || !listings ? "이어서 조사하기" : "이 후보로 좁히기";
      const primary = node("button", "button button--primary", primaryLabel);
      primary.type = "submit";
      actions.append(primary);
      if (!(reviewsOnly || !listings)) {
        const fresh = button("새로 찾아보기");
        fresh.addEventListener("click", () => {
          try { startRun(makeFollowupPayload(input.value, run.workflow, run.run_id)); } catch (e) { fieldError("refine-error", e.message, input); input.focus(); }
        });
        actions.append(fresh);
        s.append(node("p", "", "이 후보로 좁히기는 저장한 목록만 다시 봐요. 새로 찾아보기는 판매처를 다시 읽어요."));
      }
      form.append(label, input, error, actions);
      form.addEventListener("submit", (event) => {
        event.preventDefault();
        try {
          startRun(reviewsOnly || !listings ? makeFollowupPayload(input.value, run.workflow, run.run_id) : makeSnapshotPayload(input.value, run.workflow === "compare" ? "compare" : "discover", run.run_id));
        } catch (e) { fieldError("refine-error", e.message, input); input.focus(); }
      });
      s.append(form);
      return s;
    }

    /* ---------- reopen ---------- */
    async function openRun(id, { push = false } = {}) {
      const generation = endWatching();
      if (push) navigate(runURL(id), true);
      try {
        const run = await api("/api/research/runs/" + encodeURIComponent(id));
        if (generation !== state.generation) return;
        if (run?.run_id !== id) return;
        renderRun(run, generation);
        $("budget").value = run.budget_krw ?? "";
        if (run.status === "queued" || run.status === "running") watchRun(id, generation);
      } catch (error) {
        if (error.name === "AbortError" || generation !== state.generation) return;
        if (error.status === 404) { showMissing(); return; }
        showWorkspace(true);
        $("report").hidden = true;
        $("run-progress").hidden = false;
        $("run-title").textContent = "조사를 불러오지 못했어요";
        $("run-stages").replaceChildren();
        $("run-sites").hidden = true;
        const retry = button("다시 불러오기");
        retry.addEventListener("click", () => openRun(id), { once: true });
        $("run-message").replaceChildren(doc.createTextNode(error.message + " "), retry);
      }
    }
    function routeFromURL() {
      const params = new URLSearchParams(env.location.search);
      const id = params.get("run");
      if (id) { if (id !== state.run?.run_id) openRun(id); }
      else if (state.run || !$("workspace").hidden) newQuestion({ push: false, focus: false });
    }

    /* ---------- wiring ---------- */
    function bind() {
      $("research-form").addEventListener("submit", (event) => { event.preventDefault(); submit(); });
      $("research-query").addEventListener("input", () => {
        if (!state.workflowManual) setWorkflow(suggestWorkflow($("research-query").value));
        if (!$("query-error").hidden) fieldError("query-error", "", $("research-query"));
      });
      modeButtons().forEach((b) => b.addEventListener("click", () => setWorkflow(b.dataset.workflow, { manual: true })));
      $("mode-group").addEventListener("liquid-change", (event) => setWorkflow(event.detail.item.dataset.workflow, { manual: true }));
      $("mode-group").addEventListener("keydown", (event) => {
        if (env.liquid) return;
        const ids = modeButtons().map((b) => b.dataset.workflow);
        const at = ids.indexOf(state.workflow);
        const to = { ArrowRight: at + 1, ArrowDown: at + 1, ArrowLeft: at - 1, ArrowUp: at - 1, Home: 0, End: ids.length - 1 }[event.key];
        if (to === undefined) return;
        event.preventDefault();
        const next = ids[(to + ids.length) % ids.length];
        setWorkflow(next, { manual: true });
        modeButtons().find((b) => b.dataset.workflow === next).focus();
      });
      $("site-add-button").addEventListener("click", () => addSite($("site-add"), "site-add-error"));
      $("site-add").addEventListener("keydown", (event) => { if (event.key === "Enter") { event.preventDefault(); addSite($("site-add"), "site-add-error"); } });
      $("connect-skip").addEventListener("click", skipConnect);
      $("connect-recheck").addEventListener("click", () => { $("connect-message").textContent = "다시 확인하고 있어요."; loadConnection(); });
      $("connect-continue").addEventListener("click", closeConnect);
      $("connect-disconnect").addEventListener("click", disconnect);
      $("connect-close").addEventListener("click", closeConnect);
      $("connect-hint-open").addEventListener("click", () => openConnect());
      // On this page the nav pill (base.html, a link to /#connect) opens the dialog in place; a clicked link is not
      // always focused, so the pill is named as the element focus returns to. At small widths the pill sits in the
      // shell menu: that menu closes first (its Escape handler would otherwise swallow the dialog's Escape) and focus
      // returns to the menu button, since the pill is hidden with the menu.
      const pill = doc.getElementById("sp-conn");
      pill?.addEventListener("click", (event) => {
        event.preventDefault();
        const menu = pill.closest("[data-open]") && doc.querySelector('.sp-menu-button[aria-expanded="true"]');
        menu?.click();
        openConnect({ trigger: menu || pill });
      });
      // Escape closes the native modal; a backdrop click does nothing (the steps are not lost by a stray click).
      $("connect").addEventListener("close", connectClosed);
      $("new-question").addEventListener("click", () => newQuestion());
      $("history-retry").addEventListener("click", loadHistory);
      $("history-toggle").addEventListener("click", openHistory);
      $("history-close").addEventListener("click", () => closeHistory());
      $("history-new").addEventListener("click", () => { closeHistory({ restore: false }); newQuestion(); });
      $("history").addEventListener("close", historyClosed);
      // A click on the backdrop lands on the dialog itself; the sheet fills the dialog box.
      $("history").addEventListener("click", (event) => { if (event.target === $("history")) closeHistory(); });
      $("toast-undo").addEventListener("click", undoDelete);
      env.onVisibility?.(() => {
        if (env.isHidden()) {
          // Hidden tabs do no work: abort the pending read and drop the timer; the 180 s wall clock keeps running.
          if (state.watch) { env.clearTimeout(state.timer); state.timer = null; state.controller?.abort(); state.watch.paused = true; }
          return;
        }
        const watch = state.watch;
        if (watch?.paused && watch.generation === state.generation) {
          watch.paused = false;
          if (env.now() - watch.startedAt >= LIMITS.watch) showSlow(watch.id, watch.generation);
          else poll(watch.id, watch.generation);
        }
        if ($("connect").open) loadConnection();
      });
      env.onPopState?.(routeFromURL);
      env.onHashChange?.(() => { if (env.location.hash === "#connect") { clearConnectHash(); openConnect(); } });
      env.onPageHide?.(() => {
        // Leaving before the undo window ends cancels the unsent delete; the row is back on return.
        if (state.pendingDelete && !state.pendingDelete.sent) { env.clearTimeout(state.pendingDelete.timer); state.pendingDelete = null; hideToast(); }
        endWatching();
      });
    }

    // The pill links to /#connect; the hash leaves the address so the next click fires again and the current view stays.
    function clearConnectHash() { navigate(env.location.pathname + env.location.search + "#research", false); }

    async function start() {
      bind();
      setWorkflow("discover");
      setFlow("ask");
      renderSiteSettings();
      const params = new URLSearchParams(env.location.search);
      const draft = Object.hasOwn(motion?.presets || {}, params.get("draft")) ? params.get("draft") : null;
      if (draft) {
        const workflow = { value: "" };
        const fields = { query: $("research-query"), budget: $("budget"), workflow, notify: () => setWorkflow(workflow.value), focus: () => $("research-query").focus() };
        if (motion.applyPreset(draft, fields)) announce("예시 질문을 넣었어요. 고친 뒤 조사하기를 눌러 주세요.");
      }
      const connected = params.get("connected") === "handlus";
      const connectError = params.get("connect_error");
      if (draft || connected || connectError) navigate(env.location.pathname + (params.get("run") ? "?run=" + encodeURIComponent(params.get("run")) : "") + "#research", false);
      else if (params.get("history") === "open") {
        // Other pages link here to open the drawer; the flag leaves the address so a reload does not reopen it.
        params.delete("history");
        const rest = params.toString();
        navigate(env.location.pathname + (rest ? "?" + rest : "") + env.location.hash, false);
        openHistory();
      }
      try { await ensureBootstrap(); }
      catch (error) {
        state.providersError = error;
        state.providersLoaded = true;
        updateSubmit();
        $("history-loading").hidden = true;
        $("history-error-text").textContent = "세션을 시작하지 못했어요.";
        $("history-error").hidden = false;
        return;
      }
      await Promise.allSettled([loadProviders(), loadHistory(), loadConnection()]);
      if (connected || connectError) openConnect({ message: connected ? "Handlus를 연결했어요." : CONNECT_ERROR[connectError] || CONNECT_ERROR.unavailable });
      else if (env.location.hash === "#connect") { clearConnectHash(); openConnect(); }
      else if (shouldOnboard(params)) openConnect();
      if (params.get("run")) openRun(params.get("run"));
    }

    return { start, state, submit, startRun, openRun, deleteRun, undoDelete, setWorkflow, openConnect, skipConnect, loadHistory, openHistory, closeHistory, newQuestion, routeFromURL, renderRun };
  }

  const api = {
    WORKFLOWS, LIMITS, safeURL, workflowReady, suggestWorkflow, makePayload, makeFollowupPayload, makeSnapshotPayload,
    summarizeSources, sourceCounts, sourceExclusion, reportOutcome, budgetText, researchPath, siteRows, modelGroups,
    unitPriceText, connectState, normalizeSiteInput, pollDelay, tidy, createStudio,
  };
  if (typeof module !== "undefined" && module.exports) { module.exports = api; return; }
  if (!document.body?.hasAttribute("data-studio")) return;
  const browser = globalThis.SnapPriceBrowser;
  const studio = createStudio({
    document, fetch: fetch.bind(globalThis), setTimeout: setTimeout.bind(globalThis), clearTimeout: clearTimeout.bind(globalThis),
    now: () => Date.now(), location, history, storage: (() => { try { return localStorage; } catch { return null; } })(),
    live: document.getElementById("sp-live"), motion: globalThis.StudioMotion, shell: globalThis.SnapPriceShell,
    browser: browser?.detect(navigator), stores: browser?.STORES, clipboard: navigator.clipboard, liquid: Boolean(globalThis.liquidGlass),
    iconSprite: "/static/vendor/director-pds/icons.svg",
    isHidden: () => document.hidden,
    onVisibility: (fn) => document.addEventListener("visibilitychange", fn),
    onPopState: (fn) => addEventListener("popstate", fn),
    onHashChange: (fn) => addEventListener("hashchange", fn),
    onPageHide: (fn) => addEventListener("pagehide", fn),
  });
  globalThis.SnapPriceStudio = studio;
  studio.start();
})();
