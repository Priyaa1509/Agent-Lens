/*
 * Tiny DOM + chart helpers shared by the web app and the offline HTML report.
 *
 * Security: all text goes through textContent; colors and sizes are set with the
 * CSSOM (style.setProperty) or CSS classes, never inline style attributes, so this
 * works under a strict Content-Security-Policy.
 *
 * Chart rules (dataviz): thin marks with a gap between fills, a legend on every chart,
 * hover tooltips, status always shown with a text label (never color alone).
 * Colors come from classes such as .k-high or .k-t-tool_call that set --k.
 */
(function () {
  "use strict";
  var SVG_NS = "http://www.w3.org/2000/svg";

  function el(tag, attrs, children) {
    var node = document.createElement(tag);
    if (attrs) Object.keys(attrs).forEach(function (k) {
      var v = attrs[k];
      if (v == null) return;
      if (k === "text") node.textContent = v;
      else if (k === "class") node.className = v;
      else if (k === "vars") Object.keys(v).forEach(function (name) { node.style.setProperty(name, v[name]); });
      else if (k.slice(0, 2) === "on") node.addEventListener(k.slice(2), v);
      else node.setAttribute(k, v);
    });
    (children || []).forEach(function (c) {
      if (c != null) node.appendChild(typeof c === "string" ? document.createTextNode(c) : c);
    });
    return node;
  }
  function svg(tag, attrs, children) {
    var node = document.createElementNS(SVG_NS, tag);
    if (attrs) Object.keys(attrs).forEach(function (k) { if (attrs[k] != null) node.setAttribute(k, String(attrs[k])); });
    (children || []).forEach(function (c) { if (c) node.appendChild(c); });
    return node;
  }
  function clear(node) { while (node.firstChild) node.removeChild(node.firstChild); }

  // ---- one shared tooltip ----
  var tipEl = null;
  function tipNode() {
    if (!tipEl) {
      tipEl = el("div", { class: "chart-tip", role: "tooltip" });
      tipEl.hidden = true;
      document.body.appendChild(tipEl);
    }
    return tipEl;
  }
  function attachTip(node, text) {
    function show(x, y) {
      var t = tipNode();
      t.textContent = text; t.hidden = false;
      var w = t.offsetWidth, h = t.offsetHeight;
      t.style.setProperty("left", Math.max(8, Math.min(x + 12, window.innerWidth - w - 8)) + "px");
      t.style.setProperty("top", Math.max(8, y - h - 10) + "px");
    }
    function hide() { if (tipEl) tipEl.hidden = true; }
    node.addEventListener("mousemove", function (e) { show(e.clientX, e.clientY); });
    node.addEventListener("mouseleave", hide);
    node.addEventListener("focus", function () {
      var r = node.getBoundingClientRect(); show(r.left + r.width / 2, r.top);
    });
    node.addEventListener("blur", hide);
  }

  function legendItem(seg, total) {
    var tag = seg.onclick ? "button" : "span";
    var item = el(tag, { class: "lg-item " + (seg.cls || ""), type: seg.onclick ? "button" : null }, [
      el("span", { class: "swatch" }),
      el("span", { class: "lg-label", text: seg.label }),
      el("span", { class: "lg-value", text: String(seg.value) + (total ? "  (" + Math.round(100 * seg.value / total) + "%)" : "") })
    ]);
    if (seg.onclick) item.addEventListener("click", seg.onclick);
    return item;
  }

  /** Donut with a legend. segments: [{label, value, cls, onclick}] */
  function donut(host, segments, opts) {
    opts = opts || {};
    var total = segments.reduce(function (n, s) { return n + s.value; }, 0);
    var R = 40, C = 2 * Math.PI * R, GAP = 2;
    var chart = svg("svg", { viewBox: "0 0 100 100", class: "donut", role: "img",
      "aria-label": (opts.label || "Distribution") + ": " + segments.map(function (s) { return s.value + " " + s.label; }).join(", ") });
    chart.appendChild(svg("circle", { cx: 50, cy: 50, r: R, class: "donut-track", fill: "none", "stroke-width": 12 }));
    var offset = 0;
    segments.forEach(function (seg) {
      if (!seg.value || !total) return;
      var len = Math.max(0.5, C * seg.value / total - (segments.filter(function (s) { return s.value; }).length > 1 ? GAP : 0));
      var arc = svg("circle", { cx: 50, cy: 50, r: R, fill: "none", "stroke-width": 12, class: "donut-seg " + (seg.cls || ""),
        "stroke-dasharray": len + " " + (C - len), "stroke-dashoffset": -offset, transform: "rotate(-90 50 50)", tabindex: "0",
        "aria-label": seg.label + ": " + seg.value });
      attachTip(arc, seg.label + ": " + seg.value + " (" + Math.round(100 * seg.value / total) + "%)");
      if (seg.onclick) { arc.addEventListener("click", seg.onclick); arc.classList.add("clickable"); }
      chart.appendChild(arc);
      offset += C * seg.value / total;
    });
    var center = svg("text", { x: 50, y: 52, "text-anchor": "middle", class: "donut-num" });
    center.textContent = String(total);
    var sub = svg("text", { x: 50, y: 63, "text-anchor": "middle", class: "donut-sub" });
    sub.textContent = opts.centerLabel || "total";
    chart.appendChild(center); chart.appendChild(sub);
    host.appendChild(el("div", { class: "donut-wrap" }, [chart,
      el("div", { class: "legend-col" }, segments.map(function (s) { return legendItem(s, total); }))]));
  }

  /** One horizontal stacked bar with a legend. segments: [{label, value, cls, onclick}] */
  function stacked(host, segments, opts) {
    opts = opts || {};
    var total = segments.reduce(function (n, s) { return n + s.value; }, 0);
    var bar = el("div", { class: "stack", role: "img",
      "aria-label": (opts.label || "Breakdown") + ": " + segments.map(function (s) { return s.value + " " + s.label; }).join(", ") });
    segments.forEach(function (seg) {
      if (!seg.value) return;
      var part = el(seg.onclick ? "button" : "div", { class: "stack-seg " + (seg.cls || ""), type: seg.onclick ? "button" : null,
        "aria-label": seg.label + ": " + seg.value, vars: { "flex-grow": String(seg.value) } });
      attachTip(part, seg.label + ": " + seg.value + " of " + total);
      if (seg.onclick) part.addEventListener("click", seg.onclick);
      bar.appendChild(part);
    });
    if (!total) bar.appendChild(el("div", { class: "stack-seg k-empty", vars: { "flex-grow": "1" } }));
    host.appendChild(bar);
    host.appendChild(el("div", { class: "legend-row" }, segments.map(function (s) { return legendItem(s, total); })));
  }

  /** Horizontal bars, one row per item. rows: [{label, value, cls, onclick, display}] */
  function hbars(host, rows, opts) {
    opts = opts || {};
    var max = opts.max || Math.max.apply(null, rows.map(function (r) { return r.value; }).concat([1]));
    var list = el("div", { class: "hbars", role: "list" });
    rows.forEach(function (row) {
      var fill = el("span", { class: "hbar-fill", vars: { width: Math.max(1, Math.round(100 * row.value / max)) + "%" } });
      var track = el("span", { class: "hbar-track" }, [fill]);
      var item = el(row.onclick ? "button" : "div", { class: "hbar " + (row.cls || ""), role: "listitem", type: row.onclick ? "button" : null }, [
        el("span", { class: "hbar-label", text: row.label }), track,
        el("span", { class: "hbar-value", text: row.display != null ? String(row.display) : String(row.value) })
      ]);
      attachTip(item, row.label + ": " + (row.display != null ? row.display : row.value));
      if (row.onclick) item.addEventListener("click", row.onclick);
      list.appendChild(item);
    });
    host.appendChild(list);
  }

  window.AgentLensDom = { el: el, svg: svg, clear: clear };
  window.AgentLensCharts = { donut: donut, stacked: stacked, hbars: hbars, attachTip: attachTip };
})();
