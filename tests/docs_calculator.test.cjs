"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const D = require("../static/js/docs.js");

const row = (extra = {}) => ({ ...D.emptyRow("product", "a"), title: "생수 6병", price: "3000", quantity: "6", shippingFee: "2000", ...extra });
const state = (rows, extra = {}) => ({ kind: "product", name: "생수", quantity: "12", budget: "", priority: "balanced", budgetPeriod: "one_time", rules: [], rows, ...extra });

test("unknown shipping stays null and never becomes free", () => {
  const { offer, errors } = D.rowToOffer(row({ shippingScope: "unknown", shippingFee: "0" }), "product");
  assert.deepEqual(errors, []);
  assert.deepEqual(offer.shipping, { fee_krw: null, scope: "unknown" });
});

test("blank pack size is an unknown quantity, not one", () => {
  const { offer, errors } = D.rowToOffer(row({ quantity: "" }), "product");
  assert.deepEqual(errors, []);
  assert.equal(offer.quantity, null);
});

test("each invalid field is reported against its own row and field", () => {
  const { errors } = D.rowToOffer(row({ title: " ", price: "-1", shippingFee: "", url: "javascript:alert(1)" }), "product");
  assert.deepEqual(errors.map((e) => e.field).sort(), ["price", "shippingFee", "title", "url"]);
  assert.ok(errors.every((e) => e.row === "a"));
});

test("blank budget means no cap and the example flag needs every row to be an example", () => {
  const manual = D.buildRequest(state([row()]));
  assert.equal(manual.request.constraints.budget_krw, 0);
  assert.equal(manual.request.example, false);
  const mixed = D.buildRequest(state([row({ origin: "example" }), row({ id: "b" })]));
  assert.equal(mixed.request.example, false);
  const example = D.buildRequest(state([row({ origin: "example" })]));
  assert.equal(example.request.example, true);
});

test("service offers always carry the zero whole-order shipping the contract requires", () => {
  const { request, errors } = D.buildRequest(state([row({ shippingScope: "unknown", shippingFee: "" })], { kind: "service", quantity: "2", budgetPeriod: "monthly" }));
  assert.deepEqual(errors, []);
  assert.deepEqual(request.offers[0].shipping, { fee_krw: 0, scope: "whole_order" });
  assert.equal(request.constraints.budget_period, "monthly");
});

test("empty offers and an out-of-range need block the request", () => {
  const { errors } = D.buildRequest(state([], { quantity: "0" }));
  assert.deepEqual(errors.map((e) => e.field).sort(), ["quantity", "rows"]);
});

test("a product needs a name to check identity; a service does not", () => {
  assert.deepEqual(D.buildRequest(state([row()], { name: " " })).errors.map((e) => e.field), ["name"]);
  const service = D.buildRequest(state([row()], { kind: "service", name: "", quantity: "1" }));
  assert.deepEqual(service.errors, []);
  assert.equal(service.request.target.name, "서비스 비교");
});

test("draft import keeps observed time and drops fields the supplied contract rejects", () => {
  const imported = D.draftToState({
    target: { kind: "product", name: "생수" },
    budget_krw: 5000,
    offers: [{ offer_id: "a", title: "생수 6병", price_krw: 3000, quantity: 6, shipping: { scope: "unknown", fee_krw: null }, observed_at: "2026-12-01T09:00:00Z", affiliate: true, source_ids: ["s1"], requires_input: ["shipping"] }],
  });
  assert.equal(imported.budget, "5000");
  assert.equal(imported.rows[0].origin, "draft");
  assert.deepEqual(imported.rows[0].requiresInput, ["shipping"]);
  const { request } = D.buildRequest(imported);
  assert.deepEqual(Object.keys(request.offers[0]).sort(), ["attributes", "observed_at", "offer_id", "price_krw", "quantity", "seller", "shipping", "title"]);
  assert.equal(request.offers[0].observed_at, "2026-12-01T09:00:00Z");
});

const packet = {
  status: "needs_verification",
  is_example: false,
  input_summary: { target: { kind: "product" } },
  recommendation: { offer_id: "a" },
  shortlist: [{ offer_id: "a" }, { offer_id: "b" }],
  checks: [
    { offer_id: "a", code: "verify_listing", field: "url", question: "x" },
    { offer_id: "b", code: "multi_pack_shipping", field: "shipping", question: "x" },
  ],
  all_offers: [
    { offer_id: "c", title: "=HYPERLINK(1)", excluded: true, exclusion_reasons: ["over_budget"], eligibility: "review", packs_needed: 1, received_quantity: 12, overbuy: 0, order_total_krw: 90000, lower_bound_krw: 88000, unit_cost: { numerator_krw: 90000, denominator_units: 12 }, budget_fit: "over", rule_results: [] },
    { offer_id: "b", title: "생수 2병", excluded: false, eligibility: "review", packs_needed: 6, received_quantity: 12, overbuy: 0, order_total_krw: null, lower_bound_krw: 6000, unit_cost: null, budget_fit: "unknown", rule_results: [] },
    { offer_id: "a", title: "생수 6병", excluded: false, eligibility: "conditional", packs_needed: 2, received_quantity: 12, overbuy: 0, order_total_krw: 8000, lower_bound_krw: 6000, unit_cost: { numerator_krw: 8000, denominator_units: 12 }, budget_fit: "within", rule_results: [] },
  ],
};

test("result rows follow the shortlist, put exclusions last and never invent a total", () => {
  const rows = D.resultRows(packet);
  assert.deepEqual(rows.map((r) => r.id), ["a", "b", "c"]);
  assert.equal(rows[0].status, "입력 기준 1순위");
  assert.equal(rows[0].total, "8,000원");
  assert.equal(rows[0].unit, "개당 약 667원");
  assert.equal(rows[1].total, "최소 6,000원");
  assert.equal(rows[1].totalNote, "배송비 빼고 계산");
  assert.deepEqual(rows[1].checks, ["6묶음을 함께 주문할 때 배송비를 알아야 총액을 계산할 수 있어요."]);
  assert.equal(rows[2].status, "제외: 예산 초과");
  assert.equal(rows[2].saveable, false);
  assert.deepEqual(rows[0].checks, []);
});

test("user-facing copy carries no middle dot", () => {
  const labels = Object.values(D.FIELDS).flatMap((group) => Object.values(group).map(([label]) => label));
  const codes = ["quantity_unknown", "quantity_conflict", "shipping_unknown", "multi_pack_shipping", "variant_unconfirmed", "stale_offer", "condition_unconfirmed", "price_basis_unknown"];
  const texts = codes.map((code) => D.checkText({ code, question: "" }, "product", 2));
  texts.push(D.checkText({ code: "attribute_unknown", field: "variant", question: "" }, "product", 1));
  for (const text of [...labels, ...texts]) assert.ok(!text.includes("\u00b7"), text);
});

test("CSV escapes formulas and starts with a BOM", () => {
  const csv = D.csvText(packet, { offers: [{ offer_id: "c", seller: "@seller", price_krw: 88000, quantity: 12, shipping: { scope: "whole_order", fee_krw: 2000 } }] });
  assert.ok(csv.startsWith("\uFEFF"));
  assert.match(csv, /"'=HYPERLINK\(1\)"/);
  assert.match(csv, /"'@seller"/);
  assert.equal(csv.trim().split("\r\n").length, 4);
});
