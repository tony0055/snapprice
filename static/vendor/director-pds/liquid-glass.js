/* 리퀴드 글래스 고름 표시 — 겉질감 glass일 때만 쓴다(definitions/tokens/skin.json glass.js, 정본 docs/guides/liquid-glass.md).
   - 대상: data-liquid를 단 .glass-bar(탭 막대) · .segmented. 칸은 .glass-bar__item · .segmented__item, 고름은 aria-selected ·
     aria-checked · aria-current · aria-pressed 가운데 칸이 이미 쓰는 것을 그대로 바꾼다.
   - 이 파일은 상태와 자리만 정한다: 렌즈 자리(--lens-x · --lens-y · --lens-w · --lens-h), 막대 높이 ÷ 칸 높이(--lens-bar-ratio),
     data-liquid-state(lift · drag), 렌즈 아래 칸 표시(data-liquid-under). 모양 · 곡선 · 길이 · 크기는 skin-glass.css와 모션 토큰이 정한다.
   - 자리는 크기 변화가 들어가지 않은 배치 좌표(offsetLeft · offsetTop · offsetWidth · offsetHeight)로 잰다. 누르는 동안 막대가
     --glass-bar-lift-scale만큼 커져 있어도 놓은 뒤 알약이 칸에 맞는다. 손가락 x만 화면 좌표에서 막대 안 배치 좌표로 되돌린다.
   - 마우스 · 터치 · 펜은 같은 흐름(누름 → 렌즈로 들림 → 끌면 따라옴 → 놓으면 가장 가까운 칸으로 내려앉음).
     키보드(화살표 · Home · End · Enter · Space)는 고름을 옮기되 움직이지 않고 바로 놓는다 — MO-03(자주 되풀이하는 조작에 모션을 더하지 않음),
     동작 줄이기와 같은 경로.
   - 고름이 바뀌면 묶음에서 liquid-change 사건이 올라간다(detail: { item, index }). 화면은 이 사건으로 내용을 바꾼다.
   - 프레임워크 없이 <script src="liquid-glass.js" defer>로 불러오면 문서의 [data-liquid]를 모두 잡는다. 나중에 더한 묶음은
     window.liquidGlass.init(묶음)으로 잡는다. */
(() => {
  const ITEM = ":scope > :is(.glass-bar__item, .segmented__item)";
  const ATTRS = ["aria-selected", "aria-checked", "aria-current", "aria-pressed"];
  const DRAG_START = 4; // 이만큼(CSS 픽셀) 움직이면 누름이 끌기가 된다

  function setup(group) {
    if (group.liquid) return group.liquid;
    const items = () => [...group.querySelectorAll(ITEM)].filter((i) => !i.disabled);
    const attrOf = () => ATTRS.find((a) => items().some((i) => i.hasAttribute(a))) || "aria-pressed";
    const isOn = (i) => { const v = i.getAttribute(attrOf()); return v !== null && v !== "false"; };
    const current = () => items().find(isOn) || null;
    const lens = document.createElement("span");
    lens.className = "liquid__lens";
    lens.setAttribute("aria-hidden", "true");
    group.prepend(lens);

    // 화면 x → 막대 안 배치 x(막대의 크기 변화와 테두리를 되돌린다). 렌즈의 left: 0은 막대 안쪽 여백 가장자리 = offsetLeft의 기준
    const localX = (clientX) => {
      const g = group.getBoundingClientRect();
      return ((clientX - g.left) * group.offsetWidth) / g.width - group.clientLeft;
    };
    // 렌즈를 칸(또는 손가락의 배치 x)에 둔다. 칸의 크기는 칸에서 읽는다(세그먼트 칸은 너비가 저마다 다르다)
    const place = (item, atX = null) => {
      if (!item) { lens.hidden = true; return; }
      lens.hidden = false;
      const list = items();
      const last = list[list.length - 1];
      const minX = list[0].offsetLeft;
      const maxX = last.offsetLeft + last.offsetWidth - item.offsetWidth;
      const x = atX === null ? item.offsetLeft : Math.min(maxX, Math.max(minX, atX - item.offsetWidth / 2));
      lens.style.setProperty("--lens-x", `${x}px`);
      lens.style.setProperty("--lens-y", `${item.offsetTop}px`);
      lens.style.setProperty("--lens-w", `${item.offsetWidth}px`);
      lens.style.setProperty("--lens-h", `${item.offsetHeight}px`);
      lens.style.setProperty("--lens-bar-ratio", String(group.offsetHeight / item.offsetHeight));
    };
    const instant = (fn) => {
      group.setAttribute("data-liquid-instant", "");
      fn();
      void lens.offsetWidth; // 바로 그린 다음 전환을 되살린다
      group.removeAttribute("data-liquid-instant");
    };
    const nearest = (x) => {
      let best = null, dist = Infinity;
      for (const i of items()) { const d = Math.abs(i.offsetLeft + i.offsetWidth / 2 - x); if (d < dist) { dist = d; best = i; } }
      return best;
    };
    const markUnder = (item) => { for (const i of items()) i.toggleAttribute("data-liquid-under", i === item); };
    const select = (item) => {
      if (!item) return;
      const a = attrOf();
      const was = current();
      for (const i of items()) i.setAttribute(a, i === item ? (a === "aria-current" ? "page" : "true") : "false");
      for (const i of items()) if (group.matches('[role="tablist"], [role="radiogroup"]')) i.tabIndex = i === item ? 0 : -1;
      if (was !== item) group.dispatchEvent(new CustomEvent("liquid-change", { bubbles: true, detail: { item, index: items().indexOf(item) } }));
    };
    const rest = () => { group.removeAttribute("data-liquid-state"); markUnder(null); place(current()); };

    // 포인터: 누르면 바로 들리고(피클 실측 — 닿고 약 170ms 안에 렌즈), 끌면 따라오고, 놓으면 가장 가까운 칸이 골라진다
    let press = null;
    group.addEventListener("pointerdown", (e) => {
      if (e.button !== 0 || !e.target.closest(ITEM.replace(":scope > ", ""))) return;
      const item = nearest(localX(e.clientX));
      press = { id: e.pointerId, x0: e.clientX, item, dragged: false };
      group.setPointerCapture(e.pointerId);
      group.setAttribute("data-liquid-state", "lift");
      markUnder(item);
      place(item);
    });
    group.addEventListener("pointermove", (e) => {
      if (!press || e.pointerId !== press.id) return;
      if (!press.dragged && Math.abs(e.clientX - press.x0) < DRAG_START) return;
      press.dragged = true;
      group.setAttribute("data-liquid-state", "drag");
      const x = localX(e.clientX);
      const under = nearest(x);
      markUnder(under);
      place(under, x);
    });
    const release = (e, commit) => {
      if (!press || e.pointerId !== press.id) return;
      const target = press.dragged ? nearest(localX(e.clientX)) : press.item;
      press = null;
      if (commit && target) { select(target); target.focus({ preventScroll: true, focusVisible: false }); }
      rest();
    };
    group.addEventListener("pointerup", (e) => release(e, true));
    group.addEventListener("pointercancel", (e) => release(e, false));
    group.addEventListener("lostpointercapture", (e) => release(e, false));

    // 키보드: Enter · Space는 칸의 click으로, 화살표 · Home · End는 고름을 옮긴다. 둘 다 움직이지 않고 바로 놓는다(MO-03)
    group.addEventListener("click", (e) => {
      const item = e.target.closest(ITEM.replace(":scope > ", ""));
      if (item && item.parentElement === group && e.detail === 0) { select(item); instant(() => place(item)); }
    });
    group.addEventListener("keydown", (e) => {
      const list = items();
      const at = list.indexOf(document.activeElement);
      if (at < 0) return;
      const rtl = getComputedStyle(group).direction === "rtl";
      const step = { ArrowRight: rtl ? -1 : 1, ArrowLeft: rtl ? 1 : -1, ArrowDown: 1, ArrowUp: -1 }[e.key];
      const to = e.key === "Home" ? 0 : e.key === "End" ? list.length - 1 : step === undefined ? null : (at + step + list.length) % list.length;
      if (to === null) return;
      e.preventDefault();
      list[to].focus();
      select(list[to]);
      instant(() => place(list[to]));
    });

    // 처음 자리와 크기가 바뀔 때: 움직이지 않고 바로
    instant(() => place(current()));
    new ResizeObserver(() => { if (!press) instant(() => place(current())); }).observe(group);
    // 화면이 고름 속성을 바꾸면(이 파일 밖) 알약을 그 칸으로 미끄러뜨린다
    new MutationObserver(() => { if (!press) place(current()); }).observe(group, { subtree: true, attributeFilter: ATTRS });
    group.liquid = { place, select, current };
    return group.liquid;
  }

  const init = (root = document) => (root.matches?.("[data-liquid]") ? [setup(root)] : [...root.querySelectorAll("[data-liquid]")].map(setup));
  window.liquidGlass = { init };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", () => init());
  else init();
})();
