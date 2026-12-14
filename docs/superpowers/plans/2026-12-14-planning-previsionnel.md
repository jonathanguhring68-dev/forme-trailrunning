# Planning prévisionnel Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ajouter des séances planifiées éditables, une projection de charge qui les applique, et deux vues liste/calendrier semaine.

**Architecture:** Une table `planned_sessions` (prête pour l'import COROS du plan B), un module pur `planning.py` pour la charge prévue, une fonction `load.project_with_plan`, des routes CRUD FastAPI, et une section front-end en JS vanilla. La projection réutilise le moteur CTL/ATL/TSB existant et n'écrase jamais la charge réalisée.

**Tech Stack:** Python 3.14, FastAPI, SQLite, Pydantic, HTML/JS vanilla, pytest.

**Spec:** `docs/superpowers/specs/2026-12-14-coros-planning-design.md`

## Global Constraints

- Python 3.14, venv du projet. Toute commande Python est précédée de `chflags -R nohidden .venv` (le dossier est marqué hidden après git).
- Suite complète : `chflags -R nohidden .venv && .venv/bin/python -m pytest -q`.
- Aucun CDN, aucune étape de build, aucun framework front-end. JS ES5-compatible dans le style de `app.js`.
- Interface et messages en français. Dates stockées en ISO `YYYY-MM-DD`, jours locaux (`state.today`), jamais UTC pour un jour.
- RPE entier de 0 à 10 ; 0 est une valeur valide, distincte de « non noté ».
- Branche de travail : `feat/coros-planning`, créée depuis `feat/strava-forme`.
- Commits fréquents, style `feat: …` / `fix: …`, un commit par tâche.
- Le service launchd tourne sur `127.0.0.1:8765` ; ne pas modifier ses fichiers pendant un test de la base live.

## File Structure

- `strava_forme/db.py` — schéma `planned_sessions` + CRUD (une responsabilité : persistance).
- `strava_forme/planning.py` — charge prévue et résumé hebdomadaire (pur, sans I/O).
- `strava_forme/load.py` — ajout de `project_with_plan` (moteur existant).
- `strava_forme/state.py` — expose `planning` (résumé) et `forecast` (projection).
- `strava_forme/alerts.py` — règle « semaine prévue trop chargée ».
- `strava_forme/app.py` — routes `/api/planning`.
- `strava_forme/static/index.html` — section Planning + dialogue de séance.
- `strava_forme/static/app.js` — rendu liste/semaine, formulaire, fetch.
- `strava_forme/static/styles.css` — styles planning et calendrier.
- `tests/test_db.py`, `tests/test_planning.py`, `tests/test_state.py`, `tests/test_api.py` — preuves.

## Review Focus

- Une séance sans durée (seulement une distance) : charge 0, aucun crash, formulaire qui accepte la séance.
- Planning vide : résumé à zéro, aucune ligne « prévu » sur le graphique, aucune alerte.
- Jour local : une séance planifiée « aujourd'hui » apparaît dans la semaine courante même si l'UTC est déjà demain.
- Plusieurs séances le même jour : charges additionnées, une seule barre/entrée par jour.
- Suppression puis nouvel affichage : la séance ne revient pas, pas d'erreur 500 sur un id inconnu.

---

### Task 1: Table `planned_sessions` et CRUD

**Files:**
- Modify: `strava_forme/db.py`
- Test: `tests/test_db.py`

**Interfaces:**
- Consumes: `db.connect`, `db.init_db`.
- Produces:
  - `get_planned_sessions(conn, since_day: str, until_day: str) -> list[sqlite3.Row]` (lignes non supprimées, tri `day, start_time, id`).
  - `get_planned_session(conn, session_id: int) -> sqlite3.Row | None` (inclut les supprimées).
  - `insert_planned_session(conn, values: dict, now: str) -> int` (force `source='manual'`, retourne l'id).
  - `update_planned_session(conn, session_id: int, values: dict, now: str) -> bool` (False si absente).
  - `delete_planned_session(conn, session_id: int) -> bool` (False si absente ; suppression physique pour `manual`, `deleted=1` pour `coros`).
  - `values` accepte les clés `day, start_time, sport, name, duration_s, distance_m, elevation_m, target_rpe, note`.

- [ ] **Step 1: Write the failing tests**

Dans `tests/test_db.py`, ajouter :

```python
def test_planned_session_crud_roundtrip(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    db.init_db(conn)
    now = "2026-12-14T10:00:00+00:00"
    session_id = db.insert_planned_session(
        conn,
        {
            "day": "2026-12-15",
            "start_time": "08:30",
            "sport": "Run",
            "name": "Footing",
            "duration_s": 3000,
            "distance_m": 8000.0,
            "elevation_m": 120.0,
            "target_rpe": 4,
            "note": "facile",
        },
        now,
    )

    row = db.get_planned_session(conn, session_id)
    assert row["source"] == "manual"
    assert row["target_rpe"] == 4
    assert row["edited"] == 0 and row["deleted"] == 0

    updated = db.update_planned_session(
        conn, session_id, {"day": "2026-12-16", "target_rpe": 6}, now
    )
    assert updated is True
    assert db.get_planned_session(conn, session_id)["day"] == "2026-12-16"
    assert db.get_planned_session(conn, session_id)["target_rpe"] == 6

    rows = db.get_planned_sessions(conn, "2026-12-14", "2026-12-20")
    assert [row["id"] for row in rows] == [session_id]

    assert db.delete_planned_session(conn, session_id) is True
    assert db.get_planned_session(conn, session_id) is None
    assert db.delete_planned_session(conn, session_id) is False
    conn.close()


def test_delete_coros_session_is_logical_and_hidden(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    db.init_db(conn)
    now = "2026-12-14T10:00:00+00:00"
    conn.execute(
        "INSERT INTO planned_sessions "
        "(source, external_id, day, sport, name, created_at, updated_at) "
        "VALUES ('coros', 'c-1', '2026-12-15', 'Run', 'Séance COROS', ?, ?)",
        (now, now),
    )
    conn.commit()
    row = conn.execute("SELECT id FROM planned_sessions").fetchone()

    assert db.delete_planned_session(conn, row["id"]) is True

    stored = db.get_planned_session(conn, row["id"])
    assert stored["deleted"] == 1
    assert db.get_planned_sessions(conn, "2026-12-14", "2026-12-20") == []
    conn.close()


def test_update_missing_planned_session_returns_false(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    db.init_db(conn)
    assert db.update_planned_session(conn, 999, {"day": "2026-12-15"}, "now") is False
    conn.close()
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `chflags -R nohidden .venv && .venv/bin/python -m pytest tests/test_db.py -q`
Expected: FAIL (`AttributeError` / table absente).

- [ ] **Step 3: Add the schema**

Dans `SCHEMA`, après `wellness_day`, ajouter exactement :

```sql
CREATE TABLE IF NOT EXISTS planned_sessions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  source TEXT NOT NULL,
  external_id TEXT,
  day TEXT NOT NULL,
  start_time TEXT,
  sport TEXT NOT NULL,
  name TEXT,
  duration_s INTEGER,
  distance_m REAL,
  elevation_m REAL,
  target_rpe INTEGER,
  planned_load REAL,
  note TEXT,
  raw_json TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  edited INTEGER NOT NULL DEFAULT 0,
  deleted INTEGER NOT NULL DEFAULT 0,
  UNIQUE(source, external_id)
);
CREATE INDEX IF NOT EXISTS idx_planned_day ON planned_sessions(day);
```

- [ ] **Step 4: Implement the five functions**

Règles exactes :
- `insert_planned_session` insère `source='manual'`, `external_id=NULL`, `edited=0`, `deleted=0`, et les valeurs fournies (clé absente ⇒ `None`).
- `update_planned_session` met à jour uniquement les clés présentes dans `values`, pose `updated_at=now`, et passe `edited=1` si `source='coros'`.
- `delete_planned_session` supprime physiquement `manual`, sinon met `deleted=1, updated_at=now`. Retourne `False` si aucune ligne.
- `get_planned_sessions` filtre `deleted = 0` et `day BETWEEN ? AND ?`.
- Toutes les fonctions terminent par `conn.commit()`.

- [ ] **Step 5: Run tests to verify they pass**

Run: `chflags -R nohidden .venv && .venv/bin/python -m pytest tests/test_db.py -q`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add strava_forme/db.py tests/test_db.py
git commit -m "feat: store planned sessions with manual and COROS sources"
```

---

### Task 2: Charge prévue et projection avec plan

**Files:**
- Create: `strava_forme/planning.py`
- Modify: `strava_forme/load.py`
- Test: `tests/test_planning.py`

**Interfaces:**
- Consumes: `load.roll`, `load.LoadPoint`, `load.LoadPoint` shape `{day, load, ctl, atl, tsb}` via `_point_dict` (déjà dans `state.py`, non déplacé).
- Produces:
  - `planning.session_load(session: Mapping[str, Any]) -> float`
  - `planning.load_by_day(sessions: Iterable[Mapping[str, Any]]) -> dict[str, float]`
  - `planning.horizon_days(planned_by_day: Mapping[str, float], today: date, minimum: int = 28, maximum: int = 90) -> int`
  - `planning.summarize(actual_by_day, planned_by_day, today: date) -> dict` avec les clés `week_start, week_end, week_planned_load, week_actual_load, delta_pct, tsb_j7, horizon_days`.
  - `load.project_with_plan(by_day, planned_by_day, days, today) -> list[LoadPoint]`

- [ ] **Step 1: Write the failing tests**

```python
import math
from datetime import date

from strava_forme import load, planning


def test_session_load_prefers_stored_load_then_rpe_then_default():
    assert planning.session_load({"planned_load": 90, "target_rpe": 5, "duration_s": 3600}) == 90
    assert planning.session_load({"target_rpe": 6, "duration_s": 3600}) == 360
    assert planning.session_load({"sport": "Swim", "duration_s": 1800}) == 180
    assert planning.session_load({"sport": "Inconnu", "duration_s": 600}) == 40
    assert planning.session_load({"distance_m": 8000}) == 0


def test_load_by_day_sums_sessions_and_uses_local_day():
    sessions = [
        {"day": "2026-12-15", "target_rpe": 5, "duration_s": 3600},
        {"day": "2026-12-15", "target_rpe": 3, "duration_s": 1800},
        {"day": "2026-12-17", "planned_load": 42},
    ]
    assert planning.load_by_day(sessions) == {
        "2026-12-15": 390.0,
        "2026-12-17": 42.0,
    }


def test_horizon_is_at_least_28_days_and_capped_at_90():
    today = date(2026, 12, 14)
    assert planning.horizon_days({}, today) == 28
    assert planning.horizon_days({"2027-01-11": 10}, today) == 28
    assert planning.horizon_days({"2027-03-30": 10}, today) == 90


def test_summarize_reports_week_loads_and_tsb():
    today = date(2026, 12, 14)  # lundi
    actual = {"2026-12-08": 100.0, "2026-12-14": 50.0}
    planned = {"2026-12-15": 100.0, "2026-12-17": 100.0}

    summary = planning.summarize(actual, planned, today)

    assert summary["week_start"] == "2026-12-14"
    assert summary["week_end"] == "2026-12-20"
    assert summary["week_planned_load"] == 200.0
    assert summary["week_actual_load"] == 50.0
    assert summary["delta_pct"] == 300.0
    assert summary["horizon_days"] == 28
    assert math.isfinite(summary["tsb_j7"])


def test_summarize_handles_zero_actual_load_without_dividing_by_zero():
    summary = planning.summarize({}, {"2026-12-15": 100.0}, date(2026, 12, 14))
    assert summary["delta_pct"] is None
    assert summary["week_actual_load"] == 0.0


def test_project_with_plan_replaces_future_days_and_keeps_history():
    today = date(2026, 12, 14)
    actual = {"2026-12-10": 100.0, "2026-12-12": 100.0, "2026-12-14": 100.0}

    without_plan = load.project_with_plan(actual, {}, 28, today)
    with_plan = load.project_with_plan(actual, {"2026-12-15": 500.0}, 28, today)

    assert len(without_plan) == 28
    assert without_plan[0].day == "2026-12-15"
    assert with_plan[1].ctl > without_plan[1].ctl
    assert with_plan[0].load == 500.0
    assert without_plan[0].load == 0.0
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `chflags -R nohidden .venv && .venv/bin/python -m pytest tests/test_planning.py -q`
Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Implement `planning.py`**

Barème : `{"Run": 5, "TrailRun": 5, "Ride": 5, "VirtualRide": 5, "Swim": 6, "WeightTraining": 6, "Workout": 6}`, défaut 4.

`session_load` : `planned_load` si valeur numérique strictement positive ; sinon `target_rpe × duration_min` si les deux existent ; sinon `DEFAULT_RPE[sport] × duration_min` ; sinon `0.0`.

`summarize` : semaine ISO du lundi au dimanche contenant `today` ; `delta_pct = None` si charge réelle nulle, sinon `(prévu - réel) / réel × 100` arrondi à une décimale ; `tsb_j7 = project_with_plan(actual, planned, 7, today)[-1].tsb`.

- [ ] **Step 4: Implement `load.project_with_plan`**

Copier la structure de `project` : étendre `by_day` avec les jours `today+1 … today+days` en prenant `planned_by_day.get(day, 0.0)`, rouler jusqu'à `today+days`, puis retourner les `days` derniers points. Aucune exception pour un jour planifié absent.

- [ ] **Step 5: Run tests to verify they pass**

Run: `chflags -R nohidden .venv && .venv/bin/python -m pytest tests/test_planning.py -q`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add strava_forme/planning.py strava_forme/load.py tests/test_planning.py
git commit -m "feat: planned load and projection with future sessions"
```

---

### Task 3: État, projection et alerte planning

**Files:**
- Modify: `strava_forme/state.py`
- Modify: `strava_forme/alerts.py`
- Test: `tests/test_state.py`, `tests/test_alerts.py`

**Interfaces:**
- Consumes: `db.get_planned_sessions`, `planning.load_by_day`, `planning.horizon_days`, `planning.summarize`, `load.project_with_plan`.
- Produces: `build_state` ajoute `planning` (résumé) et `forecast` (`list[dict]`, vide sans séance future). L'alerte a l'id stable `"planning_overload"`.

- [ ] **Step 1: Write the failing tests**

Dans `tests/test_state.py` :

```python
def test_build_state_exposes_planning_summary_and_forecast(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    _seed(conn)
    now = "2026-12-10T10:00:00Z"
    db.insert_planned_session(
        conn,
        {
            "day": "2026-12-15",
            "sport": "Run",
            "name": "Footing",
            "duration_s": 3600,
            "target_rpe": 5,
        },
        now,
    )

    st = state.build_state(conn, today=TODAY)

    assert st["planning"]["week_planned_load"] == 300.0
    assert st["planning"]["horizon_days"] == 28
    assert st["forecast"], "une séance future doit produire une projection"
    assert st["forecast"][0]["day"] == "2026-12-11"
    conn.close()


def test_build_state_without_planning_has_empty_forecast(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    _seed(conn)

    st = state.build_state(conn, today=TODAY)

    assert st["planning"]["week_planned_load"] == 0.0
    assert st["forecast"] == []
    conn.close()
```

Dans `tests/test_alerts.py`, ajouter :

```python
def test_planning_overload_alert_fires_above_thirty_percent():
    st = {"planning": {"week_planned_load": 400.0, "weekly_average": 200.0}}
    ids = [alert["id"] for alert in alerts.evaluate(st)]
    assert "planning_overload" in ids


def test_planning_alert_is_silent_without_plan_or_baseline():
    assert alerts.evaluate({"planning": {"week_planned_load": 0.0, "weekly_average": 200.0}}) == []
    assert alerts.evaluate({"planning": {"week_planned_load": 400.0, "weekly_average": 0.0}}) == []
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `chflags -R nohidden .venv && .venv/bin/python -m pytest tests/test_state.py tests/test_alerts.py -q`
Expected: FAIL (`KeyError: 'planning'`).

- [ ] **Step 3: Implement state integration**

Dans `build_state`, après `wellness_series` :
- lire les séances `today-60 … today+90` avec `db.get_planned_sessions` ;
- `planned_by_day = planning.load_by_day([dict(row) for row in rows])` ;
- `summary = planning.summarize(by_day, planned_by_day, today_date)` ;
- ajouter `weekly_average` au résumé : moyenne des charges quotidiennes sur les 28 jours précédant aujourd'hui, arrondie à une décimale ;
- `forecast = load.project_with_plan(by_day, planned_by_day, summary["horizon_days"], today_date)` si au moins un jour futur a une charge > 0, sinon `[]` ;
- exposer `"planning": summary` et `"forecast": [_point_dict(p) for p in forecast]`.

`alerts.evaluate` doit évaluer la nouvelle règle après les existantes.

- [ ] **Step 4: Implement the alert**

Constante `PLANNED_WEEK_RATIO = 1.30`. L'alerte se déclenche si `weekly_average > 0` et `week_planned_load > weekly_average × 1.30` ; niveau `warn`, titre « Semaine prévue trop chargée », corps avec les deux chiffres arrondis.

- [ ] **Step 5: Run tests to verify they pass**

Run: `chflags -R nohidden .venv && .venv/bin/python -m pytest tests/test_state.py tests/test_alerts.py -q`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add strava_forme/state.py strava_forme/alerts.py tests/test_state.py tests/test_alerts.py
git commit -m "feat: planning summary, forecast series and overload alert"
```

---

### Task 4: API planning

**Files:**
- Modify: `strava_forme/app.py`
- Test: `tests/test_api.py`

**Interfaces:**
- Consumes: `state.build_state`, `db.insert_planned_session`, `db.update_planned_session`, `db.delete_planned_session`, `db.get_planned_sessions`.
- Produces:
  - `GET /api/planning` → `{"today": str, "sessions": list[dict], "summary": dict}` (fenêtre `today-60` → `today+90`, séances non supprimées).
  - `POST /api/planning` → `201` + séance créée.
  - `PUT /api/planning/{session_id}` → séance mise à jour, `404` si inconnue.
  - `DELETE /api/planning/{session_id}` → `{"ok": True}`, `404` si inconnue.
  - Payload Pydantic `PlannedSessionPayload` avec `day: str`, `sport: str`, `start_time: str | None`, `name: str | None`, `duration_s: int | None (ge=0)`, `distance_m/elevation_m: float | None (ge=0)`, `target_rpe: int | None (ge=0, le=10)`, `note: str | None`.

- [ ] **Step 1: Write the failing tests**

```python
def test_planning_crud_endpoints(env):
    client, _db_path = env
    payload = {
        "day": "2026-12-15",
        "sport": "Run",
        "name": "Footing",
        "duration_s": 3600,
        "target_rpe": 5,
    }

    created = client.post("/api/planning", json=payload)
    assert created.status_code == 201
    session = created.json()["session"]
    assert session["source"] == "manual"
    assert session["target_rpe"] == 5

    listing = client.get("/api/planning").json()
    assert [item["id"] for item in listing["sessions"]] == [session["id"]]

    updated = client.put(
        f"/api/planning/{session['id']}", json={"target_rpe": 7}
    )
    assert updated.status_code == 200
    assert updated.json()["session"]["target_rpe"] == 7

    deleted = client.delete(f"/api/planning/{session['id']}")
    assert deleted.status_code == 200
    assert client.get("/api/planning").json()["sessions"] == []


def test_planning_rejects_bad_rpe_and_unknown_id(env):
    client, _db_path = env
    assert client.post(
        "/api/planning",
        json={"day": "2026-12-15", "sport": "Run", "target_rpe": 11},
    ).status_code == 422
    assert client.put("/api/planning/999", json={"target_rpe": 5}).status_code == 404
    assert client.delete("/api/planning/999").status_code == 404
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `chflags -R nohidden .venv && .venv/bin/python -m pytest tests/test_api.py -q`
Expected: FAIL (404 sur les routes).

- [ ] **Step 3: Implement the routes**

Sérialiser une ligne avec une fonction `_session_dict(row) -> dict` (toutes les colonnes sauf `raw_json`). `POST` force `source='manual'`. `PUT` ne transmet que les clés présentes (`payload.model_dump(exclude_unset=True)`), refuse un corps vide avec `422`. `DELETE` renvoie `404` si `db.delete_planned_session` retourne `False`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `chflags -R nohidden .venv && .venv/bin/python -m pytest tests/test_api.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add strava_forme/app.py tests/test_api.py
git commit -m "feat: planning CRUD API"
```

---

### Task 5: Interface liste et formulaire

**Files:**
- Modify: `strava_forme/static/index.html`
- Modify: `strava_forme/static/app.js`
- Modify: `strava_forme/static/styles.css`
- Test: `tests/test_api.py` (markup)

**Interfaces:**
- Consumes: `GET/POST/PUT/DELETE /api/planning`, `state.today`, `formatDay`.
- Produces: ids `planning`, `planning-summary`, `planning-tabs`, `planning-list`, `planning-week`, `planning-add`, `planning-dialog`, `planning-form`; fonctions `fetchPlanning()`, `renderPlanning(payload)`, `openPlanningDialog(session)`, `submitPlanning(event)`.

- [ ] **Step 1: Write the failing markup test**

```python
def test_index_exposes_planning_section():
    client = TestClient(app)
    html = client.get("/").text
    for element_id in (
        'id="planning"',
        'id="planning-summary"',
        'id="planning-tabs"',
        'id="planning-list"',
        'id="planning-week"',
        'id="planning-add"',
        'id="planning-dialog"',
        'id="planning-form"',
    ):
        assert element_id in html
```

- [ ] **Step 2: Run test to verify it fails**

Run: `chflags -R nohidden .venv && .venv/bin/python -m pytest tests/test_api.py::test_index_exposes_planning_section -q`
Expected: FAIL.

- [ ] **Step 3: Add markup**

Section `<section id="planning" class="card planning-card">` après les graphiques de volume : en-tête avec titre « Planning », bouton `#planning-add` (« Ajouter une séance »), `#planning-summary`, deux boutons d'onglet dans `#planning-tabs` (`data-planning-view="list"` et `"week"`), `#planning-list`, `#planning-week`. Dialogue `<dialog id="planning-dialog">` avec formulaire `#planning-form` : date, sport (select des sports connus), nom, durée (minutes), distance (km), D+, RPE prévu (0-10), note, boutons Enregistrer/Annuler.

- [ ] **Step 4: Wire the list**

Dans `app.js`, au chargement (après le premier `/api/state`), appeler `fetchPlanning()`. `renderPlanning` :
- remplit `#planning-summary` (charge prévue 7 j, réalisée 7 j, écart, TSB J+7) ;
- rend les séances futures triées par date dans `#planning-list`, une carte par séance avec badge `Manuel`, boutons Modifier/Supprimer ;
- séance sans durée : afficher « durée non renseignée » et aucune charge ;
- bouton Ajouter ouvre le dialogue vide ; Modifier l'ouvre prérempli ;
- `submitPlanning` envoie `POST` (création) ou `PUT` (édition), convertit les minutes en secondes et les km en mètres, puis recharge le planning et l'état ;
- Supprimer appelle `DELETE` après confirmation, puis recharge.

- [ ] **Step 5: Add styles**

Cartes de séance, badges, dialogue en colonnes sur desktop et une colonne sous 720 px. Réutiliser `--border`, `--card`, `--orange`, `.card-title`, `.scenario-btn`.

- [ ] **Step 6: Run tests and syntax check**

Run: `chflags -R nohidden .venv && .venv/bin/python -m pytest tests/test_api.py -q`
Run: `"/System/Library/Frameworks/JavaScriptCore.framework/Versions/A/Helpers/jsc" -e "checkSyntax('strava_forme/static/app.js')"`
Expected: PASS puis `SYNTAX_OK`.

- [ ] **Step 7: Commit**

```bash
git add strava_forme/static/index.html strava_forme/static/app.js strava_forme/static/styles.css tests/test_api.py
git commit -m "feat: planning list and manual session form"
```

---

### Task 6: Calendrier semaine

**Files:**
- Modify: `strava_forme/static/index.html`
- Modify: `strava_forme/static/app.js`
- Modify: `strava_forme/static/styles.css`
- Test: `tests/test_api.py`

**Interfaces:**
- Consumes: `renderPlanning(payload)`, séances `{day, start_time, sport, duration_s, target_rpe, planned_load}`.
- Produces: `renderPlanningWeek(sessions)`, `weekStart(date, offset)`, navigation `data-week-offset="-1|1"`, bascule `data-planning-view`.

- [ ] **Step 1: Write the failing markup test**

```python
def test_index_exposes_week_navigation():
    html = TestClient(app).get("/").text
    assert 'data-week-offset="-1"' in html
    assert 'data-week-offset="1"' in html
    assert 'data-planning-view="week"' in html
```

- [ ] **Step 2: Run test to verify it fails**

Run: `chflags -R nohidden .venv && .venv/bin/python -m pytest tests/test_api.py::test_index_exposes_week_navigation -q`
Expected: FAIL.

- [ ] **Step 3: Add navigation markup**

Dans `#planning-week`, en-tête avec bouton « ‹ », libellé de semaine, bouton « › ». Le libellé est calculé en JS à partir de `state.today`.

- [ ] **Step 4: Implement the week view**

- `state.weekOffset` (0 = semaine courante), remis à 0 à chaque rechargement complet.
- Grille 7 colonnes lundi→dimanche ; jour courant surligné ; chaque séance = pastille `sport · durée · charge prévue`.
- Les séances sans durée affichent le sport seul.
- Les boutons d'onglet basculent la visibilité de `#planning-list` et `#planning-week` et mettent à jour `aria-selected`.
- Un clic sur une pastille ouvre le dialogue de modification.
- Navigation : offset -1/+1 sur `weekOffset`, sans requête réseau (les 150 jours sont déjà chargés).

- [ ] **Step 5: Add styles**

Grille `grid-template-columns: repeat(7, minmax(0, 1fr))`, cellules min-height 120 px, défilement horizontal sous 720 px. Pastilles compactes, contraste suffisant.

- [ ] **Step 6: Run tests and syntax check**

Run: `chflags -R nohidden .venv && .venv/bin/python -m pytest tests/test_api.py -q`
Run: `jsc -e "checkSyntax('strava_forme/static/app.js')"` (chemin complet).
Expected: PASS puis `SYNTAX_OK`.

- [ ] **Step 7: Commit**

```bash
git add strava_forme/static/index.html strava_forme/static/app.js strava_forme/static/styles.css tests/test_api.py
git commit -m "feat: planning week calendar"
```

---

### Task 7: Graphique « prévu » et carte de synthèse

**Files:**
- Modify: `strava_forme/static/app.js`
- Modify: `strava_forme/static/index.html`
- Modify: `strava_forme/static/styles.css`
- Test: `tests/test_api.py`

**Interfaces:**
- Consumes: `state.forecast` (`[{day, load, ctl, atl, tsb}]`), `buildLoadSeries`, `scenarioPoints`.
- Produces: série pointillée `CTL prévu (planning)`, couleur `#f59e0b`, affichée seulement si `state.forecast` est non vide.

- [ ] **Step 1: Write the failing markup test**

```python
def test_index_exposes_planning_summary_card():
    html = TestClient(app).get("/").text
    assert 'id="planning-summary"' in html
    assert "TSB à J+7" in html
```

- [ ] **Step 2: Run test to verify it fails**

Run: `chflags -R nohidden .venv && .venv/bin/python -m pytest tests/test_api.py::test_index_exposes_planning_summary_card -q`
Expected: FAIL (text absent).

- [ ] **Step 3: Add the forecast series**

Dans `renderLoadChart`, si `state.forecast` est non vide, construire une série `{name: "CTL prévu (planning)", color: "#f59e0b", dashed: true, width: 2, showInLegend: true}` dont le premier point reprend le dernier CTL réel puis les points `forecast[].ctl`. Ajouter le nom dans `orderedNames` du tooltip. Ne pas modifier les scénarios existants.

- [ ] **Step 4: Add the summary card**

Dans `#planning-summary`, afficher quatre valeurs : charge prévue 7 j, charge réalisée 7 j, écart en %, TSB à J+7. Sans séance future, afficher « Aucune séance planifiée » et des zéros.

- [ ] **Step 5: Run tests and syntax check**

Run: `chflags -R nohidden .venv && .venv/bin/python -m pytest tests/test_api.py -q`
Run: `jsc -e "checkSyntax('strava_forme/static/app.js')"`.
Expected: PASS puis `SYNTAX_OK`.

- [ ] **Step 6: Commit**

```bash
git add strava_forme/static/app.js strava_forme/static/index.html strava_forme/static/styles.css tests/test_api.py
git commit -m "feat: planned load forecast on the load chart"
```

---

### Task 8: Vérification réelle et documentation

**Files:**
- Modify: `README.md`
- No source change expected; corriger en avant si une vérification échoue.

- [ ] **Step 1: Run the full suite**

Run: `chflags -R nohidden .venv && .venv/bin/python -m pytest -q`
Expected: PASS, 0 échec.

- [ ] **Step 2: Restart the service**

Run: `launchctl kickstart -k "gui/$(id -u)/com.jonathanguhring.stravaforme"`
Expected: service `running` ; attendre 3 s.

- [ ] **Step 3: Verify the live API**

Créer une séance demain via `curl`, vérifier `GET /api/planning`, puis la supprimer. Vérifier que `GET /api/state` contient `planning.week_planned_load > 0` et `forecast` non vide pendant que la séance existe.

- [ ] **Step 4: Verify both views in headless Chrome**

```bash
CHROME="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
"$CHROME" --headless --disable-gpu --virtual-time-budget=8000 \
  --dump-dom "http://127.0.0.1:8765/" > /tmp/planning.html
```

Expected: la section `#planning` contient le résumé, la liste avec la séance créée, et le calendrier avec 7 colonnes. Vérifier la ligne « CTL prévu (planning) » dans le conteneur du graphique (`grep -c "CTL prévu"`).

- [ ] **Step 5: Verify an empty planning state**

Supprimer la séance, recharger, vérifier « Aucune séance planifiée », absence de série prévue et absence d'alerte `planning_overload`.

- [ ] **Step 6: Document**

Dans `README.md`, ajouter une section « Planning prévisionnel » : création d'une séance, vues liste/semaine, charge prévue (RPE cible × durée), projection « prévu », et le fait que les séances COROS arriveront avec le plan B.

- [ ] **Step 7: Commit and push**

```bash
git add README.md
git commit -m "docs: planning usage"
git push origin feat/coros-planning
```

---

## Self-Review

- **Spec coverage :** séances manuelles (tâches 1, 4, 5), calendrier semaine (6), charge prévue et projection (2, 3, 7), alerte 30 % (3), CRUD (1, 4), tests et vérification (8). L'import COROS et la carte récupération relèvent du plan B ; le schéma `planned_sessions` est déjà prêt pour lui.
- **Cohérence des types :** `session_load`/`load_by_day`/`horizon_days`/`summarize` sont définis en tâche 2 et consommés tels quels en tâche 3 ; `forecast` est une liste de points `{day, load, ctl, atl, tsb}` en tâche 3 et consommée en tâche 7 ; les colonnes de la tâche 1 sont les clés du payload de la tâche 4.
- **Review Focus couvert :** séance sans durée (test tâche 2 + rendu tâche 5), planning vide (tests tâches 2, 3 et vérification 8), jour local (test `test_load_by_day_sums_sessions_and_uses_local_day` + `state.today`), plusieurs séances le même jour (test tâche 2), suppression/id inconnu (tests tâches 1 et 4).
- **Proportion :** le plan décrit des signatures et des assertions, pas les corps de fonction ; le code de production reste à écrire par l'implémenteur.
