"""Alert rules evaluated over the assembled dashboard state.

Pure functions: ``evaluate`` consumes the plain dict produced by
``strava_forme.state.build_state`` and returns JSON-serializable alert dicts
shaped ``{"id", "level", "title", "body"}``. No I/O lives here, and this module
must not import ``strava_forme.state`` (state imports alerts) to avoid a cycle.

Each rule fires at most once with a stable ``id``. Missing metrics
(``None``) never raise and never trigger an alert.
"""

from __future__ import annotations

from typing import Any

from strava_forme import wellness

TSB_THRESHOLD = -30.0
MONOTONY_THRESHOLD = 2.0
ACWR_HIGH = 1.5
ACWR_LOW = 0.8
HOOPER_DAYS = 2
HOOPER_THRESHOLD = 14
RESTART_GAP_DAYS = 7
RESTART_RATIO = 1.30
RESTART_BASELINE_DAYS = 7
RESTART_RECENCY_DAYS = 7
PLANNED_WEEK_RATIO = 1.30


def _alert(alert_id: str, level: str, title: str, body: str) -> dict[str, str]:
    return {"id": alert_id, "level": level, "title": title, "body": body}


def _daily(state: dict[str, Any]) -> list[dict[str, Any]]:
    return (state.get("series") or {}).get("daily") or []


def _kpis(state: dict[str, Any]) -> dict[str, Any]:
    return state.get("kpis") or {}


def _tsb_alert(state: dict[str, Any]) -> list[dict[str, str]]:
    daily = _daily(state)
    if not daily:
        return []
    tsb = daily[-1].get("tsb")
    if tsb is not None and tsb < TSB_THRESHOLD:
        return [
            _alert(
                "tsb",
                "danger",
                "Fraîcheur très basse",
                f"TSB à {tsb:.0f} : fatigue accumulée, privilégiez la récupération.",
            )
        ]
    return []


def _monotony_alert(state: dict[str, Any]) -> list[dict[str, str]]:
    monotony = _kpis(state).get("monotony")
    if monotony is not None and monotony > MONOTONY_THRESHOLD:
        return [
            _alert(
                "monotony",
                "warn",
                "Semaine monotone",
                f"Monotonie à {monotony:.1f} : variez l'intensité et les jours de repos.",
            )
        ]
    return []


def _acwr_alert(state: dict[str, Any]) -> list[dict[str, str]]:
    acwr = _kpis(state).get("acwr")
    if acwr is None or ACWR_LOW <= acwr <= ACWR_HIGH:
        return []
    return [
        _alert(
            "acwr",
            "warn",
            "Charge hors zone de vigilance",
            f"Ratio aigu:chronique à {acwr:.2f}, hors de la zone de vigilance : "
            "progressez par paliers.",
        )
    ]


def _wellness_alert(state: dict[str, Any]) -> list[dict[str, str]]:
    """Alert only when the two most recent wellness days are both degraded.

    We evaluate ``degraded`` on the last ``HOOPER_DAYS`` entries (today and
    yesterday) rather than the whole series, so an old bad pair cannot keep the
    alert stuck on forever once the athlete has recovered.
    """
    recent = (state.get("wellness") or [])[-HOOPER_DAYS:]
    if wellness.degraded(recent, days=HOOPER_DAYS, threshold=HOOPER_THRESHOLD):
        return [
            _alert(
                "wellness",
                "warn",
                "Ressenti dégradé",
                f"Indice de Hooper ≥ {HOOPER_THRESHOLD} sur {HOOPER_DAYS} jours : "
                "allégez la charge et surveillez la récupération.",
            )
        ]
    return []


def _zero_runs(loads: list[float]) -> list[tuple[int, int]]:
    """Return inclusive (start, end) index pairs of consecutive zero-load days."""
    runs: list[tuple[int, int]] = []
    start: int | None = None
    for index, load in enumerate(loads):
        if load == 0.0:
            if start is None:
                start = index
        elif start is not None:
            runs.append((start, index - 1))
            start = None
    if start is not None:
        runs.append((start, len(loads) - 1))
    return runs


def _restart_alert(state: dict[str, Any]) -> list[dict[str, str]]:
    """Flag a restart that overshoots the pre-gap baseline by more than 30 %.

    Exact rule, over ``series["daily"]`` (oldest first): consider only the most
    recent run of >= ``RESTART_GAP_DAYS`` consecutive zero-load days that is
    followed by at least one nonzero day. If that most recent gap fails any
    check, return no alert (do not fall back to an older gap, which would make
    the alert sticky). The resumption day (first nonzero day after the gap) must
    be within the last ``RESTART_RECENCY_DAYS`` days of the series. Baseline =
    mean daily load of the ``RESTART_BASELINE_DAYS`` days immediately before the
    gap; it must be > 0. Alert when restart load > baseline * ``RESTART_RATIO``.
    Missing ``load`` values are treated as 0.0.
    """
    loads = [float(point.get("load") or 0.0) for point in _daily(state)]
    for start, end in reversed(_zero_runs(loads)):
        gap_days = end - start + 1
        if gap_days < RESTART_GAP_DAYS:
            continue
        if end + 1 >= len(loads):
            # Gap at end of series (no resumption yet) is not a candidate.
            continue
        # Most recent qualifying gap found; do not fall back to older gaps.
        if start < RESTART_BASELINE_DAYS:
            return []
        if end + 1 < len(loads) - RESTART_RECENCY_DAYS:
            return []
        baseline = sum(loads[start - RESTART_BASELINE_DAYS : start]) / (
            RESTART_BASELINE_DAYS
        )
        if baseline <= 0.0:
            return []
        restart_load = loads[end + 1]
        if restart_load > baseline * RESTART_RATIO:
            return [
                _alert(
                    "restart",
                    "warn",
                    "Reprise trop forte",
                    f"Reprise à {restart_load:.0f} après {gap_days} jours d'arrêt, "
                    f"soit plus de 30 % au-dessus de la moyenne d'avant le trou "
                    f"({baseline:.0f}).",
                )
            ]
        return []
    return []


def _planning_alert(state: dict[str, Any]) -> list[dict[str, str]]:
    """Flag a week whose plan overshoots the recent average by over 30 %.

    Needs both figures: an empty plan cannot be overloaded, and without a
    positive baseline there is nothing meaningful to be over.
    """
    summary = state.get("planning") or {}
    planned = summary.get("week_planned_load")
    average = summary.get("weekly_average")
    if planned is None or average is None:
        return []
    if average <= 0.0:
        return []
    if planned > average * PLANNED_WEEK_RATIO:
        return [
            _alert(
                "planning_overload",
                "warn",
                "Semaine prévue trop chargée",
                f"Planifié {planned:.0f} pour la semaine contre une moyenne "
                f"récente de {average:.0f} : allégez la semaine ou décalez "
                "une séance.",
            )
        ]
    return []


def evaluate(state: dict[str, Any]) -> list[dict[str, str]]:
    """Return the alerts triggered by ``state`` (possibly an empty list)."""
    alerts: list[dict[str, str]] = []
    alerts.extend(_tsb_alert(state))
    alerts.extend(_monotony_alert(state))
    alerts.extend(_acwr_alert(state))
    alerts.extend(_wellness_alert(state))
    alerts.extend(_restart_alert(state))
    alerts.extend(_planning_alert(state))
    return alerts
