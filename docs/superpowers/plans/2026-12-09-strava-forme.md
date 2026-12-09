# Strava Forme — Plan d'implémentation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Un tableau de bord local qui croise la charge Strava et le ressenti saisi après chaque sortie pour prévenir le surmenage et la blessure.

**Architecture:** Un serveur FastAPI mono-athlète sert une page unique et une API JSON. Une synchro incrémentale Strava alimente une base SQLite; un moteur de charge calcule sRPE, CTL/ATL/TSB, ACWR et monotonie; la page affiche km, temps, charge, alertes et une fenêtre modale de saisie RPE/ressenti.

**Tech Stack:** Python 3.14, FastAPI, uvicorn, SQLite (`sqlite3`), pytest, HTML/CSS/JS vanilla (SVG dessiné à la main, aucune dépendance front).

**Spec:** `docs/superpowers/specs/2026-12-09-strava-forme-design.md`

## Global Constraints

- Interpréteur : `/Library/Frameworks/Python.framework/Versions/3.14/bin/python3`. `uv` et `node` sont absents du PATH : ne pas les utiliser.
- `strava-mcp` vit dans `../strava-mcp` et s'installe en éditable. Ses tests tournent avec `PYTHONPATH=src`.
- Aucune ressource front chargée depuis un CDN : l'app doit fonctionner hors ligne.
- API Strava : 100 req/15 min, 1 000/jour. Une seule synchro à la fois.
- Charge de référence : `sRPE = RPE × minutes`. Repli `suffer_score × 6.0` (`FALLBACK_FACTOR`).
- Lissage : `LAMBDA_CTL = 2/43`, `LAMBDA_ATL = 2/8`, identiques à `training_math.py`.
- Hooper = `sleep + fatigue + soreness + stress`, 4 items de 1 à 5 (plus haut = plus mauvais). L'humeur est suivie à part (1–5, plus haut = mieux).
- Tous les sports comptent. RPE par activité. Ressenti par journée locale.
- Aucune carte RPE pour une activité de moins de 20 minutes (`MIN_RPE_DURATION_S = 1200`).
- Port fixe `8765`. Données dans `~/.local/share/strava-forme/` (surchargeable par `STRAVA_FORME_DATA`).
- Les données subjectives (feedback, wellness) ne sont jamais écrasées par une synchro Strava.

## Review Focus

1. **Activité sans `suffer_score` ni RPE** → la série quotidienne doit rester continue avec une charge de 0 documentée, pas planter ni produire un `None`.
2. **RPE 0 (repos total) est une note valide** → ne jamais le confondre avec « non noté » (`None`). La carte de saisie doit disparaître après un RPE 0.
3. **Deux sorties le même jour** → les charges s'additionnent, mais le ressenti du jour n'est saisi qu'une fois : la dernière saisie gagne, sans erreur.
4. **Resync Strava** → le feedback et le wellness existants survivent à un `upsert` d'activités.
5. **401 / 429 de l'API Strava** → la synchro échoue proprement, `last_sync` reste inchangé, l'app reste utilisable avec les données en cache.

---

### Task 1: Squelette du projet, configuration et base SQLite

**Files:**
- Create: `strava-forme/pyproject.toml`, `strava-forme/.gitignore`, `strava-forme/strava_forme/__init__.py`, `strava-forme/strava_forme/config.py`, `strava-forme/strava_forme/db.py`
- Test: `strava-forme/tests/test_db.py`

**Interfaces:**
- Consumes: rien.
- Produces: `config.DB_PATH`, `config.FALLBACK_FACTOR`, `config.PORT`; `db.connect(path=None) -> sqlite3.Connection`, `db.init_db(conn) -> None`, `db.upsert_activities(conn, rows: list[dict]) -> int`, `db.get_activities(conn, since_day: str | None = None) -> list[sqlite3.Row]`, `db.get_feedback(conn) -> dict[int, dict]`, `db.upsert_feedback(conn, activity_id: int, rpe: int, note: str | None, now: str) -> None`, `db.upsert_wellness(conn, day: str, values: dict, now: str) -> None`, `db.get_wellness(conn, since_day: str) -> dict[str, dict]`, `db.get_state(conn, key: str) -> str | None`, `db.set_state(conn, key: str, value: str) -> None`.

- [ ] **Step 1: Créer l'environnement et le projet**

```bash
cd strava-forme
mkdir -p tests strava_forme/static
/Library/Frameworks/Python.framework/Versions/3.14/bin/python3 -m venv .venv
.venv/bin/pip install -e ../strava-mcp fastapi "uvicorn[standard]" pytest httpx
```

Le dépôt git existe déjà, sur la branche `feat/strava-forme` : ne pas refaire `git init`.

`pyproject.toml` : nom `strava-forme`, `requires-python = ">=3.14"`, `[tool.pytest.ini_options] pythonpath = ["."]`, `testpaths = ["tests"]`. `.gitignore` : `.venv/`, `__pycache__/`, `*.sqlite`, `.pytest_cache/`.

- [ ] **Step 2: Écrire les tests du schéma et de l'idempotence**

Dans `tests/test_db.py` : ouvrir une base temporaire, `init_db`, et vérifier `{"activities","feedback","wellness_day","sync_state"}` inclus dans les tables `sqlite3_master`. Puis deux `upsert_activities` avec le même `id` → `SELECT COUNT(*) == 1`. Puis `upsert_feedback(conn, 1, 5, None, "2026-12-09T10:00:00Z")`, un second `upsert_activities` du même id, et vérifier que le feedback existe toujours avec `rpe == 5` (Review Focus 4).

- [ ] **Step 3: Lancer les tests pour les voir échouer**

Run: `.venv/bin/python -m pytest -q tests/test_db.py`
Expected: FAIL, `ModuleNotFoundError: No module named 'strava_forme'`.

- [ ] **Step 4: Créer `config.py` et `db.py`**

Schéma SQL exact :

```sql
CREATE TABLE IF NOT EXISTS activities (
  id INTEGER PRIMARY KEY, day TEXT NOT NULL, start_date TEXT NOT NULL,
  start_date_local TEXT NOT NULL, name TEXT, sport TEXT NOT NULL,
  distance_m REAL NOT NULL DEFAULT 0, moving_time_s INTEGER NOT NULL DEFAULT 0,
  elapsed_time_s INTEGER NOT NULL DEFAULT 0, elevation_m REAL NOT NULL DEFAULT 0,
  suffer_score INTEGER, average_hr REAL, raw_json TEXT);
CREATE INDEX IF NOT EXISTS idx_activities_day ON activities(day);
CREATE TABLE IF NOT EXISTS feedback (
  activity_id INTEGER PRIMARY KEY REFERENCES activities(id) ON DELETE CASCADE,
  rpe INTEGER NOT NULL CHECK (rpe BETWEEN 0 AND 10), note TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS wellness_day (
  day TEXT PRIMARY KEY, sleep INTEGER, fatigue INTEGER, soreness INTEGER,
  stress INTEGER, mood INTEGER, note TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sync_state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
```

`upsert_activities` utilise `INSERT ... ON CONFLICT(id) DO UPDATE SET` sur les colonnes d'activité uniquement. `upsert_wellness` fait `INSERT ... ON CONFLICT(day) DO UPDATE` en gardant `created_at`.

- [ ] **Step 5: Faire passer les tests**

Run: `.venv/bin/python -m pytest -q tests/test_db.py`
Expected: PASS.

- [ ] **Step 6: Commit**

Le dépôt git et `pyproject.toml` existent déjà (créés au setup). Vérifier simplement que `.gitignore` couvre bien `.venv/`, `__pycache__/`, `*.sqlite`, `.pytest_cache/`.

```bash
git add -A && git commit -m "chore: scaffold strava-forme with SQLite schema"
```

---

### Task 2: Étendre `strava-mcp` — `suffer_score` et lissage générique

**Files:**
- Modify: `../strava-mcp/src/strava_mcp/models.py:297-336` (`SummaryActivity`)
- Modify: `../strava-mcp/src/strava_mcp/training_math.py:216-283`
- Test: `../strava-mcp/tests/test_training_math.py` (nouveau fichier)

**Interfaces:**
- Consumes: `LAMBDA_CTL`, `LAMBDA_ATL`, `LoadPoint`.
- Produces: `SummaryActivity.suffer_score: int | None`; `roll_load_series(by_day: Mapping[str, float], days: int, today: date | None = None, lam_ctl: float = LAMBDA_CTL, lam_atl: float = LAMBDA_ATL) -> list[LoadPoint]`. `LoadPoint.trimp` porte la charge du jour, quelle que soit sa source (le nom est conservé pour compatibilité).

- [ ] **Step 1: Écrire les tests**

`test_roll_load_series` : une série constante de 100 pendant 120 jours donne un `ctl` final proche de 100 (à 1 près), `tsb < 0` si la charge du dernier jour est incluse, et `len(result) == days`. (À 60 jours, `ctl` ne vaut que 94,4 : la constante de temps est de 42 jours.) `test_roll_load_series_is_zero_without_data` : dict vide → tous les `ctl == 0`. `test_summary_activity_keeps_suffer_score` : construire un `SummaryActivity` minimal avec `suffer_score=42`, l'assertion vaut 42; sans le champ, il vaut `None`.

- [ ] **Step 2: Lancer les tests pour les voir échouer**

Run: `cd ../strava-mcp && PYTHONPATH=src .venv/bin/python -m pytest -q tests/test_training_math.py`
Expected: FAIL, `AttributeError: module ... has no attribute 'roll_load_series'`.

- [ ] **Step 3: Implémenter**

Ajouter `suffer_score: int | None = None` à `SummaryActivity`. Extraire la boucle de `compute_training_load` dans `roll_load_series` (même formule, mêmes arrondis `js_round`, paramètres de lissage injectables), puis faire de `compute_training_load` un appel à `roll_load_series` après construction de `by_day`. Ne pas renommer `LoadPoint.trimp`.

- [ ] **Step 4: Vérifier toute la suite `strava-mcp`**

Run: `PYTHONPATH=src .venv/bin/python -m pytest -q tests/`
Expected: PASS, aucune régression.

- [ ] **Step 5: Vérifier que l'installation éditable voit les changements**

Run: `cd ../strava-forme && .venv/bin/python -c "from strava_mcp.training_math import roll_load_series; print('ok')"`
Expected: `ok`.

`strava-mcp` n'est pas un dépôt git : ces deux fichiers modifiés vivent hors du dépôt `strava-forme` et ne sont pas commités par ce plan. Si tu veux les versionner, fais un `git init` dans `../strava-mcp` et commite-les là-bas.

---

### Task 3: Source Strava et synchro incrémentale

**Files:**
- Create: `strava-forme/strava_forme/strava_source.py`, `strava-forme/strava_forme/sync.py`
- Test: `strava-forme/tests/test_sync.py`

**Interfaces:**
- Consumes: `db.upsert_activities`, `db.get_state`, `db.set_state`, `strava_mcp.client.StravaClient`, `strava_mcp.stdio_auth.StdioStravaAuthContext`.
- Produces: `strava_source.ActivityRow` (dataclass gelée : `id:int, day:str, start_date:str, start_date_local:str, name:str, sport:str, distance_m:float, moving_time_s:int, elapsed_time_s:int, elevation_m:float, suffer_score:int|None, average_hr:float|None`), `strava_source.to_row(activity) -> ActivityRow`, `strava_source.default_context() -> StdioStravaAuthContext`, `strava_source.fetch_rows(context, after: datetime | None) -> list[ActivityRow]`; `sync.sync(conn, fetch=None, now=None) -> dict` renvoyant `{"added": int, "updated": int, "last_sync": str}`, où `fetch` est un `Callable[[datetime | None], Awaitable[list[ActivityRow]]]` qui vaut par défaut `lambda after: fetch_rows(default_context(), after)`.

- [ ] **Step 1: Écrire les tests avec une source factice**

`test_sync_is_incremental` : première synchro avec deux activités → `added == 2`, `last_sync` écrit dans `sync_state`, second appel avec la même source → `added == 0`. `test_sync_does_not_lose_feedback` : feedback posé puis resync → feedback présent (Review Focus 4). `test_sync_failure_keeps_last_sync` : `fetch` lève `StravaAPIError` → `pytest.raises`, et `db.get_state(conn, "last_sync")` inchangé (Review Focus 5).

- [ ] **Step 2: Lancer les tests pour les voir échouer**

Run: `.venv/bin/python -m pytest -q tests/test_sync.py`
Expected: FAIL, `ModuleNotFoundError: No module named 'strava_forme.strava_source'`.

- [ ] **Step 3: Implémenter `strava_source.py`**

`to_row` mappe `start_date_local` vers `day` (`datetime.fromisoformat(...).date().isoformat()`), `type` vers `sport`, et passe `suffer_score` et `average_heartrate`. `fetch_rows` ouvre `StravaClient(context)` en `async with`, appelle `get_activities(after=after, max_activities=None)` et convertit chaque élément. `default_context()` construit `StdioStravaAuthContext()`.

- [ ] **Step 4: Implémenter `sync.py`**

`after = datetime.fromisoformat(last_sync) - timedelta(days=7)` si `last_sync` existe, sinon `None` (import complet). `added`/`updated` se distinguent par l'existence préalable de l'id. `last_sync` n'est écrit **qu'après** un `upsert` réussi. Un verrou module (`asyncio.Lock`) empêche deux synchros simultanées.

- [ ] **Step 5: Faire passer les tests**

Run: `.venv/bin/python -m pytest -q tests/test_sync.py`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add -A && git commit -m "feat: incremental Strava sync into SQLite"
```

---

### Task 4: Moteur de charge (sRPE, CTL/ATL/TSB, ACWR, monotonie)

**Files:**
- Create: `strava-forme/strava_forme/load.py`
- Test: `strava-forme/tests/test_load.py`

**Interfaces:**
- Consumes: `db.get_activities`, `db.get_feedback`, `config.FALLBACK_FACTOR`, `strava_mcp.training_math.roll_load_series`, `LoadPoint`.
- Produces: `srpe(rpe: int, moving_time_s: int) -> float`; `daily_loads(activities, feedback: dict[int, dict], fallback_factor: float = FALLBACK_FACTOR) -> list[DailyLoad]` avec `DailyLoad(day: str, load: float, source: str, rated: bool)`; `load_by_day(loads: list[DailyLoad]) -> dict[str, float]`; `roll(by_day, days: int, today: date) -> list[LoadPoint]`; `acwr(by_day, today: date) -> float | None`; `monotony_strain(by_day, today: date) -> tuple[float | None, float | None]`; `project(by_day, days: int, scenario: str, today: date) -> list[LoadPoint]` (`scenario` ∈ `{"maintien","repos","progression"}`).

- [ ] **Step 1: Écrire les tests**

Cas chiffrés à affirmer : `srpe(5, 3600) == 300.0`; `srpe(0, 3600) == 0.0` avec `rated is True` (Review Focus 2); une activité de 45 min sans feedback et `suffer_score=50` donne `300.0` avec `source == "relative_effort"`; une activité sans feedback ni `suffer_score` donne `0.0` avec `source == "none"` (Review Focus 1); deux activités le même jour → `load_by_day` contient leur somme (Review Focus 3); `acwr` vaut `None` sans historique suffisant; `monotony_strain` vaut `(None, None)` quand l'écart-type est nul; `project(..., "repos")` fait décroître `ctl`, `project(..., "maintien")` le laisse stable. Pour le lissage, une charge constante de 100 pendant 60 jours donne un `ctl` final de 94,4 ± 1 (et non 100 : la constante de temps vaut 42 jours).

- [ ] **Step 2: Lancer les tests pour les voir échouer**

Run: `.venv/bin/python -m pytest -q tests/test_load.py`
Expected: FAIL, module absent.

- [ ] **Step 3: Implémenter `load.py`**

`daily_loads` choisit le feedback s'il existe (`source="srpe"`), sinon `suffer_score * fallback_factor` (`"relative_effort"`), sinon 0 (`"none"`). `acwr` = moyenne des 7 derniers jours / moyenne des 28 derniers jours, `None` si la moyenne chronique est nulle. `monotony_strain` sur les 7 jours se terminant à `today` : monotonie = moyenne / écart-type de population, strain = total × monotonie. `project` prolonge `by_day` avec la charge du scénario puis appelle `roll`.

- [ ] **Step 4: Faire passer les tests**

Run: `.venv/bin/python -m pytest -q tests/test_load.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add -A && git commit -m "feat: training load engine with sRPE fallback and projections"
```

---

### Task 5: Ressenti et index de Hooper

**Files:**
- Create: `strava-forme/strava_forme/wellness.py`
- Test: `strava-forme/tests/test_wellness.py`

**Interfaces:**
- Consumes: `db.get_wellness`.
- Produces: `HOOPER_KEYS = ("sleep", "fatigue", "soreness", "stress")`; `hooper(values: dict) -> int | None`; `wellness_series(rows: dict[str, dict], start: date, today: date) -> list[dict]` renvoyant `{"day","hooper","mood"}` avec report de la dernière valeur connue; `degraded(series: list[dict], days: int = 2, threshold: int = 14) -> bool`.

- [ ] **Step 1: Écrire les tests**

`hooper({"sleep":2,"fatigue":4,"soreness":3,"stress":2}) == 11`; `hooper({}) is None`; une série avec une seule saisie reportée sur 3 jours garde la même valeur; `degraded` vrai pour deux jours consécutifs ≥ 14, faux si les jours ne sont pas consécutifs.

- [ ] **Step 2: Lancer les tests pour les voir échouer**

Run: `.venv/bin/python -m pytest -q tests/test_wellness.py`
Expected: FAIL, module absent.

- [ ] **Step 3: Implémenter `wellness.py`**

- [ ] **Step 4: Faire passer les tests**

Run: `.venv/bin/python -m pytest -q tests/test_wellness.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add -A && git commit -m "feat: Hooper wellness index with carry-forward"
```

---

### Task 6: Agrégats d'état (km, temps, séries, sorties en attente)

**Files:**
- Create: `strava-forme/strava_forme/state.py`
- Test: `strava-forme/tests/test_state.py`

**Interfaces:**
- Consumes: `db.get_activities`, `db.get_feedback`, `db.get_wellness`, `db.get_state`, `load.daily_loads`, `load.load_by_day`, `load.roll`, `load.project`, `load.acwr`, `load.monotony_strain`, `wellness.wellness_series`, `config.MIN_RPE_DURATION_S`, `config.PENDING_WINDOW_DAYS`.
- Produces: `build_state(conn, days: int = 730, today: date | None = None) -> dict` avec les clés `athlete`, `last_sync`, `today`, `kpis`, `pending`, `activities`, `series`, `projection`, `wellness` (sans `alerts`, ajouté en Task 7).

- [ ] **Step 1: Écrire les tests**

Fixture de 4 activités : 2 le même jour, une vieille, une courte de 10 min. Affirmer : `kpis["week_km"]` somme les activités de la semaine; `pending` exclut la courte et n'inclut que les 7 derniers jours; `activities` est trié du plus récent au plus ancien; `series["daily"]` est continu sur `days` jours (Review Focus 1); `series["weekly"]` somme km et temps par semaine ISO; une activité déjà notée n'apparaît pas dans `pending`, y compris avec `rpe = 0` (Review Focus 2).

- [ ] **Step 2: Lancer les tests pour les voir échouer**

Run: `.venv/bin/python -m pytest -q tests/test_state.py`
Expected: FAIL, module absent.

- [ ] **Step 3: Implémenter `build_state`**

Construire les agrégats jour/semaine/mois par filtrage de la liste en mémoire (pas de requête SQL par période). `day` et `week` viennent du fuseau local de l'activité (champ `day` déjà stocké).

- [ ] **Step 4: Faire passer les tests**

Run: `.venv/bin/python -m pytest -q tests/test_state.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add -A && git commit -m "feat: dashboard state aggregates for km, time and load series"
```

---

### Task 7: Règles d'alerte

**Files:**
- Create: `strava-forme/strava_forme/alerts.py`
- Modify: `strava-forme/strava_forme/state.py`
- Test: `strava-forme/tests/test_alerts.py`

**Interfaces:**
- Consumes: le dict retourné par `build_state`.
- Produces: `evaluate(state: dict) -> list[dict]` renvoyant `{"id": str, "level": "info"|"warn"|"danger", "title": str, "body": str}`; `build_state` ajoute la clé `alerts`.

- [ ] **Step 1: Écrire les tests**

Une règle, un test : `tsb < -30` produit `id == "tsb"` en `danger`; `monotony > 2` produit `"monotony"` en `warn`; `acwr > 1.5` ou `< 0.8` produit `"acwr"` en `warn` avec le mot « vigilance » et non « blessure » (pas de promesse de pronostic); Hooper ≥ 14 deux jours de suite produit `"wellness"`; une reprise > 30 % après un trou de 7 jours produit `"restart"`; un état normal produit `[]` (pas d'alerte, anti-objectif « crie au loup »). Le test vérifie aussi que `build_state` inclut `alerts`.

- [ ] **Step 2: Lancer les tests pour les voir échouer**

Run: `.venv/bin/python -m pytest -q tests/test_alerts.py`
Expected: FAIL, module absent.

- [ ] **Step 3: Implémenter `alerts.py` et brancher `build_state`**

- [ ] **Step 4: Faire passer les tests**

Run: `.venv/bin/python -m pytest -q tests/test_alerts.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add -A && git commit -m "feat: overtraining alerts"
```

---

### Task 8: API FastAPI

**Files:**
- Create: `strava-forme/strava_forme/app.py`, `strava-forme/strava_forme/notify.py`
- Test: `strava-forme/tests/test_api.py`

**Interfaces:**
- Consumes: `db`, `state.build_state`, `sync.sync`, `strava_source.fetch_rows`, `strava_source.default_context`, `notify.notify`.
- Produces: `app` (instance FastAPI); routes `GET /api/state?days=730`, `POST /api/sync`, `POST /api/feedback`, `GET /api/pending`. `GET /` et le montage de `/static` arrivent en Task 9.

- [ ] **Step 1: Écrire les tests avec `fastapi.testclient.TestClient`**

`GET /api/state` → 200 et clés `kpis`, `series`, `alerts`; `POST /api/feedback` avec `rpe: 11` → 422; avec `rpe: 0` → 201 et l'activité disparaît de `GET /api/pending`; `POST /api/feedback` deux fois le même jour pour deux activités → 201 les deux fois et un seul enregistrement `wellness_day` pour ce jour (Review Focus 3); `POST /api/sync` avec une source factice → 200 et `last_sync` mis à jour.

- [ ] **Step 2: Lancer les tests pour les voir échouer**

Run: `.venv/bin/python -m pytest -q tests/test_api.py`
Expected: FAIL, module absent.

- [ ] **Step 3: Implémenter `app.py`**

La base est ouverte par requête (`db.connect`) plutôt que partagée entre threads. `POST /api/feedback` valide `rpe` 0–10 et chaque item 1–5 (via un modèle Pydantic), écrit `feedback` et `wellness_day` dans une seule transaction. `POST /api/sync` renvoie `409` si une synchro est déjà en cours, `502` sur `StravaAPIError`.

- [ ] **Step 4: Implémenter `notify.py`**

`notify(title, body, url=None)` : si `terminal-notifier` existe (`shutil.which`), l'utiliser avec `-open url`; sinon `osascript -e 'display notification ...'`. Si la variable `STRAVA_FORME_NTFY_URL` est définie, envoyer en plus un POST JSON `{"title","message","click"}` via `urllib.request` dans un thread. Ne lève jamais d'exception. Pas d'appel dans les tests.

- [ ] **Step 5: Faire passer les tests**

Run: `.venv/bin/python -m pytest -q tests/test_api.py`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add -A && git commit -m "feat: FastAPI endpoints for state, sync and feedback"
```

---

### Task 9: Coquille visuelle, KPI et courbes km/temps

**Files:**
- Create: `strava-forme/strava_forme/static/index.html`, `strava-forme/strava_forme/static/styles.css`, `strava-forme/strava_forme/static/charts.js`, `strava-forme/strava_forme/static/app.js`
- Modify: `strava-forme/strava_forme/app.py` (montage de `/static` et service de `index.html` sur `/`)
- Test: `strava-forme/tests/test_api.py` (un test de plus)

**Interfaces:**
- Consumes: `GET /api/state`.
- Produces: `charts.lineChart(el, points, opts)`, `charts.barChart(el, points, opts)` où `points` est `[{x: str, y: number}]`; le HTML expose `#kpis`, `#chart-week-km`, `#chart-week-time`, `#activities-body`.

- [ ] **Step 1: Écrire le test de service**

`TestClient(app).get("/")` → 200 et le corps contient `id="chart-week-km"`; `GET /static/app.js` → 200.

- [ ] **Step 2: Lancer le test pour le voir échouer**

Run: `.venv/bin/python -m pytest -q tests/test_api.py -k static`
Expected: FAIL, 404.

- [ ] **Step 3: Construire le HTML et le style**

Reprendre l'esthétique du dashboard existant (fond `#f9fafb`, cartes blanches bordées, accent `#fc4c02`, typographie système, chiffres tabulaires). En-tête collant avec titre, « dernière synchro » et bouton **Mettre à jour**. Grille de KPI : aujourd'hui, semaine, mois, année — km et temps. Tableau des sorties (jour, nom, sport, km, temps, D+, RPE). Responsive sous 720 px.

- [ ] **Step 4: Implémenter `charts.js`**

SVG généré en JS (`viewBox`, axes, grille), infobulle au survol via un `<div>` positionné, aucune librairie. `barChart` pour km et temps par semaine.

- [ ] **Step 5: Implémenter `app.js`**

`fetch("/api/state")`, rendu des KPI, des deux courbes hebdomadaires, du tableau. Bouton de mise à jour → `POST /api/sync` puis rechargement. États d'erreur visibles en texte, jamais silencieux.

- [ ] **Step 6: Faire passer le test et vérifier à l'œil**

Run: `.venv/bin/python -m pytest -q tests/test_api.py -k static` → PASS.
Puis `.venv/bin/python -m uvicorn strava_forme.app:app --port 8765` et vérifier la page sur `http://localhost:8765`.

- [ ] **Step 7: Commit**

```bash
git add -A && git commit -m "feat: dashboard shell with KPI and weekly km/time charts"
```

---

### Task 10: Courbe forme/fatigue/fraîcheur, projection et alertes

**Files:**
- Modify: `strava-forme/strava_forme/static/index.html`, `strava-forme/strava_forme/static/app.js`, `strava-forme/strava_forme/static/charts.js`
- Test: `strava-forme/tests/test_state.py` (test de projection)

**Interfaces:**
- Consumes: `series.daily` (`{day, load, ctl, atl, tsb}`), `projection`, `alerts`.
- Produces: HTML avec `#chart-load`, `#alerts`, `#projection-scenario`.

- [ ] **Step 1: Écrire le test de projection**

`build_state` renvoie 14 points de projection; changer de scénario via `project(..., "repos")` produit un `tsb` final supérieur à celui de `"maintien"`.

- [ ] **Step 2: Lancer le test pour le voir échouer**

Run: `.venv/bin/python -m pytest -q tests/test_state.py -k projection`
Expected: FAIL.

- [ ] **Step 3: Ajouter la courbe**

Trois lignes (CTL, ATL, TSB) avec la partie projetée en pointillé; sélecteur de scénario à trois boutons nommés (« maintien », « repos », « +10 %/semaine »). Légende explicite, infobulle avec les trois valeurs et la source de charge du jour.

- [ ] **Step 4: Ajouter les alertes**

Bandeau au-dessus des KPI, une carte par alerte, couleur selon `level`, texte tel que fourni par l'API. Aucun rendu si la liste est vide.

- [ ] **Step 5: Vérifier à l'œil et commiter**

Lancer le serveur, vérifier que la courbe se survole et que le scénario change la projection.
```bash
git add -A && git commit -m "feat: form/fatigue/freshness chart with projection and alerts"
```

---

### Task 11: Fenêtre RPE, notification et service launchd

**Files:**
- Modify: `strava-forme/strava_forme/static/index.html`, `strava-forme/strava_forme/static/app.js`, `strava-forme/strava_forme/sync.py`, `strava-forme/strava_forme/app.py`
- Create: `strava-forme/launchd/com.jonathanguhring.stravaforme.plist`, `strava-forme/scripts/install-service.sh`, `strava-forme/README.md`
- Test: `strava-forme/tests/test_api.py` (test du pending après feedback)

**Interfaces:**
- Consumes: `sync.sync`, `notify.notify`, `GET /api/pending`.
- Produces: `?rpe=<id>` ouvre la modale sur l'activité; `POST /api/sync` notifie quand `added > 0`; script d'installation du service.

- [ ] **Step 1: Écrire le test de la fenêtre**

`GET /?rpe=1` → 200; `GET /api/pending` ne contient plus l'activité 1 après un `POST /api/feedback` avec `rpe: 0`.

- [ ] **Step 2: Lancer le test pour le voir échouer**

Run: `.venv/bin/python -m pytest -q tests/test_api.py -k pending`
Expected: FAIL.

- [ ] **Step 3: Implémenter la modale**

`<dialog id="rpe-dialog">` avec RPE 0–10 (boutons radio), les 4 items de Hooper et l'humeur en échelles 1–5, une note libre, « Enregistrer » et « Plus tard ». `app.js` : à chaque chargement, si `pending` n'est pas vide, ouvrir sur la première activité (ou celle de `?rpe=`); après enregistrement, passer à la suivante; « Plus tard » ferme et la modale revient au prochain chargement. Une seule modale à la fois.

- [ ] **Step 4: Brancher la notification**

Après un `POST /api/sync` réussi avec `added > 0`, appeler `notify("Nouvelle sortie", "<nom> — note ton RPE", "http://localhost:8765/?rpe=<id>")`. Envelopper dans `try/except` : une notification ratée ne fait jamais échouer la synchro.

- [ ] **Step 5: Écrire le service launchd**

`plist` : `Label` `com.jonathanguhring.stravaforme`, `ProgramArguments` = `["<chemin absolu>/.venv/bin/python", "-m", "uvicorn", "strava_forme.app:app", "--host", "127.0.0.1", "--port", "8765"]`, `WorkingDirectory` = chemin du projet, `RunAtLoad` et `KeepAlive` à `true`, `StandardOutPath`/`StandardErrorPath` vers `~/Library/Logs/strava-forme.log`. `install-service.sh` copie le plist dans `~/Library/LaunchAgents/` puis `launchctl bootstrap gui/$(id -u) ...`; un `uninstall` fait `launchctl bootout`.

- [ ] **Step 6: Écrire le README**

Installation, démarrage manuel, installation du service, où vivent les données, comment changer `FALLBACK_FACTOR`, et la limite assumée : pas de push téléphone natif, `ntfy` documenté en option.

- [ ] **Step 7: Vérifier l'ensemble**

Run: `.venv/bin/python -m pytest -q`
Expected: PASS sur toute la suite.

- [ ] **Step 8: Commit**

```bash
git add -A && git commit -m "feat: RPE dialog, notifications and launchd service"
```

---

## Self-review notes

- **Couverture de la spec :** km/temps (Tasks 6, 9), charge sRPE + repli (Task 4), CTL/ATL/TSB (Task 4), ACWR + monotonie/strain (Tasks 4, 7), resssenti Hooper (Task 5), alertes (Task 7), synchro 24 h + bouton (Tasks 3, 8, 11), fenêtre RPE + notification (Task 11), launchd (Task 11), modification de `strava-mcp` (Task 2), dysfonctionnements de l'API Strava (Task 3, Review Focus 5).
- **Écart assumé avec la spec :** l'index de Hooper compte 4 items (sommeil, fatigue, courbatures, stress); l'humeur est suivie séparément. La spec annonçait 5 items : la correction est appliquée ici et signalée.
- **Pas de dépendance à `node`** : les graphiques sont en SVG/JS vanilla, conformément aux contraintes globales.
