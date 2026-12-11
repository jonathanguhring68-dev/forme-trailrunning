/* Strava Forme dashboard: fetch state, render KPIs, charts and activities. */
(function () {
  "use strict";

  var KM = new Intl.NumberFormat("fr-FR", {
    minimumFractionDigits: 1,
    maximumFractionDigits: 1
  });
  var INTEGER = new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 0 });
  var DATE_TIME = new Intl.DateTimeFormat("fr-FR", {
    dateStyle: "short",
    timeStyle: "short"
  });
  var DAY = new Intl.DateTimeFormat("fr-FR", {
    weekday: "short",
    day: "numeric",
    month: "short"
  });

  var SPORT_LABELS = {
    Run: "Course",
    TrailRun: "Trail",
    VirtualRun: "Course (tapis)",
    Ride: "Vélo",
    VirtualRide: "Vélo virtuel",
    EBikeRide: "Vélo élec.",
    MountainBikeRide: "VTT",
    GravelRide: "Gravel",
    Hike: "Randonnée",
    Walk: "Marche",
    Swim: "Natation",
    WeightTraining: "Musculation",
    Workout: "Renfo",
    Yoga: "Yoga",
    Rowing: "Rameur",
    Kayaking: "Kayak",
    Crossfit: "CrossFit",
    IceSkate: "Patinage",
    AlpineSki: "Ski alpin",
    BackcountrySki: "Ski de rando",
    Snowshoe: "Raquettes",
    Soccer: "Football",
    Tennis: "Tennis",
    Golf: "Golf"
  };

  var els = {
    kpis: document.getElementById("kpis"),
    weekKm: document.getElementById("chart-week-km"),
    weekTime: document.getElementById("chart-week-time"),
    activities: document.getElementById("activities-body"),
    lastSync: document.getElementById("last-sync"),
    syncButton: document.getElementById("sync-btn"),
    banner: document.getElementById("banner")
  };

  var syncing = false;

  function formatKm(value) {
    return KM.format(Number(value) || 0);
  }

  function formatDuration(totalSeconds) {
    var minutes = Math.max(0, Math.round((Number(totalSeconds) || 0) / 60));
    if (minutes < 60) return minutes + " min";
    var hours = Math.floor(minutes / 60);
    var rest = minutes % 60;
    if (rest === 0) return hours + " h";
    return hours + " h " + String(rest).padStart(2, "0");
  }

  function formatDay(iso) {
    if (!iso) return "—";
    var parts = String(iso).split("-").map(Number);
    var valid = parts.length === 3 && parts.every(Number.isFinite);
    if (!valid) return String(iso);
    return DAY.format(new Date(parts[0], parts[1] - 1, parts[2]));
  }

  function formatSync(iso) {
    if (!iso) return "Jamais";
    var date = new Date(iso);
    if (Number.isNaN(date.getTime())) return String(iso);
    return DATE_TIME.format(date);
  }

  function sportLabel(sport) {
    return SPORT_LABELS[sport] || sport || "—";
  }

  function showBanner(message, kind) {
    els.banner.textContent = message;
    els.banner.dataset.kind = kind || "error";
    els.banner.hidden = false;
  }

  function hideBanner() {
    els.banner.hidden = true;
    els.banner.textContent = "";
    delete els.banner.dataset.kind;
  }

  function setSyncing(value) {
    syncing = value;
    els.syncButton.disabled = value;
    els.syncButton.textContent = value ? "Synchronisation…" : "Mettre à jour";
    els.syncButton.setAttribute("aria-busy", value ? "true" : "false");
  }

  function kpiCard(label, km, seconds) {
    return (
      '<article class="kpi">' +
      '<div class="kpi-label">' + label + "</div>" +
      '<div class="kpi-main">' + formatKm(km) +
      '<span class="kpi-unit">km</span></div>' +
      '<div class="kpi-time">' + formatDuration(seconds) + "</div>" +
      "</article>"
    );
  }

  function yearTotals(state) {
    var year = String(state.today || "").slice(0, 4);
    var km = 0;
    var seconds = 0;
    (state.activities || []).forEach(function (activity) {
      if (String(activity.day || "").slice(0, 4) !== year) return;
      km += Number(activity.distance_km) || 0;
      seconds += Number(activity.moving_time_s) || 0;
    });
    return { km: km, seconds: seconds };
  }

  function renderKpis(state) {
    var kpis = state.kpis || {};
    var year = yearTotals(state);
    els.kpis.innerHTML = [
      kpiCard("Aujourd'hui", kpis.today_km, kpis.today_time_s),
      kpiCard("Cette semaine", kpis.week_km, kpis.week_time_s),
      kpiCard("Ce mois", kpis.month_km, kpis.month_time_s),
      kpiCard("Cette année", year.km, year.seconds)
    ].join("");
  }

  function renderCharts(state) {
    var weekly = (state.series && state.series.weekly) || [];
    var kmPoints = weekly.map(function (week) {
      return { x: week.week, y: Number(week.km) || 0 };
    });
    var hourPoints = weekly.map(function (week) {
      return { x: week.week, y: (Number(week.time_s) || 0) / 3600 };
    });

    window.charts.barChart(els.weekKm, kmPoints, {
      ariaLabel: "Distance parcourue par semaine, en kilomètres",
      emptyMessage: "Aucune donnée hebdomadaire",
      unit: "km",
      height: 250,
      formatX: function (week) {
        return "W" + String(week).slice(6);
      },
      formatTooltipX: function (week) {
        return String(week);
      },
      formatValue: function (value) {
        return formatKm(value) + " km";
      }
    });

    window.charts.barChart(els.weekTime, hourPoints, {
      ariaLabel: "Temps d'activité par semaine, en heures",
      emptyMessage: "Aucune donnée hebdomadaire",
      unit: "h",
      height: 250,
      formatX: function (week) {
        return "W" + String(week).slice(6);
      },
      formatTooltipX: function (week) {
        return String(week);
      },
      formatValue: function (value) {
        return formatDuration(value * 3600);
      }
    });
  }

  function appendCell(row, text, className) {
    var cell = document.createElement("td");
    if (className) cell.className = className;
    cell.textContent = text;
    row.appendChild(cell);
    return cell;
  }

  function emptyTableRow(message) {
    var row = document.createElement("tr");
    var cell = appendCell(row, message, "empty");
    cell.colSpan = 7;
    return row;
  }

  function renderActivities(state) {
    var activities = state.activities || [];
    els.activities.textContent = "";

    if (activities.length === 0) {
      els.activities.appendChild(
        emptyTableRow("Aucune activité sur la période")
      );
      return;
    }

    var fragment = document.createDocumentFragment();
    activities.forEach(function (activity) {
      var row = document.createElement("tr");
      row.dataset.activityId = String(activity.id);
      appendCell(row, formatDay(activity.day), "cell-day");
      appendCell(row, activity.name || "—", "cell-name");
      appendCell(row, sportLabel(activity.sport), "cell-sport");
      appendCell(row, formatKm(activity.distance_km), "cell-num");
      appendCell(row, formatDuration(activity.moving_time_s), "cell-num");
      appendCell(
        row,
        INTEGER.format(Number(activity.elevation_m) || 0) + " m",
        "cell-num"
      );
      var unrated = activity.rpe === null || activity.rpe === undefined;
      appendCell(
        row,
        unrated ? "—" : String(activity.rpe),
        "cell-num cell-rpe" + (unrated ? " is-empty" : "")
      );
      fragment.appendChild(row);
    });
    els.activities.appendChild(fragment);
  }

  function render(state) {
    els.lastSync.textContent =
      "Dernière synchro : " + formatSync(state.last_sync);
    renderKpis(state);
    renderCharts(state);
    renderActivities(state);
  }

  function renderUnavailable() {
    els.kpis.innerHTML =
      '<p class="empty-state">Indicateurs indisponibles.</p>';
    els.activities.textContent = "";
    els.activities.appendChild(emptyTableRow("Données indisponibles"));
    window.charts.barChart(els.weekKm, [], {
      emptyMessage: "Données indisponibles"
    });
    window.charts.barChart(els.weekTime, [], {
      emptyMessage: "Données indisponibles"
    });
  }

  async function loadState() {
    try {
      var response = await fetch("/api/state", {
        headers: { Accept: "application/json" }
      });
      if (!response.ok) throw new Error("HTTP " + response.status);
      var state = await response.json();
      render(state);
      return state;
    } catch (error) {
      renderUnavailable();
      showBanner(
        "Impossible de charger les données (" + error.message + ")."
      );
      return null;
    }
  }

  async function readDetail(response, fallback) {
    try {
      var body = await response.json();
      if (body && typeof body.detail === "string" && body.detail) {
        return body.detail;
      }
    } catch (error) {
      /* response was not JSON: keep the fallback message */
    }
    return fallback;
  }

  async function onSync() {
    if (syncing) return;
    setSyncing(true);
    hideBanner();
    try {
      var response = await fetch("/api/sync", {
        method: "POST",
        headers: { Accept: "application/json" }
      });

      if (response.status === 409) {
        showBanner("Synchro déjà en cours.");
        return;
      }
      if (response.status === 502) {
        var detail = await readDetail(
          response,
          "Strava est injoignable, réessaie plus tard."
        );
        showBanner("Erreur Strava : " + detail);
        return;
      }
      if (!response.ok) {
        showBanner(
          "La synchronisation a échoué (erreur " + response.status + ")."
        );
        return;
      }

      var state = await loadState();
      if (state) showBanner("Synchronisation terminée.", "success");
    } catch (error) {
      showBanner(
        "Réseau injoignable : impossible de lancer la synchronisation."
      );
    } finally {
      setSyncing(false);
    }
  }

  els.syncButton.addEventListener("click", onSync);
  loadState();
})();
