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
  var MONTH = new Intl.DateTimeFormat("fr-FR", { month: "short" });
  var MONTH_YEAR = new Intl.DateTimeFormat("fr-FR", {
    month: "short",
    year: "numeric"
  });
  var WEEKDAY = new Intl.DateTimeFormat("fr-FR", { weekday: "short" });
  var WEEK_LABEL = new Intl.DateTimeFormat("fr-FR", {
    day: "numeric",
    month: "short",
    year: "numeric"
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
    volumePeriod: document.getElementById("volume-period"),
    loadChart: document.getElementById("chart-load"),
    alerts: document.getElementById("alerts"),
    scenarioSwitch: document.getElementById("projection-scenario"),
    activities: document.getElementById("activities-body"),
    lastSync: document.getElementById("last-sync"),
    syncButton: document.getElementById("sync-btn"),
    banner: document.getElementById("banner"),
    rpeDialog: document.getElementById("rpe-dialog"),
    rpeForm: document.getElementById("rpe-form"),
    rpeTitle: document.getElementById("rpe-title"),
    rpeActivity: document.getElementById("rpe-activity"),
    rpeStats: document.getElementById("rpe-stats"),
    rpeMap: document.getElementById("rpe-map"),
    rpeError: document.getElementById("rpe-error"),
    rpeSave: document.getElementById("rpe-save"),
    rpeLater: document.getElementById("rpe-later"),
    rpeSleep: document.getElementById("rpe-sleep"),
    rpeFatigue: document.getElementById("rpe-fatigue"),
    rpeSoreness: document.getElementById("rpe-soreness"),
    rpeStress: document.getElementById("rpe-stress"),
    rpeMood: document.getElementById("rpe-mood"),
    rpeNote: document.getElementById("rpe-note"),
    planningSummary: document.getElementById("planning-summary"),
    planningTabs: document.getElementById("planning-tabs"),
    planningList: document.getElementById("planning-list"),
    planningWeek: document.getElementById("planning-week"),
    planningAdd: document.getElementById("planning-add"),
    planningDialog: document.getElementById("planning-dialog"),
    planningForm: document.getElementById("planning-form"),
    planningTitle: document.getElementById("planning-title"),
    planningError: document.getElementById("planning-error"),
    planningDay: document.getElementById("planning-day"),
    planningSport: document.getElementById("planning-sport"),
    planningName: document.getElementById("planning-name"),
    planningDuration: document.getElementById("planning-duration"),
    planningDistance: document.getElementById("planning-distance"),
    planningElevation: document.getElementById("planning-elevation"),
    planningRpe: document.getElementById("planning-rpe"),
    planningNote: document.getElementById("planning-note"),
    planningCancel: document.getElementById("planning-cancel"),
    planningSave: document.getElementById("planning-save"),
    corosRecovery: document.getElementById("coros-recovery"),
    corosSync: document.getElementById("coros-sync"),
    corosStatus: document.getElementById("coros-status"),
    corosBanner: document.getElementById("coros-banner"),
    corosMetrics: document.getElementById("coros-metrics"),
    rpeSleepHint: document.getElementById("rpe-sleep-hint")
  };

  var syncing = false;
  var currentState = null;
  var currentScenario = "maintien";
  var SCENARIOS = ["maintien", "repos", "progression"];
  var currentPeriod = "month";
  var PERIODS = ["week", "month", "year"];
  var pendingIds = [];
  var currentRpeId = null;
  var rpeSaving = false;
  // Incremented on every open/close so a late detail response is never applied.
  var detailSeq = 0;
  // Consumed once by handlePending so a deep link does not reopen a rated ride.
  var deepLinkId = readRpeParam();
  var currentPlanning = null;
  var currentPlanningId = null;
  var planningSaving = false;
  var currentPlanningView = "list";
  var weekOffset = 0;
  var corosSyncing = false;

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

  function buildForecastSeries(daily, forecast) {
    if (!Array.isArray(forecast) || forecast.length === 0) return null;
    var last = null;
    (daily || []).forEach(function (point) {
      if (!point || !point.day || point.ctl === null || point.ctl === undefined || point.ctl === "") return;
      var value = finiteNumber(point.ctl);
      if (value === null) return;
      last = { x: String(point.day), y: value };
    });
    if (!last) return null;
    var points = [{ x: last.x, y: last.y }];
    forecast.forEach(function (point) {
      if (!point || !point.day || point.ctl === null || point.ctl === undefined || point.ctl === "") return;
      var value = finiteNumber(point.ctl);
      if (value === null) return;
      points.push({ x: String(point.day), y: value });
    });
    if (points.length < 2) return null;
    return {
      name: "CTL prévu (planning)",
      color: "#f59e0b",
      dashed: true,
      width: 2,
      showInLegend: true,
      points: points
    };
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

    var forecastSeries = buildForecastSeries(daily, state && state.forecast);
    if (forecastSeries) series.push(forecastSeries);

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
        var orderedNames = ["CTL (forme)", "ATL (fatigue)", "TSB (fraîcheur)", "CTL prévu (planning)"];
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

  function localDayString(date) {
    var year = date.getFullYear();
    var month = String(date.getMonth() + 1).padStart(2, "0");
    var day = String(date.getDate()).padStart(2, "0");
    return year + "-" + month + "-" + day;
  }

  function referenceDate(state) {
    var raw = state && state.today ? String(state.today) : "";
    var parts = raw.split("-").map(Number);
    if (parts.length === 3 && parts.every(Number.isFinite)) {
      return new Date(parts[0], parts[1] - 1, parts[2]);
    }
    var now = new Date();
    return new Date(now.getFullYear(), now.getMonth(), now.getDate());
  }

  function formatMonth(iso) {
    var parts = String(iso || "").split("-").map(Number);
    if (parts.length !== 2 || !parts.every(Number.isFinite)) {
      return String(iso || "");
    }
    return MONTH.format(new Date(parts[0], parts[1] - 1, 1));
  }

  function formatMonthYear(iso) {
    var parts = String(iso || "").split("-").map(Number);
    if (parts.length !== 2 || !parts.every(Number.isFinite)) {
      return String(iso || "");
    }
    return MONTH_YEAR.format(new Date(parts[0], parts[1] - 1, 1));
  }

  // Buckets are always complete (zero-filled) so the x-axis never shifts.
  function volumeSeries(state, period) {
    var today = referenceDate(state);
    var buckets = [];
    var byKey = {};
    var i;
    var bucket;

    if (period === "year") {
      for (i = 11; i >= 0; i -= 1) {
        var monthDate = new Date(today.getFullYear(), today.getMonth() - i, 1);
        var monthKey =
          monthDate.getFullYear() +
          "-" +
          String(monthDate.getMonth() + 1).padStart(2, "0");
        bucket = { x: monthKey, km: 0, seconds: 0 };
        buckets.push(bucket);
        byKey[monthKey] = bucket;
      }
    } else {
      var count = period === "week" ? 7 : 30;
      for (i = count - 1; i >= 0; i -= 1) {
        var dayDate = new Date(
          today.getFullYear(),
          today.getMonth(),
          today.getDate() - i
        );
        var dayKey = localDayString(dayDate);
        bucket = { x: dayKey, km: 0, seconds: 0 };
        buckets.push(bucket);
        byKey[dayKey] = bucket;
      }
    }

    var activities =
      state && Array.isArray(state.activities) ? state.activities : [];
    activities.forEach(function (activity) {
      var day = String(activity.day || "");
      var key = period === "year" ? day.slice(0, 7) : day;
      var target = byKey[key];
      if (!target) return;
      target.km += Number(activity.distance_km) || 0;
      target.seconds += Number(activity.moving_time_s) || 0;
    });

    return {
      km: buckets.map(function (item) {
        return { x: item.x, y: item.km };
      }),
      time: buckets.map(function (item) {
        return { x: item.x, y: item.seconds / 3600 };
      })
    };
  }

  function renderPeriodButtons() {
    if (!els.volumePeriod) return;
    var buttons = els.volumePeriod.querySelectorAll("[data-period]");
    Array.prototype.forEach.call(buttons, function (button) {
      var active = button.getAttribute("data-period") === currentPeriod;
      button.classList.toggle("is-active", active);
      button.setAttribute("aria-pressed", active ? "true" : "false");
    });
  }

  function onPeriodClick(event) {
    var button = event.target.closest("[data-period]");
    if (!button || !els.volumePeriod || !els.volumePeriod.contains(button)) {
      return;
    }
    var period = button.getAttribute("data-period");
    if (PERIODS.indexOf(period) === -1) return;
    currentPeriod = period;
    renderPeriodButtons();
    if (currentState) renderCharts(currentState);
  }

  function renderCharts(state) {
    renderPeriodButtons();
    var series = volumeSeries(state, currentPeriod);
    var isYear = currentPeriod === "year";
    var formatX = isYear ? formatMonth : formatDay;
    var formatTooltipX = isYear ? formatMonthYear : formatDay;

    window.charts.barChart(els.weekKm, series.km, {
      ariaLabel: "Distance parcourue sur la période, en kilomètres",
      emptyMessage: "Aucune donnée sur la période",
      unit: "km",
      height: 250,
      formatX: formatX,
      formatTooltipX: formatTooltipX,
      formatValue: function (value) {
        return formatKm(value) + " km";
      }
    });

    window.charts.barChart(els.weekTime, series.time, {
      ariaLabel: "Temps d'activité sur la période, en heures",
      emptyMessage: "Aucune donnée sur la période",
      unit: "h",
      height: 250,
      formatX: formatX,
      formatTooltipX: formatTooltipX,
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
      row.classList.add("activity-row");
      row.tabIndex = 0;
      row.setAttribute(
        "aria-label",
        "Noter ou modifier " + (activity.name || "cette sortie")
      );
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
      var rpeCell = appendCell(
        row,
        "",
        "cell-num cell-rpe" + (unrated ? " is-empty" : "")
      );
      var rpeButton = document.createElement("button");
      rpeButton.type = "button";
      rpeButton.className = "rpe-btn";
      rpeButton.textContent = unrated ? "Noter" : String(activity.rpe);
      rpeButton.title = unrated ? "Noter" : "Modifier le RPE";
      rpeButton.setAttribute(
        "aria-label",
        (unrated ? "Noter" : "Modifier le RPE de") +
          " " + (activity.name || "cette sortie")
      );
      rpeCell.appendChild(rpeButton);
      fragment.appendChild(row);
    });
    els.activities.appendChild(fragment);
  }

  function corosStat(label, value) {
    var stat = document.createElement("div");
    stat.className = "coros-stat";
    var labelElement = document.createElement("span");
    labelElement.className = "coros-stat-label";
    labelElement.textContent = label;
    stat.appendChild(labelElement);
    var valueElement = document.createElement("span");
    valueElement.className = "coros-stat-value";
    valueElement.textContent = value;
    stat.appendChild(valueElement);
    return stat;
  }

  // Number(null) is 0, so missing COROS values must be guarded explicitly
  // before any Number() conversion; a genuine stored 0 still returns 0.
  function corosNumber(value) {
    if (value === null || value === undefined || value === "") return null;
    var n = Number(value);
    return Number.isFinite(n) ? n : null;
  }

  function corosIntText(value) {
    var n = corosNumber(value);
    if (n === null) return "—";
    return INTEGER.format(Math.round(n));
  }

  function corosLoadText(value) {
    if (corosNumber(value) === null) return "—";
    return formatLoadValue(value);
  }

  function corosUnitText(text, unit) {
    return text === "—" ? text : text + " " + unit;
  }

  function showCorosBanner(message) {
    if (!els.corosBanner) return;
    els.corosBanner.setAttribute("role", "alert");
    els.corosBanner.textContent = message;
    els.corosBanner.hidden = false;
  }

  function renderCoros(state) {
    var coros =
      state && state.coros && typeof state.coros === "object"
        ? state.coros
        : {};
    var error = coros.error ? String(coros.error) : "";

    if (els.corosStatus) {
      if (error) {
        els.corosStatus.textContent = "Erreur : " + error;
      } else if (coros.synced_at) {
        els.corosStatus.textContent =
          "Synchronisé le " + formatSync(coros.synced_at);
      } else {
        els.corosStatus.textContent = "Jamais synchronisé";
      }
    }

    if (els.corosBanner) {
      if (error) {
        showCorosBanner(
          "Session COROS expirée : relance `coros-mcp login-start` — " + error
        );
      } else {
        els.corosBanner.textContent = "";
        els.corosBanner.hidden = true;
      }
    }

    if (!els.corosMetrics) return;
    els.corosMetrics.textContent = "";

    var today =
      coros.today && typeof coros.today === "object" ? coros.today : null;
    if (!today) {
      var empty = document.createElement("p");
      empty.className = "coros-empty";
      empty.textContent = "Aucune donnée COROS — synchronise";
      els.corosMetrics.appendChild(empty);
      return;
    }

    var sleepParts = [];
    if (corosNumber(today.sleep_total_s) !== null) {
      sleepParts.push(formatDuration(today.sleep_total_s));
    }
    if (corosNumber(today.sleep_score) !== null) {
      sleepParts.push(corosIntText(today.sleep_score) + " /100");
    }

    var recoveryParts = [];
    if (corosNumber(today.recovery_pct) !== null) {
      recoveryParts.push(corosIntText(today.recovery_pct) + " %");
    }
    if (today.recovery_level) recoveryParts.push(String(today.recovery_level));

    els.corosMetrics.appendChild(
      corosStat(
        "Sommeil",
        sleepParts.length > 0 ? sleepParts.join(" · ") : "—"
      )
    );
    els.corosMetrics.appendChild(
      corosStat("HRV", corosUnitText(corosIntText(today.hrv), "ms"))
    );
    els.corosMetrics.appendChild(
      corosStat(
        "FC de repos",
        corosUnitText(corosIntText(today.resting_hr), "bpm")
      )
    );
    els.corosMetrics.appendChild(corosStat("Stress", corosIntText(today.stress)));
    els.corosMetrics.appendChild(
      corosStat("Charge courte", corosLoadText(today.training_load_short))
    );
    els.corosMetrics.appendChild(
      corosStat("Charge longue", corosLoadText(today.training_load_long))
    );
    els.corosMetrics.appendChild(
      corosStat(
        "Récupération",
        recoveryParts.length > 0 ? recoveryParts.join(" · ") : "—"
      )
    );
    els.corosMetrics.appendChild(
      corosStat("VO2max", corosLoadText(today.vo2max))
    );
  }

  function render(state) {
    currentState = state;
    els.lastSync.textContent =
      "Dernière synchro : " + formatSync(state.last_sync);
    renderAlerts(state);
    renderKpis(state);
    renderCoros(state);
    renderScenario(state);
    renderCharts(state);
    renderActivities(state);
  }

  function renderUnavailable() {
    currentState = null;
    renderCoros(null);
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

  function normalizedId(value) {
    if (value === null || value === undefined) return null;
    var text = String(value);
    return text === "" ? null : text;
  }

  function findPending(pending, id) {
    var wanted = normalizedId(id);
    if (wanted === null) return null;
    for (var i = 0; i < pending.length; i += 1) {
      if (String(pending[i].id) === wanted) return pending[i];
    }
    return null;
  }

  function findActivity(activities, id) {
    var wanted = normalizedId(id);
    if (wanted === null || !Array.isArray(activities)) return null;
    for (var i = 0; i < activities.length; i += 1) {
      if (activities[i] && String(activities[i].id) === wanted) {
        return activities[i];
      }
    }
    return null;
  }

  function activityIdFromTarget(target) {
    if (!target || typeof target.closest !== "function") return null;
    var row = target.closest("tr[data-activity-id]");
    if (!row) return null;
    if (!els.activities || !els.activities.contains(row)) return null;
    return row.getAttribute("data-activity-id");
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

  function setSleepCorosHintVisible(visible) {
    if (!els.rpeSleepHint) return;
    els.rpeSleepHint.hidden = !visible;
  }

  function resetRpeForm() {
    if (!els.rpeForm) return;
    els.rpeForm.reset();
    var radios = els.rpeForm.querySelectorAll('input[name="rpe"]');
    Array.prototype.forEach.call(radios, function (radio) {
      radio.checked = false;
    });
    clearRpeError();
    setSleepCorosHintVisible(false);
  }

  function statCell(label, value) {
    var cell = document.createElement("div");
    cell.className = "rpe-stat";
    var labelElement = document.createElement("span");
    labelElement.className = "rpe-stat-label";
    labelElement.textContent = label;
    cell.appendChild(labelElement);
    var valueElement = document.createElement("span");
    valueElement.className = "rpe-stat-value";
    valueElement.textContent = value;
    cell.appendChild(valueElement);
    return cell;
  }

  function fillRpeActivity(activity) {
    if (els.rpeActivity) {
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

    if (!els.rpeStats) return;
    els.rpeStats.textContent = "";
    els.rpeStats.appendChild(
      statCell("Distance", formatKm(activity.distance_km) + " km")
    );
    els.rpeStats.appendChild(
      statCell(
        "D+",
        INTEGER.format(Number(activity.elevation_m) || 0) + " m"
      )
    );
    els.rpeStats.appendChild(
      statCell("Durée", formatDuration(activity.moving_time_s))
    );
  }

  function setRpeTitle(rated) {
    if (!els.rpeTitle) return;
    els.rpeTitle.textContent = rated ? "Modifie ta note" : "Note ta sortie";
  }

  function estimatedCorosSleep(day) {
    if (!currentState || day === null || day === undefined || day === "") {
      return null;
    }
    var dayStr = String(day);
    var wellnessList = Array.isArray(currentState.wellness)
      ? currentState.wellness
      : [];
    var entry = null;
    for (var i = 0; i < wellnessList.length; i += 1) {
      if (
        wellnessList[i] &&
        String(wellnessList[i].day || "") === dayStr
      ) {
        entry = wellnessList[i];
        break;
      }
    }
    // A manual Hooper sleep always wins over the COROS estimate.
    if (entry && entry.sleep_source === "hooper") return null;
    if (entry && entry.sleep_source === "coros") {
      var merged = corosNumber(entry.sleep);
      if (merged !== null) return Math.round(merged);
    }
    // COROS-only day with no wellness row: sleep_source stays None, so fall
    // back to today's COROS estimate.
    var coros =
      currentState.coros && typeof currentState.coros === "object"
        ? currentState.coros
        : null;
    var todayRow =
      coros && coros.today && typeof coros.today === "object"
        ? coros.today
        : null;
    if (todayRow && String(currentState.today || "") === dayStr) {
      var estimated = corosNumber(todayRow.sleep_estimated);
      if (estimated !== null) return Math.round(estimated);
    }
    return null;
  }

  function preselectCorosSleep(day) {
    if (!els.rpeSleep) return;
    var estimated = estimatedCorosSleep(day);
    if (estimated === null) {
      setSleepCorosHintVisible(false);
      return;
    }
    var text = String(estimated);
    // The field may already hold the estimate preselected at dialog open
    // (this runs again after the detail loads): keep the provenance hint.
    if (els.rpeSleep.value === text) {
      setSleepCorosHintVisible(true);
      return;
    }
    // Never overwrite a choice already made by the user.
    if (els.rpeSleep.value) {
      setSleepCorosHintVisible(false);
      return;
    }
    for (var i = 0; i < els.rpeSleep.options.length; i += 1) {
      if (els.rpeSleep.options[i].value === text) {
        els.rpeSleep.value = text;
        setSleepCorosHintVisible(true);
        return;
      }
    }
    setSleepCorosHintVisible(false);
  }

  function openRpeDialog(activity) {
    if (!els.rpeDialog || !els.rpeForm || !activity) return;
    currentRpeId = String(activity.id);
    resetRpeForm();
    setRpeTitle(
      Boolean(activity.rated) || (activity.rpe !== null && activity.rpe !== undefined)
    );
    fillRpeActivity(activity);
    preselectCorosSleep(activity.day);
    if (typeof els.rpeDialog.showModal === "function") {
      if (!els.rpeDialog.open) els.rpeDialog.showModal();
    } else if (!els.rpeDialog.hasAttribute("open")) {
      els.rpeDialog.setAttribute("open", "");
    }
  }

  function closeRpeDialog() {
    detailSeq += 1;
    currentRpeId = null;
    if (!els.rpeDialog) return;
    if (typeof els.rpeDialog.close === "function") {
      if (els.rpeDialog.open) els.rpeDialog.close();
    } else {
      els.rpeDialog.removeAttribute("open");
    }
  }

  function svgElement(name, attributes) {
    var element = document.createElementNS("http://www.w3.org/2000/svg", name);
    Object.keys(attributes).forEach(function (key) {
      element.setAttribute(key, String(attributes[key]));
    });
    return element;
  }

  function finiteCoordinate(value) {
    if (typeof value === "number") {
      return Number.isFinite(value) ? value : null;
    }
    if (typeof value === "string" && value.trim() !== "") {
      var parsed = Number(value);
      return Number.isFinite(parsed) ? parsed : null;
    }
    return null;
  }

  function roundCoordinate(value) {
    return Math.round(value * 10) / 10;
  }

  function buildRouteSvg(points) {
    if (!Array.isArray(points) || points.length < 2) return null;

    var coords = [];
    for (var i = 0; i < points.length; i += 1) {
      var point = points[i];
      if (!Array.isArray(point) || point.length < 2) return null;
      var lat = finiteCoordinate(point[0]);
      var lon = finiteCoordinate(point[1]);
      if (lat === null || lon === null) return null;
      coords.push([lat, lon]);
    }
    if (coords.length < 2) return null;

    var width = 600;
    var height = 280;
    var pad = 20;
    var minLat = Infinity;
    var maxLat = -Infinity;
    var minLon = Infinity;
    var maxLon = -Infinity;
    coords.forEach(function (point) {
      if (point[0] < minLat) minLat = point[0];
      if (point[0] > maxLat) maxLat = point[0];
      if (point[1] < minLon) minLon = point[1];
      if (point[1] > maxLon) maxLon = point[1];
    });

    var latSpan = maxLat - minLat;
    var lonSpan = maxLon - minLon;
    // A degenerate bounding box must never divide by zero.
    var span = Math.max(latSpan, lonSpan) || 1e-9;
    var innerWidth = width - pad * 2;
    var innerHeight = height - pad * 2;
    var scale = Math.min(innerWidth, innerHeight) / span;
    var offsetX = pad + (innerWidth - lonSpan * scale) / 2;
    var offsetY = pad + (innerHeight - latSpan * scale) / 2;

    function project(item) {
      return [
        roundCoordinate(offsetX + (item[1] - minLon) * scale),
        // Latitude grows upwards while SVG y grows downwards.
        roundCoordinate(offsetY + (maxLat - item[0]) * scale)
      ];
    }

    var projected = coords.map(project);
    var path = projected
      .map(function (item) {
        return item[0] + " " + item[1];
      })
      .join(" L ");

    var svg = svgElement("svg", {
      viewBox: "0 0 " + width + " " + height,
      preserveAspectRatio: "xMidYMid meet",
      focusable: "false"
    });
    svg.setAttribute("aria-hidden", "true");
    svg.appendChild(
      svgElement("path", {
        d: "M " + path,
        fill: "none",
        stroke: "#fc4c02",
        "stroke-width": 4,
        "stroke-linecap": "round",
        "stroke-linejoin": "round"
      })
    );

    var start = projected[0];
    var end = projected[projected.length - 1];
    svg.appendChild(
      svgElement("circle", {
        cx: start[0],
        cy: start[1],
        r: 7,
        fill: "#15803d"
      })
    );
    svg.appendChild(
      svgElement("circle", {
        cx: end[0],
        cy: end[1],
        r: 7,
        fill: "#9a3412"
      })
    );
    return svg;
  }

  function renderRouteMessage(message) {
    if (!els.rpeMap) return;
    els.rpeMap.textContent = "";
    var paragraph = document.createElement("p");
    paragraph.className = "rpe-map-empty";
    paragraph.textContent = message;
    els.rpeMap.appendChild(paragraph);
  }

  function renderRoute(activity, route) {
    if (!els.rpeMap) return;
    els.rpeMap.textContent = "";
    var svg = buildRouteSvg(route);
    if (svg) {
      els.rpeMap.appendChild(svg);
      var legend = document.createElement("p");
      legend.className = "rpe-map-legend";
      legend.textContent = "Départ · Arrivée";
      els.rpeMap.appendChild(legend);
      return;
    }

    var empty = document.createElement("p");
    empty.className = "rpe-map-empty";
    var sport = activity && activity.sport ? String(activity.sport) : "";
    empty.textContent =
      sport === "VirtualRun"
        ? "Sortie sur tapis — pas de tracé GPS."
        : "Pas de tracé GPS pour cette sortie.";
    els.rpeMap.appendChild(empty);
  }

  async function fetchDetail(id) {
    var response = await fetch(
      "/api/activities/" + encodeURIComponent(String(id)),
      { headers: { Accept: "application/json" } }
    );
    if (!response.ok) throw new Error("HTTP " + response.status);
    return response.json();
  }

  function setSelectValue(element, value) {
    if (!element) return;
    if (value === null || value === undefined || value === "") {
      element.value = "";
      return;
    }
    element.value = String(value);
  }

  function applyDetail(detail) {
    if (!detail || typeof detail !== "object") return;
    var activity =
      detail.activity && typeof detail.activity === "object"
        ? detail.activity
        : {};

    var rpe = activity.rpe;
    setRpeTitle(
      Boolean(activity.rated) || (rpe !== null && rpe !== undefined)
    );
    if (rpe !== null && rpe !== undefined) {
      var radio = els.rpeForm
        ? els.rpeForm.querySelector(
            'input[name="rpe"][value="' + String(rpe) + '"]'
          )
        : null;
      if (radio) radio.checked = true;
    }

    if (els.rpeNote) {
      els.rpeNote.value = activity.note ? String(activity.note) : "";
    }

    var wellness =
      detail.wellness && typeof detail.wellness === "object"
        ? detail.wellness
        : {};
    if (wellness.sleep !== null && wellness.sleep !== undefined) {
      setSelectValue(els.rpeSleep, wellness.sleep);
      setSleepCorosHintVisible(false);
    } else {
      // No manual sleep: keep any value already present (preselected at
      // dialog open or typed by the user) and preselect the COROS estimate
      // only when the field is still empty.
      preselectCorosSleep(activity.day);
    }
    setSelectValue(els.rpeFatigue, wellness.fatigue);
    setSelectValue(els.rpeSoreness, wellness.soreness);
    setSelectValue(els.rpeStress, wellness.stress);
    setSelectValue(els.rpeMood, wellness.mood);

    renderRoute(activity, detail.route);
  }

  function openActivity(activity) {
    if (!activity || activity.id === null || activity.id === undefined) return;
    var wantedId = String(activity.id);
    detailSeq += 1;
    var token = detailSeq;
    openRpeDialog(activity);
    renderRouteMessage("Chargement du tracé…");

    fetchDetail(wantedId)
      .then(function (detail) {
        if (token !== detailSeq) return;
        if (!els.rpeDialog || !els.rpeDialog.open) return;
        if (currentRpeId !== wantedId) return;
        applyDetail(detail);
      })
      .catch(function () {
        if (token !== detailSeq) return;
        if (!els.rpeDialog || !els.rpeDialog.open) return;
        if (currentRpeId !== wantedId) return;
        renderRouteMessage(
          "Détail indisponible — tu peux quand même noter la sortie."
        );
      });
  }

  function handlePending(state, preferredId) {
    var pending = state && Array.isArray(state.pending) ? state.pending : [];
    var activities =
      state && Array.isArray(state.activities) ? state.activities : [];
    pendingIds = pending.map(function (activity) {
      return String(activity.id);
    });

    var wanted = normalizedId(preferredId);
    if (wanted === null) wanted = normalizedId(deepLinkId);
    // Deep links are consumed once: a rated activity must not reopen on reload.
    deepLinkId = null;

    // A background reload (e.g. after sync) must not wipe values being typed.
    if (els.rpeDialog && els.rpeDialog.open && currentRpeId !== null) {
      return;
    }

    if (wanted !== null) {
      var target = findPending(pending, wanted);
      if (!target) target = findActivity(activities, wanted);
      if (target) {
        openActivity(target);
        return;
      }
      // Unknown id: do not silently open an unrelated ride.
      closeRpeDialog();
      return;
    }

    if (pending.length === 0) {
      closeRpeDialog();
      return;
    }
    openActivity(pending[0]);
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

    // Stay on the next pending ride. An out-of-window activity is not in
    // pendingIds, so nextId stays null and the next pass opens pending[0].
    var savedIndex = pendingIds.indexOf(currentRpeId);
    var nextId = null;
    if (savedIndex !== -1 && savedIndex + 1 < pendingIds.length) {
      nextId = pendingIds[savedIndex + 1];
    }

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

  function planningToday(payload) {
    if (payload && payload.today) return String(payload.today);
    if (currentState && currentState.today) return String(currentState.today);
    return "";
  }

  function clearPlanningError() {
    if (!els.planningError) return;
    els.planningError.textContent = "";
    els.planningError.hidden = true;
  }

  function showPlanningError(message) {
    if (!els.planningError) return;
    els.planningError.textContent = message;
    els.planningError.hidden = false;
  }

  function formatDeltaPct(value) {
    var n = finiteNumber(value);
    if (n === null) return "—";
    var rounded = Math.round(n * 10) / 10;
    var sign = rounded > 0 ? "+" : "";
    return sign + NUMBER.format(rounded) + " %";
  }

  function planningStat(label, value) {
    var stat = document.createElement("div");
    stat.className = "planning-stat";
    var labelElement = document.createElement("span");
    labelElement.className = "planning-stat-label";
    labelElement.textContent = label;
    stat.appendChild(labelElement);
    var valueElement = document.createElement("span");
    valueElement.className = "planning-stat-value";
    valueElement.textContent = value;
    stat.appendChild(valueElement);
    return stat;
  }

  function hasFuturePlanningSessions(payload) {
    var source = payload && typeof payload === "object" ? payload : currentPlanning;
    if (!source || !Array.isArray(source.sessions)) {
      source = currentPlanning;
    }
    if (!source || !Array.isArray(source.sessions)) return null;
    var today = planningToday(source) || localDayString(new Date());
    return source.sessions.some(function (session) {
      if (!session || typeof session !== "object" || session.deleted) return false;
      return String(session.day || "") >= today;
    });
  }

  function renderPlanningSummary(summary, payload) {
    if (!els.planningSummary) return;
    els.planningSummary.textContent = "";
    if (!summary || typeof summary !== "object") {
      var empty = document.createElement("p");
      empty.className = "planning-empty";
      empty.textContent = "Résumé du planning indisponible.";
      els.planningSummary.appendChild(empty);
      return;
    }
    if (hasFuturePlanningSessions(payload) === false) {
      var noFuture = document.createElement("p");
      noFuture.className = "planning-empty";
      noFuture.textContent = "Aucune séance planifiée";
      els.planningSummary.appendChild(noFuture);
      els.planningSummary.appendChild(
        planningStat("Charge prévue (semaine)", formatLoadValue(0))
      );
      els.planningSummary.appendChild(
        planningStat("Charge réalisée (semaine)", formatLoadValue(0))
      );
      els.planningSummary.appendChild(planningStat("Écart", formatDeltaPct(0)));
      els.planningSummary.appendChild(planningStat("TSB à J+7", formatLoadValue(0)));
      return;
    }
    els.planningSummary.appendChild(
      planningStat("Charge prévue (semaine)", formatLoadValue(summary.week_planned_load))
    );
    els.planningSummary.appendChild(
      planningStat("Charge réalisée (semaine)", formatLoadValue(summary.week_actual_load))
    );
    els.planningSummary.appendChild(planningStat("Écart", formatDeltaPct(summary.delta_pct)));
    els.planningSummary.appendChild(planningStat("TSB à J+7", formatLoadValue(summary.tsb_j7)));
  }

  function planningDetail(text) {
    var detail = document.createElement("span");
    detail.className = "planning-detail";
    detail.textContent = text;
    return detail;
  }

  function planningSessionCard(session) {
    var card = document.createElement("article");
    card.className = "planning-session";
    card.dataset.planningId = String(session.id);

    var head = document.createElement("div");
    head.className = "planning-session-head";
    var title = document.createElement("h3");
    title.className = "planning-session-title";
    title.textContent = session.name ? String(session.name) : sportLabel(session.sport);
    head.appendChild(title);
    if (session.source === "manual") {
      var badge = document.createElement("span");
      badge.className = "planning-badge";
      badge.textContent = "Manuel";
      head.appendChild(badge);
    }
    card.appendChild(head);

    var meta = document.createElement("p");
    meta.className = "planning-session-meta";
    meta.textContent =
      formatDay(session.day) +
      (session.start_time ? " · " + String(session.start_time) : "") +
      " · " +
      sportLabel(session.sport);
    card.appendChild(meta);

    var details = document.createElement("div");
    details.className = "planning-session-details";
    var hasDuration =
      session.duration_s !== null &&
      session.duration_s !== undefined &&
      finiteNumber(session.duration_s) !== null;
    if (hasDuration) {
      details.appendChild(planningDetail("Durée : " + formatDuration(session.duration_s)));
      var hasLoad =
        session.planned_load !== null &&
        session.planned_load !== undefined &&
        finiteNumber(session.planned_load) !== null;
      if (hasLoad) {
        details.appendChild(
          planningDetail("Charge prévue : " + formatLoadValue(session.planned_load))
        );
      }
    } else {
      details.appendChild(planningDetail("durée non renseignée"));
    }
    if (finiteNumber(session.distance_m) !== null) {
      details.appendChild(
        planningDetail("Distance : " + formatKm(Number(session.distance_m) / 1000) + " km")
      );
    }
    if (finiteNumber(session.elevation_m) !== null) {
      details.appendChild(
        planningDetail(
          "D+ : " + INTEGER.format(Number(session.elevation_m) || 0) + " m"
        )
      );
    }
    if (finiteNumber(session.target_rpe) !== null) {
      details.appendChild(planningDetail("RPE prévu : " + String(session.target_rpe)));
    }
    card.appendChild(details);

    if (session.note) {
      var note = document.createElement("p");
      note.className = "planning-session-note";
      note.textContent = String(session.note);
      card.appendChild(note);
    }

    var actions = document.createElement("div");
    actions.className = "planning-session-actions";
    var editButton = document.createElement("button");
    editButton.type = "button";
    editButton.className = "btn btn-ghost planning-session-btn";
    editButton.textContent = "Modifier";
    editButton.setAttribute("data-planning-action", "edit");
    editButton.setAttribute(
      "aria-label",
      "Modifier " + (session.name ? String(session.name) : "cette séance")
    );
    actions.appendChild(editButton);

    var deleteButton = document.createElement("button");
    deleteButton.type = "button";
    deleteButton.className = "btn btn-ghost planning-session-btn planning-delete-btn";
    deleteButton.textContent = "Supprimer";
    deleteButton.setAttribute("data-planning-action", "delete");
    deleteButton.setAttribute(
      "aria-label",
      "Supprimer " + (session.name ? String(session.name) : "cette séance")
    );
    actions.appendChild(deleteButton);
    card.appendChild(actions);

    return card;
  }

  function planningDayDate(iso) {
    if (!iso) return null;
    var parts = String(iso).split("-").map(Number);
    if (parts.length !== 3 || !parts.every(Number.isFinite)) return null;
    return new Date(parts[0], parts[1] - 1, parts[2]);
  }

  function weekStart(date, offset) {
    var base =
      date instanceof Date
        ? new Date(date.getFullYear(), date.getMonth(), date.getDate())
        : planningDayDate(date);
    if (!base || Number.isNaN(base.getTime())) {
      var now = new Date();
      base = new Date(now.getFullYear(), now.getMonth(), now.getDate());
    }
    var shift = finiteNumber(offset);
    if (shift === null) shift = 0;
    shift = Math.trunc(shift);
    var mondayOffset = (base.getDay() + 6) % 7;
    return new Date(
      base.getFullYear(),
      base.getMonth(),
      base.getDate() - mondayOffset + shift * 7
    );
  }

  function planningWeekPill(session) {
    var pill = document.createElement("button");
    pill.type = "button";
    pill.className = "planning-week-pill";
    pill.setAttribute("data-planning-id", String(session.id));
    var label = sportLabel(session.sport);
    var hasDuration =
      session.duration_s !== null &&
      session.duration_s !== undefined &&
      finiteNumber(session.duration_s) !== null;
    if (hasDuration) {
      label += " · " + formatDuration(session.duration_s);
      var hasLoad =
        session.planned_load !== null &&
        session.planned_load !== undefined &&
        finiteNumber(session.planned_load) !== null;
      if (hasLoad) {
        label += " · " + formatLoadValue(session.planned_load);
      }
    }
    pill.textContent = label;
    pill.title = session.name ? String(session.name) : label;
    pill.setAttribute(
      "aria-label",
      "Modifier la séance " +
        (session.name ? String(session.name) : label) +
        " le " +
        formatDay(session.day)
    );
    return pill;
  }

  function renderPlanningWeek(sessions) {
    if (!els.planningWeek) return;
    var today =
      planningDayDate(planningToday(currentPlanning)) ||
      (function () {
        var now = new Date();
        return new Date(now.getFullYear(), now.getMonth(), now.getDate());
      })();
    var todayStr = localDayString(today);
    var start = weekStart(today, weekOffset);
    var end = new Date(start.getFullYear(), start.getMonth(), start.getDate() + 6);

    var byDay = Object.create(null);
    var weekSessions = (Array.isArray(sessions) ? sessions.slice() : []).filter(
      function (session) {
        return session && typeof session === "object" && !session.deleted;
      }
    );
    weekSessions.sort(function (a, b) {
      var dayA = String(a.day || "");
      var dayB = String(b.day || "");
      if (dayA !== dayB) return dayA < dayB ? -1 : 1;
      var timeA = String(a.start_time || "");
      var timeB = String(b.start_time || "");
      if (timeA !== timeB) return timeA < timeB ? -1 : 1;
      return Number(a.id || 0) - Number(b.id || 0);
    });
    weekSessions.forEach(function (session) {
      var day = String(session.day || "");
      if (!planningDayDate(day)) return;
      if (!byDay[day]) byDay[day] = [];
      byDay[day].push(session);
    });

    els.planningWeek.textContent = "";

    var nav = document.createElement("div");
    nav.className = "planning-week-nav";
    nav.setAttribute("role", "group");
    nav.setAttribute("aria-label", "Navigation par semaine");

    var prevButton = document.createElement("button");
    prevButton.type = "button";
    prevButton.className = "scenario-btn planning-week-btn";
    prevButton.setAttribute("data-week-offset", "-1");
    prevButton.setAttribute("aria-label", "Semaine précédente");
    prevButton.textContent = "‹";
    nav.appendChild(prevButton);

    var weekLabel = document.createElement("span");
    weekLabel.className = "planning-week-label";
    weekLabel.id = "planning-week-label";
    weekLabel.setAttribute("aria-live", "polite");
    weekLabel.textContent =
      WEEK_LABEL.format(start) + " – " + WEEK_LABEL.format(end);
    nav.appendChild(weekLabel);

    var nextButton = document.createElement("button");
    nextButton.type = "button";
    nextButton.className = "scenario-btn planning-week-btn";
    nextButton.setAttribute("data-week-offset", "1");
    nextButton.setAttribute("aria-label", "Semaine suivante");
    nextButton.textContent = "›";
    nav.appendChild(nextButton);
    els.planningWeek.appendChild(nav);

    var scroll = document.createElement("div");
    scroll.className = "planning-week-scroll";
    var grid = document.createElement("div");
    grid.className = "planning-week-grid";
    grid.id = "planning-week-grid";

    for (var i = 0; i < 7; i += 1) {
      var dayDate = new Date(
        start.getFullYear(),
        start.getMonth(),
        start.getDate() + i
      );
      var dayStr = localDayString(dayDate);
      var cell = document.createElement("div");
      cell.className =
        "planning-week-day" +
        (weekOffset === 0 && dayStr === todayStr ? " is-today" : "");
      var head = document.createElement("div");
      head.className = "planning-week-day-head";
      head.textContent = WEEKDAY.format(dayDate) + " " + dayDate.getDate();
      cell.appendChild(head);
      (byDay[dayStr] || []).forEach(function (session) {
        cell.appendChild(planningWeekPill(session));
      });
      grid.appendChild(cell);
    }
    scroll.appendChild(grid);
    els.planningWeek.appendChild(scroll);
  }

  function onPlanningWeekClick(event) {
    if (!event.target.closest) return;
    var navButton = event.target.closest("[data-week-offset]");
    if (navButton && els.planningWeek && els.planningWeek.contains(navButton)) {
      var delta = finiteNumber(navButton.getAttribute("data-week-offset"));
      if (delta === null) return;
      weekOffset += Math.trunc(delta);
      var sessions =
        currentPlanning && Array.isArray(currentPlanning.sessions)
          ? currentPlanning.sessions
          : [];
      renderPlanningWeek(sessions);
      return;
    }
    var pill = event.target.closest("[data-planning-id]");
    if (!pill || !els.planningWeek || !els.planningWeek.contains(pill)) return;
    var session = findPlanningSession(pill.getAttribute("data-planning-id"));
    if (session) openPlanningDialog(session);
  }

  function renderPlanning(payload) {
    if (!els.planningList) return;
    var data = payload && typeof payload === "object" ? payload : {};
    renderPlanningSummary(data.summary, data);

    var today = planningToday(data);
    var sessions = (Array.isArray(data.sessions) ? data.sessions.slice() : []).filter(
      function (session) {
        if (!session || typeof session !== "object") return false;
        if (session.deleted) return false;
        if (today && String(session.day || "") < today) return false;
        return true;
      }
    );
    sessions.sort(function (a, b) {
      var dayA = String(a.day || "");
      var dayB = String(b.day || "");
      if (dayA !== dayB) return dayA < dayB ? -1 : 1;
      var timeA = String(a.start_time || "");
      var timeB = String(b.start_time || "");
      if (timeA !== timeB) return timeA < timeB ? -1 : 1;
      return Number(a.id || 0) - Number(b.id || 0);
    });

    els.planningList.textContent = "";
    if (sessions.length === 0) {
      var empty = document.createElement("p");
      empty.className = "planning-empty";
      empty.textContent = "Aucune séance prévue pour le moment.";
      els.planningList.appendChild(empty);
    } else {
      var fragment = document.createDocumentFragment();
      sessions.forEach(function (session) {
        fragment.appendChild(planningSessionCard(session));
      });
      els.planningList.appendChild(fragment);
    }

    renderPlanningWeek(Array.isArray(data.sessions) ? data.sessions : []);
    setPlanningView(currentPlanningView);
  }

  async function fetchPlanning() {
    if (!els.planningList) return null;
    try {
      var response = await fetch("/api/planning", {
        headers: { Accept: "application/json" }
      });
      if (!response.ok) throw new Error("HTTP " + response.status);
      var payload = await response.json();
      currentPlanning = payload;
      weekOffset = 0;
      renderPlanning(payload);
      return payload;
    } catch (error) {
      if (els.planningSummary) {
        els.planningSummary.textContent = "";
        var summaryEmpty = document.createElement("p");
        summaryEmpty.className = "planning-empty";
        summaryEmpty.textContent = "Résumé du planning indisponible.";
        els.planningSummary.appendChild(summaryEmpty);
      }
      els.planningList.textContent = "";
      var empty = document.createElement("p");
      empty.className = "planning-empty";
      empty.textContent = "Planning indisponible pour le moment.";
      els.planningList.appendChild(empty);
      return null;
    }
  }

  function setPlanningView(view) {
    if (view !== "list" && view !== "week") return;
    currentPlanningView = view;
    if (els.planningTabs) {
      var buttons = els.planningTabs.querySelectorAll("[data-planning-view]");
      Array.prototype.forEach.call(buttons, function (button) {
        var active = button.getAttribute("data-planning-view") === view;
        button.classList.toggle("is-active", active);
        button.setAttribute("aria-pressed", active ? "true" : "false");
      });
    }
    if (els.planningList) els.planningList.hidden = view !== "list";
    if (els.planningWeek) els.planningWeek.hidden = view !== "week";
  }

  function onPlanningTabClick(event) {
    var button = event.target.closest ? event.target.closest("[data-planning-view]") : null;
    if (!button || !els.planningTabs || !els.planningTabs.contains(button)) return;
    setPlanningView(button.getAttribute("data-planning-view"));
  }

  function resetPlanningForm() {
    if (!els.planningForm) return;
    els.planningForm.reset();
    clearPlanningError();
  }

  function openPlanningDialog(session) {
    if (!els.planningDialog || !els.planningForm) return;
    resetPlanningForm();
    currentPlanningId =
      session && session.id !== null && session.id !== undefined
        ? String(session.id)
        : null;
    if (els.planningTitle) {
      els.planningTitle.textContent = session
        ? "Modifier la séance"
        : "Ajouter une séance";
    }

    if (session) {
      if (els.planningDay) els.planningDay.value = session.day ? String(session.day) : "";
      if (els.planningSport) {
        els.planningSport.value = session.sport ? String(session.sport) : "";
      }
      if (els.planningName) {
        els.planningName.value = session.name ? String(session.name) : "";
      }
      if (els.planningDuration) {
        els.planningDuration.value =
          session.duration_s === null || session.duration_s === undefined
            ? ""
            : String(Math.round(Number(session.duration_s) / 60));
      }
      if (els.planningDistance) {
        els.planningDistance.value =
          session.distance_m === null || session.distance_m === undefined
            ? ""
            : String(Number(session.distance_m) / 1000);
      }
      if (els.planningElevation) {
        els.planningElevation.value =
          session.elevation_m === null || session.elevation_m === undefined
            ? ""
            : String(session.elevation_m);
      }
      if (els.planningRpe) {
        els.planningRpe.value =
          session.target_rpe === null || session.target_rpe === undefined
            ? ""
            : String(session.target_rpe);
      }
      if (els.planningNote) {
        els.planningNote.value = session.note ? String(session.note) : "";
      }
    } else if (els.planningDay) {
      els.planningDay.value =
        planningToday(currentPlanning) || localDayString(new Date());
    }

    if (typeof els.planningDialog.showModal === "function") {
      if (!els.planningDialog.open) els.planningDialog.showModal();
    } else if (!els.planningDialog.hasAttribute("open")) {
      els.planningDialog.setAttribute("open", "");
    }
  }

  function closePlanningDialog() {
    currentPlanningId = null;
    if (!els.planningDialog) return;
    if (typeof els.planningDialog.close === "function") {
      if (els.planningDialog.open) els.planningDialog.close();
    } else {
      els.planningDialog.removeAttribute("open");
    }
  }

  function findPlanningSession(id) {
    var wanted = normalizedId(id);
    if (wanted === null) return null;
    var sessions =
      currentPlanning && Array.isArray(currentPlanning.sessions)
        ? currentPlanning.sessions
        : [];
    for (var i = 0; i < sessions.length; i += 1) {
      if (sessions[i] && String(sessions[i].id) === wanted) return sessions[i];
    }
    return null;
  }

  function planningNumberOrNull(element) {
    if (!element || element.value === "") return null;
    var value = Number(element.value);
    return Number.isFinite(value) ? value : NaN;
  }

  async function submitPlanning(event) {
    event.preventDefault();
    if (planningSaving || !els.planningForm) return;

    var day = els.planningDay ? String(els.planningDay.value || "").trim() : "";
    var sport = els.planningSport ? String(els.planningSport.value || "").trim() : "";
    var name = els.planningName ? String(els.planningName.value || "").trim() : "";
    var note = els.planningNote ? String(els.planningNote.value || "").trim() : "";
    var durationMin = planningNumberOrNull(els.planningDuration);
    var distanceKm = planningNumberOrNull(els.planningDistance);
    var elevationM = planningNumberOrNull(els.planningElevation);
    var targetRpe = planningNumberOrNull(els.planningRpe);

    if (!day) {
      showPlanningError("Choisis une date.");
      return;
    }
    if (!sport) {
      showPlanningError("Choisis un sport.");
      return;
    }
    if (
      Number.isNaN(durationMin) ||
      Number.isNaN(distanceKm) ||
      Number.isNaN(elevationM) ||
      Number.isNaN(targetRpe)
    ) {
      showPlanningError("Vérifie les valeurs numériques saisies.");
      return;
    }
    if (
      (durationMin !== null && durationMin < 0) ||
      (distanceKm !== null && distanceKm < 0) ||
      (elevationM !== null && elevationM < 0)
    ) {
      showPlanningError("La durée, la distance et le D+ ne peuvent pas être négatifs.");
      return;
    }
    if (targetRpe !== null && (targetRpe < 0 || targetRpe > 10)) {
      showPlanningError("Le RPE prévu doit être entre 0 et 10.");
      return;
    }

    var editingId = currentPlanningId;
    var body = {
      day: day,
      sport: sport,
      name: name === "" ? null : name,
      duration_s: durationMin === null ? null : Math.round(durationMin * 60),
      distance_m: distanceKm === null ? null : Math.round(distanceKm * 1000),
      elevation_m: elevationM,
      target_rpe: targetRpe === null ? null : Math.round(targetRpe),
      note: note === "" ? null : note
    };

    planningSaving = true;
    clearPlanningError();
    if (els.planningSave) {
      els.planningSave.disabled = true;
      els.planningSave.setAttribute("aria-busy", "true");
    }

    try {
      var url =
        editingId === null
          ? "/api/planning"
          : "/api/planning/" + encodeURIComponent(editingId);
      var response = await fetch(url, {
        method: editingId === null ? "POST" : "PUT",
        headers: {
          "Content-Type": "application/json",
          Accept: "application/json"
        },
        body: JSON.stringify(body)
      });

      if (!response.ok) {
        var detail = await readDetail(response, "erreur " + response.status);
        showPlanningError("Enregistrement impossible : " + detail + ".");
        return;
      }

      closePlanningDialog();
      await fetchPlanning();
      await loadState();
    } catch (error) {
      var message = error && error.message ? error.message : "erreur réseau";
      showPlanningError("Enregistrement impossible : " + message + ".");
    } finally {
      planningSaving = false;
      if (els.planningSave) {
        els.planningSave.disabled = false;
        els.planningSave.setAttribute("aria-busy", "false");
      }
    }
  }

  async function deletePlanningSession(session) {
    if (!session || session.id === null || session.id === undefined) return;
    var label = session.name ? String(session.name) : sportLabel(session.sport);
    if (
      !window.confirm(
        "Supprimer la séance « " + label + " » (" + formatDay(session.day) + ") ?"
      )
    ) {
      return;
    }
    try {
      var response = await fetch(
        "/api/planning/" + encodeURIComponent(String(session.id)),
        {
          method: "DELETE",
          headers: { Accept: "application/json" }
        }
      );
      if (!response.ok) {
        var detail = await readDetail(response, "erreur " + response.status);
        showBanner("Suppression impossible : " + detail + ".");
        return;
      }
      await fetchPlanning();
      await loadState();
    } catch (error) {
      var message = error && error.message ? error.message : "erreur réseau";
      showBanner("Suppression impossible : " + message + ".");
    }
  }

  function onPlanningListClick(event) {
    if (!event.target.closest) return;
    var button = event.target.closest("[data-planning-action]");
    if (!button || !els.planningList || !els.planningList.contains(button)) return;
    var card = button.closest("[data-planning-id]");
    if (!card) return;
    var session = findPlanningSession(card.getAttribute("data-planning-id"));
    if (!session) return;
    var action = button.getAttribute("data-planning-action");
    if (action === "edit") {
      openPlanningDialog(session);
    } else if (action === "delete") {
      deletePlanningSession(session);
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

  function setCorosSyncing(value) {
    if (!els.corosSync) return;
    els.corosSync.disabled = value;
    els.corosSync.textContent = value ? "Synchronisation…" : "Synchroniser";
    els.corosSync.setAttribute("aria-busy", value ? "true" : "false");
  }

  function corosSyncErrorText(body) {
    if (!body || typeof body !== "object") return "";
    if (typeof body.error === "string" && body.error) return body.error;
    var parts = [];
    [body.metrics, body.schedule].forEach(function (section) {
      if (!section || typeof section !== "object") return;
      if (Array.isArray(section.errors)) {
        section.errors.forEach(function (item) {
          if (item) parts.push(String(item));
        });
      }
    });
    return parts.join(" ; ");
  }

  async function syncCoros() {
    if (corosSyncing) return;
    corosSyncing = true;
    setCorosSyncing(true);
    var transientError = null;
    try {
      try {
        var response = await fetch("/api/coros/sync", {
          method: "POST",
          headers: { Accept: "application/json" }
        });
        if (!response.ok) {
          var detail = await readDetail(
            response,
            "erreur " + response.status
          );
          transientError =
            "Synchronisation COROS impossible : " + detail + ".";
        } else {
          // HTTP 200 also covers captured per-tool failures: surface them
          // right away, on top of the persisted status shown after reload.
          var body = null;
          try {
            body = await response.json();
          } catch (error) {
            /* non-JSON body: nothing more to report */
          }
          if (body && body.ok === false) {
            var errorText = corosSyncErrorText(body);
            transientError =
              "Synchronisation COROS en échec : " +
              (errorText || "détail indisponible") +
              ".";
          }
        }
      } catch (error) {
        transientError =
          "Synchronisation COROS impossible : réseau injoignable.";
      }
      try {
        await loadState();
        await fetchPlanning();
      } catch (error) {
        /* loadState and fetchPlanning report their own errors */
      }
      // Shown after the reload so renderCoros cannot wipe the transient error.
      if (transientError) showCorosBanner(transientError);
    } finally {
      corosSyncing = false;
      setCorosSyncing(false);
    }
  }

  function onActivitiesClick(event) {
    var id = activityIdFromTarget(event.target);
    if (id === null) return;
    var activity = findActivity(currentState && currentState.activities, id);
    if (activity) openActivity(activity);
  }

  function onActivitiesKeydown(event) {
    if (event.key !== "Enter" && event.key !== " " && event.key !== "Spacebar") {
      return;
    }
    var id = activityIdFromTarget(event.target);
    if (id === null) return;
    // A focused button already activates on Enter/Space and its click bubbles
    // to the row: only activate the row itself so nothing opens twice.
    if (event.target !== event.target.closest("tr[data-activity-id]")) return;
    event.preventDefault();
    var activity = findActivity(currentState && currentState.activities, id);
    if (activity) openActivity(activity);
  }

  if (els.scenarioSwitch) {
    els.scenarioSwitch.addEventListener("click", onScenarioClick);
  }
  if (els.volumePeriod) {
    els.volumePeriod.addEventListener("click", onPeriodClick);
  }
  if (els.activities) {
    els.activities.addEventListener("click", onActivitiesClick);
    els.activities.addEventListener("keydown", onActivitiesKeydown);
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
      detailSeq += 1;
      currentRpeId = null;
      clearRpeError();
    });
    els.rpeDialog.addEventListener("close", function () {
      detailSeq += 1;
      currentRpeId = null;
    });
  }
  if (els.planningTabs) {
    els.planningTabs.addEventListener("click", onPlanningTabClick);
  }
  if (els.planningList) {
    els.planningList.addEventListener("click", onPlanningListClick);
  }
  if (els.planningWeek) {
    els.planningWeek.addEventListener("click", onPlanningWeekClick);
  }
  if (els.planningAdd) {
    els.planningAdd.addEventListener("click", function () {
      openPlanningDialog(null);
    });
  }
  if (els.planningForm) {
    els.planningForm.addEventListener("submit", submitPlanning);
  }
  if (els.planningCancel) {
    els.planningCancel.addEventListener("click", closePlanningDialog);
  }
  if (els.planningDialog) {
    els.planningDialog.addEventListener("cancel", function () {
      currentPlanningId = null;
      clearPlanningError();
    });
    els.planningDialog.addEventListener("close", function () {
      currentPlanningId = null;
    });
  }
  if (els.corosSync) {
    els.corosSync.addEventListener("click", syncCoros);
  }
  if (els.rpeSleep) {
    els.rpeSleep.addEventListener("change", function () {
      setSleepCorosHintVisible(false);
    });
  }
  els.syncButton.addEventListener("click", onSync);
  loadState().then(function () {
    fetchPlanning();
  });
})();
