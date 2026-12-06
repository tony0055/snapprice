const test = require("node:test");
const assert = require("node:assert/strict");
const { detect, STORES } = require("../static/js/browser-detect.js");

const MAC = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko)";
const WIN = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko)";
const brands = (...names) => ({ brands: names.map((brand) => ({ brand, version: "131" })), mobile: false, platform: "macOS" });

test("Chrome from client hints opens the Chrome Web Store", () => {
  const found = detect({ userAgent: `${MAC} Chrome/131.0.0.0 Safari/537.36`, userAgentData: brands("Not_A Brand", "Chromium", "Google Chrome") });
  assert.equal(found.id, "chrome");
  assert.equal(found.name, "크롬");
  assert.equal(found.url, STORES.chrome);
  assert.equal(found.supported, true);
});

test("Chrome from the user agent alone when client hints are missing", () => {
  assert.equal(detect({ userAgent: `${WIN} Chrome/131.0.0.0 Safari/537.36` }).id, "chrome");
});

test("Edge uses the Chrome Web Store and names Edge", () => {
  for (const nav of [
    { userAgent: `${WIN} Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0`, userAgentData: brands("Chromium", "Microsoft Edge") },
    { userAgent: `${WIN} Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0` },
  ]) {
    const found = detect(nav);
    assert.equal(found.id, "edge");
    assert.equal(found.name, "엣지");
    assert.equal(found.url, STORES.chrome);
  }
});

test("Whale uses the Chrome Web Store and names Whale", () => {
  for (const nav of [
    { userAgent: `${MAC} Chrome/130.0.0.0 Whale/4.29.282.14 Safari/537.36`, userAgentData: brands("Chromium", "Whale") },
    { userAgent: `${MAC} Chrome/130.0.0.0 Whale/4.29.282.14 Safari/537.36` },
  ]) {
    const found = detect(nav);
    assert.equal(found.id, "whale");
    assert.equal(found.name, "웨일");
    assert.equal(found.store, "chrome");
  }
});

test("Brave is found through navigator.brave even though it reports Chrome", () => {
  const found = detect({ userAgent: `${MAC} Chrome/131.0.0.0 Safari/537.36`, userAgentData: brands("Chromium", "Google Chrome"), brave: { isBrave() {} } });
  assert.equal(found.id, "brave");
  assert.equal(found.name, "브레이브");
  assert.equal(found.url, STORES.chrome);
});

test("Firefox 140 or later on desktop opens Firefox Add-ons", () => {
  for (const version of [140, 146]) {
    const found = detect({ userAgent: `Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:${version}.0) Gecko/20100101 Firefox/${version}.0` });
    assert.equal(found.id, "firefox");
    assert.equal(found.url, STORES.firefox);
    assert.equal(found.update, false);
    assert.equal(found.version, version);
  }
});

test("older Firefox is asked to update first, not blocked", () => {
  const found = detect({ userAgent: "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:128.0) Gecko/20100101 Firefox/128.0" });
  assert.equal(found.id, "firefox");
  assert.equal(found.update, true);
  assert.equal(found.version, 128);
  assert.equal(found.supported, true);
});

test("Safari on a Mac points to the Mac App Store app", () => {
  const found = detect({ userAgent: "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.2 Safari/605.1.15", maxTouchPoints: 0 });
  assert.equal(found.id, "safari");
  assert.equal(found.url, STORES.safari);
});

test("iPhone and iPad, including iPadOS desktop mode, are phones and tablets", () => {
  for (const nav of [
    { userAgent: "Mozilla/5.0 (iPhone; CPU iPhone OS 18_2 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.2 Mobile/15E148 Safari/604.1" },
    { userAgent: "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.2 Safari/605.1.15", maxTouchPoints: 5 },
  ]) {
    const found = detect(nav);
    assert.equal(found.mobile, true);
    assert.equal(found.os, "ios");
    assert.equal(found.url, null);
  }
});

test("Android Chrome is a phone, not a Chrome Web Store install", () => {
  const found = detect({ userAgent: "Mozilla/5.0 (Linux; Android 15; Pixel 9) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36", userAgentData: { brands: [{ brand: "Google Chrome" }], mobile: true } });
  assert.equal(found.mobile, true);
  assert.equal(found.os, "android");
  assert.equal(found.store, null);
});

test("unknown browsers get no guess and fall back to the supported list", () => {
  for (const nav of [{ userAgent: "" }, {}, null, { userAgent: `${WIN} Chrome/131.0.0.0 Safari/537.36 OPR/115.0.0.0` }]) {
    const found = detect(nav);
    assert.equal(found.id, "unknown");
    assert.equal(found.supported, false);
    assert.equal(found.url, null);
  }
});
