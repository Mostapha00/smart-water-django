/*
 * AI dashboard: Chart.js charts built from #ml-dashboard-data (json_script).
 *
 * Colors: validated palette (dataviz validator). Blue / orange / aqua for the series, grey for the simple
 * reference rule, and a "critical" red kept for possible leaks (always with a triangle and a label). Each chart
 * has a table view; without Chart.js (offline), the tables are shown instead.
 */
(function () {
  "use strict";

  const source = document.getElementById("ml-dashboard-data");
  if (!source) return;
  const D = JSON.parse(source.textContent);

  const C = {
    blue: "#257de0", orange: "#f47230", aqua: "#00b894",
    rule: "#9c9c9c", critical: "#dc3c3d",
    ink: "#0f1e33", muted: "#5d6b80", grid: "#e9eef4", axis: "#c2cbd6", surface: "#ffffff",
    wash: "rgba(37, 125, 224, 0.10)",
  };
  const fmt0 = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 }).format;
  const fmt1 = new Intl.NumberFormat("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 }).format;
  const fmt2 = new Intl.NumberFormat("en-US", { maximumFractionDigits: 3 }).format;
  const PCT = "%";

  // Table view of each chart.
  document.querySelectorAll("[data-viz-toggle]").forEach((button) => {
    button.addEventListener("click", () => {
      const table = button.closest(".aq-viz").querySelector(".aq-viz-table");
      const open = table.hidden;
      table.hidden = !open;
      button.setAttribute("aria-expanded", String(open));
      button.textContent = open ? "Hide the table" : "See the table";
    });
  });
  // "Check" and "Train" buttons take a few seconds: show it.
  document.querySelectorAll("form[data-aq-busy]").forEach((form) => {
    form.addEventListener("submit", () => {
      document.querySelectorAll("form[data-aq-busy] button").forEach((b) => { b.disabled = true; });
      form.querySelector("button").innerHTML = '<span class="spinner-border spinner-border-sm me-2"></span>Working…';
    });
  });
  // Choosing another meter reloads the page on the consumption section.
  document.querySelectorAll("select[data-autosubmit]").forEach((select) => {
    select.addEventListener("change", () => select.form.submit());
  });

  if (typeof Chart === "undefined") {
    // Chart library unavailable (no Internet access): the tables take over.
    document.querySelectorAll(".aq-viz").forEach((card) => {
      const table = card.querySelector(".aq-viz-table");
      const canvas = card.querySelector(".aq-viz-canvas");
      const button = card.querySelector("[data-viz-toggle]");
      if (table) table.hidden = false;
      if (canvas) canvas.hidden = true;
      if (button) button.hidden = true;
    });
    return;
  }

  Chart.defaults.font.family = 'Inter, system-ui, -apple-system, "Segoe UI", sans-serif';
  Chart.defaults.font.size = 12;
  Chart.defaults.color = C.muted;
  Chart.defaults.animation = false;
  Chart.defaults.maintainAspectRatio = false;
  Chart.defaults.scale.grid.color = C.grid;
  Chart.defaults.scale.border.color = C.axis;
  Chart.defaults.scale.ticks.color = C.muted;
  const legend = Chart.defaults.plugins.legend;
  legend.align = "start";
  legend.labels.usePointStyle = true;
  legend.labels.color = C.ink;
  legend.labels.padding = 14;
  const tip = Chart.defaults.plugins.tooltip;
  Object.assign(tip, {
    backgroundColor: C.surface, borderColor: C.axis, borderWidth: 1, padding: 10, cornerRadius: 8,
    titleColor: C.muted, titleFont: { weight: "500" }, bodyColor: C.ink, bodyFont: { weight: "600" },
    footerColor: C.muted, footerFont: { weight: "500" }, usePointStyle: true, boxPadding: 6, caretSize: 0,
  });

  // --- Small home-made plugins (one dependency less) --------------------------------------------------------

  // Vertical line that follows the pointer (line charts).
  const crosshair = {
    id: "aqCrosshair",
    afterDatasetsDraw(chart) {
      const active = chart.tooltip && chart.tooltip.getActiveElements();
      if (!active || !active.length) return;
      const x = Math.round(active[0].element.x) + 0.5;
      const { top, bottom } = chart.chartArea;
      const ctx = chart.ctx;
      ctx.save();
      ctx.strokeStyle = C.axis;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(x, top);
      ctx.lineTo(x, bottom);
      ctx.stroke();
      ctx.restore();
    },
  };

  function drawText(ctx, text, x, y, align, weight) {
    ctx.save();
    ctx.font = `${weight || 600} 12px ${Chart.defaults.font.family}`;
    ctx.textAlign = align;
    ctx.textBaseline = "middle";
    ctx.lineJoin = "round";
    ctx.lineWidth = 4;
    ctx.strokeStyle = C.surface;
    ctx.strokeText(text, x, y);
    ctx.fillStyle = C.ink;
    ctx.fillText(text, x, y);
    ctx.restore();
  }

  // A few direct labels: options.plugins.aqLabels.items = [{datasetIndex, index, text, position}].
  const directLabels = {
    id: "aqLabels",
    afterDatasetsDraw(chart, args, options) {
      (options.items || []).forEach((item) => {
        const point = chart.getDatasetMeta(item.datasetIndex).data[item.index];
        if (!point) return;
        const position = item.position || "left";
        if (position === "left") drawText(chart.ctx, item.text, point.x - 11, point.y, "right");
        else if (position === "right") drawText(chart.ctx, item.text, point.x + 11, point.y, "left");
        else drawText(chart.ctx, item.text, point.x, point.y - 16, position === "above-left" ? "right" : "center");
      });
    },
  };

  // Horizontal markers (thresholds): options.plugins.aqGuides.lines = [{y, text}].
  const guides = {
    id: "aqGuides",
    beforeDatasetsDraw(chart, args, options) {
      const { left, right } = chart.chartArea;
      const scale = chart.scales.y;
      const ctx = chart.ctx;
      (options.lines || []).forEach((line) => {
        const y = Math.round(scale.getPixelForValue(line.y)) + 0.5;
        ctx.save();
        ctx.strokeStyle = C.axis;
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(left, y);
        ctx.lineTo(right, y);
        ctx.stroke();
        ctx.font = `500 11px ${Chart.defaults.font.family}`;
        ctx.fillStyle = C.muted;
        ctx.textAlign = "left";  // on the left: the area of recent equipment, with no dots
        ctx.textBaseline = "bottom";
        ctx.fillText(line.text, left + 6, y - 3);
        ctx.restore();
      });
    },
  };

  // Value at the end of each horizontal bar: options.plugins.aqBarValues.format(v).
  const barValues = {
    id: "aqBarValues",
    afterDatasetsDraw(chart, args, options) {
      const meta = chart.getDatasetMeta(0);
      meta.data.forEach((bar, i) => {
        drawText(chart.ctx, options.format(chart.data.datasets[0].data[i]), bar.x + 6, bar.y, "left", 500);
      });
    },
  };

  const axisTitle = (text) => ({ display: true, text, color: C.muted, font: { weight: "500" } });

  // Long label on several lines when the chart is narrow (phone).
  function wrap(label, max) {
    const lines = [];
    let line = "";
    String(label).split(" ").forEach((word) => {
      if (line && (line + " " + word).length > max) { lines.push(line); line = word; } else { line = line ? line + " " + word : word; }
    });
    if (line) lines.push(line);
    return lines;
  }
  const xTicks = { autoSkip: true, autoSkipPadding: 18, maxRotation: 0 };

  // Charts are built once the Inter font has loaded: otherwise labels are measured with the narrower fallback
  // font and their first letter gets clipped.
  (document.fonts && document.fonts.ready ? document.fonts.ready : Promise.resolve()).then(buildCharts);

  function buildCharts() {
  // --- Failure risk: age × risk, by equipment type ----------------------------------------------------------
  const riskCanvas = document.getElementById("chart-risk");
  if (riskCanvas && D.risk) {
    const colors = { metal: C.blue, plastic: C.orange, pump: C.aqua };  // the color follows the type, not its rank
    const series = D.risk.series.filter((s) => s.points.length);
    const items = [];
    series.forEach((s, di) => s.points.forEach((p, pi) => { if (p.label) items.push({ datasetIndex: di, index: pi, text: p.ref, y: p.y }); }));
    // The two most at-risk dots are often close together: the higher label goes above its dot, the other to its left.
    items.sort((a, b) => b.y - a.y).forEach((item, i) => { item.position = i === 0 && items.length > 1 ? "above-left" : "left"; });
    const maxAge = Math.max(10, ...series.flatMap((s) => s.points.map((p) => p.x)));
    new Chart(riskCanvas, {
      type: "scatter",
      data: {
        datasets: series.map((s) => ({
          label: s.label, data: s.points, backgroundColor: colors[s.key], borderColor: C.surface, borderWidth: 2,
          pointRadius: 6, pointHoverRadius: 7, pointHitRadius: 12,
        })),
      },
      options: {
        layout: { padding: { top: 4, right: 8 } },
        interaction: { mode: "nearest", intersect: false },
        scales: {
          x: { min: 0, suggestedMax: Math.ceil((maxAge + 2) / 5) * 5, title: axisTitle("Age (years)"), ticks: { stepSize: 5 } },
          y: { min: 0, max: 100, title: axisTitle("30-day failure risk"), ticks: { stepSize: 20, callback: (v) => v + PCT } },
        },
        plugins: {
          aqGuides: { lines: [{ y: 60, text: "high risk (60" + PCT + ")" }, { y: 30, text: "medium (30" + PCT + ")" }] },
          aqLabels: { items },
          tooltip: {
            callbacks: {
              title: (items) => items[0].raw.ref,
              label: (item) => `${fmt0(item.raw.y)}${PCT} risk`,
              afterLabel: (item) => `${fmt1(item.raw.x)} yrs · ${item.raw.material} · ${item.raw.site}`,
            },
          },
        },
      },
      plugins: [guides, directLabels],
    });
  }

  // --- Random Forest variable importance --------------------------------------------------------------------
  const importanceCanvas = document.getElementById("chart-importance");
  if (importanceCanvas && D.risk && D.risk.importance.length) {
    const rows = D.risk.importance;
    new Chart(importanceCanvas, {
      type: "bar",
      data: {
        labels: rows.map((r) => r.label),
        datasets: [{ label: "Importance", data: rows.map((r) => r.value), backgroundColor: C.blue, borderRadius: 4,
                     borderSkipped: "start", maxBarThickness: 20, categoryPercentage: 0.8 }],
      },
      options: {
        indexAxis: "y",
        layout: { padding: { right: 40 } },
        scales: {
          x: { min: 0, suggestedMax: Math.max(...rows.map((r) => r.value)) * 1.1, ticks: { callback: (v) => v + PCT } },
          y: {
            grid: { display: false },
            ticks: {
              color: C.ink,
              callback(value) {
                const label = this.getLabelForValue(value);
                return this.chart.width < 400 ? wrap(label, 12) : label;
              },
            },
          },
        },
        plugins: {
          legend: { display: false },
          aqBarValues: { format: (v) => fmt0(v) + PCT },
          tooltip: {
            callbacks: {
              title: (items) => rows[items[0].dataIndex].detail,
              label: (item) => `${fmt1(item.raw)}${PCT} of the model's decisions`,
            },
          },
        },
      },
      plugins: [barValues],
    });
  }

  // --- Measured / expected consumption and possible leaks ---------------------------------------------------
  const leaksCanvas = document.getElementById("chart-leaks");
  if (leaksCanvas && D.meter) {
    const P = D.meter.periods;
    const flagged = P.some((p) => p.flag);
    const datasets = [
      { label: "Measured consumption", data: P.map((p) => p.rate), borderColor: C.blue, backgroundColor: C.blue,
        borderWidth: 2, pointRadius: 0, pointHoverRadius: 4, pointStyle: "line" },
      { label: "Expected consumption", data: P.map((p) => p.expected), borderColor: C.rule,
        backgroundColor: C.rule, borderWidth: 2, pointRadius: 0, pointHoverRadius: 4, pointStyle: "line" },
    ];
    if (flagged) {
      datasets.push({ label: "Possible leak", data: P.map((p) => (p.flag ? p.rate : null)), showLine: false,
                      pointStyle: "triangle", pointRadius: 8, pointHoverRadius: 9, backgroundColor: C.critical,
                      borderColor: C.surface, borderWidth: 2 });
    }
    const items = [];
    P.forEach((p, i) => {
      if (p.flag) items.push({ datasetIndex: 2, index: i, position: "above-left", text: `Possible leak: +${p.gap}${PCT}` });
    });
    new Chart(leaksCanvas, {
      type: "line",
      data: { labels: P.map((p) => p.label), datasets },
      options: {
        layout: { padding: { top: 14, right: 12 } },
        interaction: { mode: "index", intersect: false },
        elements: { line: { borderJoinStyle: "round", borderCapStyle: "round", tension: 0 } },
        scales: {
          x: { grid: { display: false }, ticks: { ...xTicks, maxTicksLimit: 9 } },
          // 20% headroom above the highest point: the leak label stays inside the chart.
          y: { min: 0, suggestedMax: Math.max(...P.map((p) => Math.max(p.rate, p.expected))) * 1.2,
               title: axisTitle("m³ per day"), ticks: { callback: (v) => fmt0(v) } },
        },
        plugins: {
          aqLabels: { items },
          tooltip: {
            filter: (item) => item.raw !== null,
            callbacks: {
              title: (items) => `${P[items[0].dataIndex].label} · reading on ${P[items[0].dataIndex].date}`,
              label: (item) => {
                const p = P[item.dataIndex];
                if (item.datasetIndex === 2) return `Possible leak (+${p.gap}${PCT}, score ${fmt2(p.score)})`;
                return `${fmt1(item.raw)} m³/day  ${item.datasetIndex === 0 ? "measured" : "expected"}`;
              },
            },
          },
        },
      },
      plugins: [crosshair, directLabels],
    });
  }

  // --- LightGBM forecast: test months (never seen) and the next 30 days -------------------------------------
  const forecastCanvas = document.getElementById("chart-forecast");
  if (forecastCanvas && D.meter) {
    const F = D.meter.forecast;
    const n = F.labels.length;
    const at = (label) => F.labels.indexOf(label);
    const model = new Array(n).fill(null);
    const rule = new Array(n).fill(null);
    F.tests.forEach((t) => { const i = at(t.label); if (i >= 0) { model[i] = t.model; rule[i] = t.rule; } });
    const datasets = [
      { key: "measured", label: "Measured", data: F.measured.concat(F.next ? [null] : []), borderColor: C.blue,
        backgroundColor: C.blue, borderWidth: 2, pointRadius: 0, pointHoverRadius: 4, pointStyle: "line" },
    ];
    if (F.tests.length) {
      datasets.push(
        { key: "model", label: "LightGBM on the test months", data: model, borderColor: C.orange, backgroundColor: C.orange,
          borderWidth: 2, pointRadius: 5, pointHoverRadius: 6, pointBorderColor: C.surface, pointBorderWidth: 2 },
        { key: "rule", label: "Simple average on the same months", data: rule, borderColor: C.rule, backgroundColor: C.rule,
          borderWidth: 2, pointRadius: 5, pointHoverRadius: 6, pointStyle: "rectRot", pointBorderColor: C.surface, pointBorderWidth: 2 },
      );
    }
    if (F.next) {  // the forecast volume is written in the subtitle: no label on the line
      const last = F.measured.length - 1;
      const next = new Array(n).fill(null);
      next[last] = F.measured[last];
      next[n - 1] = F.next.rate;
      const color = F.next.ml ? C.orange : C.rule;
      datasets.push({ key: "next", label: F.next.ml ? "LightGBM forecast (next 30 days)" : "Average forecast (next 30 days)",
                      data: next, borderColor: color, backgroundColor: color, borderWidth: 2, borderDash: [6, 4],
                      pointRadius: (ctx) => (ctx.dataIndex === n - 1 ? 5 : 0), pointHoverRadius: 6,
                      pointBorderColor: C.surface, pointBorderWidth: 2 });
    }
    new Chart(forecastCanvas, {
      type: "line",
      data: { labels: F.labels, datasets },
      options: {
        layout: { padding: { top: 14, right: 12 } },
        interaction: { mode: "index", intersect: false },
        elements: { line: { borderJoinStyle: "round", borderCapStyle: "round", tension: 0 } },
        scales: {
          x: { grid: { display: false }, ticks: { ...xTicks, maxTicksLimit: 7 } },
          y: { min: 0, title: axisTitle("m³ per day"), ticks: { callback: (v) => fmt0(v) } },
        },
        plugins: {
          tooltip: {
            filter: (item) => item.raw !== null && !(item.dataset.key === "next" && item.dataIndex !== n - 1),
            callbacks: { label: (item) => `${fmt1(item.raw)} m³/day  ${item.dataset.label.toLowerCase()}` },
          },
        },
      },
      plugins: [crosshair],
    });
  }

  // --- Error by meter: LightGBM vs the simple average -------------------------------------------------------
  const errorsCanvas = document.getElementById("chart-errors");
  if (errorsCanvas && D.errors && D.errors.length) {
    const E = D.errors;
    errorsCanvas.parentElement.style.height = Math.max(240, E.length * 22 + 96) + "px";
    const bar = { borderRadius: 4, borderSkipped: "start", maxBarThickness: 8, barPercentage: 0.84, categoryPercentage: 0.8 };
    new Chart(errorsCanvas, {
      type: "bar",
      data: {
        labels: E.map((r) => r.meter),
        datasets: [
          { label: "LightGBM", data: E.map((r) => r.model), backgroundColor: C.orange, pointStyle: "rect", ...bar },
          { label: "Simple average", data: E.map((r) => r.rule), backgroundColor: C.rule, pointStyle: "rect", ...bar },
        ],
      },
      options: {
        indexAxis: "y",
        interaction: { mode: "index", axis: "y", intersect: false },
        scales: {
          x: { min: 0, title: axisTitle("Mean error on the test months"), ticks: { callback: (v) => v + PCT } },
          y: { grid: { display: false }, ticks: { color: C.ink } },
        },
        plugins: {
          tooltip: { callbacks: { label: (item) => `${fmt1(item.raw)}${PCT} error  ${item.dataset.label}` } },
        },
      },
    });
  }

  // --- PuLP vs simple ranking, by budget ----------------------------------------------------------------------
  const optimizationCanvas = document.getElementById("chart-optimization");
  if (optimizationCanvas && D.optimization && D.optimization.length) {
    const O = D.optimization;
    const pulp = O.every((p) => p.solver === "PuLP");
    const datasets = [];
    if (pulp) {
      datasets.push({ label: "PuLP: the best combination", data: O.map((p) => p.best), borderColor: C.blue, backgroundColor: C.blue,
                      borderWidth: 2, pointRadius: 4, pointHoverRadius: 5, pointBorderColor: C.surface, pointBorderWidth: 2,
                      fill: { target: 1, above: C.wash, below: "rgba(0, 0, 0, 0)" } });
    }
    datasets.push({ label: "Simple ranking: best m³/TND ratio first", data: O.map((p) => p.greedy), borderColor: C.rule,
                    backgroundColor: C.rule, borderWidth: 2, pointRadius: 4, pointHoverRadius: 5, pointStyle: "rectRot",
                    pointBorderColor: C.surface, pointBorderWidth: 2 });
    const items = [];
    if (pulp) {
      let best = 0;
      O.forEach((p, i) => { if (p.gain > O[best].gain) best = i; });
      if (O[best].gain > 0) items.push({ datasetIndex: 0, index: best, position: "above-left", text: `+${fmt0(O[best].gain)} m³/yr` });
    }
    new Chart(optimizationCanvas, {
      type: "line",
      data: { labels: O.map((p) => fmt0(p.budget)), datasets },
      options: {
        layout: { padding: { top: 14, right: 12 } },
        interaction: { mode: "index", intersect: false },
        elements: { line: { borderJoinStyle: "round", borderCapStyle: "round", tension: 0 } },
        scales: {
          x: { grid: { display: false }, title: axisTitle("Budget (TND)"), ticks: xTicks },
          y: { min: 0, title: axisTitle("Water saved (m³/yr)"), ticks: { callback: (v) => fmt0(v) } },
        },
        plugins: {
          aqLabels: { items },
          tooltip: {
            callbacks: {
              title: (items) => `Budget ${fmt0(O[items[0].dataIndex].budget)} TND`,
              label: (item) => `${fmt0(item.raw)} m³/yr  ${pulp && item.datasetIndex === 0 ? "PuLP" : "simple ranking"}`,
              footer: (items) => {
                const p = O[items[0].dataIndex];
                return pulp ? (p.gain > 0 ? `PuLP gain: +${fmt0(p.gain)} m³/yr` : "Same result") : "";
              },
            },
          },
        },
      },
      plugins: [crosshair, directLabels],
    });
  }
  }  // end of buildCharts
})();
