# Strava Forme v2 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Show km/D+/durée et le tracé dans la fenêtre RPE, permettre de noter n'importe quelle sortie, ajouter les périodes 1 semaine / 1 mois / 1 an, plafonner les relances à 7 et resynchroniser toutes les 24 h.

**Architecture:** Une colonne `summary_polyline` stocke le tracé Strava ; un endpoint de détail décode le tracé à la demande (jamais dans `/api/state`). La page calcule les agrégats jour/mois à partir des activités déjà chargées. Une tâche asyncio dans le `lifespan` réutilise `sync.sync` pour la synchro 24 h.

**Tech Stack:** Python 3.14, FastAPI, SQLite, JS vanilla + SVG maison, launchd. Aucun CDN, aucun node requis.

**Spec:** `docs/superpowers/specs/2026-12-13-strava-forme-v2-design.md`

## Global Constraints

- Python 3.14, FastAPI, SQLite, page HTML/JS servie localement ; aucune ressource chargée depuis un CDN.
- Tous les sports comptent dans la charge et les volumes ; ne pas modifier le modèle de charge ni les seuils d'alerte.
- `pending` = sorties non notées de plus de 20 min (`MIN_RPE_DURATION_S = 1200`) dans les 7 derniers jours, plafonnées aux 7 plus récentes.
- `feedback` et `wellness_day` sont la source de vérité locale : un resync ne les touche jamais.
- La migration SQLite est additive et idempotente (`init_db` rejouable sur une base v1).
- Les 90 tests existants doivent rester verts ; toute la copie visible est en français.
- Le projet doit tourner sans `uv` ni `node` ; le service macOS reste `com.jonathanguhring.stravaforme`.
- Chemin du projet avec espace : toujours citer `"/Users/jonathanguhring/Documents/Projet par défaut/strava-forme"`.

## Review Focus

- Sortie sans GPS (tapis, muscu, rameur) : `route` vaut `null` et la fenêtre affiche un message, jamais une carte vide ou déformée. (Task 3 + Task 5)
- Polyline tronquée ou illisible : le décodeur ne lève pas et ne boucle pas ; `route` vaut `null`. (Task 2)
- Base v1 existante mise à jour sur place : colonne ajoutée, lignes et feedback intacts, `init_db` rejouable. (Task 1)
- Plus de 7 sorties non notées : seules les 7 plus récentes sont relancées, les autres restent notables par le tableau et `?rpe=`. (Task 3)
- Strava injoignable pendant la synchro auto : la boucle journalise, attend avant de réessayer et ne bloque ni le service ni la synchro manuelle. (Task 4)

---

### Task 1: Persister les tracés Strava

**Files:**
- Modify: `strava_forme/db.py` (SCHEMA, `_ACTIVITY_COLUMNS`, upsert, `init_db`)
- Modify: `strava_forme/strava_source.py` (`ActivityRow`, `to_row`)
- Test: `tests/test_db.py`, `tests/test_sync.py`
- Modify test helpers: `tests/test_db.py:6-23`, `tests/test_api.py:11-28`, `tests/test_state.py:8-25`

**Interfaces:**
- Consumes: rien de nouveau.
- Produces: colonne `activities.summary_polyline TEXT` ; `ActivityRow.summary_polyline: str | None = None` (dernier champ, avec défaut) ; `to_row` renseigne la valeur.

- [ ] **Step 1: Write the failing migration test in `tests/test_db.py`**

```python
def test_init_db_migrates_existing_activities_table(tmp_path):
    conn = db.connect(tmp_path / "old.sqlite")
    conn.executescript(
        """
        CREATE TABLE activities (
          id INTEGER PRIMARY KEY, day TEXT NOT NULL, start_date TEXT NOT NULL,
          start_date_local TEXT NOT NULL, name TEXT, sport TEXT NOT NULL,
          distance_m REAL NOT NULL DEFAULT 0,
          moving_time_s INTEGER NOT NULL DEFAULT 0,
          elapsed_time_s INTEGER NOT NULL DEFAULT 0,
          elevation_m REAL NOT NULL DEFAULT 0,
          suffer_score INTEGER, average_hr REAL, raw_json TEXT);
        """
    )
    conn.execute(
        "INSERT INTO activities (id, day, start_date, start_date_local, sport) "
        "VALUES (1, '2026-12-09', 'a', 'b', 'Run')"
    )
    conn.commit()

    db.init_db(conn)
    db.init_db(conn)  # idempotent

    columns = {row["name"] for row in conn.execute("PRAGMA table_info(activities)")}
    assert "summary_polyline" in columns
    assert conn.execute("SELECT COUNT(*) FROM activities").fetchone()[0] == 1
    conn.close()
```

- [ ] **Step 2: Run it to verify it fails**

Run: `chflags -R nohidden .venv && .venv/bin/python -m pytest tests/test_db.py::test_init_db_migrates_existing_activities_table -v`
Expected: FAIL, `assert 'summary_polyline' in columns`.

- [ ] **Step 3: Add the column and the migration in `db.py`**

- `SCHEMA`: `activities` gagne `summary_polyline TEXT` avant `raw_json`.
- `_ACTIVITY_COLUMNS` et `_UPSERT_ACTIVITY_SQL` gagnent `summary_polyline` (insert et `DO UPDATE SET summary_polyline=excluded.summary_polyline`).
- `init_db` :

```python
def _migrate(conn: sqlite3.Connection) -> None:
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(activities)")}
    if "summary_polyline" not in columns:
        conn.execute("ALTER TABLE activities ADD COLUMN summary_polyline TEXT")


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    _migrate(conn)
    conn.commit()
```

- [ ] **Step 4: Run the migration test and the existing db tests**

Run: `.venv/bin/python -m pytest tests/test_db.py -v`
Expected: PASS (les tests existants échouent encore si les helpers n'ont pas la clé : voir Step 7).

- [ ] **Step 5: Write the failing tests for storage and mapping**

Dans `tests/test_db.py`, ajouter `"summary_polyline": None` au dict `_activity`, puis :

```python
def test_upsert_activities_stores_summary_polyline(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    db.init_db(conn)
    db.upsert_activities(conn, [_activity(1, summary_polyline="_p~iF~ps|U")])
    got = conn.execute(
        "SELECT summary_polyline FROM activities WHERE id = 1"
    ).fetchone()[0]
    assert got == "_p~iF~ps|U"
    conn.close()
```

Dans `tests/test_sync.py`, ajouter :

```python
def test_to_row_reads_summary_polyline():
    from strava_mcp.models import PolylineMap

    activity = _summary(1, datetime(2026, 12, 9, 8, 0, tzinfo=timezone.utc))
    activity.map = PolylineMap(id="m1", summary_polyline="_p~iF~ps|U")
    assert to_row(activity).summary_polyline == "_p~iF~ps|U"


def test_to_row_without_map_has_no_polyline():
    activity = _summary(1, datetime(2026, 12, 9, 8, 0, tzinfo=timezone.utc))
    assert to_row(activity).summary_polyline is None


def test_sync_stores_summary_polyline(tmp_path):
    conn = _connection(tmp_path)

    async def fake_fetch(after):
        return [_row(1, summary_polyline="_p~iF~ps|U")]

    asyncio.run(sync(conn, fetch=fake_fetch))
    got = conn.execute(
        "SELECT summary_polyline FROM activities WHERE id = 1"
    ).fetchone()[0]
    assert got == "_p~iF~ps|U"
    conn.close()
```

- [ ] **Step 6: Run the new tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_db.py::test_upsert_activities_stores_summary_polyline tests/test_sync.py::test_to_row_reads_summary_polyline tests/test_sync.py::test_sync_stores_summary_polyline -v`
Expected: FAIL (`ActivityRow` sans champ, colonne absente).

- [ ] **Step 7: Implement in `strava_source.py` and align helpers**

- `ActivityRow` : ajouter `summary_polyline: str | None = None` en **dernier** champ.
- `to_row` :

```python
        summary_polyline=(
            activity.map.summary_polyline if activity.map is not None else None
        ),
```

- Ajouter `"summary_polyline": None` aux dicts `_activity` de `tests/test_db.py`, `tests/test_api.py` et `tests/test_state.py` (l'upsert nommé exige la clé).

- [ ] **Step 8: Run the full suite**

Run: `chflags -R nohidden .venv && .venv/bin/python -m pytest -q`
Expected: PASS, `90 passed` + les 4 nouveaux.

- [ ] **Step 9: Commit**

```bash
git add strava_forme/db.py strava_forme/strava_source.py tests/test_db.py tests/test_sync.py tests/test_api.py tests/test_state.py
git commit -m "feat: store Strava summary polyline in activities"
```

---

### Task 2: Décoder et normaliser un tracé GPS

**Files:**
- Create: `strava_forme/geo.py`
- Test: `tests/test_geo.py`

**Interfaces:**
- Consumes: rien.
- Produces:
  - `decode_polyline(encoded: str) -> list[tuple[float, float]]` (lat, lon).
  - `downsample(points: list[tuple[float, float]], limit: int = 300) -> list[tuple[float, float]]` ; `[]` si moins de 2 points distincts.
  - `route_points(encoded: str | None, limit: int = 300) -> list[list[float]] | None` ; `None` si vide/dégénéré.

- [ ] **Step 1: Write the failing tests in `tests/test_geo.py`**

```python
import pytest

from strava_forme import geo

GOOGLE_EXAMPLE = "_p~iF~ps|U_ulLnnqC_mqNvxq`@"


def test_decode_polyline_google_example():
    assert geo.decode_polyline(GOOGLE_EXAMPLE) == pytest.approx(
        [(38.5, -120.2), (40.7, -120.95), (43.252, -126.453)]
    )


def test_decode_polyline_empty_is_empty():
    assert geo.decode_polyline("") == []


def test_decode_polyline_truncated_does_not_raise():
    assert isinstance(geo.decode_polyline("_p~iF~ps|U_ulLnnqC_mqN"), list)
    assert geo.decode_polyline("_") == []


def test_downsample_keeps_first_and_last_and_caps():
    points = [(45.0 + i * 1e-4, 5.0) for i in range(1000)]
    out = geo.downsample(points, 300)
    assert len(out) == 300
    assert out[0] == points[0]
    assert out[-1] == points[-1]
    assert geo.downsample(points, 2000) == points


def test_downsample_degenerate_is_empty():
    assert geo.downsample([(45.0, 5.0), (45.0, 5.0)]) == []
    assert geo.downsample([]) == []


def test_route_points_none_and_degenerate():
    assert geo.route_points(None) is None
    assert geo.route_points("") is None
    assert geo.route_points(GOOGLE_EXAMPLE) == [
        [38.5, -120.2],
        [40.7, -120.95],
        [43.252, -126.453],
    ]
```

- [ ] **Step 2: Run to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_geo.py -v`
Expected: FAIL, `ModuleNotFoundError: strava_forme.geo`.

- [ ] **Step 3: Implement `geo.py`**

Décodeur standard Google polyline, tolérant aux chaînes tronquées : si `index >= len(encoded)` pendant une lecture de bloc, retourner les points déjà lus (pas d'exception). `downsample` :

```python
def downsample(points, limit=300):
    if len(set(points)) < 2:
        return []
    if len(points) <= limit:
        return list(points)
    step = (len(points) - 1) / (limit - 1)
    picked = [points[round(i * step)] for i in range(limit)]
    picked[-1] = points[-1]
    return picked
```

`route_points` décode puis renvoie `[[lat, lon], ...]` ou `None` si `downsample` renvoie `[]`.

- [ ] **Step 4: Run tests**

Run: `.venv/bin/python -m pytest tests/test_geo.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add strava_forme/geo.py tests/test_geo.py
git commit -m "feat: decode Strava polylines into route points"
```

---

### Task 3: Note par activité, plafond de 7 et endpoint de détail

**Files:**
- Modify: `strava_forme/db.py` (`get_activity`, `get_wellness_day`)
- Modify: `strava_forme/state.py` (`_activity_dict`, `pending`, `build_activity_detail`)
- Modify: `strava_forme/config.py` (`PENDING_MAX`)
- Modify: `strava_forme/app.py` (route détail)
- Test: `tests/test_state.py`, `tests/test_api.py`, `tests/test_db.py`

**Interfaces:**
- Consumes: `geo.route_points` (Task 2), `activities.summary_polyline` (Task 1).
- Produces:
  - `db.get_activity(conn, activity_id) -> sqlite3.Row | None`
  - `db.get_wellness_day(conn, day) -> dict | None`
  - `state.build_activity_detail(conn, activity_id) -> dict | None` avec clés `activity`, `wellness`, `route`.
  - `GET /api/activities/{activity_id}` → 200 avec ce dict, 404 sinon.
  - `state.pending` ≤ 7 ; `state.activities[].note` exposé.

- [ ] **Step 1: Write the failing state tests**

```python
def test_pending_is_capped_to_seven_newest(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    db.init_db(conn)
    rows = [
        _activity(
            i,
            day="2026-12-10",
            start_date_local=f"2026-12-10T{7 + i:02d}:00:00+01:00",
            moving_time_s=1800,
        )
        for i in range(1, 10)
    ]
    db.upsert_activities(conn, rows)

    st = state.build_state(conn, days=30, today=TODAY)

    assert [a["id"] for a in st["pending"]] == [9, 8, 7, 6, 5, 4, 3]
    conn.close()


def test_activity_dict_exposes_feedback_note(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    _seed(conn)
    db.upsert_feedback(conn, 1, 5, "jambes lourdes", "2026-12-10T10:00:00Z")

    st = state.build_state(conn, days=45, today=TODAY)

    activity = next(a for a in st["activities"] if a["id"] == 1)
    assert activity["rpe"] == 5
    assert activity["note"] == "jambes lourdes"
    conn.close()


def test_build_activity_detail_returns_activity_wellness_and_route(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    db.init_db(conn)
    db.upsert_activities(
        conn,
        [_activity(1, summary_polyline="_p~iF~ps|U_ulLnnqC_mqNvxq`@")],
    )
    db.upsert_feedback(conn, 1, 6, "ok", "2026-12-10T10:00:00Z")
    db.upsert_wellness(
        conn,
        "2026-12-10",
        {"sleep": 3, "fatigue": 2, "soreness": 1, "stress": 2, "mood": 4, "note": "fin"},
        "2026-12-10T10:00:00Z",
    )

    detail = state.build_activity_detail(conn, 1)

    assert detail["activity"]["id"] == 1
    assert detail["activity"]["rpe"] == 6
    assert detail["activity"]["note"] == "ok"
    assert detail["wellness"]["sleep"] == 3
    assert detail["wellness"]["note"] == "fin"
    assert detail["route"][0] == [38.5, -120.2]
    assert state.build_activity_detail(conn, 999) is None
    conn.close()
```

- [ ] **Step 2: Run to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_state.py -k "capped or note or detail" -v`
Expected: FAIL (`PENDING_MAX`/`build_activity_detail` absent).

- [ ] **Step 3: Implement state/config/db**

- `config.py` : `PENDING_MAX = 7`.
- `state.py` :
  - dans `per_activity[id]`, ajouter `"note": entry["note"] if entry is not None else None` ;
  - `_activity_dict` ajoute `"note": meta["note"]` ;
  - après le tri de `pending`, `pending = pending[: config.PENDING_MAX]` ;
  - `build_activity_detail` : lire la ligne, `load.daily_loads([activity], feedback, fallback_factor=config.FALLBACK_FACTOR)`, construire le `meta` avec `load/source/rated/rpe/note` puis `_activity_dict`, `wellness` limité aux clés `sleep/fatigue/soreness/stress/mood/note` (ou `None`), `route = geo.route_points(activity["summary_polyline"])`.
- `db.py` : getters ci-dessus (`SELECT * FROM activities WHERE id = ?` ; `SELECT ... FROM wellness_day WHERE day = ?`).

- [ ] **Step 4: Run state tests**

Run: `.venv/bin/python -m pytest tests/test_state.py -v`
Expected: PASS.

- [ ] **Step 5: Write the failing API tests in `tests/test_api.py`**

```python
def test_get_activity_detail_returns_route_and_feedback(env):
    client, db_path = env
    _seed(db_path, [_activity(1, summary_polyline="_p~iF~ps|U_ulLnnqC_mqNvxq`@")])

    body = client.get("/api/activities/1").json()
    assert body["activity"]["distance_km"] == 5.0
    assert body["activity"]["rpe"] is None
    assert body["wellness"] is None
    assert body["route"] == [[38.5, -120.2], [40.7, -120.95], [43.252, -126.453]]

    client.post(
        "/api/feedback",
        json={"activity_id": 1, "rpe": 6, "sleep": 3, "note": "ok"},
    )
    body = client.get("/api/activities/1").json()
    assert body["activity"]["rpe"] == 6
    assert body["activity"]["note"] == "ok"
    assert body["wellness"]["sleep"] == 3


def test_get_activity_detail_without_polyline_has_null_route(env):
    client, db_path = env
    _seed(db_path, [_activity(2)])

    body = client.get("/api/activities/2").json()
    assert body["route"] is None


def test_get_activity_detail_returns_404_for_unknown(env):
    client, _db_path = env
    assert client.get("/api/activities/999").status_code == 404
```

- [ ] **Step 6: Run to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_api.py -k activity_detail -v`
Expected: FAIL, 404 sur la route absente.

- [ ] **Step 7: Add the route in `app.py`**

```python
@app.get("/api/activities/{activity_id}")
async def get_activity_detail(
    activity_id: int, conn=Depends(get_conn)
) -> dict[str, Any]:
    detail = state.build_activity_detail(conn, activity_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="Activity not found")
    return detail
```

- [ ] **Step 8: Run the full suite**

Run: `chflags -R nohidden .venv && .venv/bin/python -m pytest -q`
Expected: PASS.

- [ ] **Step 9: Commit**

```bash
git add strava_forme/config.py strava_forme/db.py strava_forme/state.py strava_forme/app.py tests/test_state.py tests/test_api.py tests/test_db.py
git commit -m "feat: activity detail endpoint with note, wellness and route"
```

---

### Task 4: Synchro automatique toutes les 24 h

**Files:**
- Create: `strava_forme/autosync.py`
- Create: `tests/conftest.py`
- Create: `tests/test_autosync.py`
- Modify: `strava_forme/config.py`
- Modify: `strava_forme/app.py` (lifespan)
- Test: `tests/test_api.py` (démarrage sans boucle)

**Interfaces:**
- Consumes: `sync.sync`, `db.get_state`, `app.state.sync_fetch`, `app.state.notify`.
- Produces:
  - `config.SYNC_INTERVAL_S: int` (défaut 86400).
  - `config.auto_sync_enabled() -> bool`.
  - `autosync.next_delay(now: datetime, last_sync: str | None, interval_s: float) -> float`.
  - `autosync.run(interval_s: float, fetch=None, on_added=None, sleep=asyncio.sleep) -> None`.
  - `app.state.auto_sync_task` (`asyncio.Task | None`).

- [ ] **Step 1: Create `tests/conftest.py` so tests never sync for real**

```python
import os

# The app starts a background sync when the env flag is absent; tests must not
# call Strava. This runs before any test module imports strava_forme.config.
os.environ["STRAVA_FORME_AUTO_SYNC"] = "0"
```

- [ ] **Step 2: Write the failing `tests/test_autosync.py`**

```python
import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from strava_forme import autosync, db
from strava_forme.strava_source import ActivityRow

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)


def _row(activity_id=1):
    return ActivityRow(
        id=activity_id,
        day="2026-12-13",
        start_date="2026-12-13T08:00:00+00:00",
        start_date_local="2026-12-13T09:00:00+01:00",
        name="Run",
        sport="Run",
        distance_m=5000.0,
        moving_time_s=1500,
        elapsed_time_s=1600,
        elevation_m=50.0,
        suffer_score=42,
        average_hr=145.0,
        summary_polyline=None,
    )


def test_next_delay_without_last_sync_is_immediate():
    assert autosync.next_delay(NOW, None, 86400) == 0.0


def test_next_delay_waits_the_remaining_interval():
    last = (NOW - timedelta(hours=1)).isoformat()
    assert autosync.next_delay(NOW, last, 86400) == pytest.approx(82800)


def test_next_delay_is_zero_when_overdue_or_unreadable():
    old = (NOW - timedelta(days=2)).isoformat()
    assert autosync.next_delay(NOW, old, 86400) == 0.0
    assert autosync.next_delay(NOW, "not-a-date", 86400) == 0.0


def test_next_delay_accepts_naive_iso():
    last = (NOW.replace(tzinfo=None) - timedelta(hours=2)).isoformat()
    assert autosync.next_delay(NOW, last, 86400) == pytest.approx(79200)


def test_run_syncs_immediately_then_waits_interval(tmp_path, monkeypatch):
    monkeypatch.setattr("strava_forme.config.DB_PATH", tmp_path / "auto.sqlite")
    conn = db.connect()
    db.init_db(conn)
    conn.close()

    calls = []

    async def fetch(after):
        calls.append(after)
        return [_row(1)]

    delays = []

    class Stop(Exception):
        pass

    async def fake_sleep(seconds):
        delays.append(seconds)
        if len(delays) == 2:
            raise Stop

    with pytest.raises(Stop):
        asyncio.run(autosync.run(86400, fetch=fetch, sleep=fake_sleep))

    assert calls == [None]
    assert delays[0] == 0
    assert 86000 < delays[1] <= 86400
    conn = db.connect()
    assert conn.execute("SELECT COUNT(*) FROM activities").fetchone()[0] == 1
    conn.close()


def test_run_survives_fetch_errors_and_backs_off(tmp_path, monkeypatch):
    monkeypatch.setattr("strava_forme.config.DB_PATH", tmp_path / "auto.sqlite")
    conn = db.connect()
    db.init_db(conn)
    conn.close()

    async def fetch(after):
        raise RuntimeError("strava down")

    delays = []

    class Stop(Exception):
        pass

    async def fake_sleep(seconds):
        delays.append(seconds)
        if len(delays) == 2:
            raise Stop

    with pytest.raises(Stop):
        asyncio.run(autosync.run(3600, fetch=fetch, sleep=fake_sleep))

    assert delays == [0, 3600]
```

- [ ] **Step 3: Run to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_autosync.py -v`
Expected: FAIL, `ModuleNotFoundError: strava_forme.autosync`.

- [ ] **Step 4: Implement `autosync.py` and config**

`next_delay` : `last_sync` absent/illisible → `0.0` ; naïf → UTC ; sinon `max(0.0, interval_s - (now - last).total_seconds())`.

`run` : boucle infinie où chaque itération (a) lit `last_sync` sur une connexion courte, (b) dort `next_delay(...)`, (c) ouvre une connexion, `await sync.sync(conn, fetch=fetch)`, appelle `on_added(conn)` si `added > 0`, (d) en cas d'`Exception` journalise (`logging.getLogger(__name__).exception`) et dort `interval_s` avant de réessayer, (e) ferme la connexion en `finally`. Le `sleep` injecté est le seul point d'attente, pour que les tests n'attendent jamais.

`config.py` :

```python
SYNC_INTERVAL_S = int(os.environ.get("STRAVA_FORME_SYNC_INTERVAL_S", str(24 * 3600)))


def auto_sync_enabled() -> bool:
    return os.environ.get("STRAVA_FORME_AUTO_SYNC", "1") != "0"
```

- [ ] **Step 5: Wire the loop in the lifespan**

Dans `app.py` : importer `asyncio`, `contextlib.suppress`, `autosync`. Dans `lifespan`, après l'init du schéma, si `config.auto_sync_enabled()` créer `app.state.auto_sync_task = asyncio.create_task(autosync.run(config.SYNC_INTERVAL_S, fetch=app.state.sync_fetch, on_added=_notify_new_activity))`, sinon `app.state.auto_sync_task = None`. Dans le `finally`, annuler la tâche et `with suppress(asyncio.CancelledError): await task`. `_notify_new_activity` doit être défini avant `lifespan` ou référencé au moment de l'appel (déplacer la fonction au-dessus du lifespan si nécessaire).

- [ ] **Step 6: Add the startup test in `tests/test_api.py`**

```python
def test_startup_does_not_start_auto_sync_when_disabled(env):
    assert app.state.auto_sync_task is None
```

- [ ] **Step 7: Run the full suite**

Run: `chflags -R nohidden .venv && .venv/bin/python -m pytest -q`
Expected: PASS ; aucun appel réseau.

- [ ] **Step 8: Commit**

```bash
git add strava_forme/autosync.py strava_forme/config.py strava_forme/app.py tests/conftest.py tests/test_autosync.py tests/test_api.py
git commit -m "feat: sync Strava every 24 hours in the background"
```

---

### Task 5: Fenêtre RPE enrichie, clic pour noter, carte SVG

**Files:**
- Modify: `strava_forme/static/index.html` (stats + zone de carte dans la modale)
- Modify: `strava_forme/static/app.js`
- Modify: `strava_forme/static/styles.css`
- Test: `tests/test_api.py` (markup) + vérification headless (Step 10, Task 8)

**Interfaces:**
- Consumes: `GET /api/activities/{id}` → `{activity, wellness, route}` (Task 3) ; `state.activities[].note` ; `state.pending` (≤ 7).
- Produces: fonctions JS internes `openActivity(activity)`, `fetchDetail(id)`, `applyDetail(detail)`, `buildRouteSvg(points)`, `renderRoute(activity, route)` ; lignes `.activity-row` cliquables et bouton `.rpe-btn`.

- [ ] **Step 1: Write the failing static markup test**

Dans `tests/test_api.py`, ajouter :

```python
def test_index_exposes_rich_rpe_dialog_markup():
    client = TestClient(app)
    html = client.get("/").text
    assert 'id="rpe-stats"' in html
    assert 'id="rpe-map"' in html
```

Run: `.venv/bin/python -m pytest tests/test_api.py::test_index_exposes_rich_rpe_dialog_markup -v`
Expected: FAIL.

- [ ] **Step 2: Add the modal stats and map markup**

Dans `index.html`, après `<p class="rpe-activity" id="rpe-activity"></p>` :

```html
<div class="rpe-stats" id="rpe-stats"></div>
<div class="rpe-map" id="rpe-map" aria-label="Tracé de la sortie"></div>
```

Run: `.venv/bin/python -m pytest tests/test_api.py::test_index_exposes_rich_rpe_dialog_markup -v`
Expected: PASS.

- [ ] **Step 3: Build the stats line**

Dans `app.js`, `els` gagne `rpeStats` et `rpeMap`. `fillRpeActivity(activity)` remplit aussi `els.rpeStats` avec trois cellules (`Distance`, `D+`, `Durée`) et les valeurs `formatKm(distance_km) + " km"`, `INTEGER.format(elevation_m) + " m"`, `formatDuration(moving_time_s)`. Utiliser `textContent`, jamais `innerHTML` avec des données Strava.

- [ ] **Step 4: Load the detail and prefill**

- `var detailSeq = 0;`
- `async function fetchDetail(id)` : `fetch("/api/activities/" + encodeURIComponent(id))`, erreur si `!response.ok`.
- `function openActivity(activity)` : incrémente `detailSeq`, ouvre la fenêtre vide (`openRpeDialog`), remplit identité + stats, affiche « Chargement du tracé… », puis `fetchDetail` ; n'applique que si le jeton est encore courant, `els.rpeDialog.open` et `currentRpeId === String(activity.id)`. En cas d'échec, message « Détail indisponible — tu peux quand même noter la sortie. » sans bloquer le formulaire.
- `function applyDetail(detail)` : coche le radio `input[name="rpe"][value="<rpe>"]` si `activity.rpe !== null`, remplit `#rpe-note` avec `activity.note || ""`, remplit les 5 `select` depuis `detail.wellness` (objet nul → `""` pour chaque champ), puis `renderRoute(detail.activity, detail.route)`.
- `closeRpeDialog()` incrémente `detailSeq` pour invalider une réponse tardive.

- [ ] **Step 5: Draw the route**

`buildRouteSvg(points)` : si `points` n'est pas un tableau de ≥ 2 paires, renvoyer `null`. Calculer min/max lat/lon, `span = max(latSpan, lonSpan) || 1e-9`, projeter dans un `viewBox="0 0 600 280"` avec 20 px de marge, axe Y inversé (latitude vers le haut), trait `#fc4c02` `stroke-width="4"`, départ `#15803d` (cercle r=7), arrivée `#9a3412` (r=7).

`renderRoute(activity, route)` : vide `els.rpeMap` ; si SVG → l'ajouter + une légende « Départ · Arrivée » ; sinon afficher un `<p class="rpe-map-empty">` :
- `activity.sport === "VirtualRun"` → « Sortie sur tapis — pas de tracé GPS. »
- sinon → « Pas de tracé GPS pour cette sortie. »

- [ ] **Step 6: Make every row openable**

Dans `renderActivities` : `row.classList.add("activity-row")`, `row.tabIndex = 0`, `row.setAttribute("aria-label", "Noter ou modifier " + (activity.name || "cette sortie"))`. La cellule RPE contient un `<button type="button" class="rpe-btn">` avec `Noter` si non notée, sinon la valeur ; `title` « Noter » / « Modifier le RPE ».

Ajouter une délégation sur `els.activities` : clic sur `tr[data-activity-id]` → `findActivity(currentState.activities, id)` → `openActivity(activity)` ; `keydown` Entrée/Espace sur la ligne → même chose avec `preventDefault()`.

- [ ] **Step 7: Route the pending prompt and deep link through `openActivity`**

Au chargement, `var deepLinkId = readRpeParam();` (une seule fois). `handlePending(state, preferredId)` : `wanted` = `preferredId` s'il est fourni et non nul, sinon `deepLinkId` ; puis mettre `deepLinkId = null` après le premier passage. Chercher dans `pending`, puis dans `state.activities` (cela couvre `?rpe=` hors plafond), puis `pending[0]` ; si rien, fermer. Remplacer `openRpeDialog(target)` par `openActivity(target)`. Conserver la garde « ne pas écraser une saisie en cours ».

Conséquence voulue : après un enregistrement, `loadState({preferredPendingId: nextId})` avec `nextId = null` ne rouvre pas la sortie déjà notée via un vieux `?rpe=` ; la fenêtre passe à la sortie en attente suivante. Si `pendingIds` ne contient pas l'id sauvegardé (activité hors plafond), `nextId` reste `null`.

Garde de saisie : si la fenêtre est ouverte et `currentRpeId !== null`, `handlePending` ne fait rien (quel que soit l'id, noté ou non), pour qu'un rechargement de fond n'écrase jamais une saisie en cours. L'enregistrement ferme la fenêtre avant de recharger, donc la relance suivante fonctionne normalement.

- [ ] **Step 8: Style the new UI**

`styles.css` : `.rpe-stats` (grille 3 colonnes, fond `#fff7ed`, coins arrondis), `.rpe-stat-label` (petit, gris), `.rpe-stat-value` (gras), `.rpe-map` (hauteur min 170 px, fond `#f8fafc`, bord pointillé), `.rpe-map svg` (`width:100%`, `height:180px`), `.rpe-map-empty` (centré, gris), `.activity-row` (`cursor:pointer` + `:hover`/`:focus-visible` fond), `.rpe-btn` (bouton texte orange, focus visible).

- [ ] **Step 9: Syntax-check the JS**

Run: `"/System/Library/Frameworks/JavaScriptCore.framework/Versions/A/Helpers/jsc" -e "checkSyntax('strava_forme/static/app.js')"` (ou `jsc strava_forme/static/app.js` si `checkSyntax` indisponible ; l'important est l'absence d'erreur de syntaxe). Expected: no output / exit 0.

- [ ] **Step 10: Note the headless verification (done in Task 8)**

La vérification réelle est dans Task 8 : `?rpe=<id>` doit afficher les 3 statistiques et un `<svg>` dans `#rpe-map`, et une sortie sans GPS doit afficher le message tapis/sans GPS.

- [ ] **Step 11: Commit**

```bash
git add strava_forme/static/index.html strava_forme/static/app.js strava_forme/static/styles.css
git commit -m "feat: richer RPE dialog with stats, click-to-rate and route map"
```

---

### Task 6: Périodes 1 semaine / 1 mois / 1 an

**Files:**
- Modify: `strava_forme/static/index.html`
- Modify: `strava_forme/static/app.js`
- Modify: `strava_forme/static/styles.css`
- Test: `tests/test_api.py` (markup) + vérification headless (Task 8)

**Interfaces:**
- Consumes: `state.activities` (`day`, `distance_km`, `moving_time_s`), `state.today`.
- Produces: `currentPeriod` (`"week" | "month" | "year"`), `volumeSeries(state, period)` renvoyant `{km: [{x,y}], time: [{x,y}]}`.

- [ ] **Step 1: Write the failing static selector test**

Dans `tests/test_api.py`, ajouter :

```python
def test_index_exposes_volume_period_selector():
    client = TestClient(app)
    assert 'id="volume-period"' in client.get("/").text
```

Run: `.venv/bin/python -m pytest tests/test_api.py::test_index_exposes_volume_period_selector -v`
Expected: FAIL.

- [ ] **Step 2: Add the selector markup**

Dans la section des deux cartes de volume, insérer un en-tête qui couvre les deux colonnes :

```html
<div class="volume-head">
  <h2 class="card-title">Volume</h2>
  <div class="period-switch" id="volume-period" role="group" aria-label="Période des graphiques">
    <button type="button" class="scenario-btn" data-period="week" aria-pressed="false">1 semaine</button>
    <button type="button" class="scenario-btn is-active" data-period="month" aria-pressed="true">1 mois</button>
    <button type="button" class="scenario-btn" data-period="year" aria-pressed="false">1 an</button>
  </div>
</div>
```

Run: `.venv/bin/python -m pytest tests/test_api.py::test_index_exposes_volume_period_selector -v`
Expected: PASS.

- [ ] **Step 3: Compute the buckets**

Ajouter `var MONTH = new Intl.DateTimeFormat("fr-FR", { month: "short" });`, `var currentPeriod = "month";`, `els.volumePeriod`.

`volumeSeries(state, period)` :
- `week` : 7 jours finissant à `state.today`, une entrée par jour (`x` = `YYYY-MM-DD`, `y` km / heures) ; sommer les activités dont `day` correspond.
- `month` : 30 jours glissants, même agrégation.
- `year` : 12 mois (mois courant + 11 précédents), `x` = `YYYY-MM`, label via `MONTH` ; sommer par préfixe `day.slice(0, 7)`.
- Construire les dates en local depuis `state.today` (`new Date(y, m - 1, d)`) et formater en `YYYY-MM-DD` sans passer par UTC.
- Toujours renvoyer les buckets vides (`y: 0`) pour que l'axe reste stable.

- [ ] **Step 4: Render with the selected period**

`renderCharts(state)` utilise `volumeSeries(state, currentPeriod)` : km en `y`, temps en `y = seconds / 3600`, `unit: "h"`, `formatValue` temps → `formatDuration(value * 3600)`. `formatX` : `formatDay(x)` pour semaine/mois, `formatMonth(x)` (`MONTH.format(new Date(y, m - 1, 1))`) pour l'année. Ajouter `renderPeriodButtons()` (classe `is-active`, `aria-pressed`).

- [ ] **Step 5: Wire clicks**

`els.volumePeriod.addEventListener("click", ...)` : valider `week|month|year`, mettre à jour `currentPeriod`, les boutons, et `if (currentState) renderCharts(currentState)`.

- [ ] **Step 6: Style the switch and header**

`.volume-head` occupe les deux colonnes (`grid-column: 1 / -1`), aligne titre et boutons, `.period-switch` réutilise l'apparence de `.scenario-switch`. Vérifier le rendu mobile (boutons sur une ligne, pas de débordement).

- [ ] **Step 7: Syntax-check the JS**

Run: `jsc strava_forme/static/app.js` (même vérification qu'en Task 5). Expected: exit 0.

- [ ] **Step 8: Run the static test**

Run: `.venv/bin/python -m pytest tests/test_api.py::test_index_exposes_volume_period_selector -v`
Expected: PASS.

- [ ] **Step 9: Commit**

```bash
git add strava_forme/static/index.html strava_forme/static/app.js strava_forme/static/styles.css tests/test_api.py
git commit -m "feat: volume charts for 1 week, 1 month and 1 year"
```

---

### Task 7: Backfill des tracés existants

**Files:**
- Create: `strava_forme/backfill.py`
- Create: `scripts/backfill.py`
- Create: `tests/test_backfill.py`
- Modify: `README.md`

**Interfaces:**
- Consumes: `sync.sync`, `db.set_state`/`get_state`.
- Produces: `async def backfill(conn, fetch=None) -> dict` (supprime `last_sync`, relance un import complet) ; CLI `scripts/backfill.py`.

- [ ] **Step 1: Write the failing test**

```python
import asyncio

from strava_forme import db
from strava_forme.backfill import backfill
from strava_forme.strava_source import ActivityRow


def _row(activity_id=1):
    return ActivityRow(
        id=activity_id,
        day="2026-12-13",
        start_date="2026-12-13T08:00:00+00:00",
        start_date_local="2026-12-13T09:00:00+01:00",
        name="Run",
        sport="Run",
        distance_m=5000.0,
        moving_time_s=1500,
        elapsed_time_s=1600,
        elevation_m=50.0,
        suffer_score=42,
        average_hr=145.0,
        summary_polyline="_p~iF~ps|U",
    )


def test_backfill_clears_cursor_and_imports_everything(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    db.init_db(conn)
    db.set_state(conn, "last_sync", "2026-12-01T00:00:00+00:00")
    db.set_state(conn, "other", "keep")

    seen = []

    async def fetch(after):
        seen.append(after)
        return [_row(1)]

    result = asyncio.run(backfill(conn, fetch=fetch))

    assert seen == [None]
    assert result["added"] == 1
    assert db.get_state(conn, "other") == "keep"
    assert db.get_state(conn, "last_sync") is not None
    polyline = conn.execute(
        "SELECT summary_polyline FROM activities WHERE id = 1"
    ).fetchone()[0]
    assert polyline == "_p~iF~ps|U"
    conn.close()
```

- [ ] **Step 2: Run to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_backfill.py -v`
Expected: FAIL, module absent.

- [ ] **Step 3: Implement `strava_forme/backfill.py`**

```python
"""One-off full re-import to fill columns added after the initial sync."""

from __future__ import annotations

import sqlite3

from strava_forme import sync


async def backfill(conn: sqlite3.Connection, fetch=None) -> dict:
    conn.execute("DELETE FROM sync_state WHERE key = 'last_sync'")
    conn.commit()
    return await sync.sync(conn, fetch=fetch)
```

- [ ] **Step 4: Run the test**

Run: `.venv/bin/python -m pytest tests/test_backfill.py -v`
Expected: PASS.

- [ ] **Step 5: Add the CLI and README**

`scripts/backfill.py` : insérer la racine du projet dans `sys.path`, `db.connect()`, `db.init_db`, `asyncio.run(backfill.backfill(conn))`, afficher le résultat, fermer en `finally`. README : section « Remplir les tracés » avec `launchctl bootout gui/$(id -u)/com.jonathanguhring.stravaforme`, `.venv/bin/python scripts/backfill.py`, puis re-run `scripts/install-service.sh`.

- [ ] **Step 6: Run the full suite**

Run: `chflags -R nohidden .venv && .venv/bin/python -m pytest -q`
Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add strava_forme/backfill.py scripts/backfill.py tests/test_backfill.py README.md
git commit -m "feat: backfill existing activities with route polylines"
```

---

### Task 8: Vérification réelle et redéploiement

**Files:**
- No source change expected; fix forward if a check fails.

- [ ] **Step 1: Run the whole suite from a clean hidden-flag state**

Run: `chflags -R nohidden .venv && .venv/bin/python -m pytest -q`
Expected: PASS, aucun échec.

- [ ] **Step 2: Backfill the live database with the service stopped**

```bash
launchctl bootout "gui/$(id -u)/com.jonathanguhring.stravaforme" 2>/dev/null || true
.venv/bin/python scripts/backfill.py
scripts/install-service.sh
```

Expected: `{"added": 0, "updated": 1682, "last_sync": "…"}` (les compteurs peuvent varier), service relancé.

- [ ] **Step 3: Verify the live API**

```bash
curl -s http://127.0.0.1:8765/api/state | .venv/bin/python -c "import json,sys; s=json.load(sys.stdin); print(len(s['pending']), len(s['activities'])); print(s['activities'][0].get('note','missing'))"
curl -s http://127.0.0.1:8765/api/activities/$(curl -s http://127.0.0.1:8765/api/state | .venv/bin/python -c "import json,sys; s=json.load(sys.stdin); print(next(a['id'] for a in s['activities'] if a['sport'] in ('Run','TrailRun','Ride')))") | .venv/bin/python -c "import json,sys; d=json.load(sys.stdin); print(d['activity']['name'], len(d['route'] or []), d['activity']['distance_km'])"
```

Expected: `len(pending) <= 7`, `note` present (souvent `None`), un tracé non vide pour une sortie outdoor.

- [ ] **Step 4: Verify the page and the modal in headless Chrome**

```bash
CHROME="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
ID=$(curl -s http://127.0.0.1:8765/api/state | .venv/bin/python -c "import json,sys; s=json.load(sys.stdin); print(next(a['id'] for a in s['activities'] if a['sport'] in ('Run','TrailRun')))")
"$CHROME" --headless --disable-gpu --virtual-time-budget=8000 --dump-dom "http://127.0.0.1:8765/?rpe=$ID" > /tmp/strava-forme-v2.html
grep -c "rpe-stat-value" /tmp/strava-forme-v2.html
grep -c "rpe-map" /tmp/strava-forme-v2.html
grep -o 'class="chart-bar"' /tmp/strava-forme-v2.html | wc -l
```

Expected: 3 statistiques, `rpe-map` présent, `#rpe-map` contient un `<svg>` (vérifier avec `grep -A2 'id="rpe-map"'`), et **60** barres (30 jours × 2 graphiques) car « 1 mois » est le défaut. Si Chrome n'est pas à ce chemin, utiliser le binaire détecté (`ls /Applications/*Chrome*.app/Contents/MacOS/*`).

- [ ] **Step 5: Verify a no-GPS activity**

Choisir une activité `VirtualRun` ou sans polyline, ouvrir `/?rpe=<id>` en headless et vérifier la présence de « pas de tracé GPS ». Aucun `<svg>` ne doit être dans `#rpe-map`.

- [ ] **Step 6: Verify the 24 h loop is alive**

Run: `launchctl print "gui/$(id -u)/com.jonathanguhring.stravaforme" | grep -E "state|pid"` et `tail -n 20 ~/Library/Logs/strava-forme.log`.
Expected: service `running`, aucune trace d'erreur de la boucle au démarrage. `last_sync` reste celui du backfill ; la prochaine synchro auto est à +24 h.

- [ ] **Step 7: Commit any fix and push**

```bash
git status --short
git push origin feat/strava-forme
```

Expected: branche poussée ; le lien PR est
`https://github.com/jonathanguhring68-dev/forme-trailrunning/compare/main...feat/strava-forme?expand=1`.
