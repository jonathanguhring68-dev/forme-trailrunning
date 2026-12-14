# Import COROS Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Importer chaque jour le sommeil, la récupération, la charge et le calendrier COROS dans SQLite, les afficher dans le dashboard et pré-remplir le bien-être sans écraser la saisie manuelle.

**Architecture:** Une CLI Node officielle (`coros-mcp`) est appelée en sous-processus, ses réponses texte sont analysées par des parseurs purs, puis upsertées dans `coros_daily` et `planned_sessions`. La boucle de fond existante reçoit une seconde tâche dédiée à COROS. L'interface ajoute une carte « Récupération COROS », un bouton de synchro et un bandeau d'erreur.

**Tech Stack:** Python 3.14, FastAPI, SQLite, `subprocess`, HTML/JS vanilla, pytest, Node 22 + `coros-mcp` (hors application).

**Spec:** `docs/superpowers/specs/2026-12-14-coros-planning-design.md`

## Global Constraints

- Plan B dépend du plan A (`docs/superpowers/plans/2026-12-14-planning-previsionnel.md`) : `planned_sessions` et sa CRUD existent déjà. Exécuter A avant B.
- `coros-mcp` installé dans `~/.local/node/bin/coros-mcp` (Node 22.24.0). Binaire surchargeable par `COROS_MCP_BIN`.
- L'application **ne se connecte jamais** à COROS en écriture : uniquement `call-tool` en lecture.
- Aucun identifiant COROS dans le dépôt : la session vit dans `~/.coros-mcp-skill-gateway-ts/`.
- Les outils COROS renvoient `{"content":[{"text":"\"…\""}],"isError":false}` : le texte est une **chaîne JSON encodée deux fois**. Le décodeur doit faire `json.loads` sur `content[0]["text"]`.
- Fixtures de test **synthétiques** : jamais les données personnelles réelles (nom, poids, anniversaire, heures de sommeil réelles).
- Toute commande Python est précédée de `chflags -R nohidden .venv`.
- Tests réseau interdits : la fonction d'appel est injectée.
- Interface en français, dates ISO locales, RPE 0-10.
- Branche : `feat/coros-planning` (celle du plan A).
- Commits `feat:` / `fix:`.

## Outils COROS découverts (compte, 2026-12-14)

| Outil | Arguments utiles | Sortie |
|---|---|---|
| `querySleepOverview` | `days` (défaut 7) ou `startDate`/`endDate` `yyyyMMdd` | blocs par jour : score, durées, fenêtre, siestes |
| `querySleepHrv` | `days` max 7, ou plage explicite | section « HRV Assessment » puis une énorme série temporelle à ignorer |
| `queryRestingHeartRate` | `days` | `YYYY-MM-DD: NN bpm` |
| `queryStressLevel` | `days` | moyenne par jour |
| `queryTrainingLoadAssessment` | `days` | short/long/ratio + commentaire |
| `queryRecoveryStatus` | aucun | instantané : pourcentage, niveau, délai |
| `queryFitnessAssessmentOverview` | aucun | instantané : VO2max, allure seuil, prédictions |
| `queryDailyHealthData` | `days` | pas, calories, minutes d'exercice, stress, résumé sommeil |
| `queryTrainingSchedule` | `startDate`/`endDate` `yyyyMMdd` | blocs date : titre, Plan ID, idInPlan, distance, durée, charge TL |
| `queryTrainingPlanDetails` | `planId`, fenêtre ≤ 28 jours | JSON de cours par jour, dont `sportType` (1=course, 2=cyclisme, 5=trail) |
| `queryUserInfo` | aucun | profil (non importé) |

## File Structure

- `strava_forme/coros_source.py` — appel CLI, décodage de l'enveloppe MCP, erreurs typées.
- `strava_forme/coros_parse.py` — parseurs texte purs (une fonction par outil).
- `strava_forme/coros_import.py` — orchestration, upserts `coros_daily` et `planned_sessions`.
- `strava_forme/coros.py` — mapping score de sommeil → note Hooper 1-5 et résumé du jour.
- `strava_forme/autosync.py` — boucle COROS dédiée.
- `strava_forme/db.py` — table `coros_daily` + helpers.
- `strava_forme/state.py`, `strava_forme/app.py`, `strava_forme/static/*` — exposition et interface.
- `scripts/install-coros.sh` — installation Node locale + `coros-mcp` (idempotente).
- `tests/test_coros_source.py`, `tests/test_coros_parse.py`, `tests/test_coros_import.py`, `tests/test_coros_state.py`, `tests/test_autosync.py`, `tests/fixtures/coros/*.txt`.

## Review Focus

- Réponse COROS vide ou « No data » : import qui ne crée pas de ligne fantôme, aucun crash.
- Session COROS supprimée dans COROS : la ligne locale non éditée disparaît ; une ligne éditée localement reste.
- Session éditée localement puis réimportée : l'édition locale gagne.
- Sommeil Hooper déjà saisi : COROS ne l'écrase jamais.
- Session COROS sans durée : charge COROS (TL) utilisée, sinon 0 ; jamais de division par zéro.
- Deux séances COROS le même jour : deux lignes, charges additionnées dans le résumé.

---

### Task 1: Appel CLI et décodage des réponses

**Files:**
- Create: `strava_forme/coros_source.py`
- Create: `scripts/install-coros.sh`
- Test: `tests/test_coros_source.py`

**Interfaces:**
- Consumes: binaire `coros-mcp`.
- Produces:
  - `class CorosError(RuntimeError)`
  - `call_tool(tool: str, arguments: dict | None = None, *, binary: str | None = None, timeout: float = 90.0, runner=subprocess.run) -> str` — retourne le texte décodé, lève `CorosError` sur échec.
  - `COROS_MCP_BIN` (env, défaut `~/.local/node/bin/coros-mcp`).

- [ ] **Step 1: Write the failing tests**

```python
import json
import subprocess

import pytest

from strava_forme import coros_source


def _completed(stdout: str, returncode: int = 0):
    return subprocess.CompletedProcess(args=[], returncode=returncode, stdout=stdout, stderr="")


def test_call_tool_unwraps_double_encoded_text():
    payload = {
        "content": [{"type": "text", "text": json.dumps("Sleep Overview\n========\n\n2026-12-14\nSleep Score: 80")}],
        "isError": False,
    }
    calls = []

    def runner(command, **kwargs):
        calls.append(command)
        return _completed(json.dumps(payload))

    text = coros_source.call_tool("querySleepOverview", {"days": 1}, runner=runner)

    assert text.startswith("Sleep Overview")
    assert calls[0][:4] == [coros_source.COROS_MCP_BIN, "call-tool", "--tool", "querySleepOverview"]
    assert json.loads(calls[0][calls[0].index("--arguments-json") + 1]) == {"days": 1}


def test_call_tool_raises_on_api_error_text():
    payload = {"content": [{"type": "text", "text": json.dumps("COROS API error: bad range")}], "isError": False}

    def runner(command, **kwargs):
        return _completed(json.dumps(payload))

    with pytest.raises(coros_source.CorosError, match="bad range"):
        coros_source.call_tool("queryTrainingSchedule", {}, runner=runner)


def test_call_tool_raises_on_process_failure_and_bad_json():
    def failing(command, **kwargs):
        return _completed("", returncode=2)

    with pytest.raises(coros_source.CorosError):
        coros_source.call_tool("queryUserInfo", {}, runner=failing)

    def garbage(command, **kwargs):
        return _completed("not json")

    with pytest.raises(coros_source.CorosError):
        coros_source.call_tool("queryUserInfo", {}, runner=garbage)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `chflags -R nohidden .venv && .venv/bin/python -m pytest tests/test_coros_source.py -q`
Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Implement `coros_source.py`**

Décodage exact :
1. `subprocess.run(command, capture_output=True, text=True, timeout=timeout)` ; `check=False`.
2. `returncode != 0` ou `stdout` vide ⇒ `CorosError` avec `stderr` tronqué.
3. `json.loads(stdout)` puis `payload["isError"] is True` ⇒ `CorosError`.
4. `text = payload["content"][0]["text"]` ; si `text` commence par `"`, `text = json.loads(text)`.
5. `text.startswith("COROS API error:")` ⇒ `CorosError(text)`.

- [ ] **Step 4: Write `scripts/install-coros.sh`**

Script idempotent : détecte `~/.local/node/bin/node`, sinon télécharge `node-v22.24.0-darwin-arm64.tar.gz` (ou `x64` selon `uname -m`), vérifie le SHA-256 publié, extrait dans `~/.local/node`, puis `npm install -g coros-mcp`. Affiche ensuite les commandes `login-start` / `login-finish`. Ne modifie pas `~/.zshrc` (le service utilise le chemin absolu).

- [ ] **Step 5: Run tests to verify they pass**

Run: `chflags -R nohidden .venv && .venv/bin/python -m pytest tests/test_coros_source.py -q`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add strava_forme/coros_source.py scripts/install-coros.sh tests/test_coros_source.py
git commit -m "feat: COROS MCP subprocess client"
```

---

### Task 2: Parseurs texte

**Files:**
- Create: `strava_forme/coros_parse.py`
- Create: `tests/fixtures/coros/*.txt` (fixtures synthétiques)
- Test: `tests/test_coros_parse.py`

**Interfaces:**
- Consumes: texte décodé de `call_tool`.
- Produces:
  - `parse_duration(value: str) -> int | None` (`9h 18min`, `1h 21min`, `57:00`, `1:22:00` → secondes).
  - `parse_sleep_overview(text) -> list[dict]` clés `day, score, total_s, deep_s, light_s, rem_s, awake_s, naps_s, window, awake_count`.
  - `parse_hrv(text) -> list[dict]` clés `day, hrv, range_low, range_high, baseline` (ignore la série temporelle).
  - `parse_resting_hr(text) -> list[dict]` clés `day, bpm`.
  - `parse_stress(text) -> list[dict]` clés `day, stress`.
  - `parse_training_load(text) -> list[dict]` clés `day, short_load, long_load, ratio, comment`.
  - `parse_recovery(text) -> dict` clés `recovery_pct, level, full_recovery_s`.
  - `parse_fitness(text) -> dict` clés `vo2max, threshold_pace, predictions` (dict texte).
  - `parse_health(text) -> list[dict]` clés `day, steps, calories, exercise_s`.
  - `parse_schedule(text) -> list[dict]` clés `day, name, plan_id, id_in_plan, distance_m, duration_s, planned_load`.
  - `parse_plan_sports(text) -> dict[str, str]` date → sport Strava (`Run`/`Ride`/`TrailRun`/`Autre`).

- [ ] **Step 1: Create synthetic fixtures**

Créer un fichier par sortie avec **les mêmes libellés** que COROS mais des valeurs inventées, par exemple `tests/fixtures/coros/sleep_overview.txt` :

```text
Sleep Overview
========================
Note: each record below is dated by its wake-up day.

2026-12-12
Sleep Score: 80
Daily Sleep: 8h 00min (incl. naps)
Main Sleep (asleep): 8h 00min
Main Sleep Period (incl. awake): 8h 30min
Deep Sleep Ratio: 20%
Light Sleep Ratio: 50%
REM Ratio: 20%
Awake Ratio: 10%
Awake Time: 30 min
Awake Count (>5 min): 2
Main Sleep Window: 2026-12-12 00:00 - 2026-12-12 08:30
Naps Total: 0 min
```

Idem pour `hrv.txt` (section Assessment + début de série temporelle), `resting_hr.txt`, `stress.txt`, `training_load.txt`, `recovery.txt`, `fitness.txt`, `health.txt`, `schedule.txt`, `plan_details.txt`.

- [ ] **Step 2: Write the failing tests**

```python
from pathlib import Path

from strava_forme import coros_parse

FIXTURES = Path(__file__).parent / "fixtures" / "coros"


def _read(name):
    return (FIXTURES / name).read_text()


def test_parse_duration_formats():
    assert coros_parse.parse_duration("9h 18min") == 9 * 3600 + 18 * 60
    assert coros_parse.parse_duration("30 min") == 1800
    assert coros_parse.parse_duration("57:00") == 57 * 60
    assert coros_parse.parse_duration("1:22:00") == 4920
    assert coros_parse.parse_duration("No data") is None


def test_parse_sleep_overview():
    rows = coros_parse.parse_sleep_overview(_read("sleep_overview.txt"))
    assert rows[0]["day"] == "2026-12-12"
    assert rows[0]["score"] == 80
    assert rows[0]["total_s"] == 8 * 3600
    assert rows[0]["awake_s"] == 30 * 60
    assert rows[0]["naps_s"] == 0


def test_parse_hrv_ignores_time_series():
    rows = coros_parse.parse_hrv(_read("hrv.txt"))
    assert rows[0] == {
        "day": "2026-12-12",
        "hrv": 70.0,
        "range_low": 60.0,
        "range_high": 80.0,
        "baseline": 68.0,
    }
    assert len(rows) == 2


def test_parse_simple_daily_series():
    assert coros_parse.parse_resting_hr(_read("resting_hr.txt"))[0] == {"day": "2026-12-12", "bpm": 50.0}
    assert coros_parse.parse_stress(_read("stress.txt"))[0]["stress"] == 20.0
    load_row = coros_parse.parse_training_load(_read("training_load.txt"))[0]
    assert load_row["short_load"] == 60.0
    assert load_row["ratio"] == 0.6


def test_parse_snapshots():
    recovery = coros_parse.parse_recovery(_read("recovery.txt"))
    assert recovery == {"recovery_pct": 100.0, "level": "Fresh", "full_recovery_s": 0}
    fitness = coros_parse.parse_fitness(_read("fitness.txt"))
    assert fitness["vo2max"] == 55.0
    assert fitness["threshold_pace"] == "4:20 /km"


def test_parse_schedule_and_plan_sports():
    rows = coros_parse.parse_schedule(_read("schedule.txt"))
    assert rows[0] == {
        "day": "2026-12-15",
        "name": "3 x 6' @SV1",
        "plan_id": "463693016610291715",
        "id_in_plan": "307",
        "distance_m": 11680.0,
        "duration_s": 3420,
        "planned_load": 160.0,
    }
    sports = coros_parse.parse_plan_sports(_read("plan_details.txt"))
    assert sports["2026-12-15"] == "Run"
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `chflags -R nohidden .venv && .venv/bin/python -m pytest tests/test_coros_parse.py -q`
Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 4: Implement the parsers**

Règles :
- Découper en blocs par ligne de date `^\d{4}-\d{2}-\d{2}` pour les séries.
- `parse_hrv` s'arrête à la ligne `Sleep HRV Time Series`.
- `parse_schedule` : blocs date, puis `Name`, `Plan ID:`, `idInPlan:`, `Distance: X km`, `Estimated Time:`, `Load: N TL`. Le titre est la ligne immédiatement après la date.
- `parse_plan_sports` : chercher `Day \d+ - YYYY-MM-DD`, puis le `"sportType":N` du JSON de cours qui suit ; mapper `{1: "Run", 2: "Ride", 5: "TrailRun"}`, défaut `"Autre"`.
- Les valeurs absentes restent `None` ; ne jamais lever sur une ligne manquante.

- [ ] **Step 5: Run tests to verify they pass**

Run: `chflags -R nohidden .venv && .venv/bin/python -m pytest tests/test_coros_parse.py -q`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add strava_forme/coros_parse.py tests/fixtures/coros tests/test_coros_parse.py
git commit -m "feat: parse COROS text responses"
```

---

### Task 3: Table `coros_daily` et import des métriques

**Files:**
- Modify: `strava_forme/db.py`
- Create: `strava_forme/coros_import.py`
- Test: `tests/test_coros_import.py`

**Interfaces:**
- Consumes: `coros_source.call_tool`, `coros_parse.*`.
- Produces:
  - table `coros_daily` (colonnes : `day` PK, `sleep_total_s, sleep_score, sleep_deep_s, sleep_light_s, sleep_rem_s, sleep_awake_s, sleep_awake_count, sleep_naps_s, sleep_window, hrv, hrv_baseline, hrv_range_low, hrv_range_high, resting_hr, stress, recovery_pct, recovery_level, recovery_full_s, training_load_short, training_load_long, load_ratio, training_comment, vo2max, threshold_pace, steps, calories, exercise_s, raw_json, fetched_at`).
  - `db.get_coros_day(conn, day: str) -> dict | None`
  - `db.get_coros_days(conn, since_day: str) -> dict[str, dict]`
  - `db.upsert_coros_daily(conn, rows: list[dict], now: str) -> None` (UPSERT par `day`, fusion partielle : ne remplace pas une colonne par `None` si la ligne existante a une valeur).
  - `coros_import.import_metrics(conn, call, today: date, days: int = 7, now: str | None = None) -> dict` (retourne `{"days": n, "errors": [...]}`).

- [ ] **Step 1: Write the failing tests**

```python
from datetime import date

from strava_forme import coros_import, db

NOW = "2026-12-14T10:00:00+00:00"


def _fake_call(name, text):
    def call(tool, arguments=None):
        if tool == name:
            return text
        raise AssertionError(f"unexpected tool {tool}")
    return call


def test_upsert_coros_daily_merges_partial_rows(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    db.init_db(conn)
    db.upsert_coros_daily(conn, [{"day": "2026-12-14", "sleep_score": 80, "hrv": 70.0}], NOW)
    db.upsert_coros_daily(conn, [{"day": "2026-12-14", "resting_hr": 50.0}], NOW)

    row = db.get_coros_day(conn, "2026-12-14")
    assert row["sleep_score"] == 80
    assert row["hrv"] == 70.0
    assert row["resting_hr"] == 50.0
    conn.close()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `chflags -R nohidden .venv && .venv/bin/python -m pytest tests/test_coros_import.py -q`
Expected: FAIL (table absente).

- [ ] **Step 3: Add the schema and helpers**

`CREATE TABLE IF NOT EXISTS coros_daily (...)` dans `SCHEMA`, index sur `day`. L'UPSERT construit dynamiquement la liste des colonnes fournies : `INSERT ... ON CONFLICT(day) DO UPDATE SET col = COALESCE(excluded.col, coros_daily.col)`. `fetched_at` est toujours mis à jour.

- [ ] **Step 4: Implement `import_metrics`**

Appels (dans cet ordre) : `querySleepOverview {"days": days}`, `querySleepHrv {"days": min(days, 7)}`, `queryRestingHeartRate {"days": days}`, `queryStressLevel {"days": days}`, `queryTrainingLoadAssessment {"days": days}`, `queryDailyHealthData {"days": days}`, `queryRecoveryStatus {}`, `queryFitnessAssessmentOverview {}`. Chaque appel est isolé : un `CorosError` est ajouté à `errors` et n'empêche pas les autres. Fusionner les lignes par `day`, ajouter les instantanés (`recovery`, `fitness`) à la ligne `today.isoformat()`. `raw_json` contient un objet `{tool: text}` tronqué à 20 000 caractères par outil.

- [ ] **Step 5: Write the pipeline test**

```python
def test_import_metrics_merges_tools_and_survives_one_failure(tmp_path, monkeypatch):
    conn = db.connect(tmp_path / "test.sqlite")
    db.init_db(conn)
    texts = {
        "querySleepOverview": "Sleep Overview\n========================\n\n2026-12-14\nSleep Score: 80\nDaily Sleep: 8h 00min (incl. naps)\nMain Sleep (asleep): 8h 00min\nDeep Sleep Ratio: 20%\nLight Sleep Ratio: 50%\nREM Ratio: 20%\nAwake Ratio: 10%\nAwake Time: 30 min\nAwake Count (>5 min): 2\nNaps Total: 0 min",
        "queryRestingHeartRate": "Resting Heart Rate\n========================\n\n2026-12-14: 50 bpm",
        "queryRecoveryStatus": "Recovery Status\n========================\n\nRecovery: 100%\nLevel: Fresh\nEstimated Full Recovery: 0h",
    }

    def call(tool, arguments=None):
        if tool in texts:
            return texts[tool]
        raise coros_import.CorosError("not available in test")

    result = coros_import.import_metrics(conn, call, today=date(2026, 12, 14), days=1)

    row = db.get_coros_day(conn, "2026-12-14")
    assert row["sleep_score"] == 80
    assert row["resting_hr"] == 50.0
    assert row["recovery_pct"] == 100.0
    assert result["errors"]
    conn.close()
```

`coros_import.CorosError` est réexporté depuis `coros_source` pour que ce test n'importe pas deux modules.

- [ ] **Step 6: Run tests to verify they pass**

Run: `chflags -R nohidden .venv && .venv/bin/python -m pytest tests/test_coros_import.py -q`
Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add strava_forme/db.py strava_forme/coros_import.py tests/test_coros_import.py
git commit -m "feat: import COROS daily metrics"
```

---

### Task 4: Import du calendrier COROS

**Files:**
- Modify: `strava_forme/coros_import.py`
- Test: `tests/test_coros_import.py`

**Interfaces:**
- Consumes: `parse_schedule`, `parse_plan_sports`, `db.insert/update` de séances, `planned_sessions`.
- Produces: `import_schedule(conn, call, today: date, past_days: int = 60, future_days: int = 30) -> dict` (`{"seen": n, "created": n, "updated": n, "hidden": n, "errors": [...]}`).

Règles :
- fenêtre `today-past_days … today+future_days` ; dates COROS `yyyyMMdd`.
- `external_id = f"{plan_id}:{id_in_plan}"`.
- sport : `parse_plan_sports` sur `queryTrainingPlanDetails` (fenêtre ≤ 28 jours, aujourd'hui → aujourd'hui+27) ; repli `"Run"` si le plan est un plan d'entraînement, `"Autre"` sinon.
- upsert qui **n'écrase jamais** `edited=1` ni `deleted=1` (`ON CONFLICT ... DO UPDATE ... WHERE planned_sessions.edited = 0 AND planned_sessions.deleted = 0`).
- après import, les lignes `source='coros'` de la fenêtre dont `external_id` n'apparaît plus et qui ne sont ni éditées ni supprimées passent `deleted=1`.

- [ ] **Step 1: Write the failing tests**

```python
def test_import_schedule_creates_and_updates(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    db.init_db(conn)
    schedule = (Path(__file__).parent / "fixtures" / "coros" / "schedule.txt").read_text()

    def call(tool, arguments=None):
        if tool == "queryTrainingSchedule":
            return schedule
        if tool == "queryTrainingPlanDetails":
            return (Path(__file__).parent / "fixtures" / "coros" / "plan_details.txt").read_text()
        raise coros_import.CorosError("unexpected")

    result = coros_import.import_schedule(conn, call, today=date(2026, 12, 14))

    row = conn.execute("SELECT * FROM planned_sessions WHERE source='coros'").fetchone()
    assert row["external_id"] == "463693016610291715:307"
    assert row["day"] == "2026-12-15"
    assert row["duration_s"] == 3420
    assert row["planned_load"] == 160.0
    assert row["sport"] == "Run"
    assert result["created"] == 1
    conn.close()


def test_reimport_preserves_local_edit_and_deletion(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    db.init_db(conn)
    schedule = (Path(__file__).parent / "fixtures" / "coros" / "schedule.txt").read_text()

    def call(tool, arguments=None):
        return schedule if tool == "queryTrainingSchedule" else (Path(__file__).parent / "fixtures" / "coros" / "plan_details.txt").read_text()

    coros_import.import_schedule(conn, call, today=date(2026, 12, 14))
    row = conn.execute("SELECT * FROM planned_sessions").fetchone()
    db.update_planned_session(conn, row["id"], {"name": "Ma séance"}, NOW)

    coros_import.import_schedule(conn, call, today=date(2026, 12, 14))
    stored = db.get_planned_session(conn, row["id"])
    assert stored["name"] == "Ma séance"
    assert stored["edited"] == 1
    conn.close()


def test_missing_removed_schedule_row_is_hidden(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    db.init_db(conn)
    now = "2026-12-14T10:00:00+00:00"
    conn.execute(
        "INSERT INTO planned_sessions (source, external_id, day, sport, name, created_at, updated_at) "
        "VALUES ('coros', 'p:1', '2026-12-15', 'Run', 'Ancienne', ?, ?)",
        (now, now),
    )
    conn.commit()

    def call(tool, arguments=None):
        return "Training Schedule\n========================\n"

    result = coros_import.import_schedule(conn, call, today=date(2026, 12, 14))

    assert result["hidden"] == 1
    assert db.get_planned_sessions(conn, "2026-12-14", "2026-12-20") == []
    conn.close()
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `chflags -R nohidden .venv && .venv/bin/python -m pytest tests/test_coros_import.py -q`
Expected: FAIL (`import_schedule` absent).

- [ ] **Step 3: Implement `import_schedule`**

Formatage des dates COROS : `today.strftime("%Y%m%d")`. Un échec de `queryTrainingPlanDetails` n'empêche pas l'import du calendrier ; sports par défaut. Les séances passées restent importées (comparaison prévu/réalisé).

- [ ] **Step 4: Run tests to verify they pass**

Run: `chflags -R nohidden .venv && .venv/bin/python -m pytest tests/test_coros_import.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add strava_forme/coros_import.py tests/test_coros_import.py
git commit -m "feat: import COROS training schedule"
```

---

### Task 5: Fusion bien-être et état

**Files:**
- Create: `strava_forme/coros.py`
- Modify: `strava_forme/state.py`
- Test: `tests/test_coros_state.py`

**Interfaces:**
- Consumes: `db.get_coros_days`, `db.get_coros_day`.
- Produces:
  - `coros.sleep_score_to_hooper(score: float | None) -> int | None` : `<50→1, <65→2, <75→3, <85→4, ≥85→5`, `None` si score absent.
  - `coros.recovery_summary(conn, day: str) -> dict | None` : métriques du jour + `sleep_estimated`.
  - `state.build_state` ajoute `"coros": {"today": dict|None, "synced_at": str|None, "error": str|None}`.
  - Les lignes `wellness` du state portent `sleep_source: "hooper"|"coros"|None`.

- [ ] **Step 1: Write the failing tests**

```python
def test_sleep_score_mapping():
    assert coros.sleep_score_to_hooper(None) is None
    assert coros.sleep_score_to_hooper(49) == 1
    assert coros.sleep_score_to_hooper(64) == 2
    assert coros.sleep_score_to_hooper(74) == 3
    assert coros.sleep_score_to_hooper(84) == 4
    assert coros.sleep_score_to_hooper(85) == 5


def test_state_coros_fills_missing_sleep_only(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    _seed(conn)
    db.upsert_coros_daily(
        conn,
        [{"day": TODAY, "sleep_score": 80, "hrv": 70.0, "resting_hr": 50.0}],
        "2026-12-10T10:00:00Z",
    )
    db.upsert_wellness(conn, TODAY, {"fatigue": 3}, "2026-12-10T10:00:00Z")

    st = state.build_state(conn, today=TODAY)

    today_row = next(row for row in st["wellness"] if row["day"] == TODAY)
    assert today_row["sleep"] == 4
    assert today_row["sleep_source"] == "coros"
    assert st["coros"]["today"]["hrv"] == 70.0
    conn.close()


def test_state_coros_never_overrides_hooper_sleep(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    _seed(conn)
    db.upsert_coros_daily(conn, [{"day": TODAY, "sleep_score": 90}], "now")
    db.upsert_wellness(conn, TODAY, {"sleep": 2}, "now")

    st = state.build_state(conn, today=TODAY)

    today_row = next(row for row in st["wellness"] if row["day"] == TODAY)
    assert today_row["sleep"] == 2
    assert today_row["sleep_source"] == "hooper"
    conn.close()
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `chflags -R nohidden .venv && .venv/bin/python -m pytest tests/test_coros_state.py -q`
Expected: FAIL.

- [ ] **Step 3: Implement the merge**

Dans `state.build_state`, charger `coros_rows = db.get_coros_days(conn, since_day)` avant `wellness.wellness_series`. Pour chaque ligne de `wellness_rows` : si `sleep` est `None` et que `coros_rows[day]["sleep_score"]` existe, injecter la note estimée et `sleep_source="coros"` ; sinon `sleep_source="hooper"` si une valeur existe, sinon `None`. Ne pas modifier la base : la fusion est une vue.

`coros` du state : ligne du jour, `synced_at = db.get_state(conn, "coros_last_sync")`, `error = db.get_state(conn, "coros_last_error")`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `chflags -R nohidden .venv && .venv/bin/python -m pytest tests/test_coros_state.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add strava_forme/coros.py strava_forme/state.py tests/test_coros_state.py
git commit -m "feat: merge COROS sleep into wellness state"
```

---

### Task 6: API et synchronisation de fond

**Files:**
- Modify: `strava_forme/app.py`
- Modify: `strava_forme/autosync.py`
- Test: `tests/test_api.py`, `tests/test_autosync.py`

**Interfaces:**
- Consumes: `coros_import.import_metrics`, `coros_import.import_schedule`.
- Produces:
  - `POST /api/coros/sync` → `{"ok": bool, "metrics": dict, "schedule": dict, "synced_at": str|None, "error": str|None}` ; `502` si l'import lève.
  - `coros_import.import_all(conn, call, today: date) -> dict` : métriques + calendrier, met à jour `coros_last_sync` et `coros_last_error`.
  - `autosync.run_coros(interval_s, import_fn, sleep=asyncio.sleep)` : boucle 24 h, même logique de délai que `run`.
  - `app.state.coros_call` injectable (défaut `coros_source.call_tool`), `app.state.coros_sync_task`.

- [ ] **Step 1: Write the failing tests**

```python
def test_coros_sync_endpoint(env):
    client, _db_path = env

    def fake_call(tool, arguments=None):
        if tool == "queryRecoveryStatus":
            return "Recovery Status\n========================\n\nRecovery: 90%\nLevel: Good\nEstimated Full Recovery: 4h"
        raise coros_source.CorosError("not in test")

    app.state.coros_call = fake_call

    response = client.post("/api/coros/sync")

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["synced_at"] is not None
    assert app.state.coros_sync_task is None  # désactivé dans les tests


def test_coros_sync_endpoint_reports_failure(env):
    client, _db_path = env

    def failing(tool, arguments=None):
        raise coros_source.CorosError("session expired")

    app.state.coros_call = failing

    response = client.post("/api/coros/sync")

    assert response.status_code == 200
    assert response.json()["ok"] is False
    assert "session expired" in response.json()["error"]
```

Dans `tests/test_autosync.py` :

```python
def test_run_coros_waits_then_imports(monkeypatch):
    events = []
    delays = []

    async def fake_sleep(seconds):
        delays.append(seconds)

    def fake_import():
        events.append("import")
        return {"ok": True}

    monkeypatch.setattr(autosync.db, "get_state", lambda conn, key: "2026-12-14T10:00:00+00:00")
    monkeypatch.setattr(autosync.db, "connect", lambda: _FakeConn())

    import asyncio
    asyncio.run(_run_once(autosync.run_coros, 3600, fake_import, fake_sleep))
    assert events == ["import"]
    assert delays[0] > 0
```

`_run_once` et `_FakeConn` sont de petits helpers de test à écrire dans le fichier (la boucle est infinie : `fake_import` lève `asyncio.CancelledError` après le premier import, ou le test annule la tâche).

- [ ] **Step 2: Run tests to verify they fail**

Run: `chflags -R nohidden .venv && .venv/bin/python -m pytest tests/test_api.py tests/test_autosync.py -q`
Expected: FAIL.

- [ ] **Step 3: Implement `import_all` and the endpoint**

`import_all` appelle `import_metrics` puis `import_schedule`, combine les erreurs, écrit `coros_last_sync = now` si au moins un appel a réussi, sinon `coros_last_error`. `POST /api/coros/sync` exécute `import_all` dans `asyncio.to_thread` pour ne pas bloquer la boucle (les appels CLI sont synchrones), avec `app.state.coros_call`.

- [ ] **Step 4: Implement `run_coros` and lifespan wiring**

`run_coros` copie la structure de `run` : lecture `coros_last_sync`, `sleep(next_delay(...))`, import, backoff d'un intervalle sur erreur, connexion courte. Dans `lifespan`, si `config.coros_sync_enabled()` (env `STRAVA_FORME_COROS_SYNC=0` pour désactiver), créer `app.state.coros_sync_task = asyncio.create_task(autosync.run_coros(config.SYNC_INTERVAL_S, ...))` ; l'annuler au shutdown comme l'autre tâche.

- [ ] **Step 5: Run tests to verify they pass**

Run: `chflags -R nohidden .venv && .venv/bin/python -m pytest tests/test_api.py tests/test_autosync.py -q`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add strava_forme/app.py strava_forme/autosync.py tests/test_api.py tests/test_autosync.py
git commit -m "feat: COROS sync endpoint and background loop"
```

---

### Task 7: Interface récupération et synchro

**Files:**
- Modify: `strava_forme/static/index.html`
- Modify: `strava_forme/static/app.js`
- Modify: `strava_forme/static/styles.css`
- Test: `tests/test_api.py`

**Interfaces:**
- Consumes: `state.coros`, `state.wellness[].sleep_source`, `POST /api/coros/sync`.
- Produces: ids `coros-recovery`, `coros-sync`, `coros-status`, `coros-banner` ; fonctions `renderCoros(state)`, `syncCoros()`.

- [ ] **Step 1: Write the failing markup test**

```python
def test_index_exposes_coros_recovery_card():
    html = TestClient(app).get("/").text
    for element_id in ('id="coros-recovery"', 'id="coros-sync"', 'id="coros-status"', 'id="coros-banner"'):
        assert element_id in html
    assert "Récupération COROS" in html
```

- [ ] **Step 2: Run test to verify it fails**

Run: `chflags -R nohidden .venv && .venv/bin/python -m pytest tests/test_api.py::test_index_exposes_coros_recovery_card -q`
Expected: FAIL.

- [ ] **Step 3: Add the card**

Section au-dessus du questionnaire bien-être : « Récupération COROS », valeurs sommeil (durée + score), HRV, FC de repos, stress, charge courte/longue, statut de récupération, VO2max. Si aucune donnée : « Aucune donnée COROS — synchronise ». Bouton `#coros-sync` et texte `#coros-status` (« Jamais synchronisé », date, ou erreur). `#coros-banner` en `role="alert"` quand `state.coros.error` est présent, avec le message « Session COROS expirée : relance `coros-mcp login-start` ».

- [ ] **Step 4: Show provenance in the wellness form**

Dans `applyDetail` et à l'ouverture du dialogue, si la ligne de bien-être du jour a `sleep_source === "coros"` et que le champ sommeil est vide, présélectionner la valeur estimée et afficher « Sommeil estimé depuis COROS ». Ne jamais écraser un choix déjà fait par l'utilisateur.

- [ ] **Step 5: Wire the sync button**

`syncCoros()` : désactive le bouton, `POST /api/coros/sync`, met à jour le statut, recharge `/api/state` et `/api/planning` (le calendrier a pu changer), réactive le bouton. Affiche l'erreur sans bloquer le reste du dashboard.

- [ ] **Step 6: Run tests and syntax check**

Run: `chflags -R nohidden .venv && .venv/bin/python -m pytest tests/test_api.py -q`
Run: `jsc -e "checkSyntax('strava_forme/static/app.js')"` (chemin complet).
Expected: PASS puis `SYNTAX_OK`.

- [ ] **Step 7: Commit**

```bash
git add strava_forme/static/index.html strava_forme/static/app.js strava_forme/static/styles.css tests/test_api.py
git commit -m "feat: COROS recovery card and sync button"
```

---

### Task 8: Vérification réelle, import initial et documentation

**Files:**
- Modify: `README.md`
- Create: `scripts/coros-backfill.py`
- No source change expected; corriger en avant si une vérification échoue.

- [ ] **Step 1: Run the full suite**

Run: `chflags -R nohidden .venv && .venv/bin/python -m pytest -q`
Expected: PASS.

- [ ] **Step 2: Write the backfill CLI**

`scripts/coros-backfill.py` : `--days 30` par défaut, appelle `coros_import.import_all` avec la vraie CLI sur une connexion `db.connect()`, affiche le nombre de jours et de séances importés. Refuse de tourner si `STRAVA_FORME_COROS_SYNC=0` n'est pas défini ? Non : le script est manuel, il ignore ce drapeau. Il doit fermer la connexion.

- [ ] **Step 3: Backfill the live database with the service stopped**

```bash
launchctl bootout "gui/$(id -u)/com.jonathanguhring.stravaforme" 2>/dev/null || true
chflags -R nohidden .venv
.venv/bin/python scripts/coros-backfill.py --days 30
scripts/install-service.sh
```

Expected: au moins 7 jours de métriques, les séances du calendrier COROS (passées et futures), service relancé.

- [ ] **Step 4: Verify the live API**

`GET /api/state` : `coros.today` non nul, `coros.error` nul, `wellness` du jour avec `sleep_source` renseigné. `GET /api/planning` : séances `source='coros'` présentes, badges corrects, charges TL. `POST /api/coros/sync` : `ok=true` et compteurs.

- [ ] **Step 5: Verify the UI in headless Chrome**

Charger `http://127.0.0.1:8765/`, vérifier : carte « Récupération COROS » remplie, statut de synchro, séances COROS dans les deux vues, ligne « CTL prévu (planning) », et aucun bandeau d'erreur. Tester une édition locale d'une séance COROS, resynchroniser, vérifier que l'édition survit.

- [ ] **Step 6: Verify graceful degradation**

`STRAVA_FORME_COROS_SYNC=0` : aucune tâche COROS au démarrage, le reste fonctionne. Simuler une session expirée (binaire bidon via `COROS_MCP_BIN`) : bandeau d'erreur, dashboard intact, Strava continue.

- [ ] **Step 7: Document**

Dans `README.md` : installation `scripts/install-coros.sh`, connexion, variables `COROS_MCP_BIN` et `STRAVA_FORME_COROS_SYNC`, backfill, interprétation de la carte récupération, provenance du sommeil, limites (texte COROS, session à renouveler).

- [ ] **Step 8: Commit and push**

```bash
git add README.md scripts/coros-backfill.py
git commit -m "docs: COROS setup and backfill"
git push origin feat/coros-planning
```

---

## Self-Review

- **Spec coverage :** architecture CLI (tâche 1), découverte documentée (en-tête + parseurs tâche 2), stockage `coros_daily` et `planned_sessions` (tâches 3, 4), fusion bien-être (5), projection planning (plan A + tâche 5), interface récupération (7), synchro 24 h et API (6), tests/vérification (8), édition locale des séances COROS (4, 8), sparadrap session expirée (6, 7, 8), documentation (8).
- **Cohérence des types :** `call_tool` retourne `str` partout ; les parseurs retournent des listes de dicts aux clés listées ; `import_metrics`/`import_schedule`/`import_all` retournent des dicts avec `errors` ; `state.coros.today` est la ligne `coros_daily` sérialisée.
- **Review Focus couvert :** réponses vides (tests parseurs + import tolérant), suppression/édition COROS (tests tâche 4), sommeil Hooper prioritaire (test tâche 5), séance sans durée (test tâche 4 + plan A), deux séances le même jour (test tâche 4 + plan A).
- **Proportion :** signatures, formats et assertions ; pas de corps de parseur recopié.
