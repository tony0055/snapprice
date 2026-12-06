"use strict";
/* Which Handlus install path fits the browser the visitor is using right now. Guidance only: the result never blocks
   anything, and an unknown browser gets the supported list. */
(() => {
  const STORES = Object.freeze({
    chrome: "https://chromewebstore.google.com/detail/handlus-mcp/meodneekanmoljoeepigfnldjdcpigal",
    firefox: "https://addons.mozilla.org/firefox/addon/handlus-mcp/",
    safari: "https://apps.apple.com/app/id6837567448",
  });
  const FIREFOX_MIN = 140;
  const BROWSERS = Object.freeze({
    chrome: { name: "크롬", store: "chrome" },
    edge: { name: "엣지", store: "chrome" },
    whale: { name: "웨일", store: "chrome" },
    brave: { name: "브레이브", store: "chrome" },
    firefox: { name: "파이어폭스", store: "firefox" },
    safari: { name: "사파리", store: "safari" },
  });

  function result(id, extra = {}) {
    const known = BROWSERS[id];
    return {
      id,
      name: known ? known.name : null,
      store: known ? known.store : null,
      url: known ? STORES[known.store] : null,
      supported: Boolean(known),
      mobile: false,
      update: false,
      ...extra,
    };
  }

  function brandsOf(navigatorLike) {
    const brands = navigatorLike?.userAgentData?.brands;
    return Array.isArray(brands) ? brands.map((b) => String(b?.brand || "")) : [];
  }

  function isMobile(navigatorLike, ua) {
    if (navigatorLike?.userAgentData?.mobile === true) return true;
    if (/Android|iPhone|iPad|iPod|Mobile/i.test(ua)) return true;
    // iPadOS reports a desktop Mac user agent but has touch points.
    return /Macintosh/.test(ua) && Number(navigatorLike?.maxTouchPoints) > 1;
  }

  function detect(navigatorLike) {
    const ua = String(navigatorLike?.userAgent || "");
    if (isMobile(navigatorLike, ua)) {
      const os = /iPhone|iPad|iPod|Macintosh/.test(ua) ? "ios" : /Android/.test(ua) ? "android" : "other";
      return { ...result("mobile"), mobile: true, os };
    }
    const brands = brandsOf(navigatorLike);
    if (navigatorLike?.brave || brands.some((b) => /Brave/i.test(b))) return result("brave");
    if (brands.some((b) => /Edge/i.test(b)) || /Edg\//.test(ua)) return result("edge");
    if (brands.some((b) => /Whale/i.test(b)) || /Whale\//.test(ua)) return result("whale");
    const firefox = ua.match(/Firefox\/(\d+)/);
    if (firefox) {
      const version = Number(firefox[1]);
      return version >= FIREFOX_MIN ? result("firefox", { version }) : { ...result("firefox", { version }), update: true };
    }
    if (/OPR\/|Opera|SamsungBrowser|YaBrowser|Vivaldi/.test(ua)) return result("unknown");
    if (brands.some((b) => /Google Chrome/i.test(b)) || /Chrome\/\d+/.test(ua)) return result("chrome");
    if (/Macintosh/.test(ua) && /Version\/\d+.*Safari\//.test(ua)) return result("safari");
    return result("unknown");
  }

  const api = { detect, STORES, BROWSERS, FIREFOX_MIN };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else globalThis.SnapPriceBrowser = api;
})();
