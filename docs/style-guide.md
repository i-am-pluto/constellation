# Constellation style guide

Quiet engineering tool. Light theme only, no web fonts, no network assets, no build step.
One stylesheet: `constellation/ui/web/static/css/app.css` (CSS variables). Page CSS only where a task owns such a file.
Tailwind utility classes are not used. Macros live in `constellation/ui/web/templates/_components.html`.

## Tokens
| Token | Value | Use |
|---|---|---|
| `--page` | `#fafafa` | page background |
| `--surface` | `#ffffff` | panels, cards, inputs |
| `--border` | `#e5e7eb` | borders |
| `--text` / `--muted` | `#111827` / `#6b7280` | text / secondary text |
| `--accent` | `#4f46e5` | links, primary button, focus ring |
| `--ok` | `#15803d` | success |
| `--warn` on `--warn-bg` | `#b45309` on `#fffbeb` | warning, low confidence |
| `--danger` | `#b91c1c` | errors, destructive |
| `--info` | `#1d4ed8` | information |

Text contrast is at least 4.5:1. Space is a 4 px grid: `--s1..--s8` = 4, 8, 12, 16, 24, 32, 48, 64.
Type: system UI stack, monospace (`.mono`) for ids; scale 12/13/14 (body)/16/20/24 px, line-height 1.4.
Density compact: table rows 32 px, controls 28 px, radius 6 px, one shadow, 2 px accent focus ring.
Layout: 48 px top nav, content max width 1200 px; workspace and graph pages are full width (`main.wide`).

## Components
- Badge: `<span class="badge">scanner</span>`
- Low confidence (below 0.7, same everywhere): `<span class="badge low">0.55 low</span>`, `<tr class="low">`, `<p class="low">Check this.</p>`
- Buttons: `<button class="btn">Cancel</button> <button class="btn btn-primary">Save</button> <button class="btn btn-danger btn-sm">Delete</button>`
- Field: `<label class="lbl">Name</label><input class="field">`
- Panel: `<section class="panel">...</section>`
- Card: `<div class="card">...</div>`
- Table: `<table class="tbl"><thead><tr><th>Name</th></tr></thead><tbody><tr><td>pay</td></tr></tbody></table>`
- Muted text: `<span class="muted">updated today</span>`
- Source chips (fixed colours): `<span class="chip-user">user</span> <span class="chip-scanner">scanner</span> <span class="chip-model">model</span>`
  or `{{ source_chip(node.source) }}`; confidence via `{{ conf_badge(node.confidence) }}`.

## Utilities
`.row` (flex row, centred), `.stack` (flex column), `.grow`, `.gap-1..4` (4/8/12/16 px), `.mono`, `.right`.
```html
<div class="row gap-3"><span class="grow">Title</span><button class="btn right">Go</button></div>
```

## Three states
Every page defines all three with the shared `.state` component.
```html
{% from "_components.html" import state_empty, state_loading, state_error %}
{{ state_empty("No applications onboarded", "Use Onboard to add one.") }}
{{ state_loading("Loading applications") }}
{{ state_error("Could not load applications", "Retry, or check the API is running.") }}
```
- Empty says what to do next. Loading says what is loading. Error says what failed and how to retry.

## Do
- Use tokens (`var(--s3)`, `var(--border)`), never raw hex or pixel values in templates.
- Show low confidence the same way everywhere (`low` class, amber).
- Keep semantic class names: `badge`, `badge low`, `low`, `btn`, `btn-primary`, `btn-danger`, `btn-sm`, `panel`, `tbl`, `card`, `muted`, `field`.

## Don't
- No Tailwind or other utility frameworks, no Node, no CSS build step.
- No web fonts, CDN assets, or inline `<style>` blocks for shared components.
- No new colours, shadows or radii; ask for a token instead.
- No dark theme.
