# SnapPrice design contract

Status: December 2026 redesign (package D). This file is the contract that the studio, report, example and docs pages build on. The build specification is `research/2026-12-redesign/plan.md` (sections 3-5, Lead amendment). Every colour, size and spacing value used in templates traces to a token below; templates never write raw hex, px or ms.

## 1. Sources and load order

The look comes from the AI-native Director System public site (floating glass pill navigation, centered editorial scale, warm paper ground, white working surfaces, docs reading rail). The frozen PDS `default` bundle (variant A, `context: auto`, `skin: glass`) is vendored in `static/vendor/director-pds/` exactly as the Director site ships it, with its licences; see that directory's `README.md` and "Design system departures" below.

`templates/base.html` loads, in this order:

1. `static/js/theme.js` (synchronous, external because the CSP forbids inline script): sets `html[data-theme]` from `localStorage "pf-theme"` (`light` | `dark`; absent = follow the system) before first paint.
2. `vendor/director-pds/tokens.css`, `layout.css`, `components.css`, `skin.css` (never `fonts.css`: its remote `@import` is not loaded).
3. `vendor/director-pds/theme-context.css`: the bundle's own light and dark semantic token blocks re-keyed to `html[data-theme]`, so the stored choice wins over the system setting. Derived mechanically, see the vendor README.
4. `static/css/site.css`: local `@font-face` (Pretendard, Wanted Sans Bold), SnapPrice roles, shell, docs frame and reusable section classes.
5. `{% block styles %}`: page CSS (`studio.css`, `docs.css`, ...).
6. Scripts, deferred: `vendor/director-pds/liquid-glass.js`, `static/js/shell.js`, then `{% block scripts %}`.

No page loads the November `preset.css` + `app.css` stack: `base.html` has no legacy block, so a new template cannot pull it in by default.

## 2. Colour roles

One accent hue, iris violet, for every primary action. Selection, focus and links reuse it; statuses use semantic text plus an icon, never a second CTA colour.

| Role | Token | Light | Dark |
| --- | --- | --- | --- |
| Page ground | `--sp-ground` | `#F7F6F4` | `#131619` |
| Wide panel, docs article, working surface | `--sp-surface` | `#FFFFFF` | `#1C2023` |
| Small inner well only | `--sp-well` | `#F0EEEA` | `#292D31` |
| Primary ink | `--sp-ink-1` | `#131619` | `#F5F6F7` |
| Secondary ink | `--sp-ink-2` | `#56534C` | `#C9CCD1` |
| Tertiary ink | `--sp-ink-3` | `#66635C` | `#ADB1B8` |
| Essential control boundary | `--sp-boundary` | `#68665E` | `#ADB1B8` |
| Decorative rule | `--sp-rule` | `rgb(19 22 25 / .12)` | `rgb(255 255 255 / .18)` |
| Action fill / hover / press | `--sp-action`, `--sp-action-hover`, `--sp-action-press` | `#6536D6` / `#6032C5` / `#542AAC` | `#B49AFF` / `#A98CEF` / `#9D7FE4` |
| Ink on action | `--sp-action-ink` | `#FFFFFF` | `#19132A` |
| Accent text (links, current step marker) | `--sp-accent-text` | `#6536D6` | `#B49AFF` |
| Immersive band | `--sp-band` | `#131619` | `#0E1012` |
| Ink on band | `--sp-band-ink-1`, `--sp-band-ink-2` | `#F5F6F7`, `#C9CCD1` | same |

Contrast of the action pair against its ink (computed): light 6.88 / 7.61 / 9.12 : 1, dark 7.71 / 6.58 / 5.64 : 1. The PDS semantic tokens follow these roles: `--color-accent`, `--color-link`, `--color-focus-ring`, `--color-selection-*`, `--color-surface-page` and `--color-surface` are mapped onto the SnapPrice tokens in `site.css`.

Field errors (an invalid input's border and the dot before its message) use the bundle's semantic `--color-status-error`, never a hard-coded red.

Focus: a 2 px violet outline with a 2 px gap in the opposing surface colour (`outline: 2px solid var(--sp-action); outline-offset: 2px`).

## 3. Type

Body: `-apple-system, BlinkMacSystemFont, "SF Pro Text", "SF Pro", "Apple SD Gothic Neo", "Pretendard Variable", "Malgun Gothic", sans-serif`, 16 px / 1.65, measure 45 rem (65-75 characters). Display roles use local Wanted Sans Bold first, then the body stack. Prices use tabular numerals (`.sp-num`). Monospace only in code.

| Role | Class | Size (max / min) | Line height | Tracking |
| --- | --- | --- | --- | --- |
| Hero display | `.sp-display` | 80 / 49 px | 1.15 | -0.03em |
| Section display | `.sp-title` | 60 / 41 px | 1.18 | -0.03em |
| Heading | `.sp-heading` | 32 / 26 px | 1.25 | -0.02em |
| Item heading | `.sp-subhead` | 24 / 20 px | 1.3 | -0.02em |
| Lead | `.sp-lead` | 20 / 18 px | 1.6 | 0 |
| Step label | `.sp-eyebrow` | 14 px, 600 | 1.5 | 0.02em |
| Body | (default) | 16 px | 1.65 | 0 |
| Small | `.sp-small` | 14 px | 1.6 | 0 |
| Docs H1 / H2 / H3 / lead | `.sp-docs__article h1/h2/h3`, `.sp-docs__lead` | 40 (33 narrow) / 26 / 20 / 18 px | 1.15 / 1.3 / 1.4 / 1.6 | -0.022em |

`.sp-eyebrow` labels a step number or a figure caption; it never sits as a kicker above a heading.

## 4. Space, layout and material

Two tiers. Inside a section: `--sp-gap-tight` 8, `--sp-gap-item` 16-24, `--sp-gap-lead` 24-32, `--sp-gap-content` 40-48 px. Between editorial sections: `--sp-gap-section` 96-160 px (about three times the largest inside gap). Reports and docs use only the inside tier between blocks so evidence stays attached to its claim.

Measures: `--sp-measure` 45 rem (prose), `--sp-form` 44 rem (studio composer), `--sp-wide` 72 rem (answer area), `--sp-max` 90 rem (frame). Inline padding `--sp-pad-inline` 16-48 px.

Material: stage corners `--sp-radius-stage` 28 px, panel corners `--sp-radius-panel` 20 px, pills 9999 px with equal 20 px inline padding. Glass only on floating controls (pill nav, segmented selection); it falls back to an opaque surface under increased contrast, reduced transparency or without `backdrop-filter`. Shadow: `--sp-shadow` `0 1px 2px rgb(19 22 25 / .04)` only. Matte grain: a monochrome generated noise at 2 % opacity on the page ground, never over text surfaces.

Motion: hover 140 ms, press 100 ms (at most 1 px), selection or opacity swap 220 ms; keyboard and `prefers-reduced-motion` swap immediately. No perpetual animation, tilt, auto carousel or scroll lock.

Layouts (PDS affordance IDs, set as `data-layout` on each top-level section): studio opening = split hero (title left, composer right from 1024 px, stacked below; fills the first view under the nav with the content on its vertical center); example opening = center; report = stack; history = left drawer, not a page section; docs = sidebar frame (`layout.front-page-with-research-rail`) whose article sections carry their own IDs from plan section 4.

## 5. Components and section briefs

Every component starts from the PDS bundle anatomy (`.button`, `.field`, `.segmented`, `.glass-bar`, `.groupbox`, table) restyled with the tokens above.

| Component | Classes | Source and anatomy |
| --- | --- | --- |
| Page frame | `body.sp-site`, `main#main.sp-main` | Paper ground, matte grain, skip link `.sp-skip` |
| Floating pill nav | `header.sp-top > nav.sp-bar.glass-bar` with `.sp-bar__start` (`.sp-hist-button` + `.sp-brand`), `.sp-nav__list` (two items: 조사, 사용 안내), `.sp-nav__link.glass-bar__item` (`aria-current="page"`), `.sp-theme`, `.sp-menu-button`, `#sp-menu.sp-menu` | PDS glass bar. Top and side breathing room; active item is the neutral ink pill from the bundle, never a coloured edge. `.sp-hist-button` (block `history_toggle`) is the history hamburger: a `button#history-toggle` on the studio, a link to `/?history=open` elsewhere |
| History drawer (studio) | `dialog#history.st-drawer` > `.st-drawer__sheet` (head with `#history-close`, `#history-new` 새 질문, `#history-body` with `ol#history-list.st-rail`, undo `#toast`) | Modal left sheet (24 rem, full width under 600 px). Each run is a `.st-row` step: `.st-row__dot` (`data-status` active / done / failed = 진행 중 / 완료 / 실패), question, time; follow-ups indented by `data-depth`; one neutral hairline trunk; the open run is marked by a tonal wash and full ink |
| Theme control | `.sp-theme.segmented[data-liquid][role=radiogroup]` with `.segmented__item[role=radio]` 자동 / 밝게 / 어둡게 | PDS segmented + `liquid-glass.js` |
| Primary action | `.button.button--primary` (violet via site.css), `.sp-cta` for large | PDS button, fixed box in every state |
| Quiet action | `.button.button--secondary`, `.sp-link` | PDS button / text link |
| Section | `section.sp-section` + `data-ground="paper\|surface\|band"`; head `.sp-section__head` (centered); body `.sp-axis` (centered measure) or `.sp-axis--wide` | Director section rhythm |
| White wide panel | `.sp-panel` (on paper ground only) | Opaque surface, panel radius, no nested coloured box |
| Small well | `.sp-well` | Gray inner well inside a panel |
| Media band | `.sp-media` (`> img`), `.sp-media--portrait` | Opaque frame, image carries meaning, text never sits on a shadow blob |
| Stepped story (home H4) | `.sp-story[data-sp-story]` > `.sp-story__steps` (`button.sp-story__step[aria-controls][aria-current]` with `.sp-eyebrow` + `.sp-story__name` + `.sp-story__text`) and `.sp-story__frame` (`figure.sp-story__plate[data-step]` images) | Director work panel: one still per step, pinned on the viewport's vertical center (never under the nav), active step full ink with a violet marker, others at 62 % ink (readable), click and arrow keys select, scrolling past a step selects it without locking scroll, reduced motion = instant swap (behaviour in `shell.js`) |
| Closing band | `.sp-close` > `.sp-close__media` + `.sp-close__body` (centered statement + one `.button--primary`) | Bright full-bleed still, dark ink at the vertical center, flows into the footer |
| Product shot | `figure.st-why__product > img` | The candidate's own photo on `--sp-product-ground` (white in both themes), `object-fit: contain`, at most 300 px for a 600 px source |
| Footer | `footer.sp-foot` | Three links: 조사 / 사용 안내 / 비서 연결 |
| Docs frame | `.sp-docs` > `nav.sp-docs__nav` + `.sp-docs__main` (`article.sp-docs__article`) + `aside.sp-docs__toc`; inline `details.sp-docs__toc-fold`; drawer button `.sp-docs__drawer-button` | Director docs anatomy (`docs-site.css`): 17.5 rem nav, 45 rem article, 15 rem TOC, 90 rem max |

Section briefs (primary action and priorities) for each route live in plan section 4 and are restated where each page is built. Shell-level brief:

- Primary action on every page is the page's own action (`조사하기`, `질문 쓰기`, `계산하기`, ...). The nav carries no competing CTA.
- Information priorities: 1 the page title, 2 the page's working content, 3 navigation back to research.
- Left out on purpose: sitewide promotional footer copy, provider badges in the nav, "counted on" or provenance lines, testimonials, stat tiles, kicker labels above headings, coloured edge stripes.
- Layout: page = center axis inside `.sp-main` (scroll owner `html`); docs = sidebar frame with sticky rails that scroll only inside their own height, article scrolls with `html`.

## 6. States the shell owns

| State | Deciding fact | What the user sees | Next action | Must not show |
| --- | --- | --- | --- | --- |
| Theme unknown at first paint | No stored `pf-theme` | System theme, `자동` selected | Pick 밝게 or 어둡게 | A flash of the other theme (theme.js runs before CSS) |
| Storage denied | `localStorage` throws | Choice applies to this page only | None | An error message |
| Nav at < 760 px | Viewport width | Wordmark, current page name, `메뉴` button | Open menu (Escape or outside click closes, focus returns) | Links hidden from keyboard order when open |
| No JavaScript | `html` lacks `data-js` | All nav links inline, theme follows system, docs TOC as normal links | Use links | A permanent overlay or dead buttons |
| History drawer | Hamburger, `/?history=open`, or 내 기록 확인 | Left modal sheet with the run rail; page behind is inert | Open a run, 새 질문, delete with 6 s undo; Escape, close or backdrop returns focus to the hamburger | A history section in the home body |
| Docs drawer at < 900 px | Viewport width | `차례` button opens the left nav as a modal drawer | Escape or close restores focus | A body that scrolls behind an open drawer |
| Stepped story, reduced motion | `prefers-reduced-motion` | Immediate still swap | Select another step | Cross-fades or scroll-tied motion |

## 7. Rejected treatments

Coloured stripe on any card edge, accent outline on rounded cards, accent underline under headings or tabs, glass or blur on content panels, gray fills on wide panels, a coloured box holding white cards, mesh gradients, heavy or dark drop shadows behind text, kicker labels above headings, subtitles under every heading, decorative badges, invented proof, emoji icons, provenance or "counted on" lines on public pages, "~ 분량의" qualifiers, wording that implies an exhaustive list, Director cyan, a second CTA hue, monospace as costume, scroll-locked or pinned stories, auto-playing loops that gate input.

## Design system departures

`./pds doctor` reports these on purpose; they are decisions, not debt.

| Departure | Doctor finding | Reason |
| --- | --- | --- |
| `static/vendor/director-pds/` is frozen and differs from the canonical `default` build | `pds/bundle-sync` (10 files) | It is the copy the Director site serves, so SnapPrice matches that site. Its body stack puts the Apple system fonts before Pretendard, per the user's rule; the canonical build puts Pretendard first. Do not resync it. |
| Wanted Sans Bold for display roles | `pds/font-family` (`site.css` `@font-face`, `fonts/wanted/WantedSans-Bold.woff2`) | The Director display face. Body text stays on the system stack with Pretendard. |
| SnapPrice palette as raw values | `pds/color-literals` (the token block at the top of `site.css`) | The palette is the source of the `--sp-*` roles in section 2; every rule below that block reads a token. |
| 1 px hairline values | `pds/spacing-scale` (`.sr-only` margin -1px, `code` padding 1px in `site.css`) | Standard screen-reader-only clip and a hairline inset for inline code; not layout spacing. |

## 8. Accepted debt

None recorded yet. A WCAG 2.2 AA result table for each delivered surface lives in its package report under `.omo/evidence/snapprice-redesign-20261205/phase2/`.

## History

The October citrus/SUIT design (`design/system.md`, `design-standard/`, `static/design-standard.html`, `.impeccable/design.json`) and the November `preset.css` approximation are superseded by this contract. Every page has moved; `preset.css` and `app.css` stay on disk unreferenced.
