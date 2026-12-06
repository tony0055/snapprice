"use strict";
// Docs pages: copy buttons, browser-first ordering on /docs, and the calculator on /docs/compare.
// The pure part (request building, draft import, result rows, CSV) is exported for tests.
(function (root, factory) {
  const pure = factory();
  if (typeof module === "object" && module.exports) module.exports = pure;
  else root.SnapDocs = pure;
})(typeof self !== "undefined" ? self : this, function () {
  const FIELDS = {
    product: {
      brand: ["브랜드", "string"],
      variant: ["규격이나 모델", "string"],
      size: ["크기", "string"],
      color: ["색상", "string"],
      delivery_days: ["배송 소요일", "nonnegative"],
      returnable: ["반품 가능", "bool"],
    },
    service: {
      available: ["예약 가능", "bool"],
      cancellation_free: ["무료 취소", "bool"],
      wheelchair_accessible: ["휠체어 접근", "bool"],
      recurring: ["정기 이용", "bool"],
      duration_minutes: ["이용 시간", "positive"],
      location: ["장소", "string"],
      billing_period: ["요금 기준", "period"],
    },
  };
  const SCOPES = ["whole_order", "one_pack", "unknown"];
  const PRIORITIES = ["balanced", "lowest_total", "unit_value"];
  const EXCLUSIONS = {
    over_budget: "예산 초과",
    accessory: "부속품으로 보여요",
    variant_mismatch: "규격이 달라요",
    hard_constraint_mismatch: "필수 조건과 달라요",
    invalid_listing: "입력 오류",
  };
  const BUDGET = {
    within: "예산 안",
    over: "예산 초과",
    unknown: "확인 필요",
    no_cap: "상한 없음",
  };
  const RUN_ID = /^[A-Za-z0-9_-]{1,64}$/;

  const won = (value) =>
    value == null ? "" : `${new Intl.NumberFormat("ko-KR").format(value)}원`;
  const intOrNull = (text) => {
    const value = String(text ?? "").trim().replaceAll(",", "");
    if (value === "") return null;
    return /^\d+$/.test(value) ? Number(value) : NaN;
  };
  const safeURL = (value) => {
    try {
      const url = new URL(value);
      return ["http:", "https:"].includes(url.protocol) &&
        !url.username &&
        !url.password
        ? url.href
        : null;
    } catch {
      return null;
    }
  };

  function emptyRow(kind, id) {
    return {
      id,
      origin: "manual",
      title: "",
      price: "",
      quantity: kind === "service" ? "1" : "",
      shippingScope: "whole_order",
      shippingFee: "",
      seller: "",
      url: "",
      observedAt: null,
      requiresInput: [],
      attributes: {},
    };
  }

  // One check per field; messages name the field and keep every other row intact.
  function rowToOffer(row, kind) {
    const errors = [];
    const fail = (field, message) => errors.push({ row: row.id, field, message });
    const title = row.title.trim();
    if (!title || title.length > 500) fail("title", "후보 이름을 적어 주세요.");
    const price = intOrNull(row.price);
    if (price == null || Number.isNaN(price) || price < 1 || price > 100000000)
      fail("price", "가격은 1원 이상 정수로 적어 주세요.");
    const quantity = intOrNull(row.quantity);
    if (Number.isNaN(quantity) || (quantity != null && (quantity < 1 || quantity > 1000)))
      fail(
        "quantity",
        kind === "service"
          ? "예약 횟수는 1에서 1,000 사이 정수예요."
          : "묶음 수량은 1에서 1,000 사이 정수예요. 모르면 비워 두세요.",
      );
    if (kind === "service" && quantity == null)
      fail("quantity", "이 금액에 포함된 예약 횟수를 적어 주세요.");
    let shipping = { fee_krw: 0, scope: "whole_order" };
    if (kind === "product") {
      const scope = SCOPES.includes(row.shippingScope) ? row.shippingScope : "unknown";
      if (scope === "unknown") shipping = { fee_krw: null, scope };
      else {
        const fee = intOrNull(row.shippingFee);
        if (fee == null || Number.isNaN(fee) || fee > 10000000)
          fail("shippingFee", "배송비를 적거나 배송비 기준을 모름으로 바꿔 주세요.");
        shipping = { fee_krw: fee, scope };
      }
    }
    const url = row.url.trim();
    if (url && !safeURL(url)) fail("url", "링크는 https로 시작하는 주소로 적어 주세요.");
    const attributes = {};
    for (const [field, [, type]] of Object.entries(FIELDS[kind])) {
      const raw = row.attributes[field];
      if (raw == null || raw === "") continue;
      if (type === "bool") attributes[field] = raw === true || raw === "true";
      else if (type === "period") attributes[field] = raw;
      else if (type === "string") attributes[field] = String(raw).trim().slice(0, 240);
      else {
        const number = Number(raw);
        if (!Number.isFinite(number) || number < 0 || (type === "positive" && number === 0))
          fail(field, `${FIELDS[kind][field][0]} 값을 확인해 주세요.`);
        else attributes[field] = number;
      }
    }
    const offer = {
      offer_id: row.id,
      title,
      price_krw: price,
      quantity,
      shipping,
      seller: row.seller.trim().slice(0, 240),
      attributes,
    };
    if (url) offer.url = url;
    if (row.observedAt) offer.observed_at = row.observedAt;
    return { offer, errors };
  }

  function ruleToContract(rule, kind) {
    const type = FIELDS[kind][rule.field]?.[1];
    if (!type) return { error: "조건 종류를 다시 골라 주세요." };
    let value = rule.value;
    if (type === "bool") value = value === true || value === "true";
    else if (type === "nonnegative" || type === "positive") {
      value = Number(value);
      if (String(rule.value).trim() === "" || !Number.isFinite(value) || value < 0 || (type === "positive" && value === 0))
        return { error: `${FIELDS[kind][rule.field][0]} 조건 값을 숫자로 적어 주세요.` };
    } else if (type === "string") {
      value = String(value ?? "").trim();
      if (!value) return { error: `${FIELDS[kind][rule.field][0]} 조건 값을 적어 주세요.` };
    }
    const op = type === "nonnegative" || type === "positive" ? rule.op : "eq";
    const out = { id: rule.id, field: rule.field, op, value, level: rule.level };
    if (rule.level === "prefer") out.weight = Math.min(5, Math.max(1, Number(rule.weight) || 1));
    return { rule: out };
  }

  // state -> {request, errors}. The request only carries keys the supplied contract allows.
  function buildRequest(state) {
    const errors = [];
    const kind = state.kind === "service" ? "service" : "product";
    const name = state.name.trim() || (kind === "service" ? "서비스 비교" : "");
    if (!name) errors.push({ field: "name", message: "비교할 상품 이름을 적어 주세요." });
    const need = intOrNull(state.quantity);
    if (need == null || Number.isNaN(need) || need < 1 || need > 100)
      errors.push({ field: "quantity", message: "필요한 수량은 1에서 100 사이 정수예요." });
    const budget = intOrNull(state.budget) ?? 0;
    if (Number.isNaN(budget) || budget > 10000000)
      errors.push({ field: "budget", message: "예산은 0원에서 1,000만 원 사이 정수로 적어 주세요." });
    if (!state.rows.length)
      errors.push({ field: "rows", message: "비교할 후보를 하나 이상 적어 주세요." });
    const offers = [];
    for (const row of state.rows) {
      const result = rowToOffer(row, kind);
      offers.push(result.offer);
      errors.push(...result.errors);
    }
    const rules = [];
    for (const rule of state.rules) {
      const result = ruleToContract(rule, kind);
      if (result.error) errors.push({ rule: rule.id, field: "rule", message: result.error });
      else rules.push(result.rule);
    }
    const request = {
      mode: "supplied",
      target: { kind, name: name.slice(0, 240) },
      constraints: {
        quantity: need,
        budget_krw: Number.isNaN(budget) ? 0 : budget,
        priority: PRIORITIES.includes(state.priority) ? state.priority : "balanced",
        budget_period: kind === "service" && state.budgetPeriod === "monthly" ? "monthly" : "one_time",
        rules,
      },
      detail: "full",
      example: state.rows.length > 0 && state.rows.every((row) => row.origin === "example"),
      offers,
    };
    return { request, errors };
  }

  // A supplied decision request (an example or a history entry) back into editable state.
  function requestToState(request, origin) {
    const kind = request.target.kind === "service" ? "service" : "product";
    return {
      kind,
      name: request.target.name || "",
      quantity: String(request.constraints.quantity ?? 1),
      budget: request.constraints.budget_krw ? String(request.constraints.budget_krw) : "",
      priority: request.constraints.priority || "balanced",
      budgetPeriod: request.constraints.budget_period || "one_time",
      rules: (request.constraints.rules || []).map((rule) => ({ ...rule })),
      rows: (request.offers || []).map((offer) => ({
        id: offer.offer_id,
        origin: origin || (request.example ? "example" : "manual"),
        title: offer.title,
        price: String(offer.price_krw),
        quantity: offer.quantity == null ? "" : String(offer.quantity),
        shippingScope: offer.shipping?.scope || "unknown",
        shippingFee: offer.shipping?.fee_krw == null ? "" : String(offer.shipping.fee_krw),
        seller: offer.seller || "",
        url: offer.url || "",
        observedAt: offer.observed_at || null,
        requiresInput: [],
        attributes: { ...(offer.attributes || {}) },
      })),
    };
  }

  // comparison-draft (plan section 2) -> editable rows. Observed times stay as they were read.
  function draftToState(draft) {
    const kind = draft.target?.kind === "service" ? "service" : "product";
    const rows = (draft.offers || []).slice(0, 100).map((offer) => ({
      id: String(offer.offer_id).slice(0, 64),
      origin: "draft",
      title: String(offer.title || "").slice(0, 500),
      price: offer.price_krw == null ? "" : String(offer.price_krw),
      quantity: offer.quantity == null ? "" : String(offer.quantity),
      shippingScope: SCOPES.includes(offer.shipping?.scope) ? offer.shipping.scope : "unknown",
      shippingFee: offer.shipping?.fee_krw == null ? "" : String(offer.shipping.fee_krw),
      seller: "",
      url: "",
      observedAt: typeof offer.observed_at === "string" ? offer.observed_at : null,
      requiresInput: Array.isArray(offer.requires_input) ? offer.requires_input : [],
      attributes: {},
    }));
    return {
      kind,
      name: String(draft.target?.name || "").slice(0, 240),
      quantity: "1",
      budget: draft.budget_krw ? String(draft.budget_krw) : "",
      priority: "balanced",
      budgetPeriod: "one_time",
      rules: [],
      rows,
    };
  }

  function checkText(check, kind, packs) {
    if (check.code === "attribute_unknown") {
      const label = FIELDS.product[check.field]?.[0] || FIELDS.service[check.field]?.[0];
      return label ? `${label} 값을 확인해 주세요.` : check.question;
    }
    const texts = {
      quantity_unknown:
        kind === "service"
          ? "이 금액에 예약 몇 회가 포함되는지 확인해 주세요."
          : "이 가격에 몇 개가 들어 있는지 확인해 주세요.",
      quantity_conflict: "제목에 적힌 수량과 입력한 수량이 달라요. 실제로 들어 있는 수량을 확인해 주세요.",
      shipping_unknown: "필요한 수량을 한 번에 주문할 때 배송비를 알아야 총액을 계산할 수 있어요.",
      multi_pack_shipping: `${packs > 1 ? `${packs}묶음` : "여러 묶음"}을 함께 주문할 때 배송비를 알아야 총액을 계산할 수 있어요.`,
      variant_unconfirmed: "찾는 상품과 브랜드, 규격, 옵션이 같은지 확인해 주세요.",
      stale_offer: "확인한 지 하루가 지난 가격이에요. 판매 페이지에서 다시 확인해 주세요.",
      condition_unconfirmed: "리퍼나 구독, 중고처럼 조건이 붙은 판매인지 확인해 주세요.",
      price_basis_unknown: "이 요금이 한 번 이용 기준인지 한 달 기준인지 확인해 주세요.",
    };
    return texts[check.code] || check.question;
  }

  function unitText(offer, kind) {
    const unit = offer.unit_cost;
    if (!unit || !unit.denominator_units) return "";
    const exact = unit.numerator_krw / unit.denominator_units;
    const rounded = Math.round(exact);
    return `${kind === "service" ? "회당" : "개당"} ${rounded === exact ? "" : "약 "}${won(rounded)}`;
  }

  // Display rows in the engine's order: shortlist first, then other kept offers, then exclusions.
  function resultRows(packet) {
    const kind = packet.input_summary?.target?.kind === "service" ? "service" : "product";
    const all = packet.all_offers || packet.shortlist || [];
    const order = new Map((packet.shortlist || []).map((offer, index) => [offer.offer_id, index]));
    const rank = (offer) =>
      order.has(offer.offer_id) ? order.get(offer.offer_id) : offer.excluded ? 2000 : 1000;
    const checks = (packet.checks || []).filter((check) => check.code !== "verify_listing");
    const recommended = packet.recommendation?.offer_id;
    return [...all]
      .map((offer, index) => ({ offer, index }))
      .sort((a, b) => rank(a.offer) - rank(b.offer) || a.index - b.index)
      .map(({ offer }) => {
        const excluded = !!offer.excluded;
        const total = offer.order_total_krw;
        const lower = offer.lower_bound_krw;
        return {
          id: offer.offer_id,
          title: offer.title,
          kind,
          recommended: offer.offer_id === recommended,
          saveable: order.has(offer.offer_id),
          status: offer.offer_id === recommended
            ? "입력 기준 1순위"
            : excluded
              ? `제외: ${(offer.exclusion_reasons || []).map((code) => EXCLUSIONS[code] || code).join(", ")}`
              : offer.eligibility === "review"
                ? "확인 필요"
                : "조건 맞음",
          excluded,
          packs: offer.packs_needed == null ? "모름" : `${offer.packs_needed}${kind === "service" ? "번" : "묶음"}`,
          received:
            offer.received_quantity == null
              ? "모름"
              : `${offer.received_quantity}${kind === "service" ? "회" : "개"}${offer.overbuy > 0 ? `, ${offer.overbuy}${kind === "service" ? "회" : "개"} 남음` : ""}`,
          total:
            total != null
              ? won(total)
              : lower != null
                ? `최소 ${won(lower)}`
                : "계산하지 못했어요",
          totalNote: total == null && lower != null && kind === "product" ? "배송비 빼고 계산" : "",
          unit: unitText(offer, kind) || "모름",
          budget: BUDGET[offer.budget_fit] || "확인 필요",
          rules: (offer.rule_results || []).map((result) => ({
            id: result.rule_id,
            result: result.result,
          })),
          checks: checks
            .filter((check) => check.offer_id === offer.offer_id)
            .map((check) => checkText(check, kind, offer.packs_needed)),
        };
      });
  }

  function csvText(packet, request) {
    const inputs = new Map((request?.offers || []).map((offer) => [offer.offer_id, offer]));
    const scope = { whole_order: "주문 전체에 한 번", one_pack: "묶음마다", unknown: "모름" };
    const header = [
      "후보", "판매처", "가격", "묶음 수량", "배송비 기준", "배송비", "필요한 묶음", "받는 수량",
      "총액", "최소 금액", "하나당 금액", "예산", "상태", "확인한 시각", "입력 구분",
    ];
    const lines = [header];
    for (const row of resultRows(packet)) {
      const offer = (packet.all_offers || packet.shortlist).find((o) => o.offer_id === row.id);
      const input = inputs.get(row.id) || {};
      lines.push([
        row.title,
        input.seller || "",
        input.price_krw ?? "",
        input.quantity ?? "",
        scope[input.shipping?.scope] || "",
        input.shipping?.fee_krw ?? "",
        offer.packs_needed ?? "",
        offer.received_quantity ?? "",
        offer.order_total_krw ?? "",
        offer.order_total_krw == null ? offer.lower_bound_krw ?? "" : "",
        offer.unit_cost ? (offer.unit_cost.numerator_krw / offer.unit_cost.denominator_units).toFixed(2) : "",
        row.budget,
        row.status,
        input.observed_at || "",
        packet.is_example ? "예시" : "직접 입력",
      ]);
    }
    const cell = (value) => {
      let text = value == null ? "" : String(value);
      if (/^[\s]*[=+@\-\t\r]/.test(text)) text = "'" + text;
      return '"' + text.replaceAll('"', '""') + '"';
    };
    return "\uFEFF" + lines.map((line) => line.map(cell).join(",")).join("\r\n");
  }

  return {
    FIELDS, RUN_ID, won, safeURL, emptyRow, rowToOffer, buildRequest, requestToState,
    draftToState, checkText, resultRows, csvText,
  };
});

if (typeof document !== "undefined") {
  (() => {
    const D = window.SnapDocs;
    const $ = (id) => document.getElementById(id);
    const el = (tag, cls, text) => {
      const node = document.createElement(tag);
      if (cls) node.className = cls;
      if (text != null) node.textContent = text;
      return node;
    };
    const announce = (message) => {
      const live = $("sp-live");
      if (live) {
        live.textContent = "";
        requestAnimationFrame(() => (live.textContent = message));
      }
    };
    const date = (value) => {
      const d = new Date(value);
      return Number.isNaN(d.getTime())
        ? ""
        : d.toLocaleString("ko-KR", { month: "long", day: "numeric", hour: "2-digit", minute: "2-digit" });
    };

    // ---------- Copy: the button reports the outcome; a denied clipboard selects the text instead ----------
    async function copy(button) {
      const target = $(button.dataset.copyTarget);
      if (!target) return;
      const status = button.parentElement.querySelector(".docs-copy__status");
      let message;
      try {
        await navigator.clipboard.writeText(target.textContent);
        message = "복사했어요.";
      } catch {
        const range = document.createRange();
        range.selectNodeContents(target);
        const selection = getSelection();
        selection.removeAllRanges();
        selection.addRange(range);
        target.focus();
        message = "복사하지 못했어요. 선택한 내용을 직접 복사해 주세요.";
      }
      if (status) status.textContent = message;
      announce(message);
    }
    document.addEventListener("click", (event) => {
      const button = event.target.closest("[data-copy-target]");
      if (button) copy(button);
    });
    window.SnapDocsCopy = copy;

    // ---------- /docs: the visitor's current browser first ----------
    const browsers = document.querySelector("[data-browser-list]");
    if (browsers && typeof window.SnapPriceBrowser?.detect === "function") {
      let detected;
      try {
        detected = window.SnapPriceBrowser.detect(navigator);
      } catch {
        detected = null;
      }
      const id = String(detected?.id || "").replace(/[^a-z]/g, "");
      const match = id && id !== "unknown" && browsers.querySelector(`[data-browser~="${id}"]`);
      if (match) {
        browsers.prepend(match);
        match.dataset.current = "true";
        const tag = match.querySelector(".docs-browser__here");
        if (tag) tag.hidden = false;
      }
    }

    // ---------- /docs/compare calculator ----------
    const form = $("calc-form");
    if (!form) return;
    let seq = 0;
    const nextId = () => `r${Date.now().toString(36)}${++seq}`;
    let state = { kind: "product", name: "", quantity: "1", budget: "", priority: "balanced", budgetPeriod: "one_time", rules: [], rows: [D.emptyRow("product", nextId())] };
    let csrf = "";
    let boot = null;
    let saved = [];
    let history = [];
    let shown = null; // {packet, request, comparisonId, stored}
    let calcGeneration = 0;
    let busy = false;
    const params = new URLSearchParams(location.search);
    const runId = D.RUN_ID.test(params.get("run") || "") ? params.get("run") : null;

    async function api(path, { method = "GET", body, signal } = {}) {
      const headers = { Accept: "application/json" };
      if (method !== "GET") headers["X-CSRF-Token"] = csrf;
      if (body !== undefined) headers["Content-Type"] = "application/json";
      const response = await fetch(path, {
        method, headers, signal, credentials: "same-origin",
        body: body === undefined ? undefined : JSON.stringify(body),
      });
      let payload = null;
      try {
        payload = await response.json();
      } catch {
        payload = null;
      }
      if (!response.ok || payload?.status !== "success") {
        const error = new Error(payload?.message || "요청을 처리하지 못했어요.");
        error.status = response.status;
        throw error;
      }
      return payload.data;
    }
    function bootstrap() {
      boot ||= api("/api/bootstrap").then((data) => {
        csrf = data.csrf_token;
        saved = data.saved || [];
        history = data.history || [];
        renderRecords();
        return data;
      }).catch((error) => {
        boot = null;
        throw error;
      });
      return boot;
    }

    // ---------- Form rendering ----------
    const fieldsFor = () => D.FIELDS[state.kind];
    function control(tag, attrs, value, onInput) {
      const node = el(tag, tag === "select" ? "select__control" : "input");
      Object.entries(attrs).forEach(([k, v]) => k !== "__options" && node.setAttribute(k, v));
      for (const [v, t] of attrs.__options || []) {
        const option = el("option", "", t);
        option.value = v;
        node.append(option);
      }
      node.value = value ?? "";
      node.addEventListener(tag === "select" ? "change" : "input", () => {
        onInput(node.value);
        markStale();
      });
      if (tag !== "select") return node;
      const wrap = el("span", "select");
      wrap.append(node, icon("chevron-down", "select__chevron"));
      return wrap;
    }
    function icon(name, cls = "") {
      const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      svg.setAttribute("class", `icon ${cls}`.trim());
      svg.setAttribute("aria-hidden", "true");
      const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
      use.setAttribute("href", `${form.dataset.icons}#icon-${name}`);
      svg.append(use);
      return svg;
    }
    function field(label, id, input, { hint, error } = {}) {
      const box = el("div", "field");
      const lab = el("label", "field__label", label);
      lab.htmlFor = id;
      box.append(lab, input);
      if (hint) {
        const h = el("p", "field__hint", hint);
        h.id = `${id}-hint`;
        (input.querySelector?.("select") || input).setAttribute("aria-describedby", h.id);
        box.append(h);
      }
      const message = el("p", "field__message");
      message.id = `${id}-error`;
      message.dataset.errorFor = id;
      message.hidden = !error;
      if (error) message.textContent = error;
      box.append(message);
      return box;
    }
    const boolOptions = [["", "모름"], ["true", "예"], ["false", "아니요"]];

    function renderRows() {
      const list = $("calc-offers");
      list.replaceChildren();
      state.rows.forEach((row, index) => list.append(rowNode(row, index)));
      $("calc-add").disabled = state.rows.length >= 100;
    }
    function rowNode(row, index) {
      const item = el("li", "docs-offer");
      item.dataset.row = row.id;
      const head = el("div", "docs-offer__head");
      const title = el("h4", "docs-offer__title", `후보 ${index + 1}`);
      head.append(title);
      if (row.origin !== "manual")
        head.append(el("span", "docs-tag", row.origin === "draft" ? "조사에서 가져옴" : "예시"));
      const remove = el("button", "button button--secondary button--small docs-offer__remove", "빼기");
      remove.type = "button";
      remove.setAttribute("aria-label", `후보 ${index + 1} 빼기`);
      remove.disabled = state.rows.length === 1;
      remove.addEventListener("click", () => {
        state.rows = state.rows.filter((r) => r.id !== row.id);
        renderRows();
        markStale();
        const next = $("calc-offers").querySelector(`li:nth-child(${Math.min(index + 1, state.rows.length)}) input`);
        next?.focus();
      });
      head.append(remove);
      item.append(head);
      if (row.observedAt)
        item.append(el("p", "docs-offer__meta", `조사 당시 표시가예요. ${date(row.observedAt)}에 확인했어요.`));
      const grid = el("div", "docs-offer__grid");
      const id = (name) => `calc-${row.id}-${name}`;
      const service = state.kind === "service";
      grid.append(
        field(service ? "서비스 이름" : "상품 이름", id("title"),
          control("input", { id: id("title"), maxlength: "500", autocomplete: "off", "data-field": "title" }, row.title, (v) => (row.title = v))),
        field(service ? "금액" : "가격", id("price"),
          control("input", { id: id("price"), inputmode: "numeric", autocomplete: "off", "data-field": "price", "data-suffix": "원" }, row.price, (v) => (row.price = v))),
        field(service ? "포함된 예약 횟수" : "한 묶음에 든 수량", id("quantity"),
          control("input", { id: id("quantity"), inputmode: "numeric", autocomplete: "off", "data-field": "quantity" }, row.quantity, (v) => (row.quantity = v)),
          { hint: service ? "" : row.requiresInput.includes("quantity") ? "조사에서 수량을 읽지 못했어요. 확인해서 적어 주세요." : "모르면 비워 두세요." }),
      );
      if (!service) {
        const fee = control("input", { id: id("fee"), inputmode: "numeric", autocomplete: "off", "data-field": "shippingFee" }, row.shippingFee, (v) => (row.shippingFee = v));
        fee.disabled = row.shippingScope === "unknown";
        const scope = control("select", {
          id: id("scope"), "data-field": "shippingScope",
          __options: [["whole_order", "주문 전체에 한 번"], ["one_pack", "묶음마다"], ["unknown", "모름"]],
        }, row.shippingScope, (v) => {
          row.shippingScope = v;
          fee.disabled = v === "unknown";
          if (v === "unknown") fee.value = row.shippingFee = "";
        });
        grid.append(
          field("배송비 기준", id("scope"), scope,
            { hint: row.requiresInput.includes("shipping") ? "조사에서 배송비 기준을 읽지 못했어요." : "무료배송 표시만 보고 0원으로 적지 마세요." }),
          field("배송비", id("fee"), fee),
        );
      }
      item.append(grid);
      const more = el("details", "docs-offer__more");
      const summary = el("summary", "", service ? "제공처와 이용 조건" : "판매처와 상세 조건");
      summary.append(icon("chevron-down"));
      more.append(summary);
      const extra = el("div", "docs-offer__grid");
      extra.append(
        field(service ? "제공처" : "판매처", id("seller"),
          control("input", { id: id("seller"), maxlength: "240", autocomplete: "off" }, row.seller, (v) => (row.seller = v))),
        field("링크", id("url"),
          control("input", { id: id("url"), type: "url", inputmode: "url", maxlength: "2048", autocomplete: "off", placeholder: "https://", "data-field": "url" }, row.url, (v) => (row.url = v))),
      );
      for (const [name, [label, type]] of Object.entries(fieldsFor())) {
        const fid = id(name);
        const value = row.attributes[name] == null ? "" : String(row.attributes[name]);
        const set = (v) => {
          if (v === "") delete row.attributes[name];
          else row.attributes[name] = type === "bool" ? v === "true" : v;
        };
        const input = type === "bool"
          ? control("select", { id: fid, "data-field": name, __options: boolOptions }, value, set)
          : type === "period"
            ? control("select", { id: fid, "data-field": name, __options: [["", "모름"], ["one_time", "한 번 이용"], ["monthly", "한 달"]] }, value, set)
            : control("input", { id: fid, "data-field": name, inputmode: type === "string" ? "text" : "decimal", autocomplete: "off" }, value, set);
        extra.append(field(name === "duration_minutes" ? "이용 시간 분" : label, fid, input));
      }
      more.append(extra);
      item.append(more);
      return item;
    }

    function renderRules() {
      for (const level of ["must", "prefer"]) {
        const box = $(`calc-rules-${level}`);
        box.replaceChildren();
        state.rules.filter((rule) => rule.level === level).forEach((rule, index) => {
          const row = el("div", "docs-rule");
          row.dataset.rule = rule.id;
          const fields = fieldsFor();
          const type = () => fields[rule.field][1];
          const name = `${level === "must" ? "꼭 맞아야 하는" : "있으면 좋은"} 조건 ${index + 1}`;
          const kind = control("select", { "aria-label": `${name} 종류`, __options: Object.entries(fields).map(([v, [t]]) => [v, t]) }, rule.field, (v) => {
            rule.field = v;
            rule.op = "eq";
            rule.value = fields[v][1] === "bool" ? true : fields[v][1] === "period" ? "one_time" : "";
            renderRules();
          });
          row.append(kind);
          if (type() === "nonnegative" || type() === "positive")
            row.append(control("select", { "aria-label": `${name} 비교`, __options: [["gte", "이상"], ["lte", "이하"], ["eq", "같음"]] }, rule.op, (v) => (rule.op = v)));
          if (type() === "bool")
            row.append(control("select", { "aria-label": `${name} 값`, __options: [["true", "예"], ["false", "아니요"]] }, String(rule.value), (v) => (rule.value = v === "true")));
          else if (type() === "period")
            row.append(control("select", { "aria-label": `${name} 값`, __options: [["one_time", "한 번 이용"], ["monthly", "한 달"]] }, rule.value, (v) => (rule.value = v)));
          else
            row.append(control("input", { "aria-label": `${name} 값`, inputmode: type() === "string" ? "text" : "decimal", maxlength: "100", "data-rule-value": rule.id }, rule.value, (v) => (rule.value = v)));
          if (level === "prefer")
            row.append(control("select", { "aria-label": `${name} 중요도`, __options: [1, 2, 3, 4, 5].map((n) => [String(n), `중요도 ${n}`]) }, String(rule.weight || 1), (v) => (rule.weight = Number(v))));
          const remove = el("button", "button button--secondary button--small", "빼기");
          remove.type = "button";
          remove.setAttribute("aria-label", `${name} 빼기`);
          remove.addEventListener("click", () => {
            state.rules = state.rules.filter((r) => r.id !== rule.id);
            renderRules();
            markStale();
          });
          row.append(remove);
          box.append(row);
        });
      }
    }

    function renderForm() {
      form.querySelectorAll('input[name="calc-kind"]').forEach((radio) => (radio.checked = radio.value === state.kind));
      $("calc-name").value = state.name;
      $("calc-quantity").value = state.quantity;
      $("calc-budget").value = state.budget;
      $("calc-priority").value = state.priority;
      $("calc-period").value = state.budgetPeriod;
      $("calc-period-field").hidden = state.kind !== "service";
      $("calc-quantity-label").textContent = state.kind === "service" ? "필요한 예약 횟수" : "필요한 수량";
      renderRows();
      renderRules();
      clearErrors();
    }

    function load(next, message) {
      state = next;
      if (!state.rows.length) state.rows = [D.emptyRow(state.kind, nextId())];
      renderForm();
      markStale();
      if (message) setStatus(message);
    }

    form.querySelectorAll('input[name="calc-kind"]').forEach((radio) =>
      radio.addEventListener("change", () => {
        if (!radio.checked || radio.value === state.kind) return;
        state.kind = radio.value;
        state.rules = [];
        state.rows = state.rows.map((row) => ({ ...row, attributes: {}, quantity: radio.value === "service" && !row.quantity ? "1" : row.quantity }));
        renderForm();
        markStale();
      }),
    );
    for (const [id, key] of [["calc-name", "name"], ["calc-quantity", "quantity"], ["calc-budget", "budget"], ["calc-priority", "priority"], ["calc-period", "budgetPeriod"]])
      $(id).addEventListener($(id).tagName === "SELECT" ? "change" : "input", () => {
        state[key] = $(id).value;
        markStale();
      });
    $("calc-add").addEventListener("click", () => {
      state.rows.push(D.emptyRow(state.kind, nextId()));
      renderRows();
      markStale();
      $("calc-offers").lastElementChild.querySelector("input").focus();
    });
    form.querySelectorAll("[data-rule-add]").forEach((button) =>
      button.addEventListener("click", () => {
        if (state.rules.length >= 20) {
          setStatus("조건은 20개까지 넣을 수 있어요.");
          return;
        }
        const first = Object.keys(fieldsFor())[0];
        const type = fieldsFor()[first][1];
        state.rules.push({
          id: `rule-${nextId()}`,
          field: first,
          op: "eq",
          value: type === "bool" ? true : "",
          level: button.dataset.ruleAdd,
          ...(button.dataset.ruleAdd === "prefer" ? { weight: 1 } : {}),
        });
        renderRules();
        markStale();
        $(`calc-rules-${button.dataset.ruleAdd}`).lastElementChild?.querySelector("select")?.focus();
      }),
    );
    form.querySelectorAll("[data-example]").forEach((button) =>
      button.addEventListener("click", () => {
        const request = window.SnapExamples?.get(button.dataset.example);
        if (!request) return;
        load(D.requestToState(request, "example"), `${button.textContent.trim()} 예시를 채웠어요. 계산하기를 누르면 결과가 나와요.`);
        $("calc-name").focus();
      }),
    );

    // ---------- Validation feedback ----------
    function clearErrors() {
      form.querySelectorAll("[aria-invalid]").forEach((node) => node.removeAttribute("aria-invalid"));
      form.querySelectorAll("[data-error-for]").forEach((node) => {
        node.hidden = true;
        node.textContent = "";
      });
      $("calc-form-error").hidden = true;
    }
    function showErrors(errors) {
      clearErrors();
      let first = null;
      const general = [];
      for (const error of errors) {
        let input = null;
        if (error.row) input = $(`calc-${error.row}-${{ title: "title", price: "price", quantity: "quantity", shippingFee: "fee", url: "url" }[error.field] || error.field}`);
        else if (error.rule) input = form.querySelector(`[data-rule="${error.rule}"] input, [data-rule="${error.rule}"] select`);
        else if (error.field === "name") input = $("calc-name");
        else if (error.field === "quantity") input = $("calc-quantity");
        else if (error.field === "budget") input = $("calc-budget");
        if (!input) {
          general.push(error.message);
          continue;
        }
        input.setAttribute("aria-invalid", "true");
        const details = input.closest("details");
        if (details) details.open = true;
        const message = $(`${input.id}-error`);
        if (message) {
          message.textContent = error.message;
          message.hidden = false;
          input.setAttribute("aria-describedby", [input.getAttribute("aria-describedby"), message.id].filter(Boolean).join(" "));
        } else general.push(error.message);
        first ||= input;
      }
      if (general.length) {
        $("calc-form-error").textContent = [...new Set(general)].join(" ");
        $("calc-form-error").hidden = false;
      }
      (first || $("calc-form-error")).focus?.();
      setStatus(`고칠 곳이 ${errors.length}곳 있어요.`);
    }

    // ---------- Status, busy slot, stale result ----------
    function setStatus(message) {
      $("calc-status").textContent = message;
    }
    function setBusy(on) {
      busy = on;
      const button = $("calc-submit");
      button.dataset.busy = String(on);
      button.setAttribute("aria-disabled", String(on));
    }
    function markStale() {
      if (!shown || shown.stale) return;
      shown.stale = true;
      $("calc-stale").hidden = false;
      $("calc-export").disabled = true;
    }

    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (busy) return;
      const { request, errors } = D.buildRequest(state);
      if (errors.length) {
        showErrors(errors);
        return;
      }
      clearErrors();
      const generation = ++calcGeneration;
      const controller = new AbortController();
      const deadline = setTimeout(() => controller.abort(), 20000);
      setBusy(true);
      setStatus("계산하고 있어요.");
      try {
        await bootstrap();
        const packet = await api("/api/decisions", { method: "POST", body: request, signal: controller.signal });
        if (generation !== calcGeneration) return;
        shown = { packet, request, comparisonId: packet.comparison_id, stored: null, stale: false };
        renderResult();
        setStatus("계산을 마쳤어요.");
        announce("계산을 마쳤어요. 계산 결과로 이동해요.");
        $("result").focus();
        api("/api/history").then((rows) => {
          history = rows;
          renderRecords();
        }).catch(() => {});
      } catch (error) {
        if (generation !== calcGeneration) return;
        if (error.name === "AbortError" || error.status === undefined) {
          setStatus("응답을 받지 못했어요. 아래 최근 비교에 계산이 저장됐는지 확인한 뒤 다시 계산해 주세요.");
          boot = null;
          bootstrap().catch(() => {});
        } else setStatus(`계산하지 못했어요. ${error.message}`);
      } finally {
        clearTimeout(deadline);
        if (generation === calcGeneration) setBusy(false);
      }
    });

    // ---------- Result ----------
    const ruleLabel = (rule, kind) => {
      const [label, type] = D.FIELDS[kind][rule.field] || [rule.field, "string"];
      const value = type === "bool" ? (rule.value ? "예" : "아니요") : rule.value === "one_time" ? "한 번 이용" : rule.value === "monthly" ? "한 달" : rule.value;
      return `${label} ${value}${rule.op === "gte" ? " 이상" : rule.op === "lte" ? " 이하" : ""}`;
    };
    function renderResult() {
      const { packet, request, stored } = shown;
      const box = $("calc-result");
      box.replaceChildren();
      const kind = request.target.kind;
      const headline = {
        ready: "입력한 조건에 맞는 후보가 있어요.",
        needs_verification: "확인할 점이 남아 있어요.",
        no_match: "조건에 맞는 후보가 없어요.",
      }[packet.status] || "계산 결과예요.";
      const head = el("div", "docs-result__head");
      head.append(el("p", "docs-result__verdict", headline));
      const meta = [
        packet.is_example ? "예시 입력으로 계산했어요." : "적어 주신 값으로만 계산했어요.",
        stored ? `${date(stored)}에 저장한 계산이에요.` : "",
        `필요한 ${kind === "service" ? "예약 횟수" : "수량"} ${request.constraints.quantity}${kind === "service" ? "회" : "개"}, ${request.constraints.budget_krw ? `예산 ${D.won(request.constraints.budget_krw)}` : "예산 상한 없음"}.`,
      ].filter(Boolean).join(" ");
      head.append(el("p", "docs-result__meta", meta));
      box.append(head);

      const rows = D.resultRows(packet);
      const rules = request.constraints.rules;
      const table = el("table", "docs-table");
      const caption = el("caption", "sr-only", "후보별 계산 결과");
      table.append(caption);
      const thead = el("thead");
      const hr = el("tr");
      const columns = ["후보", kind === "service" ? "결제 횟수" : "필요한 묶음", kind === "service" ? "받는 횟수" : "받는 수량", "총액", "하나당", "예산", ""];
      columns.forEach((text, i) => {
        const th = el("th", i >= 3 && i <= 4 ? "docs-num" : "", text);
        th.scope = "col";
        if (!text) th.append(el("span", "sr-only", "저장"));
        hr.append(th);
      });
      thead.append(hr);
      table.append(thead);
      const tbody = el("tbody");
      for (const row of rows) {
        const tr = el("tr");
        if (row.recommended) tr.dataset.recommended = "true";
        if (row.excluded) tr.dataset.excluded = "true";
        const name = el("th", "docs-table__name");
        name.scope = "row";
        name.append(el("span", "docs-table__title", row.title));
        const status = el("span", "docs-table__status");
        if (row.recommended) status.append(icon("checkmark"));
        status.append(row.status);
        name.append(status);
        if (row.rules.length) {
          const list = el("ul", "docs-table__rules");
          for (const result of row.rules) {
            const rule = rules.find((r) => r.id === result.id);
            if (!rule) continue;
            list.append(el("li", `docs-rule-result docs-rule-result--${result.result}`, `${ruleLabel(rule, kind)}: ${{ match: "맞아요", mismatch: "맞지 않아요", unknown: "확인 필요" }[result.result] || "확인 필요"}`));
          }
          name.append(list);
        }
        if (row.checks.length) {
          const list = el("ul", "docs-table__checks");
          row.checks.forEach((text) => list.append(el("li", "", text)));
          name.append(list);
        }
        tr.append(name);
        const cell = (label, text, cls = "", note = "") => {
          const td = el("td", cls, text);
          td.dataset.label = label;
          if (note) td.append(el("span", "docs-table__note", note));
          tr.append(td);
        };
        cell(columns[1], row.packs);
        cell(columns[2], row.received);
        cell("총액", row.total, "docs-num", row.totalNote);
        cell("하나당", row.unit, "docs-num");
        cell("예산", row.budget, "docs-nowrap");
        const action = el("td", "docs-table__action");
        if (row.saveable && shown.comparisonId && !stored) {
          const exists = saved.some((s) => s.comparison_id === shown.comparisonId && s.item?.id === row.id);
          const save = el("button", "button button--secondary button--small", exists ? "저장했어요" : "후보 저장");
          save.type = "button";
          save.disabled = exists;
          save.setAttribute("aria-label", `${row.title} ${exists ? "저장했어요" : "후보 저장"}`);
          save.addEventListener("click", () => saveItem(save, row));
          action.append(save);
        }
        tr.append(action);
        tbody.append(tr);
      }
      table.append(tbody);
      box.append(table);
      if ((packet.checks || []).some((check) => check.code === "verify_listing"))
        box.append(el("p", "docs-result__note", "구매 전에 판매 페이지에서 옵션과 최신 가격을 다시 확인해 주세요."));
      $("calc-result-actions").hidden = false;
      $("calc-export").disabled = false;
      $("calc-stale").hidden = true;
      $("calc-empty").hidden = true;
    }

    $("calc-export").addEventListener("click", () => {
      if (!shown || shown.stale) return;
      const url = URL.createObjectURL(new Blob([D.csvText(shown.packet, shown.request)], { type: "text/csv;charset=utf-8" }));
      const a = document.createElement("a");
      a.href = url;
      a.download = "snapprice-comparison.csv";
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      announce("CSV 파일을 내려받기 시작했어요.");
    });

    async function saveItem(button, row) {
      button.disabled = true;
      try {
        await bootstrap();
        const entry = await api("/api/saved", { method: "POST", body: { comparison_id: shown.comparisonId, item_id: row.id } });
        saved = [entry, ...saved.filter((s) => s.id !== entry.id)];
        button.textContent = "저장했어요";
        button.setAttribute("aria-label", `${row.title} 저장했어요`);
        renderRecords();
        announce("후보를 저장했어요.");
      } catch (error) {
        button.disabled = false;
        announce(`저장하지 못했어요. ${error.message}`);
        setStatus(`저장하지 못했어요. ${error.message}`);
      }
    }

    // ---------- Records ----------
    function renderRecords() {
      const savedList = $("records-saved-list");
      savedList.replaceChildren();
      if (!saved.length) savedList.append(el("li", "docs-records__empty", "아직 저장한 후보가 없어요. 계산 결과에서 후보 저장을 누르면 여기에 남아요."));
      for (const entry of saved) {
        const item = entry.item || {};
        const li = el("li", "docs-record");
        const body = el("div", "docs-record__body");
        body.append(el("p", "docs-record__title", item.title || "이름 없는 후보"));
        const total = item.order_total ?? item.total_price;
        body.append(el("p", "docs-record__meta", [
          entry.is_demo ? "예시" : "",
          entry.query,
          total != null ? `총액 ${D.won(total)}` : item.estimated_total != null ? `최소 ${D.won(item.estimated_total)}` : "총액 확인 필요",
          `${date(entry.saved_at)} 저장`,
        ].filter(Boolean).join(", ")));
        const remove = el("button", "button button--secondary button--small", "지우기");
        remove.type = "button";
        remove.setAttribute("aria-label", `${item.title || "저장한 후보"} 지우기`);
        remove.addEventListener("click", async () => {
          if (!(await confirm("저장한 후보를 지울까요?", "이 후보의 저장 기록만 지워요. 최근 비교는 그대로 남아요."))) return;
          remove.disabled = true;
          try {
            await bootstrap();
            await api(`/api/saved/${encodeURIComponent(entry.id)}`, { method: "DELETE" });
            saved = saved.filter((s) => s.id !== entry.id);
            renderRecords();
            $("records-saved").focus();
            announce("저장한 후보를 지웠어요.");
          } catch (error) {
            remove.disabled = false;
            announce(`지우지 못했어요. ${error.message}`);
          }
        });
        li.append(body, remove);
        savedList.append(li);
      }
      const historyList = $("records-history-list");
      historyList.replaceChildren();
      $("records-clear").disabled = !history.length;
      if (!history.length) historyList.append(el("li", "docs-records__empty", "아직 계산한 기록이 없어요."));
      for (const entry of history) {
        const li = el("li", "docs-record");
        const body = el("div", "docs-record__body");
        body.append(el("p", "docs-record__title", `${entry.is_demo ? "예시: " : ""}${entry.query}`));
        body.append(el("p", "docs-record__meta", [entry.summary, date(entry.created_at)].filter(Boolean).join(", ")));
        li.append(body);
        if (entry.decision_request?.mode === "supplied" && entry.decision_packet) {
          const open = el("button", "button button--secondary button--small", "다시 열기");
          open.type = "button";
          open.setAttribute("aria-label", `${entry.query} 다시 열기`);
          open.addEventListener("click", () => {
            load(D.requestToState(entry.decision_request), "저장한 계산을 불러왔어요. 값을 바꾸고 다시 계산할 수 있어요.");
            shown = { packet: entry.decision_packet, request: entry.decision_request, comparisonId: entry.id, stored: entry.created_at, stale: false };
            renderResult();
            $("result").focus();
          });
          li.append(open);
        }
        historyList.append(li);
      }
      $("records-status").hidden = true;
    }
    $("records-clear").addEventListener("click", async () => {
      if (!(await confirm("최근 비교를 모두 지울까요?", "계산 기록을 지워요. 저장한 후보와 조사 기록은 남아요."))) return;
      try {
        await bootstrap();
        await api("/api/history", { method: "DELETE" });
        history = [];
        renderRecords();
        announce("최근 비교를 지웠어요.");
      } catch (error) {
        announce(`지우지 못했어요. ${error.message}`);
      }
    });

    let confirmReturn = null;
    function confirm(title, text) {
      const dialog = $("calc-confirm");
      $("calc-confirm-title").textContent = title;
      $("calc-confirm-text").textContent = text;
      confirmReturn = document.activeElement;
      dialog.showModal();
      $("calc-confirm-no").focus();
      return new Promise((resolve) => {
        const done = (value) => {
          dialog.removeEventListener("close", onClose);
          resolve(value);
        };
        const onClose = () => {
          confirmReturn?.focus();
          done(dialog.returnValue === "yes");
        };
        dialog.returnValue = "";
        dialog.addEventListener("close", onClose);
      });
    }

    // ---------- Draft import (?run=<id>) ----------
    async function importDraft() {
      const notice = $("calc-import");
      const text = $("calc-import-text");
      const retry = $("calc-import-retry");
      const back = $("calc-import-back");
      notice.hidden = false;
      retry.hidden = true;
      back.href = `/?run=${encodeURIComponent(runId)}#research`;
      back.hidden = false;
      text.textContent = "조사 결과에서 후보를 가져오고 있어요.";
      try {
        await bootstrap();
        const draft = await api(`/api/research/runs/${encodeURIComponent(runId)}/comparison-draft`);
        if (!draft.offers?.length) {
          text.textContent = "이 조사에는 계산할 상품 후보가 없어요. 후보를 직접 적어 계산할 수 있어요.";
          return;
        }
        load(D.draftToState(draft));
        text.textContent = `조사에서 후보 ${draft.offers.length}개를 가져왔어요. 수량과 배송비를 확인한 뒤 계산해 주세요.`;
      } catch (error) {
        if (error.status === 404) text.textContent = "이 조사 결과를 찾지 못했어요. 후보를 직접 적어 계산할 수 있어요.";
        else if (error.status === 409) {
          text.textContent = "조사가 아직 끝나지 않았어요. 조사가 끝난 뒤 다시 가져와 주세요.";
          retry.hidden = false;
        } else {
          text.textContent = "조사 결과를 가져오지 못했어요. 후보를 직접 적거나 다시 시도해 주세요.";
          retry.hidden = false;
        }
      }
    }
    $("calc-import-retry").addEventListener("click", importDraft);

    renderForm();
    if (runId) importDraft();
    else bootstrap().catch(() => {
      $("records-status").hidden = false;
    });
    $("records-retry").addEventListener("click", () => bootstrap().catch(() => {}));
    const view = params.get("view");
    if (view === "saved" || view === "history")
      requestAnimationFrame(() => $(`records-${view}`).scrollIntoView());
  })();
}
