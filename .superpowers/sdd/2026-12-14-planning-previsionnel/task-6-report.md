# Task 6 Report — Calendrier semaine (planning)

## Status
DONE. Commit `43de49b831647ef161330fd84e9cfc517ca46465` — `feat: planning week calendar` (branch `feat/coros-planning`).

## What was implemented

### Tests (TDD)
- Added `test_index_exposes_week_navigation` to `tests/test_api.py` exactly as briefed (`data-week-offset="-1"`, `data-week-offset="1"`, `data-planning-view="week"`).
- RED confirmed first: `1 failed` — `assert 'data-week-offset="-1"' in html`.

### `strava_forme/static/index.html`
- Inside `#planning-week`: header `.planning-week-nav` with « ‹ » button (`data-week-offset="-1"`, aria-label « Semaine précédente »), `#planning-week-label` (`aria-live="polite"`, placeholder « Semaine en cours » — recomputed in JS), « › » button (`data-week-offset="1"`, aria-label « Semaine suivante »); below, `.planning-week-scroll > #planning-week-grid.planning-week-grid`.

### `strava_forme/static/app.js` (vanilla `var` style)
- Module-level `weekOffset` (0 = current week), reset to `0` in `fetchPlanning()` on a full reload (new payload) — navigation never goes through `fetchPlanning`/`renderPlanning`, so it cannot reset the offset.
- `weekStart(date, offset)` — accepts a `Date` or `YYYY-MM-DD` string (via new `planningDayDate` helper), returns local-midnight Monday of the week shifted by `offset * 7` days.
- `renderPlanningWeek(sessions)` — clears and rebuilds `#planning-week` on every call (replacing the Task 5 placeholder block in `renderPlanning`, which now passes the raw payload sessions):
  - today from `planningToday(currentPlanning)` (payload `today`, else `state.today`, else local date);
  - week label `#planning-week-label` = `WEEK_LABEL.format(start) + " – " + WEEK_LABEL.format(end)` (fr-FR day/month/year), nav buttons recreated with the same `data-week-offset` attributes in a `.planning-week-scroll` wrapper;
  - sessions filtered (`deleted` excluded), sorted by day/start_time/id, grouped by day; 7 cells Monday→Sunday with weekday+day-number heads; current day gets `.is-today` when `weekOffset === 0`;
  - each session = compact pill button (`data-planning-id`): `sport · durée · charge prévue` (sport label via `sportLabel`, `formatDuration`, `formatLoadValue(planned_load)`); sessions without `duration_s` show the sport alone; `title`/aria-label carry the session name.
- `onPlanningWeekClick` (delegated on `#planning-week`): nav buttons adjust `weekOffset` by ±1 and re-render from `currentPlanning.sessions` in memory — no network request; pill clicks look the session up by id in `currentPlanning.sessions` (`findPlanningSession`) and call `openPlanningDialog(session)`.
- `renderPlanning` otherwise unchanged (list still future-only); `setPlanningView(currentPlanningView)` still runs after week rendering, preserving the active tab. Tabs keep Task 5's `aria-pressed`/`is-active` behavior.

### `strava_forme/static/styles.css`
- `.planning-week-nav`/`.planning-week-btn` (34 px tall, min-width 40 px)/`.planning-week-label` (centered, tabular nums).
- `.planning-week-grid`: `grid-template-columns: repeat(7, minmax(0, 1fr))`, gap 8 px; `.planning-week-day`: `min-height: 120px`, border/radius, `.is-today` orange border + `#fff7ed` background + inset ring, today head in `--orange-dark`.
- `.planning-week-pill`: full-width compact button, `#ffedd5` background with `--ink` text (readable contrast), `#fdba74` border darkening on hover, focus-visible outline like other buttons.
- Responsive: under 720 px the grid gets `min-width: 640px` inside `.planning-week-scroll` (`overflow-x: auto`), so the week scrolls horizontally instead of crushing cells; nav stays outside the scroller.

## Verification (all run with `chflags -R nohidden .venv &&` prefix where Python)
- RED: `pytest tests/test_api.py::test_index_exposes_week_navigation -q` → 1 failed (before markup).
- Focused: `pytest tests/test_api.py -q` → **27 passed**.
- JS syntax: briefed `jsc -e "checkSyntax('strava_forme/static/app.js')"` exits 0 silently on this jsc build; wrapped with try/print it outputs `SYNTAX_OK` (same as Task 5 report).
- Full suite before commit: `pytest tests/ -q` → **138 passed** (baseline 137 + 1 new test).
- Commit contains only the four briefed files; this report is not part of the commit.

## Self-review notes / concerns
- No blocking concerns.
- `renderPlanning` passes raw sessions to `renderPlanningWeek` (which itself drops `deleted` ones), so Monday/Tuesday of the current week — already past — still show in the week grid even though the list hides past sessions; navigating to the previous week likewise shows that week's planned sessions. This matches "les 150 jours sont déjà chargés" / no-refetch navigation.
- `weekOffset` resets only in `fetchPlanning` (full reload after create/edit/delete/sync-driven reload via initial load), not in `renderPlanningWeek`, so ±1 navigation is stable until the next reload.
- Static nav markup in `#planning-week` is replaced on first render by the JS-rebuilt nav (identical attributes/classes/ids), so the markup test and the no-JS initial state both expose the navigation.
- Pill shows planned load only when a duration exists (per brief: no duration → sport alone); a session with duration but no `planned_load` shows `sport · durée`.
- `Math.trunc` is used for offset parsing (supported in all modern browsers/JSC).

## Review fix (post-review, follow-up commit)

Independent review found an Important display bug: `db.py:insert_planned_session` never sets `planned_load`, so it is NULL for every manual session. But `finiteNumber(null)` is `Number(null)` = `0` (finite, not null), so `formatLoadValue(null)` returned `"0"` and the `finiteNumber(session.planned_load) !== null` guards passed — every timed manual session showed a bogus planned load (`· 0` in week pills from Task 6, « Charge prévue : 0 » in list cards from Task 5).

Fix (JS only, commit `fix: hide planned load for sessions without a computed load`): added the same explicit null/undefined guard already used for `duration_s` in both places —

```js
var hasLoad =
  session.planned_load !== null &&
  session.planned_load !== undefined &&
  finiteNumber(session.planned_load) !== null;
```

— in `planningWeekPill()` (append `" · " + formatLoadValue(...)` only if `hasLoad`) and in `planningSessionCard()` (append the « Charge prévue … » detail only if `hasLoad`). A genuine stored `0` still displays (`0 !== null/undefined` and `finiteNumber(0) === 0`). `finiteNumber`/`formatLoadValue` were intentionally left unchanged globally, since other callers rely on their current behavior (e.g. summary stats). No new Python test: the bug is in client-side rendering of a JS-computed string, which the API/markup test suite cannot meaningfully exercise; verified by JS syntax check plus the full suite staying green.
