# LinkForge frontend: design directions

**Written for:** the owner and anyone extending the frontend.
**Skills used:** frontend-design for the directions and tokens, and dataviz for chart colours and marks. The chart colours were checked with the dataviz palette validator.
**Brief:** white, light blue, soft blue gradients, dark readable text. It must not look like a template.
**Users:** people who share links for work. Their two jobs are making a link quickly and seeing whether it gets clicked (spec §12.3).

## Three directions considered

### A. Clear Air (minimal premium SaaS)
- **Layout:** a top navigation bar, a centred 960 px column with generous white space, and pale blue accents.
- **Strengths:** calm and very readable.
- **Weakness:** this is the default look of almost every SaaS product. Dense data like link tables and analytics fits poorly into large padded cards. The result would look like the cards every SaaS template uses.

### B. Cyanotype Instrument (modern technical product)
- **Layout:**
  - A light blue left rail drawn on a faint blueprint grid. It is the only gradient in the product.
  - White work surfaces.
  - Tables first.
  - Numbers in tabular figures.
- **Typography:** the short link is set as a large monospace token, which is the thing users actually copy and share.
- **Name:** the colour comes from cyanotype, the blueprint printing process: deep blue ink on white.
- **Strengths:** dense but calm, clear hierarchy, and a distinctive navigation.
- **Risk:** it could feel cold. That is offset by warm copy and one clear accent.

### C. Editorial Ledger (contemporary dashboard)
- **Layout:**
  - Large display numbers and asymmetric two-column compositions.
  - A serif headline face.
  - Analytics shown like a magazine spread.
- **Strengths:** the most memorable on first view.
- **Weakness:** it is slow to scan for repeated daily work, like finding a link or copying it. Display type also competes with the real data. It reads best on the dashboard and worst on forms and tables.

## Comparison

| | A Clear Air | B Cyanotype Instrument | C Editorial Ledger |
|---|---|---|---|
| Visual uniqueness | low | high | high |
| Professional appearance | high | high | medium–high |
| Usability (daily, repeated) | medium | high | medium |
| Readability of dense data | medium | high | medium |
| Responsiveness | high | high (the rail becomes a top bar) | medium (asymmetry breaks on mobile) |
| Consistency across 7 pages | high | high | low (forms don't fit the editorial look) |

## Decision: B, Cyanotype Instrument

- **Why it wins:** B is the only direction that is both distinctive and good for repeated daily work.
- **What it keeps from the approved spec:** the "precise instrument" concept, Public Sans with JetBrains Mono, and tables first.
- **What changes:** the teal palette is replaced by the requested blues.
- **What it does not borrow:** nothing from A or C; we are not mixing directions.

### Tokens (`frontend/src/styles/tokens.css`)

| Token | Light | Dark | Use |
|---|---|---|---|
| Paper | `#F5F8FC` | `#0B121D` | page background |
| Surface | `#FFFFFF` | `#111A27` | work surfaces, tables |
| Ink | `#0F1B2D` | `#E6EDF7` | text |
| Slate | `#4E5D75` | `#9AA9BF` | secondary text |
| Rule | `#DCE4EF` | `#233047` | borders, table lines |
| Signal | `#1F5FCC` | `#7FAAF0` | primary actions, links, focus |
| Wash | `#E9F1FD` | `#16243A` | active navigation, selected states |
| Chart | `#2563C9` | `#5B8FE6` | the single chart hue (validator: PASS) |
| Halt | `#B42318` | `#F28B82` | destructive actions and errors only |
| Caution | `#8A5A00` | `#E3B45C` | "Deleted" and "Disabled" statuses |

### Type
- **Public Sans** is used for all interface text, with tabular figures in tables and metrics.
- **JetBrains Mono** is used only for short codes and URLs, because those are literal strings people type and compare.
- Both fonts are self-hosted through `@fontsource`. No Google Fonts requests are made, and the Nginx CSP (`default-src 'self'`) stays intact.
- The type scale is 12 / 14 / 16 / 20 / 28 / 40.

### Layout principles
- **The one memorable element** is the short link token: the host in slate, the code in Signal blue, set large, with a copy button. It appears after you create a link and in the link page header.
- **One gradient,** used only on the rail and the sign-in panel. Nothing else has a gradient.
- **Dashboard metrics sit in one divided strip,** not four separate cards. Tables have no rounded corners, and panels use one small radius.
- **Charts use one blue hue.** Bars have thin rounded data ends, the line chart is a 2 px area line, and both have hover tooltips. Every chart has a "Show as table" option.
- **The quality floor:**
  - WCAG AA contrast, visible focus rings, and reduced motion respected.
  - Works at 360 px width.
  - On mobile, tables become stacked rows.

## What the backend does not provide (shown honestly in the UI)

- **No account-wide daily click series.** The dashboard's activity chart adds up the per-link daily series of your five most-clicked links, and it is labelled that way.
- **No lifetime click totals.** Totals cover the last 30 days (`link-summaries`) or the selected range (`analytics`).
- **No count endpoint.** The dashboard counts links by paging through `GET /links` (100 per page).
- **Name and email can't be edited in v1** (spec §12.2). Settings shows them read-only.
