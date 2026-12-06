"use strict";
// One set of explicitly illustrative inputs, shared by the human desk and /agents.
window.SnapExamples = (() => {
  const base = (kind, name, quantity, budget) => ({
    mode: "supplied",
    target: { kind, name },
    constraints: {
      quantity,
      budget_krw: budget,
      priority: "lowest_total",
      budget_period: "one_time",
      rules: [],
    },
    detail: "full",
    example: true,
    offers: [],
  });
  const offer = (id, title, price, quantity, fee, attributes = {}) => ({
    offer_id: id,
    title,
    price_krw: price,
    quantity,
    shipping: { fee_krw: fee, scope: fee === null ? "unknown" : "whole_order" },
    seller: "직접 준비한 예시",
    attributes,
  });
  const ramen = base("product", "농심 신라면 120g", 5, 6000);
  ramen.target.brand = "농심";
  ramen.target.variant = "120g";
  ramen.offers = [
    offer("A", "농심 신라면 120g 5개입", 4200, 5, 0, {
      brand: "농심",
      variant: "120g",
    }),
    offer("B", "농심 신라면 120g 5개입", 3600, 5, null, {
      brand: "농심",
      variant: "120g",
    }),
    offer("C", "신라면 미니어처 키링", 500, 1, 0),
  ];
  const headphones = base("product", "무선 헤드폰", 1, 150000);
  headphones.constraints.rules = [
    { id: "return", field: "returnable", op: "eq", value: true, level: "must" },
  ];
  headphones.offers = [
    offer("H1", "무선 헤드폰", 89000, 1, 0, { returnable: true }),
    offer("H2", "무선 헤드폰", 75000, 1, 0, { returnable: null }),
    offer("H3", "무선 헤드폰", 65000, 1, 0, { returnable: false }),
  ];
  const sunscreen = base("product", "선크림 50ml", 1, 20000);
  sunscreen.offers = [
    offer("U1", "선크림 50ml 1개", 12000, 1, 3000),
    offer("U2", "선크림 50ml 2개", 19000, 2, null),
  ];
  const meeting_room = base("service", "2시간 회의실", 1, 60000);
  meeting_room.constraints.rules = [
    {
      id: "access",
      field: "wheelchair_accessible",
      op: "eq",
      value: true,
      level: "must",
    },
    {
      id: "duration",
      field: "duration_minutes",
      op: "gte",
      value: 120,
      level: "must",
    },
    {
      id: "cancel",
      field: "cancellation_free",
      op: "eq",
      value: true,
      level: "prefer",
      weight: 2,
    },
  ];
  meeting_room.offers = [
    offer("S1", "도심 회의실", 50000, 1, 0, {
      duration_minutes: 120,
      wheelchair_accessible: true,
      cancellation_free: true,
      available: true,
      billing_period: "one_time",
      location: "서울",
    }),
    offer("S2", "조용한 회의실", 35000, 1, 0, {
      duration_minutes: 120,
      wheelchair_accessible: null,
      cancellation_free: true,
      available: true,
      billing_period: "one_time",
      location: "서울",
    }),
    offer("S3", "작은 회의실", 25000, 1, 0, {
      duration_minutes: 60,
      wheelchair_accessible: false,
      cancellation_free: false,
      billing_period: "one_time",
    }),
  ];
  const examples = { ramen, headphones, sunscreen, meeting_room };
  return {
    get: (name) => JSON.parse(JSON.stringify(examples[name] || examples.ramen)),
    names: Object.keys(examples),
  };
})();
