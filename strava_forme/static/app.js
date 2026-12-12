/* Strava Forme dashboard: fetch state, render KPIs, charts and activities. */
(function () {
  "use strict";

  var KM = new Intl.NumberFormat("fr-FR", {
    minimumFractionDigits: 1,
    maximumFractionDigits: 1
  });
  var INTEGER = new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 0 });
  var NUMBER = new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 1 });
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
    loadChart: document.getElementById("chart-load"),
    alerts: document.getElementById("alerts"),
    scenarioSwitch: document.getElementById("projection-scenario"),
    activities: document.getElementById("activities-body"),
    lastSync: document.getElementById("last-sync"),
    syncButton: document.getElementById("sync-btn"),
    banner: document.getElementById("banner"),
    rpeDialog: document.getElementById("rpe-dialog"),
    rpeForm: document.getElementById("rpe-form"),
    rpeActivity: document.getElementById("rpe-activity"),
    rpeError: document.getElementById("rpe-error"),
    rpeSave: document.getElementById("rpe-save"),
    rpeLater: document.getElementById("rpe-later"),
    rpeSleep: document.getElementById("rpe-sleep"),
    rpeFatigue: document.getElementById("rpe-fatigue"),
    rpeSoreness: document.getElementById("rpe-soreness"),
    rpeStress: document.getElementById("rpe-stress"),
    rpeMood: document.getElementById("rpe-mood"),
    rpeNote: document.getElementById("rpe-note")
  };

  var syncing = false;
  var currentState = null;
  var currentScenario = "maintien";
  var SCENARIOS = ["maintien", "repos", "progression"];
  var pendingIds = [];
  var currentRpeId = null;
  var rpeSaving = false;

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

  function finiteNumber(value) {
    var n = Number(value);
    return Number.isFinite(n) ? n : null;
  }

  function formatLoadValue(value) {
    var n = finiteNumber(value);
    if (n === null) return "—";
    return NUMBER.format(Math.round(n * 10) / 10);
  }

  function alertLevelClass(level) {
    if (level === "danger") return "alert-danger";
    if (level === "warn") return "alert-warn";
    return "alert-info";
  }

  function renderAlerts(state) {
    var alerts = Array.isArray(state.alerts) ? state.alerts : [];
    els.alerts.textContent = "";
    if (alerts.length === 0) {
      els.alerts.hidden = true;
      return;
    }

    var fragment = document.createDocumentFragment();
    alerts.forEach(function (alert) {
      if (!alert || typeof alert !== "object") return;
      var card = document.createElement("article");
      card.className = "alert " + alertLevelClass(alert.level);
      card.dataset.alertId = String(alert.id || "");

      var title = document.createElement("p");
      title.className = "alert-title";
      title.textContent = alert.title ? String(alert.title) : "Alerte";
      card.appendChild(title);

      var body = document.createElement("p");
      body.className = "alert-body";
      body.textContent = alert.body ? String(alert.body) : "";
      card.appendChild(body);

      fragment.appendChild(card);
    });

    if (!fragment.childNodes.length) {
      els.alerts.hidden = true;
      return;
    }
    els.alerts.appendChild(fragment);
    els.alerts.hidden = false;
  }

  function scenarioPoints(state, scenario) {
    var projection = state && state.projection;
    if (!projection || typeof projection !== "object") return [];
    var points = projection[scenario];
    return Array.isArray(points) ? points : [];
  }

  function setActiveScenarioButton(scenario) {
    if (!els.scenarioSwitch) return;
    var buttons = els.scenarioSwitch.querySelectorAll("[data-scenario]");
    Array.prototype.forEach.call(buttons, function (button) {
      var active = button.getAttribute("data-scenario") === scenario;
      button.classList.toggle("is-active", active);
      button.setAttribute("aria-pressed", active ? "true" : "false");
    });
  }

  function buildLoadSeries(daily, projectionPoints) {
    var metrics = [
      { key: "ctl", name: "CTL (forme)", color: "#2563eb" },
      { key: "atl", name: "ATL (fatigue)", color: "#dc2626" },
      { key: "tsb", name: "TSB (fraîcheur)", color: "#16a34a" }
    ];

    var series = [];
    metrics.forEach(function (metric) {
      var historical = [];
      daily.forEach(function (point) {
        var value = finiteNumber(point[metric.key]);
        if (value === null) return;
        historical.push({ x: String(point.day), y: value });
      });
      if (historical.length > 0) {
        series.push({
          name: metric.name,
          color: metric.color,
          dashed: false,
          width: 2.4,
          points: historical
        });
      }

      if (projectionPoints.length > 0 && historical.length > 0) {
        var last = historical[historical.length - 1];
        var projected = [{ x: last.x, y: last.y }];
        projectionPoints.forEach(function (point) {
          var value = finiteNumber(point[metric.key]);
          if (value === null) return;
          projected.push({ x: String(point.day), y: value });
        });
        if (projected.length > 1) {
          series.push({
            name: metric.name,
            color: metric.color,
            dashed: true,
            width: 2,
            points: projected,
            showInLegend: false,
            showMarker: true
          });
        }
      }
    });

    return series;
  }

  function loadByDayMap(daily, projectionPoints) {
    var map = Object.create(null);
    (daily || []).forEach(function (point) {
      if (!point || point.day === undefined) return;
      var value = finiteNumber(point.load);
      if (value !== null) map[String(point.day)] = value;
    });
    (projectionPoints || []).forEach(function (point) {
      if (!point || point.day === undefined) return;
      if (Object.prototype.hasOwnProperty.call(map, String(point.day))) return;
      var value = finiteNumber(point.load);
      if (value !== null) map[String(point.day)] = value;
    });
    return map;
  }

  function renderLoadChart(state, scenario) {
    if (!els.loadChart) return;
    var daily = (state && state.series && Array.isArray(state.series.daily))
      ? state.series.daily
      : [];
    var projectionPoints = scenarioPoints(state, scenario);

    if (daily.length === 0) {
      window.charts.lineChart(els.loadChart, [], {
        emptyMessage: "Aucune donnée de charge disponible"
      });
      return;
    }

    var series = buildLoadSeries(daily, projectionPoints);
    if (series.length === 0) {
      window.charts.lineChart(els.loadChart, [], {
        emptyMessage: "Aucune donnée de charge disponible"
      });
      return;
    }

    var loads = loadByDayMap(daily, projectionPoints);

    window.charts.lineChart(els.loadChart, series, {
      ariaLabel: "Évolution de la forme (CTL), fatigue (ATL) et fraîcheur (TSB), avec projection",
      emptyMessage: "Aucune donnée de charge disponible",
      unit: "pts",
      height: 320,
      formatX: function (day) {
        return formatDay(day);
      },
      formatTooltipX: function (day) {
        return formatDay(day);
      },
      formatValue: function (value) {
        return formatLoadValue(value);
      },
      renderTooltip: function (tooltip, ctx) {
        tooltip.textContent = "";

        var title = document.createElement("div");
        title.className = "chart-tooltip-title";
        title.textContent = ctx.xLabel;
        tooltip.appendChild(title);

        // Show one value per metric name (prefer solid/historical over dashed when same day).
        var seen = Object.create(null);
        ctx.items.forEach(function (item) {
          if (seen[item.name] && !item.dashed) {
            // replace dashed with solid by rebuilding - easier to handle by skipping dashed when solid exists
          }
        });
        // Build ordered unique by metric name, preferring non-dashed.
        var orderedNames = ["CTL (forme)", "ATL (fatigue)", "TSB (fraîcheur)"];
        orderedNames.forEach(function (name) {
          var chosen = null;
          ctx.items.forEach(function (item) {
            if (item.name !== name) return;
            if (!chosen || (!item.dashed && chosen.dashed)) chosen = item;
          });
          if (!chosen) return;
          var row = document.createElement("div");
          row.className = "chart-tooltip-row";
          var swatch = document.createElement("span");
          swatch.className = "chart-tooltip-swatch";
          swatch.style.background = chosen.color;
          row.appendChild(swatch);
          var label = document.createElement("span");
          label.textContent = name + " : " + formatLoadValue(chosen.value);
          row.appendChild(label);
          tooltip.appendChild(row);
        });

        var loadValue = loads[String(ctx.x)];
        var loadRow = document.createElement("div");
        loadRow.className = "chart-tooltip-row chart-tooltip-muted";
        var loadSwatch = document.createElement("span");
        loadSwatch.className = "chart-tooltip-swatch";
        loadSwatch.style.background = "#9ca3af";
        loadRow.appendChild(loadSwatch);
        var loadLabel = document.createElement("span");
        loadLabel.textContent = "Charge : " + (loadValue === undefined ? "—" : formatLoadValue(loadValue));
        loadRow.appendChild(loadLabel);
        tooltip.appendChild(loadRow);
      }
    });
  }

  function renderScenario(state) {
    if (!els.scenarioSwitch) return;
    var available = state && state.projection && typeof state.projection === "object"
      ? state.projection
      : {};
    if (!available[currentScenario]) {
      currentScenario = available.maintien ? "maintien" : (SCENARIOS.filter(function (name) {
        return !!available[name];
      })[0] || "maintien");
    }
    setActiveScenarioButton(currentScenario);
    renderLoadChart(state, currentScenario);
  }

  function onScenarioClick(event) {
    var button = event.target.closest("[data-scenario]");
    if (!button || !els.scenarioSwitch || !els.scenarioSwitch.contains(button)) return;
    var scenario = button.getAttribute("data-scenario");
    if (!scenario || scenario === currentScenario) return;
    if (SCENARIOS.indexOf(scenario) === -1) return;
    currentScenario = scenario;
    setActiveScenarioButton(currentScenario);
    if (currentState) {
      renderLoadChart(currentState, currentScenario);
    }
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
    currentState = state;
    els.lastSync.textContent =
      "Dernière synchro : " + formatSync(state.last_sync);
    renderAlerts(state);
    renderKpis(state);
    renderScenario(state);
    renderCharts(state);
    renderActivities(state);
  }

  function renderUnavailable() {
    currentState = null;
    if (els.alerts) {
      els.alerts.textContent = "";
      els.alerts.hidden = true;
    }
    els.kpis.innerHTML =
      '<p class="empty-state">Indicateurs indisponibles.</p>';
    els.activities.textContent = "";
    els.activities.appendChild(emptyTableRow("Données indisponibles"));
    if (els.loadChart) {
      window.charts.lineChart(els.loadChart, [], {
        emptyMessage: "Données indisponibles"
      });
    }
    window.charts.barChart(els.weekKm, [], {
      emptyMessage: "Données indisponibles"
    });
    window.charts.barChart(els.weekTime, [], {
      emptyMessage: "Données indisponibles"
    });
  }

  function readRpeParam() {
    try {
      return new URLSearchParams(window.location.search).get("rpe");
    } catch (error) {
      return null;
    }
  }

  function findPending(pending, id) {
    if (id === null || id === undefined) return null;
    var wanted = String(id);
    for (var i = 0; i < pending.length; i += 1) {
      if (String(pending[i].id) === wanted) return pending[i];
    }
    return null;
  }

  function clearRpeError() {
    if (!els.rpeError) return;
    els.rpeError.textContent = "";
    els.rpeError.hidden = true;
  }

  function showRpeError(message) {
    if (!els.rpeError) return;
    els.rpeError.textContent = message;
    els.rpeError.hidden = false;
  }

  function resetRpeForm() {
    if (!els.rpeForm) return;
    els.rpeForm.reset();
    var radios = els.rpeForm.querySelectorAll('input[name="rpe"]');
    Array.prototype.forEach.call(radios, function (radio) {
      radio.checked = false;
    });
    clearRpeError();
  }

  function fillRpeActivity(activity) {
    if (!els.rpeActivity) return;
    els.rpeActivity.textContent = "";
    var name = document.createElement("strong");
    name.textContent = activity.name ? String(activity.name) : "Sortie";
    els.rpeActivity.appendChild(name);
    var meta = document.createElement("span");
    meta.className = "rpe-activity-meta";
    meta.textContent =
      " · " + formatDay(activity.day) + " · " + sportLabel(activity.sport);
    els.rpeActivity.appendChild(meta);
  }

  function openRpeDialog(activity) {
    if (!els.rpeDialog || !els.rpeForm || !activity) return;
    currentRpeId = String(activity.id);
    resetRpeForm();
    fillRpeActivity(activity);
    if (typeof els.rpeDialog.showModal === "function") {
      if (!els.rpeDialog.open) els.rpeDialog.showModal();
    } else if (!els.rpeDialog.hasAttribute("open")) {
      els.rpeDialog.setAttribute("open", "");
    }
  }

  function closeRpeDialog() {
    currentRpeId = null;
    if (!els.rpeDialog) return;
    if (typeof els.rpeDialog.close === "function") {
      if (els.rpeDialog.open) els.rpeDialog.close();
    } else {
      els.rpeDialog.removeAttribute("open");
    }
  }

  function handlePending(state, preferredId) {
    var pending =
      state && Array.isArray(state.pending) ? state.pending : [];
    pendingIds = pending.map(function (activity) {
      return String(activity.id);
    });

    if (pending.length === 0) {
      closeRpeDialog();
      return;
    }

    // A background reload (e.g. after sync) must not wipe values being typed.
    if (
      els.rpeDialog &&
      els.rpeDialog.open &&
      currentRpeId !== null &&
      pendingIds.indexOf(currentRpeId) !== -1
    ) {
      return;
    }

    var target = findPending(pending, preferredId);
    if (!target) target = findPending(pending, readRpeParam());
    if (!target) target = pending[0];
    openRpeDialog(target);
  }

  function selectInt(element) {
    if (!element || element.value === "") return null;
    var value = Number(element.value);
    return Number.isFinite(value) ? value : null;
  }

  function collectRpeValues() {
    var checked = els.rpeForm
      ? els.rpeForm.querySelector('input[name="rpe"]:checked')
      : null;
    var note = els.rpeNote ? els.rpeNote.value.trim() : "";
    return {
      activity_id: currentRpeId === null ? null : Number(currentRpeId),
      rpe: checked ? Number(checked.value) : null,
      sleep: selectInt(els.rpeSleep),
      fatigue: selectInt(els.rpeFatigue),
      soreness: selectInt(els.rpeSoreness),
      stress: selectInt(els.rpeStress),
      mood: selectInt(els.rpeMood),
      note: note === "" ? null : note
    };
  }

  async function onRpeSave(event) {
    event.preventDefault();
    if (rpeSaving || currentRpeId === null) return;

    // Read every field before the await so nothing is lost on the round trip.
    var values = collectRpeValues();
    if (values.rpe === null) {
      showRpeError("Choisis une note RPE entre 0 et 10.");
      return;
    }

    var savedIndex = pendingIds.indexOf(currentRpeId);
    var nextId =
      savedIndex >= 0 && savedIndex + 1 < pendingIds.length
        ? pendingIds[savedIndex + 1]
        : null;

    rpeSaving = true;
    clearRpeError();
    if (els.rpeSave) {
      els.rpeSave.disabled = true;
      els.rpeSave.setAttribute("aria-busy", "true");
    }

    try {
      var response = await fetch("/api/feedback", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Accept: "application/json"
        },
        body: JSON.stringify(values)
      });

      if (!response.ok) {
        var detail = await readDetail(
          response,
          "erreur " + response.status
        );
        showRpeError("Enregistrement impossible : " + detail + ".");
        return;
      }

      closeRpeDialog();
      await loadState({ preferredPendingId: nextId });
    } catch (error) {
      var message = error && error.message ? error.message : "erreur réseau";
      showRpeError("Enregistrement impossible : " + message + ".");
    } finally {
      rpeSaving = false;
      if (els.rpeSave) {
        els.rpeSave.disabled = false;
        els.rpeSave.setAttribute("aria-busy", "false");
      }
    }
  }

  async function loadState(options) {
    var settings = options || {};
    try {
      var response = await fetch("/api/state", {
        headers: { Accept: "application/json" }
      });
      if (!response.ok) throw new Error("HTTP " + response.status);
      var state = await response.json();
      render(state);
      handlePending(state, settings.preferredPendingId);
      return state;
    } catch (error) {
      renderUnavailable();
      handlePending(null);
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

  if (els.scenarioSwitch) {
    els.scenarioSwitch.addEventListener("click", onScenarioClick);
  }
  if (els.rpeForm) {
    els.rpeForm.addEventListener("submit", onRpeSave);
  }
  if (els.rpeLater) {
    els.rpeLater.addEventListener("click", closeRpeDialog);
  }
  if (els.rpeDialog) {
    // Esc closes the dialog (same as « Plus tard »); it reopens on reload.
    els.rpeDialog.addEventListener("cancel", function () {
      currentRpeId = null;
      clearRpeError();
    });
    els.rpeDialog.addEventListener("close", function () {
      currentRpeId = null;
    });
  }
  els.syncButton.addEventListener("click", onSync);
  loadState();
})();
