# Vendored Director PDS bundle

Source: `~/Documents/Projects/AI-native Director System/.agents/skills/director-view/preset/pds/` (frozen `./pds build default` output, generated 2026-11-25: variant A, accent blue, context auto, skin glass; see `preset.json`).

Byte-identical copies (SHA-256 checked against the source when copied, 2026-12-06):

| File | Loaded by | Licence |
| --- | --- | --- |
| `tokens.css` | `templates/base.html` | Product design system (user's own) |
| `layout.css` | `templates/base.html` | same |
| `components.css` | `templates/base.html` | same |
| `skin.css` | `templates/base.html` | same |
| `liquid-glass.js` | `templates/base.html` (deferred) | same |
| `icons.svg` | external `<use href>` sprite | Lucide, ISC: `icons-LICENSE.txt` |
| `preset.json` | not loaded; records the bundle axes | same |

Not copied: `fonts.css` (its only rule is a remote `@import` from a CDN, which the CSP `font-src 'self'` forbids; Pretendard is served from `static/fonts/` and declared in `static/css/site.css`) and the bundle's `DESIGN.md` (reference only).

## Derived file

`theme-context.css` is the only file here that is not a copy. The bundle switches light and dark only through `prefers-color-scheme`. SnapPrice keeps a stored choice (`html[data-theme]`, `localStorage "pf-theme"`), so this file repeats the bundle's own declarations under `html[data-theme]`:

1. `:root[data-theme="light"]`: the light value of every property the dark block overrides.
2. `:root[data-theme="dark"]`: the `@media (prefers-color-scheme: dark)` block.
3. The `prefers-contrast: more`, dark-plus-contrast and `prefers-reduced-transparency` blocks, re-keyed the same way.

Regenerate after any bundle update by parsing the top-level blocks of `tokens.css` (blocks 1-2 light `:root`, 4 dark, 5 contrast, 6 dark contrast, 7 reduced transparency) and writing them under the selectors above. Never edit values by hand.
