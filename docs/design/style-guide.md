# CyberArena style guide (revision 2)

This replaces the colour, type, shape and motion rules in the original mockups
(`CyberArena Redesign.pdf`). Keep the mockups' **layout and content**. Change the look to the
rules below. The goal is a formal, restrained, institutional look, like a university portal or
an exam board site. It must not look like a generic AI-generated dashboard.

## Brand assets (updated 23 December 2026)

- The VIT seal is downloaded once and stored at `frontend/public/vit-logo.webp`
  and `static/img/vit-logo.webp`. Rendering never fetches it from the VIT website.
- `frontend/src/components/BrandLogo.jsx` renders the full seal in a white chip,
  divider, Sora 300/700 cyberarena wordmark and JetBrains Mono 500 VIT CHENNAI tag.
  React Router owns its home link; Jinja uses `templates/partials/brand.html`.
- Styles are namespaced `ca-brand` in `frontend/src/styles/brand.css`, mirrored in
  `static/css/brand.css`. Dark mode uses the actual `data-mode="dark"` selector.
  The tagline/divider hide below 520px; the cursor stops for reduced motion.
- React's public asset URL uses `import.meta.env.BASE_URL` so deployed images load
  from `/arena-assets/`. Flask templates use their local `/static/img/` copy.
- `frontend/public/favicon.svg` and `static/images/brand/favicon.svg` crop the
  central VIT lettering and emblem using an SVG viewport. The original downloaded
  WEBP is embedded in each file; these icons require no remote resource. The mark
  SVG copies use this same artwork. `/favicon.ico` serves the local SVG as well.
- All active logo placements use this branding, including Landing, Login, Guide,
  the participant navigation, the admin header and the development UI kit. Saved
  operator event-logo uploads retain their existing behavior.
- `/vdp` uses the cyberarena wordmark without the VIT seal in both its header and
  page introduction. Its template sets `brand_show_mark = false`; other pages
  keep the full brand by default.
- Sora is added to the existing Google Fonts stylesheet in both HTML heads;
  existing Inter and JetBrains Mono weights remain available for application UI.

## Colour: three colours only
| Role | Light | Dark |
|---|---|---|
| **White** (surfaces) | `#FFFFFF`; page background `#F6F8FB` (the logo's off-white) | surfaces `#1A1F27`, page `#12161C` |
| **Blue** (brand, the only accent) | `#123A73`; hover `#0D2C58`; tint `#E9EEF6` | `#8FB0E6` for text/links/borders; fills `#123A73`; tint `#1C2A40` |
| **Slate** (text, borders, quiet UI) | ink `#1E2530`, muted `#56606E`, border `#CDD3DC`, faint `#E6E9EE` | ink `#E6EAF0`, muted `#A3ADBB`, border `#343C48`, faint `#262D37` |

- No green, red, amber, cyan, purple, or gold/silver/bronze anywhere in the UI. Tokens like
  `--ca-success`, `--ca-danger`, `--ca-warning`, `--ca-info`, `--ca-amber` stay defined as
  aliases so nothing breaks, but they point at blue or slate.
- State is shown with **words and icons**, not colour:
  - Solved: blue check icon + "Solved".
  - Running: blue filled square marker + "Running".
  - Error: slate icon + bold "Error:" prefix + a left rule in blue.
  - Locked: slate lock icon + "Locked".
- Contrast is WCAG AA: 4.5:1 for text, 3:1 for control borders.
- Event palettes (`data-theme`) no longer change colours. Ignore the attribute visually.

## Type: one family
- Everything uses one family, set once in `--ca-font` (`frontend/src/styles/tokens.css` and
  `static/css/cyberarena.css`): currently `"Inter"` (Google Fonts, weights 400/700, linked in
  `frontend/index.html` and `templates/base.html`) with a Times New Roman fallback. Headings, body,
  buttons, inputs, tables, nav all use it. Do not set `font-family` anywhere else.
- The single exception: flag inputs and connection strings use
  `ui-monospace, "Cascadia Mono", Consolas, monospace`, because characters like l/1 and O/0 must
  be distinguishable there. Nothing else is monospace.
- Scale: body 17px / line-height 1.55; small 14px; h1 34px; h2 22px; h3 18px. Weights 400 and
  700 only. Headings are ink colour, not blue.
- Eyebrows and table headers: 13px, uppercase, letter-spacing .08em, muted.
- Numbers in tables: `font-variant-numeric: tabular-nums lining-nums`.

## Shape
- `border-radius: 0` on everything: cards, buttons, inputs, chips/tags, avatars (square
  initials), popovers, dialogs, progress bars, badges. The only exception is a native radio
  input.
- No shadows. Separate things with 1px slate borders and whitespace.
- No gradients, glows, blurs, or decorative backgrounds.
- Card: white, 1px border, 24px padding. "Accent" cards get a 3px **blue top rule** (as in the
  mockups); no other decoration.

## Components
- **Header:** white bar with a 1px border below and a 3px blue rule on top. The wordmark sits on
  the left. Nav links are ink text; the active link is blue with a 2px blue underline. On the
  right: bell, points as plain text ("120 pts", muted; hidden for admins), and a user menu with
  a square avatar. No pills.
- **Buttons:** rectangular, 40px tall, 0 radius.
  - Primary: blue fill, white text.
  - Secondary: white with a 1px blue border and blue text.
  - Quiet: ink text with an underline on hover.
  - Destructive: secondary style, and the label says what happens ("Stop instance").
  - The old `amber`, `amber-soft` and `danger-outline` variants become primary/secondary aliases.
- **Tags (Chip):** rectangular, 1px border, 13px uppercase, slate text. A `primary` tone uses a
  blue border and blue text. Difficulty is a neutral tag ("EASY"). Points are plain text.
  Category tags have no icons.
- **Banners:** white/surface background, 1px border, 3px blue left rule, ink text, one small
  slate icon. Errors start with a bold "Error:".
- **Progress bar:** 4px, blue on faint slate, square ends.
- **Tables:** 1px row separators, uppercase muted headers, own row in blue tint. Rank #1–#3 are
  not coloured; #1 may be bold.
- **Status markers:** an 8px square (not a circle). Blue = active/solved; slate = idle/locked.
- **Avatars:** square, blue tint background, blue initials.
- **Icons (lucide):** functional only (search, bell, chevron, menu, copy, download,
  external-link, check, lock, alert, refresh, play, stop, sun/moon/monitor). Stroke width 1.5,
  16px, slate or currentColor. Remove decorative icons: category icons, star before points,
  book on the guide button, the clock in placeholder cards, and icons in headings.
- **No emoji** anywhere, including admin templates and server messages.

## Motion: smooth and minimal
- Interactive elements: `transition: background-color .15s ease, color .15s ease,
  border-color .15s ease`. Buttons get `transform: translateY(1px)` on `:active`.
- Route changes: the page content fades in (opacity 0→1, translateY 4px→0, 180ms ease-out),
  keyed on the route.
- Popovers, menus and dialogs: fade 120ms. Collapsibles: height or opacity 150ms.
- Nothing bounces, spins (except a loading spinner), pulses, or loops.
- `@media (prefers-reduced-motion: reduce)`: disable all of the above.

## Copy
Sentence case for UI copy, with plain, formal wording. No exclamation marks except in the
"First blood" note. No marketing filler.
