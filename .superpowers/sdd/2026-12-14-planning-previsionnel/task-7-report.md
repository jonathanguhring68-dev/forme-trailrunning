# Task 7 Report — Graphique « prévu » et carte de synthèse

## Status
DONE. Commit `feat: planned load forecast on the load chart` (branch `feat/coros-planning`, on top of `f5561fa`).

## What was implemented

### Tests (TDD)
- Added `test_index_exposes_planning_summary_card` to `tests/test_api.py` exactly as briefed (`id="planning-summary"` and `TSB à J+7` in the served index HTML).
- RED confirmed first: `1 failed` — `assert 'TSB à J+7' in html`.

### `strava_forme/static/app.js` (vanilla `var` style)
- New `buildForecastSeries(daily, forecast)` helper next to `buildLoadSeries`:
  - returns `null` when `forecast` is not a non-empty array, when there is no historical CTL point, or when no forecast point has a finite CTL;
  - finds the last historical CTL point (explicit `null`/`undefined`/`""` guard before `finiteNumber`, since `finiteNumber(null) === 0`) and reuses its `{x, y}` as the first point for continuity;
  - appends one point per forecast entry with a finite `ctl` (null/invalid/dayless entries skipped);
  - series: `{name: "CTL prévu (planning)", color: "#f59e0b", dashed: true, width: 2, showInLegend: true, points}`.
- `renderLoadChart`: after `buildLoadSeries` (and its empty check), pushes `buildForecastSeries(daily, state.forecast)` when non-null. Existing scenario/projection series untouched.
- Tooltip `orderedNames` gains `"CTL prévu (planning)"` after `"TSB (fraîcheur)"`, so the planned series shows in tooltips.
- Summary card empty state: new `hasFuturePlanningSessions(payload)` (payload, else `currentPlanning`) returns `null` when no sessions array is known, otherwise whether any non-deleted session has `day >= planningToday(source)` (local-date fallback). `renderPlanningSummary(summary, payload)` — called from `renderPlanning` with the full payload — when that is positively `false`, renders « Aucune séance planifiée » (`.planning-empty`) plus the four stats at zero (`formatLoadValue(0)` / `formatDeltaPct(0)`). When sessions are unknown (`null`), summary values render as before; a missing summary still shows « Résumé du planning indisponible. ».
- Label aligned with the brief/test: `TSB J+7` → `TSB à J+7` in both empty and normal branches. Other labels unchanged (`Charge prévue (semaine)`, `Charge réalisée (semaine)`, `Écart`).

### `strava_forme/static/index.html`
- `#planning-summary` now carries a static pre-JS placeholder identical to the JS empty state: « Aucune séance planifiée » plus four `.planning-stat` blocks (charge prévue/réalisée 0, écart `0 %`, `TSB à J+7` 0). JS replaces it on fetch; the markup test checks the served HTML, which contains no JS-rendered text.

### `strava_forme/static/styles.css`
- `.planning-summary .planning-empty { grid-column: 1 / -1; }` so the empty message spans the 4-column summary grid instead of occupying one stat cell. No other CSS needed; existing `.planning-empty`/`.planning-stat` reused.

## Verification (all Python commands with `chflags -R nohidden .venv &&` prefix)
- RED: `pytest tests/test_api.py::test_index_exposes_planning_summary_card -q` → 1 failed (before markup).
- Focused: `pytest tests/test_api.py -q` → **28 passed**.
- JS syntax: briefed `jsc -e "checkSyntax('strava_forme/static/app.js')"` exits 0 silently on this jsc build; wrapped with try/print it outputs `SYNTAX_OK` (same as Tasks 5/6).
- Forecast logic spot-check: extracted the real `finiteNumber` + `buildForecastSeries` into a temp script run under `jsc` — daily ending `2026-12-12 ctl=44`, forecast `[45, null, "x", 46]` → points `[{12-12,44},{12-13,45},{12-16,46}]` (continuity reused, null/invalid skipped); empty forecast and no-historical-CTL both → `null`.
- Full suite before commit: `pytest -q` → **139 passed** (baseline 138 + 1 new test).

## Self-review notes / concerns
- No blocking concerns.
- The empty state deliberately zeroes all four stats per the brief (« Aucune séance planifiée » et des zéros), even though `summary.week_actual_load`/`tsb_j7` could carry real values (e.g. a planned session earlier this week but none from today on). The four labels and `id="planning-summary"` are unchanged apart from the briefed `TSB à J+7` wording.
- If the planning payload has no `sessions` array at all, `hasFuturePlanningSessions` returns `null` and the summary values are shown rather than forcing the empty state — the normal `GET /api/planning` flow always sends `sessions`, so this only affects hypothetical partial payloads.
- The static placeholder in `index.html` duplicates the JS empty-state copy; `renderPlanningSummary`/the `fetchPlanning` error path always clears and replaces it, so the two cannot drift visibly once JS runs (they would only diverge in markup, not behavior).
- Forecast series is appended after the scenario projections, so legend order is CTL/ATL/TSB (solid), scenario projections (hidden from legend), then « CTL prévu (planning) »; both dashed series may overlap on the chart, which matches the brief (scenarios unchanged).
