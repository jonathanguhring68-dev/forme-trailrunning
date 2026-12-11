/*
 * Small dependency-free SVG charts (bar + line) with a hover tooltip.
 * Exposed as window.charts.{barChart,lineChart}(el, points, opts).
 * `points` is an array of {x: string, y: number}.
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

  function build(container, points, options, type) {
    var opts = options || {};
    container.textContent = "";

    var data = (points || [])
      .filter(function (point) {
        return point && Number.isFinite(Number(point.y));
      })
      .map(function (point) {
        return { x: String(point.x), y: Number(point.y) };
      });

    if (data.length === 0) {
      container._chartState = null;
      showEmpty(container, opts.emptyMessage);
      return;
    }

    var width = Math.max(280, Math.round(container.clientWidth || DEFAULT_WIDTH));
    var height = opts.height || 260;
    var m = MARGIN;
    var innerW = width - m.left - m.right;
    var innerH = height - m.top - m.bottom;
    var maxValue = Math.max.apply(
      null,
      data.map(function (point) {
        return point.y;
      }).concat([0])
    );
    var step = niceStep(maxValue / 4);
    var top = step * Math.max(1, Math.ceil(maxValue / step));
    var yOf = function (value) {
      return m.top + innerH * (1 - value / top);
    };
    var formatTick = opts.formatTick || defaultFormat;
    var formatX = opts.formatX || function (x) {
      return x;
    };
    var formatTooltipX = opts.formatTooltipX || formatX;
    var formatValue = opts.formatValue || function (value) {
      return formatTick(value);
    };

    var svg = svgEl("svg", {
      viewBox: "0 0 " + width + " " + height,
      class: "chart-svg",
      role: "img",
      "aria-label": opts.ariaLabel || "Graphique",
      preserveAspectRatio: "xMidYMid meet"
    });

    // Horizontal grid and y-axis labels.
    var tickCount = Math.round(top / step);
    for (var i = 0; i <= tickCount; i += 1) {
      var tickValue = step * i;
      var tickY = yOf(tickValue);
      svg.appendChild(
        svgEl("line", {
          x1: m.left,
          x2: width - m.right,
          y1: tickY,
          y2: tickY,
          class: tickValue === 0 ? "chart-axis-line" : "chart-grid"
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

    var xOf = type === "bar"
      ? function (index) {
          return m.left + (innerW / data.length) * (index + 0.5);
        }
      : function (index) {
          return data.length === 1
            ? m.left + innerW / 2
            : m.left + (innerW * index) / (data.length - 1);
        };

    // X-axis ticks, thinned out so labels never collide.
    var maxTicks = Math.max(2, Math.floor(innerW / 66));
    var stride = Math.max(1, Math.ceil(data.length / maxTicks));
    var tickIndices = [];
    for (var index = 0; index < data.length; index += stride) {
      tickIndices.push(index);
    }
    var lastIndex = data.length - 1;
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
        formatX(data[index].x)
      );
    });

    var marks = [];
    var marker = null;

    if (type === "bar") {
      var slot = innerW / data.length;
      var barWidth = Math.max(1.5, Math.min(28, slot * 0.66));
      var barLayer = svgEl("g", {});
      data.forEach(function (point, index) {
        var barY = yOf(Math.max(point.y, 0));
        var barHeight = Math.max(0, yOf(0) - barY);
        var bar = svgEl("rect", {
          x: xOf(index) - barWidth / 2,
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
    } else {
      var coordinates = data.map(function (point, index) {
        return xOf(index) + "," + yOf(point.y);
      });
      var pointsAttribute = coordinates.join(" ");
      svg.appendChild(
        svgEl("polygon", {
          points:
            m.left + "," + yOf(0) + " " + pointsAttribute + " " +
            (m.left + innerW) + "," + yOf(0),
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

    if (type === "line") {
      marker = svgEl("circle", { r: 4.5, class: "chart-marker" });
      marker.style.display = "none";
      svg.appendChild(marker);
    }

    container.appendChild(svg);

    var tooltip = document.createElement("div");
    tooltip.className = "chart-tooltip";
    container.appendChild(tooltip);

    function hide() {
      tooltip.classList.remove("is-visible");
      marks.forEach(function (bar) {
        bar.classList.remove("is-active");
      });
      if (marker) marker.style.display = "none";
    }

    function show(index) {
      var point = data[index];
      var x = xOf(index);
      var y = yOf(point.y);

      if (type === "bar") {
        marks.forEach(function (bar, barIndex) {
          bar.classList.toggle("is-active", barIndex === index);
        });
      } else if (marker) {
        marker.setAttribute("cx", x);
        marker.setAttribute("cy", y);
        marker.style.display = "";
      }

      tooltip.textContent =
        formatTooltipX(point.x) + " · " + formatValue(point.y);
      tooltip.classList.add("is-visible");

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

    svg.addEventListener("pointermove", function (event) {
      var rect = svg.getBoundingClientRect();
      if (!rect.width) return;
      var x = ((event.clientX - rect.left) / rect.width) * width;
      if (x < m.left - 2 || x > width - m.right + 2) {
        hide();
        return;
      }

      var index;
      if (type === "bar") {
        var slot = innerW / data.length;
        index = Math.floor((x - m.left) / slot);
      } else {
        index = data.length === 1
          ? 0
          : Math.round(((x - m.left) / innerW) * (data.length - 1));
      }
      index = Math.max(0, Math.min(data.length - 1, index));
      show(index);
    });

    svg.addEventListener("pointerleave", hide);

    // Re-render when the card width changes (responsive grids, window resize).
    container._chartState = {
      points: points,
      options: options,
      type: type,
      width: width
    };
    if (!container._chartObserver && typeof ResizeObserver === "function") {
      container._chartObserver = new ResizeObserver(function () {
        var state = container._chartState;
        if (!state) return;
        var nextWidth = Math.max(
          280,
          Math.round(container.clientWidth || state.width)
        );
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
