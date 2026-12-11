/*
 * Small dependency-free SVG charts (bar + line) with a hover tooltip.
 * Exposed as window.charts.{barChart,lineChart}(el, points, opts).
 *
 * lineChart supports two shapes:
 *  - Single series (Task 9 contract): points is [{x, y}, ...]
 *  - Multi-series: series is [{name, points:[{x,y}], color, dashed, width}, ...]
 *    (detected when the first element has a `points` array). All series share
 *    the same x axis (union of x values in first-seen order). The tooltip shows
 *    every series value for the hovered x; opts.renderTooltip(tooltipEl, ctx)
 *    may customize it (ctx: {x, xLabel, items:[{name,value,color,dashed}]}).
 *    opts.legend !== false renders a DOM legend for named series.
 */
(function () {
  "use strict";

  var SVG_NS = "http://www.w3.org/2000/svg";
  var DEFAULT_WIDTH = 760;
  var MARGIN = { top: 26, right: 14, bottom: 30, left: 48 };
  var NUMBER = new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 1 });

  function svgEl(tag, attrs) {
    var node = document.createElementNS(SVG_NS, tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (key) {
        node.setAttribute(key, String(attrs[key]));
      });
    }
    return node;
  }

  function addText(parent, attrs, content) {
    var node = svgEl("text", attrs);
    node.textContent = content;
    parent.appendChild(node);
    return node;
  }

  function niceStep(raw) {
    if (!Number.isFinite(raw) || raw <= 0) return 1;
    var exponent = Math.floor(Math.log10(raw));
    var base = Math.pow(10, exponent);
    var fraction = raw / base;
    var nice = fraction <= 1 ? 1 : fraction <= 2 ? 2 : fraction <= 5 ? 5 : 10;
    return nice * base;
  }

  function defaultFormat(value) {
    return NUMBER.format(value);
  }

  function showEmpty(container, message) {
    container.textContent = "";
    var empty = document.createElement("div");
    empty.className = "chart-empty";
    empty.textContent = message || "Aucune donnée";
    container.appendChild(empty);
  }

  function isSeriesList(input) {
    return Array.isArray(input) && input.length > 0 && !!input[0] &&
      Array.isArray(input[0].points);
  }

  function normalizePoint(point) {
    if (!point) return null;
    var y = Number(point.y);
    if (!Number.isFinite(y)) return null;
    return { x: String(point.x), y: y };
  }

  function normalizeSingle(points) {
    return (points || []).map(normalizePoint).filter(Boolean);
  }

  function normalizeMulti(seriesList) {
    return (seriesList || []).map(function (series, index) {
      var points = (series.points || []).map(normalizePoint).filter(Boolean);
      return {
        name: series.name || ("Série " + (index + 1)),
        color: series.color || "#fc4c02",
        dashed: !!series.dashed,
        width: Number(series.width) > 0 ? Number(series.width) : 2.2,
        points: points,
        showInLegend: series.showInLegend !== false,
        showMarker: series.showMarker !== false
      };
    });
  }

  function collectX(seriesList) {
    var seen = Object.create(null);
    var xs = [];
    seriesList.forEach(function (series) {
      series.points.forEach(function (point) {
        if (seen[point.x]) return;
        seen[point.x] = true;
        xs.push(point.x);
      });
    });
    return xs;
  }

  function indexByX(points) {
    var map = Object.create(null);
    points.forEach(function (point) {
      map[point.x] = point.y;
    });
    return map;
  }

  function formatYLabel(value) {
    if (Math.abs(value - Math.round(value)) < 0.05) {
      return String(Math.round(value));
    }
    return defaultFormat(value);
  }

  function build(container, pointsOrSeries, options, type) {
    var opts = options || {};
    container.textContent = "";

    var multi = type === "line" && isSeriesList(pointsOrSeries);
    var seriesList = multi ? normalizeMulti(pointsOrSeries) : null;
    var data = multi ? null : normalizeSingle(pointsOrSeries);

    var hasData = multi
      ? seriesList.some(function (series) { return series.points.length > 0; })
      : data.length > 0;

    if (!hasData) {
      container._chartState = null;
      showEmpty(container, opts.emptyMessage);
      return;
    }

    // For multi-series, x axis is the union of x values (in order seen).
    var xs = multi ? collectX(seriesList) : data.map(function (p) { return p.x; });
    if (xs.length === 0) {
      container._chartState = null;
      showEmpty(container, opts.emptyMessage);
      return;
    }

    // Per-series y lookup for multi mode.
    var lookups = multi ? seriesList.map(function (s) { return indexByX(s.points); }) : null;

    var width = Math.max(280, Math.round(container.clientWidth || DEFAULT_WIDTH));
    var height = opts.height || 260;
    var m = MARGIN;
    var innerW = width - m.left - m.right;
    var innerH = height - m.top - m.bottom;

    // Y domain.
    var yValues = [];
    var yMin = 0;
    var yMax = 0;
    if (multi) {
      seriesList.forEach(function (series) {
        series.points.forEach(function (point) {
          yValues.push(point.y);
          if (point.y < yMin) yMin = point.y;
          if (point.y > yMax) yMax = point.y;
        });
      });
    } else {
      data.forEach(function (point) {
        yValues.push(point.y);
        if (point.y > yMax) yMax = point.y;
      });
      yMin = 0;
    }

    // Allow negative values (TSB can go below zero). Keep 0 visible.
    if (yMin > 0) yMin = 0;
    if (yMax < 0) yMax = 0;
    var range = yMax - yMin;
    if (range <= 0) range = 1;
    var step = niceStep(range / 4);
    var top = Math.ceil(yMax / step) * step;
    var bottom = Math.floor(yMin / step) * step;
    if (top === bottom) { top = bottom + step; }
    // Ensure zero is on a gridline when crossing.
    if (bottom > 0) bottom = 0;
    if (top < 0) top = 0;

    var yOf = function (value) {
      return m.top + innerH * (1 - (value - bottom) / (top - bottom));
    };

    var formatTick = opts.formatTick || formatYLabel;
    var formatX = opts.formatX || function (x) { return x; };
    var formatTooltipX = opts.formatTooltipX || formatX;
    var formatValue = opts.formatValue || function (value) { return formatTick(value); };

    var svg = svgEl("svg", {
      viewBox: "0 0 " + width + " " + height,
      class: "chart-svg",
      role: "img",
      "aria-label": opts.ariaLabel || "Graphique",
      preserveAspectRatio: "xMidYMid meet"
    });

    // Horizontal grid and y-axis labels.
    var tickCount = Math.round((top - bottom) / step);
    for (var i = 0; i <= tickCount; i += 1) {
      var tickValue = bottom + step * i;
      // Avoid floating noise like -0
      if (Math.abs(tickValue) < step * 0.001) tickValue = 0;
      var tickY = yOf(tickValue);
      svg.appendChild(
        svgEl("line", {
          x1: m.left,
          x2: width - m.right,
          y1: tickY,
          y2: tickY,
          class: tickValue === 0 ? "chart-axis-line chart-zero" : "chart-grid"
        })
      );
      addText(
        svg,
        { x: m.left - 8, y: tickY + 4, "text-anchor": "end", class: "chart-axis" },
        formatTick(tickValue)
      );
    }
    if (opts.unit) {
      addText(
        svg,
        {
          x: m.left - 8,
          y: 13,
          "text-anchor": "end",
          class: "chart-axis chart-unit"
        },
        opts.unit
      );
    }

    var count = xs.length;
    var xOf = function (index) {
      if (type === "bar") {
        return m.left + (innerW / count) * (index + 0.5);
      }
      return count === 1 ? m.left + innerW / 2 : m.left + (innerW * index) / (count - 1);
    };

    // X-axis ticks, thinned out so labels never collide.
    var maxTicks = Math.max(2, Math.floor(innerW / 66));
    var stride = Math.max(1, Math.ceil(count / maxTicks));
    var tickIndices = [];
    for (var idx = 0; idx < count; idx += stride) {
      tickIndices.push(idx);
    }
    var lastIndex = count - 1;
    if (tickIndices[tickIndices.length - 1] !== lastIndex) {
      if (lastIndex - tickIndices[tickIndices.length - 1] >= stride * 0.6) {
        tickIndices.push(lastIndex);
      } else {
        tickIndices[tickIndices.length - 1] = lastIndex;
      }
    }
    tickIndices.forEach(function (index) {
      addText(
        svg,
        {
          x: xOf(index),
          y: height - 8,
          "text-anchor": "middle",
          class: "chart-axis"
        },
        formatX(xs[index])
      );
    });

    var marks = [];
    var markers = [];

    if (type === "bar") {
      var slot = innerW / count;
      var barWidth = Math.max(1.5, Math.min(28, slot * 0.66));
      var barLayer = svgEl("g", {});
      data.forEach(function (point, index) {
        // x position follows xs index (same as data order here)
        var px = xOf(index);
        var barY = yOf(Math.max(point.y, 0));
        var barHeight = Math.max(0, yOf(0) - barY);
        var bar = svgEl("rect", {
          x: px - barWidth / 2,
          y: barY,
          width: barWidth,
          height: barHeight,
          rx: Math.min(3, barWidth / 2),
          class: "chart-bar"
        });
        barLayer.appendChild(bar);
        marks.push(bar);
      });
      svg.appendChild(barLayer);
    } else if (multi) {
      // Draw each series as a polyline. No filled area for multi-series (would clash).
      seriesList.forEach(function (series) {
        var lookup = indexByX(series.points);
        var coords = [];
        xs.forEach(function (x, index) {
          if (!Object.prototype.hasOwnProperty.call(lookup, x)) return;
          var value = lookup[x];
          if (!Number.isFinite(value)) return;
          coords.push(xOf(index) + "," + yOf(value));
        });
        if (coords.length === 0) return;
        var lineAttrs = {
          points: coords.join(" "),
          class: "chart-line",
          fill: "none",
          "stroke-linecap": "round",
          "stroke-linejoin": "round"
        };
        if (series.dashed) {
          lineAttrs["stroke-dasharray"] = "6 4";
        }
        var line = svgEl("polyline", lineAttrs);
        // Author CSS (.chart-line) overrides presentation attributes, so the
        // per-series color/width must be applied as inline styles.
        line.style.stroke = series.color;
        line.style.strokeWidth = String(series.width) + "px";
        svg.appendChild(line);

        // Single-point series: draw a dot.
        if (coords.length === 1) {
          var parts = coords[0].split(",");
          svg.appendChild(svgEl("circle", {
            cx: parts[0],
            cy: parts[1],
            r: 3,
            fill: series.color,
            stroke: "#fff",
            "stroke-width": 1.5
          }));
        }
      });

      // Hover markers: one per series.
      seriesList.forEach(function (series) {
        if (series.showMarker === false) {
          markers.push(null);
          return;
        }
        var marker = svgEl("circle", {
          r: 4,
          class: "chart-marker",
          stroke: "#fff",
          "stroke-width": 2
        });
        // .chart-marker { fill: var(--orange) } wins over the attribute, so
        // the per-series marker color must be an inline style too.
        marker.style.fill = series.color;
        marker.style.display = "none";
        svg.appendChild(marker);
        markers.push(marker);
      });
    } else {
      // Single-series line (original behavior).
      var coordinates = data.map(function (point, index) {
        return xOf(index) + "," + yOf(point.y);
      });
      var pointsAttribute = coordinates.join(" ");
      svg.appendChild(
        svgEl("polygon", {
          points:
            m.left + "," + yOf(0) + " " + pointsAttribute + " " +
            xOf(count - 1) + "," + yOf(0),
          class: "chart-area"
        })
      );
      svg.appendChild(
        svgEl("polyline", { points: pointsAttribute, class: "chart-line" })
      );
      if (data.length === 1) {
        svg.appendChild(
          svgEl("circle", {
            cx: xOf(0),
            cy: yOf(data[0].y),
            r: 3.5,
            class: "chart-marker"
          })
        );
      }
      var singleMarker = svgEl("circle", { r: 4.5, class: "chart-marker" });
      singleMarker.style.display = "none";
      svg.appendChild(singleMarker);
      markers.push(singleMarker);
    }

    // Transparent overlay makes the whole plot area hoverable.
    svg.appendChild(
      svgEl("rect", {
        x: m.left,
        y: m.top,
        width: innerW,
        height: innerH,
        class: "chart-overlay"
      })
    );

    container.appendChild(svg);

    var tooltip = document.createElement("div");
    tooltip.className = "chart-tooltip";
    container.appendChild(tooltip);

    function hide() {
      tooltip.classList.remove("is-visible");
      marks.forEach(function (bar) { bar.classList.remove("is-active"); });
      markers.forEach(function (marker) { if (marker) marker.style.display = "none"; });
    }

    function positionTooltip(x, y) {
      var svgRect = svg.getBoundingClientRect();
      var boxRect = container.getBoundingClientRect();
      var originX = svgRect.left - boxRect.left;
      var originY = svgRect.top - boxRect.top;
      var pixelX = originX + (x / width) * svgRect.width;
      var pixelY = originY + (y / height) * svgRect.height;
      var tipWidth = tooltip.offsetWidth;
      var tipHeight = tooltip.offsetHeight;

      var left = pixelX + 14;
      if (left + tipWidth > container.clientWidth - 4) {
        left = pixelX - tipWidth - 14;
      }
      left = Math.max(4, left);

      var topPosition = pixelY - tipHeight - 10;
      if (topPosition < 2) topPosition = pixelY + 14;

      tooltip.style.left = left + "px";
      tooltip.style.top = topPosition + "px";
    }

    function show(index) {
      var x = xOf(index);
      var xLabel = xs[index];

      if (type === "bar") {
        var point = data[index];
        var y = yOf(point.y);
        marks.forEach(function (bar, barIndex) {
          bar.classList.toggle("is-active", barIndex === index);
        });
        tooltip.textContent = formatTooltipX(point.x) + " · " + formatValue(point.y);
        tooltip.classList.add("is-visible");
        positionTooltip(x, y);
        return;
      }

      if (multi) {
        var items = [];
        var anchorY = null;
        seriesList.forEach(function (series, seriesIndex) {
          var lookup = lookups[seriesIndex];
          if (!Object.prototype.hasOwnProperty.call(lookup, xLabel)) {
            if (markers[seriesIndex]) markers[seriesIndex].style.display = "none";
            return;
          }
          var value = lookup[xLabel];
          if (!Number.isFinite(value)) {
            if (markers[seriesIndex]) markers[seriesIndex].style.display = "none";
            return;
          }
          items.push({ name: series.name, value: value, color: series.color, dashed: series.dashed });
          var py = yOf(value);
          if (anchorY === null) anchorY = py;
          var marker = markers[seriesIndex];
          if (marker) {
            marker.setAttribute("cx", x);
            marker.setAttribute("cy", py);
            marker.style.display = "";
          }
        });

        if (items.length === 0) {
          hide();
          return;
        }

        // Build tooltip content.
        tooltip.textContent = "";
        if (typeof opts.renderTooltip === "function") {
          opts.renderTooltip(tooltip, {
            x: xLabel,
            xLabel: formatTooltipX(xLabel),
            index: index,
            items: items
          });
        } else {
          var title = document.createElement("div");
          title.className = "chart-tooltip-title";
          title.textContent = formatTooltipX(xLabel);
          tooltip.appendChild(title);
          items.forEach(function (item) {
            var row = document.createElement("div");
            row.className = "chart-tooltip-row";
            var swatch = document.createElement("span");
            swatch.className = "chart-tooltip-swatch";
            swatch.style.background = item.color;
            if (item.dashed) swatch.classList.add("is-dashed");
            row.appendChild(swatch);
            var label = document.createElement("span");
            label.textContent = item.name + " : " + formatValue(item.value);
            row.appendChild(label);
            tooltip.appendChild(row);
          });
        }
        tooltip.classList.add("is-visible");
        positionTooltip(x, anchorY !== null ? anchorY : m.top + innerH / 2);
        return;
      }

      // Single-series line.
      var sp = data[index];
      var sy = yOf(sp.y);
      var single = markers[0];
      if (single) {
        single.setAttribute("cx", x);
        single.setAttribute("cy", sy);
        single.style.display = "";
      }
      tooltip.textContent = formatTooltipX(sp.x) + " · " + formatValue(sp.y);
      tooltip.classList.add("is-visible");
      positionTooltip(x, sy);
    }

    svg.addEventListener("pointermove", function (event) {
      var rect = svg.getBoundingClientRect();
      if (!rect.width) return;
      var px = ((event.clientX - rect.left) / rect.width) * width;
      if (px < m.left - 2 || px > width - m.right + 2) {
        hide();
        return;
      }
      var index;
      if (type === "bar") {
        var slotW = innerW / count;
        index = Math.floor((px - m.left) / slotW);
      } else {
        index = count === 1 ? 0 : Math.round(((px - m.left) / innerW) * (count - 1));
      }
      index = Math.max(0, Math.min(count - 1, index));
      show(index);
    });

    svg.addEventListener("pointerleave", hide);

    // Legend (multi-series only).
    if (multi && opts.legend !== false) {
      var legendNames = Object.create(null);
      var legend = document.createElement("div");
      legend.className = "chart-legend";
      seriesList.forEach(function (series) {
        if (!series.name || series.showInLegend === false) return;
        // Deduplicate by name+color+dashed so solid/dashed pair shows once? No - we want
        // one entry per metric. The app will mark projection series showInLegend:false.
        var key = series.name + "|" + series.color + "|" + (series.dashed ? "1" : "0");
        if (legendNames[key]) return;
        legendNames[key] = true;
        var item = document.createElement("div");
        item.className = "chart-legend-item";
        var swatch = document.createElement("span");
        swatch.className = "chart-legend-swatch";
        swatch.style.borderColor = series.color;
        swatch.style.background = series.dashed ? "transparent" : series.color;
        if (series.dashed) swatch.classList.add("is-dashed");
        item.appendChild(swatch);
        var label = document.createElement("span");
        label.textContent = series.name;
        item.appendChild(label);
        legend.appendChild(item);
      });
      if (legend.childNodes.length > 0) {
        container.appendChild(legend);
      }
    }

    // Re-render when the card width changes (responsive grids, window resize).
    container._chartState = {
      points: pointsOrSeries,
      options: options,
      type: type,
      width: width
    };
    if (!container._chartObserver && typeof ResizeObserver === "function") {
      container._chartObserver = new ResizeObserver(function () {
        var state = container._chartState;
        if (!state) return;
        var nextWidth = Math.max(280, Math.round(container.clientWidth || state.width));
        if (Math.abs(nextWidth - state.width) < 8) return;
        build(container, state.points, state.options, state.type);
      });
      container._chartObserver.observe(container);
    }
  }

  window.charts = {
    lineChart: function (el, points, opts) {
      build(el, points, opts, "line");
    },
    barChart: function (el, points, opts) {
      build(el, points, opts, "bar");
    }
  };
})();
