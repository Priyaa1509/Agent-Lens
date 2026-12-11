/*
 * AgentLens web app. A thin client: every action is one call to the HTTP API
 * (/api/v1/...); the report is drawn by report-view.js. Nothing here analyzes
 * traces, so the UI can be replaced without touching the backend.
 *
 * Pages (hash routes): #/analyze, #/runs, #/runs/<id>[?tab=findings], #/formats, #/rules, #/policies
 * Runs are kept in memory for this tab only; nothing is stored.
 */
(function () {
  "use strict";
  var D = window.AgentLensDom, View = window.AgentLensReportView, UI = window.AgentLensUI;
  var el = D.el, clear = D.clear;
  var meta = document.querySelector('meta[name="agentlens-api"]');
  var API = ((meta && meta.content) || "").replace(/\/$/, "") + "/api/v1";
  var $ = function (id) { return document.getElementById(id); };
  var SEVS = ["critical", "high", "medium", "low", "info"];
  var MAX_RUNS = 25;

  var S = {
    adapters: [], samples: [], rules: [], rulesMap: {}, templates: [], samplePolicy: null,
    runs: [], runSeq: 0,
    draft: { file: null, sampleFile: null, format: "", policy: "", policyFile: null },
    pipe: null, paintDraft: null
  };

  // ------------------------------------------------------------------ API helpers
  function apiError(body, status) {
    var e = new Error("API error " + status);
    e.detail = body && body.error ? body.error : { code: "HTTP " + status, title: "Request failed", what: "The server answered with status " + status + "." };
    return e;
  }
  function localError(title, what, next) {
    var e = new Error(title);
    e.detail = { code: "", title: title, what: what, next: next };
    return e;
  }
  function networkError(err) {
    if (err && err.detail) return err;
    var e = new Error("Cannot reach the AgentLens server");
    e.detail = { code: "", title: "Cannot reach the AgentLens server", what: String(err && err.message || err),
      next: "Check that `agentlens serve` is still running, then try again." };
    return e;
  }
  function getJSON(path) {
    return fetch(API + path).then(function (r) {
      return r.json().then(function (b) { if (!r.ok) throw apiError(b, r.status); return b; });
    }).catch(function (e) { throw networkError(e); });
  }
  function post(path, form, asText) {
    return fetch(API + path, { method: "POST", body: form }).then(function (r) {
      if (!r.ok) return r.json().then(function (b) { throw apiError(b, r.status); }, function () { throw apiError(null, r.status); });
      return asText ? r.text() : r.json();
    }).catch(function (e) { throw networkError(e); });
  }
  function traceForm(d) {
    var form = new FormData();
    form.append("file", d.file, d.file.name);
    if (d.format) form.append("input_format", d.format);
    return form;
  }
  function formFor(d) {
    var form = traceForm(d), p = d.policy || "";
    if (p === "upload" && d.policyFile) form.append("policy", d.policyFile, d.policyFile.name);
    else if (p === "sample" && S.samplePolicy) form.append("policy", S.samplePolicy, "sample-policy.yaml");
    else if (p.indexOf("template:") === 0) form.append("policy_template", p.slice(9));
    return form;
  }
  function policyLabel(d) {
    var p = d.policy || "";
    if (p === "upload") return d.policyFile ? d.policyFile.name : "uploaded policy";
    if (p === "sample") return "sample policy";
    if (p.indexOf("template:") === 0) return p.slice(9) + " template";
    return "no policy";
  }
  function download(name, content, type) {
    var url = URL.createObjectURL(new Blob([content], { type: type }));
    var a = el("a", { href: url, download: name });
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
  }
  function fetchSample(file) {
    return fetch(API + "/samples/" + encodeURIComponent(file)).then(function (r) {
      if (!r.ok) return r.json().then(function (b) { throw apiError(b, r.status); });
      return r.blob();
    }).then(function (blob) { return new File([blob], file, { type: "application/json" }); }).catch(function (e) { throw networkError(e); });
  }
  function sleep(ms) { return new Promise(function (resolve) { setTimeout(resolve, ms); }); }
  function kb(n) { return n < 1024 ? n + " B" : (n / 1024).toFixed(n < 10240 ? 1 : 0) + " KB"; }
  function clock(d) { return d.toTimeString().slice(0, 5); }
  function stem(name) { return name.replace(/\.[^.]+$/, ""); }
  function plural(n, w) { return n + " " + w + (n === 1 ? "" : "s"); }
  function showError(err) {
    var d = (err && err.detail) || { title: "Something went wrong", what: String((err && err.message) || err) };
    UI.toast({ tone: "error", title: ((d.code ? d.code + "  " : "") + (d.title || "Error")), text: [d.what, d.next].filter(Boolean).join(" ") });
  }

  // ------------------------------------------------------------------ small components
  function sevChips(counts) {
    return el("span", { class: "mini" }, SEVS.filter(function (s) { return counts[s]; }).map(function (s) {
      return el("span", { class: "sevn k-" + s, text: counts[s] + " " + s, title: plural(counts[s], s + " finding") });
    }).concat(SEVS.some(function (s) { return counts[s]; }) ? [] : [el("span", { class: "tag", text: "no findings" })]));
  }
  function pageHead(crumbs, title, sub, actions, tags) {
    var c = el("div", { class: "crumbs" });
    crumbs.forEach(function (x, i) {
      if (i) c.appendChild(document.createTextNode("  ›  "));
      c.appendChild(x.href ? el("a", { href: x.href, text: x.label }) : document.createTextNode(x.label));
    });
    var titles = el("div", { class: "titles" }, [c, el("h1", { text: title })]);
    if (sub) titles.appendChild(el("p", { class: "sub", text: sub }));
    if (tags && tags.length) titles.appendChild(el("div", { class: "tagrow" }, tags));
    return el("div", { class: "page-head" }, [titles, el("div", { class: "page-actions" }, actions || [])]);
  }
  function menu(label, items) {
    var panel = el("div", { class: "menu-panel" });
    items.forEach(function (it) {
      if (it.heading) panel.appendChild(el("div", { class: "menu-label", text: it.heading }));
      else panel.appendChild(el("button", { type: "button", text: it.label, onclick: function (e) {
        e.target.closest("details").open = false; it.onclick();
      } }));
    });
    return el("details", { class: "menu" }, [el("summary", { class: "btn", text: label + " ▾" }), panel]);
  }
  function adapterBadge(a) {
    return el("span", { class: "badge " + (a.origin === "agentdebugx" ? "ported" : "native"),
      text: a.origin === "agentdebugx" ? "ported from AgentDebugX" : "AgentLens native" });
  }

  // ------------------------------------------------------------------ analysis pipeline
  var STEP_DEFS = [
    { id: "read", label: "Read file", desc: "Check the file is not empty" },
    { id: "detect", label: "Detect format", desc: "Score every format adapter on the file" },
    { id: "normalize", label: "Validate and normalize", desc: "Map events to the AgentLens schema" },
    { id: "checks", label: "Run checks", desc: "Reliability, policy, and security rules" },
    { id: "report", label: "Build report", desc: "Findings, evidence, and charts" }
  ];
  function newPipe() {
    return { busy: false, error: null, detection: null, done: false,
      steps: STEP_DEFS.map(function (d) { return { id: d.id, label: d.label, desc: d.desc, state: "pending", detail: "", ms: null }; }) };
  }
  var GLYPH = { pending: "", running: "", done: "✓", error: "✕", skipped: "–" };

  function paintPipe() {
    if (S.paintDraft) S.paintDraft();
    var host = $("pipe-body");
    if (!host) return;
    clear(host);
    var P = S.pipe || newPipe();
    var list = el("ol", { class: "stepper" });
    P.steps.forEach(function (st, i) {
      list.appendChild(el("li", { class: "stp " + st.state, "aria-current": st.state === "running" ? "step" : null }, [
        el("span", { class: "stp-dot", text: st.state === "pending" ? String(i + 1) : GLYPH[st.state], "aria-hidden": "true" }),
        el("div", null, [el("div", { class: "stp-label", text: st.label }),
          el("div", { class: "stp-desc", text: st.detail || st.desc })]),
        el("span", { class: "stp-ms", text: st.ms != null ? st.ms + " ms" : "" })
      ]));
    });
    host.appendChild(list);
    if (P.error) {
      var d = P.error, dl = el("dl");
      [["What", d.what], ["Where", d.where], ["Why", d.why], ["Next", d.next]].forEach(function (p) {
        if (p[1]) { dl.appendChild(el("dt", { text: p[0] })); dl.appendChild(el("dd", { text: p[1] })); }
      });
      host.appendChild(el("div", { class: "err-box", role: "alert" }, [el("h3", { text: (d.code ? d.code + "  " : "") + (d.title || "Failed") }), dl]));
    }
    if (P.detection) {
      var box = el("div");
      View.renderDetection(box, P.detection, "");
      host.appendChild(box);
    }
  }

  async function runStep(P, i, fn) {
    var st = P.steps[i];
    st.state = "running"; st.detail = ""; paintPipe();
    var t0 = performance.now();
    try {
      var out = await fn();
      var ms = Math.round(performance.now() - t0);
      await sleep(Math.max(0, 260 - ms)); // keep each stage visible long enough to follow
      st.state = "done"; st.detail = out.detail; st.ms = ms; paintPipe();
      return out.value;
    } catch (err) {
      st.state = "error"; st.detail = (err.detail && err.detail.title) || "Failed";
      for (var j = i + 1; j < P.steps.length; j++) P.steps[j].state = "skipped";
      P.error = err.detail || { title: "Failed", what: String(err.message || err) };
      paintPipe();
      throw err;
    }
  }

  async function readAndDetect(P, d) {
    await runStep(P, 0, async function () {
      if (!d.file.size) throw localError("Empty file", d.file.name + " has no content.", "Choose a file that contains a trace.");
      return { detail: d.file.name + "  ·  " + kb(d.file.size) };
    });
    var det = await runStep(P, 1, async function () {
      var r = await post("/detect", traceForm(d));
      var top = r.detection.candidates.filter(function (c) { return c.adapter === r.detection.adapter.name; })[0];
      return { value: r, detail: r.detection.adapter.title + "  (score " + (top ? top.score : "?") + (r.detection.forced ? ", chosen by you" : "") + ")" };
    });
    // /detect loads, detects, and normalizes in one request; this stage reports the normalize part of its answer.
    await runStep(P, 2, async function () {
      return { detail: plural(det.trace.event_count, "event") + ",  " + plural(det.quality_issues.length, "trace-quality note") };
    });
    return det;
  }

  async function runPipeline(d, detectOnly) {
    if (S.pipe && S.pipe.busy) return;
    if (!d.file) return;
    var P = S.pipe = newPipe();
    P.busy = true;
    if (currentRoute().view !== "analyze") location.hash = "#/analyze";
    paintPipe();
    try {
      var det = await readAndDetect(P, d);
      if (detectOnly) {
        P.detection = det.detection; P.busy = false; paintPipe();
        UI.toast({ tone: "info", title: "Format detected", text: det.detection.adapter.title + ". Run the full analysis when you are ready." });
        return;
      }
      var report = await runStep(P, 3, async function () {
        var r = await post("/analyze", formFor(d));
        return { value: r, detail: plural(r.findings.length, "finding") + " from " + plural(r.checks.length, "check") };
      });
      var run = await runStep(P, 4, async function () {
        var rec = addRun(d, report);
        return { value: rec, detail: "Report ready" };
      });
      run.pipeline = P.steps.map(function (s) { return { label: s.label, detail: s.detail, ms: s.ms }; });
      P.busy = false; P.done = true; paintPipe();
      await sleep(350);
      location.hash = "#/runs/" + run.id;
      announce(run); // after navigating, so the dialog opens over the report it is about
    } catch (err) {
      P.busy = false; paintPipe();
      showError(err);
    }
  }

  function addRun(d, report) {
    var run = { id: "r" + (++S.runSeq), name: d.file.name, file: d.file, format: d.format, policy: d.policy, policyFile: d.policyFile,
      report: report, createdAt: new Date(), pipeline: [] };
    S.runs.unshift(run);
    if (S.runs.length > MAX_RUNS) S.runs.length = MAX_RUNS;
    updateSide();
    return run;
  }

  function announce(run) {
    var counts = run.report.at_a_glance.severity_counts;
    var urgent = (counts.critical || 0) + (counts.high || 0);
    var total = run.report.findings.length;
    if (urgent) {
      UI.toast({ tone: "warning", title: plural(urgent, "high-severity finding") + " need attention", text: run.name + " produced " + plural(total, "finding") + "." });
      var list = el("ul", { class: "attn-list" });
      run.report.findings.filter(function (f) { return f.severity === "critical" || f.severity === "high"; }).slice(0, 5).forEach(function (f) {
        list.appendChild(el("li", null, [el("b", { text: f.finding_id + "  " + f.title }), el("div", { class: "note", text: f.observation })]));
      });
      UI.modal({ tone: "warning", title: "Attention: " + plural(urgent, "high-severity finding"),
        body: el("div", null, [el("p", { text: "These are trace-based indicators, not proof of an attack or of impact. Review the evidence first." }), list]),
        actions: [{ label: "Dismiss" }, { label: "Review findings", primary: true, onclick: function () { location.hash = "#/runs/" + run.id + "?tab=findings"; } }] });
    } else {
      UI.toast({ tone: "success", title: "Analysis complete", text: run.name + ": " + (total ? plural(total, "finding") + ", none high severity." : "no findings from the checks that ran.") });
    }
  }

  // ------------------------------------------------------------------ routing
  function currentRoute() {
    var raw = location.hash.replace(/^#\/?/, "");
    var parts = raw.split("?");
    var path = parts[0].split("/");
    return { view: path[0] || "analyze", id: path[1] || null, query: new URLSearchParams(parts[1] || "") };
  }
  function updateSide() {
    var r = currentRoute();
    document.querySelectorAll(".side-nav a[data-route]").forEach(function (a) {
      if (a.getAttribute("data-route") === r.view && !(r.view === "runs" && r.id)) a.setAttribute("aria-current", "page");
      else a.removeAttribute("aria-current");
    });
    $("runs-count").textContent = S.runs.length ? String(S.runs.length) : "";
    var side = $("side-runs"); clear(side);
    S.runs.slice(0, 6).forEach(function (run) {
      var worst = SEVS.filter(function (s) { return run.report.at_a_glance.severity_counts[s] > 0; })[0];
      var a = el("a", { href: "#/runs/" + run.id, title: run.name }, [el("span", { class: "swatch k-" + (worst || "pass") }), el("span", { class: "nm", text: run.report.trace.trace_id })]);
      if (r.view === "runs" && r.id === run.id) a.setAttribute("aria-current", "page");
      side.appendChild(a);
    });
  }
  function routeChanged() {
    document.body.classList.remove("nav-open");
    $("menu-btn").setAttribute("aria-expanded", "false");
    S.paintDraft = null;
    var r = currentRoute(), view = $("view");
    clear(view);
    var pages = { analyze: pageAnalyze, runs: r.id ? pageRun : pageRuns, formats: pageFormats, rules: pageRules, policies: pagePolicies };
    (pages[r.view] || pageAnalyze)(view, r);
    updateSide();
    window.scrollTo(0, 0);
  }

  // ------------------------------------------------------------------ page: analyze
  function pageAnalyze(root) {
    var d = S.draft;
    root.appendChild(pageHead([{ label: "Analyze" }], "New analysis",
      "Choose a trace, pick options, and follow the pipeline. The format is detected automatically."));
    var left = el("div"), right = el("div");
    root.appendChild(el("div", { class: "an-grid" }, [left, right]));

    // step 1: trace
    var fileInput = el("input", { type: "file", id: "file-input", accept: ".json,.jsonl,.ndjson,application/json" });
    var dz = el("label", { class: "dropzone", for: "file-input" }, [fileInput,
      el("span", { class: "dz-title", text: "Drop a trace file here, or click to choose" }),
      el("span", { class: "dz-sub", text: "JSON or JSONL from any supported framework (17 formats)." })]);
    var chosen = el("div");
    var gallery = el("div", { class: "gallery" });
    left.appendChild(el("section", { class: "step-card" }, [el("h2", null, [el("span", { class: "num", text: "1" }), "Choose a trace"]),
      dz, chosen, el("div", { class: "gallery-title", text: "Or start from a bundled sample" }), gallery]));

    // step 2: options
    var formatSel = el("select", { id: "format-select", "aria-label": "Trace format" }, [el("option", { value: "", text: "Auto-detect (recommended)" })]);
    S.adapters.forEach(function (a) { formatSel.appendChild(el("option", { value: a.name, text: a.title + " (" + a.name + ")" })); });
    var policySel = el("select", { id: "policy-select", "aria-label": "Tool policy" }, [
      el("option", { value: "", text: "None (policy checks report 'not evaluated')" }),
      el("option", { value: "sample", text: "Sample policy (forbids delete and export)" })]);
    S.templates.forEach(function (t) { policySel.appendChild(el("option", { value: "template:" + t.name, text: "Template: " + t.name })); });
    policySel.appendChild(el("option", { value: "upload", text: "Upload a policy file..." }));
    var policyInput = el("input", { type: "file", accept: ".yaml,.yml", hidden: "" });
    var policyHint = el("span", { class: "hint" });
    left.appendChild(el("section", { class: "step-card" }, [el("h2", null, [el("span", { class: "num", text: "2" }), "Options"]),
      el("div", { class: "field" }, [el("label", { for: "format-select", text: "Trace format" }), formatSel,
        el("span", { class: "hint", text: "Leave on auto-detect unless the detection panel shows the wrong format." })]),
      el("div", { class: "field" }, [el("label", { for: "policy-select", text: "Tool policy" }), policySel, policyInput, policyHint])]));

    // pipeline
    var runBtn = el("button", { class: "btn primary", type: "button", text: "Run analysis", onclick: function () { runPipeline(d, false); } });
    var detectBtn = el("button", { class: "btn", type: "button", text: "Detect format only", onclick: function () { runPipeline(d, true); } });
    right.appendChild(el("section", { class: "step-card pipe-card" }, [el("h2", null, [el("span", { class: "num", text: "3" }), "Pipeline"]),
      el("div", { id: "pipe-body" }), el("div", { class: "pipe-actions" }, [runBtn, detectBtn]),
      el("p", { class: "note", text: "Files are analyzed in memory by your local AgentLens server and are not stored." })]));

    function paintDraft() {
      var busy = !!(S.pipe && S.pipe.busy);
      runBtn.disabled = busy || !d.file; detectBtn.disabled = busy || !d.file;
      runBtn.textContent = busy ? "Running..." : "Run analysis";
      clear(chosen);
      if (d.file) {
        chosen.appendChild(el("div", { class: "chosen-file" }, [el("span", { class: "tagpill k-pass", text: "READY" }),
          el("span", { class: "nm", text: d.file.name + "  (" + kb(d.file.size) + ")" }),
          el("button", { class: "btn small", type: "button", text: "Remove", onclick: function () { setFile(null, null); } })]));
      }
      Array.prototype.forEach.call(gallery.children, function (b) { b.setAttribute("aria-pressed", String(b.getAttribute("data-file") === d.sampleFile)); });
      policyHint.textContent = d.policy === "upload" ? (d.policyFile ? d.policyFile.name : "No policy file chosen yet") : "";
    }
    function setFile(file, sampleFile) {
      d.file = file; d.sampleFile = sampleFile; S.pipe = null; paintPipe();
    }
    S.paintDraft = paintDraft;

    S.samples.forEach(function (s) {
      gallery.appendChild(el("button", { class: "sample", type: "button", "data-file": s.file, "aria-pressed": "false", title: s.description,
        onclick: function () {
          fetchSample(s.file).then(function (f) { setFile(f, s.file); }).catch(showError);
        } }, [el("b", { text: s.title }), el("span", { text: s.adapter })]));
    });
    fileInput.addEventListener("change", function (e) { if (e.target.files[0]) setFile(e.target.files[0], null); });
    ["dragenter", "dragover"].forEach(function (t) { dz.addEventListener(t, function (e) { e.preventDefault(); dz.classList.add("over"); }); });
    ["dragleave", "drop"].forEach(function (t) { dz.addEventListener(t, function () { dz.classList.remove("over"); }); });
    dz.addEventListener("drop", function (e) { e.preventDefault(); if (e.dataTransfer.files[0]) setFile(e.dataTransfer.files[0], null); });
    formatSel.value = d.format; policySel.value = d.policy;
    formatSel.addEventListener("change", function () { d.format = formatSel.value; });
    policySel.addEventListener("change", function () { d.policy = policySel.value; if (d.policy === "upload") policyInput.click(); paintDraft(); });
    policyInput.addEventListener("change", function (e) { d.policyFile = e.target.files[0] || null; paintDraft(); });
    paintPipe();
  }

  // ------------------------------------------------------------------ page: runs list
  function pageRuns(root) {
    root.appendChild(pageHead([{ label: "Runs" }], "Runs", "Analyses from this browser tab. They disappear when you close or reload the tab.",
      [el("a", { class: "btn primary", href: "#/analyze", text: "+ New analysis" })]));
    if (!S.runs.length) {
      root.appendChild(el("div", { class: "empty-state" }, [el("h2", { text: "No runs yet" }),
        el("p", { text: "Analyze a trace and it will show up here with its findings." }),
        el("a", { class: "btn primary", href: "#/analyze", text: "Start an analysis" })]));
      return;
    }
    var body = el("tbody");
    S.runs.forEach(function (run) {
      var r = run.report;
      var tr = el("tr", { class: "clickable", tabindex: "0", onclick: function () { location.hash = "#/runs/" + run.id; },
        onkeydown: function (e) { if (e.key === "Enter") location.hash = "#/runs/" + run.id; } }, [
        el("td", null, [el("b", { text: r.trace.trace_id }), el("div", { class: "note", text: run.name })]),
        el("td", { text: r.analysis.detection ? r.analysis.detection.adapter.title : r.analysis.detected_format }),
        el("td", null, [sevChips(r.at_a_glance.severity_counts)]),
        el("td", { text: r.run_summary.outcome }), el("td", { text: r.trace.event_count }),
        el("td", { text: policyLabel(run) }), el("td", { text: clock(run.createdAt) })]);
      body.appendChild(tr);
    });
    root.appendChild(el("div", { class: "table-wrap" }, [el("table", null, [el("thead", null, [el("tr", null,
      ["Trace", "Format", "Findings", "Outcome", "Events", "Policy", "Time"].map(function (h) { return el("th", { text: h }); }))]), body])]));
  }

  // ------------------------------------------------------------------ page: one run
  function pageRun(root, r) {
    var run = S.runs.filter(function (x) { return x.id === r.id; })[0];
    if (!run) {
      root.appendChild(pageHead([{ label: "Runs", href: "#/runs" }, { label: "Not found" }], "Run not found"));
      root.appendChild(el("div", { class: "empty-state" }, [el("h2", { text: "This run is no longer in memory" }),
        el("p", { text: "Runs are kept only while the tab stays open. Analyze the trace again to recreate it." }),
        el("a", { class: "btn primary", href: "#/analyze", text: "New analysis" })]));
      return;
    }
    var rep = run.report, det = rep.analysis.detection;
    var tags = [];
    if (det) { tags.push(el("span", { class: "badge", text: det.adapter.title })); tags.push(adapterBadge(det.adapter)); }
    tags.push(el("span", { class: "badge", text: "outcome: " + rep.run_summary.outcome }));
    tags.push(el("span", { class: "badge", text: policyLabel(run) }));
    tags.push(el("span", { class: "badge", text: plural(rep.trace.event_count, "event") }));
    var actions = [
      el("button", { class: "btn", type: "button", text: "Re-run with policy", onclick: function () { rerunDialog(run); } }),
      menu("Download", [
        { label: "Report (JSON)", onclick: function () { download(stem(run.name) + ".report.json", JSON.stringify(rep, null, 2), "application/json"); } },
        { label: "Report (Markdown)", onclick: function () { fetchReport(run, "md", stem(run.name) + ".md", "text/markdown"); } },
        { label: "Report (offline HTML)", onclick: function () { fetchReport(run, "html", stem(run.name) + ".html", "text/html"); } },
        { label: "Trace as AgentLens generic JSON", onclick: function () { convertTrace(run); } }]),
      menu("Share", [{ heading: "Best-effort redaction" },
        { label: "Preview what would be redacted", onclick: function () { redactPreview(run); } },
        { label: "Download sanitized copy", onclick: function () { confirmSanitize(run); } }]),
      el("button", { class: "btn danger", type: "button", text: "Delete", onclick: function () { deleteRun(run); } })
    ];
    root.appendChild(pageHead([{ label: "Runs", href: "#/runs" }, { label: run.name }], rep.trace.trace_id,
      "Analyzed at " + clock(run.createdAt) + " from " + run.name, actions, tags));
    var box = el("div", { id: "agentlens-root" });
    root.appendChild(box);
    var ctl = View.render(box, { report: rep, rules: S.rulesMap }, { pipeline: run.pipeline, actions: { addPolicy: function () { rerunDialog(run); } } });
    var tab = r.query.get("tab");
    if (tab) ctl.select(tab);
  }
  function fetchReport(run, fmt, name, type) {
    post("/analyze?format=" + fmt, formFor(run), true).then(function (text) {
      download(name, text, type); UI.toast({ tone: "success", title: "Downloaded " + name });
    }).catch(showError);
  }
  function convertTrace(run) {
    post("/convert", traceForm(run)).then(function (data) {
      download(stem(run.name) + ".agentlens.json", JSON.stringify(data, null, 2) + "\n", "application/json");
      UI.toast({ tone: "warning", title: "Converted trace downloaded", text: "Values are not redacted. Use the Share menu to sanitize before sharing." });
    }).catch(showError);
  }
  function redactPreview(run) {
    var form = new FormData(); form.append("file", run.file, run.file.name);
    post("/redact-preview", form).then(function (res) {
      var body = el("div");
      if (res.count) {
        var tb = el("tbody");
        res.hits.slice(0, 50).forEach(function (h) {
          tb.appendChild(el("tr", null, [el("td", { text: h.kind }), el("td", null, [el("code", { text: h.location })]), el("td", null, [el("code", { text: h.placeholder })])]));
        });
        body.appendChild(el("p", { text: plural(res.count, "value") + " would be replaced. The values themselves are never shown." }));
        body.appendChild(el("table", null, [el("thead", null, [el("tr", null, ["Kind", "Location", "Placeholder"].map(function (t) { return el("th", { text: t }); }))]), tb]));
      } else body.appendChild(el("p", { text: "Nothing matched the redaction patterns." }));
      body.appendChild(el("p", { class: "note", text: res.notice }));
      UI.modal({ tone: res.count ? "warning" : "success", title: "Redaction preview", body: body });
    }).catch(showError);
  }
  function confirmSanitize(run) {
    UI.modal({ tone: "warning", title: "Review before you share",
      body: "Automated redaction is best-effort. It recognizes common secret formats (API keys, tokens, passwords, private keys) but can miss unusual ones. Open the sanitized file and read it yourself before sending it to anyone.",
      actions: [{ label: "Cancel" }, { label: "Download sanitized copy", primary: true, onclick: function () {
        var form = new FormData(); form.append("file", run.file, run.file.name);
        post("/sanitize", form).then(function (res) {
          download(stem(run.name) + ".sanitized." + (res.kind === "jsonl" ? "jsonl" : "json"), res.content, "application/json");
          UI.toast({ tone: "warning", title: plural(res.replaced, "value") + " replaced", text: "Read the file before sharing it." });
        }).catch(showError);
      } }] });
  }
  function deleteRun(run) {
    S.runs = S.runs.filter(function (x) { return x.id !== run.id; });
    location.hash = "#/runs"; updateSide();
    UI.toast({ tone: "info", title: "Run removed", text: run.name });
  }
  function rerunDialog(run) {
    var sel = el("select", { "aria-label": "Policy for the new run" }, [el("option", { value: "", text: "None" }), el("option", { value: "sample", text: "Sample policy" })]);
    S.templates.forEach(function (t) { sel.appendChild(el("option", { value: "template:" + t.name, text: "Template: " + t.name })); });
    sel.appendChild(el("option", { value: "upload", text: "Upload a policy file..." }));
    sel.value = run.policy || "";
    var upload = el("input", { type: "file", accept: ".yaml,.yml", hidden: "" });
    sel.addEventListener("change", function () { upload.hidden = sel.value !== "upload"; });
    upload.hidden = sel.value !== "upload";
    UI.modal({ tone: "info", title: "Re-run with a policy",
      body: el("div", { class: "field" }, [el("p", { text: "Policy checks (SEC-002, SEC-004, EVL-001, EVL-002) report 'not evaluated' until a policy is supplied. The same trace is analyzed again as a new run." }),
        el("label", { text: "Policy" }), sel, upload]),
      actions: [{ label: "Cancel" }, { label: "Re-run", primary: true, onclick: function () {
        if (sel.value === "upload" && !upload.files[0]) { UI.toast({ tone: "warning", title: "Choose a policy file first" }); return false; }
        S.draft = { file: run.file, sampleFile: null, format: run.format, policy: sel.value, policyFile: upload.files[0] || null };
        runPipeline(S.draft, false);
      } }] });
  }

  // ------------------------------------------------------------------ page: formats
  function pageFormats(root) {
    root.appendChild(pageHead([{ label: "Library" }, { label: "Formats" }], "Supported trace formats",
      "Every adapter scores your file and the highest unique match wins. Ported adapters reuse AgentDebugX's detection rules and mappings (MIT). Their samples are synthetic, so check the adapter notes on your first real export."));
    var q = "", origin = "";
    var grid = el("div", { class: "adapter-grid" });
    var search = el("input", { type: "search", placeholder: "Search formats...", "aria-label": "Search formats", oninput: function (e) { q = e.target.value.toLowerCase(); paint(); } });
    var chips = el("div", { class: "chips" });
    [["", "All"], ["agentlens", "AgentLens native"], ["agentdebugx", "Ported from AgentDebugX"]].forEach(function (o) {
      chips.appendChild(el("button", { class: "chip", type: "button", "aria-pressed": String(o[0] === origin), text: o[1], onclick: function () {
        origin = o[0]; Array.prototype.forEach.call(chips.children, function (c, i) { c.setAttribute("aria-pressed", String([ "", "agentlens", "agentdebugx"][i] === origin)); }); paint();
      } }));
    });
    root.appendChild(el("div", { class: "filters" }, [search, chips]));
    root.appendChild(grid);
    function paint() {
      clear(grid);
      S.adapters.filter(function (a) {
        return (!origin || a.origin === origin) && (!q || (a.name + " " + a.title + " " + a.framework + " " + a.description).toLowerCase().indexOf(q) !== -1);
      }).forEach(function (a) {
        var sample = S.samples.filter(function (s) { return s.adapter === a.name; })[0];
        grid.appendChild(el("div", { class: "adapter-card" }, [
          el("div", { class: "meta" }, [el("h3", { text: a.title }), adapterBadge(a)]),
          el("div", { class: "meta" }, [el("code", { text: a.name }), el("span", { class: "tag", text: a.framework })]),
          el("p", { text: a.description }), el("p", { class: "note", text: "Mapping source: " + a.provenance }),
          sample ? el("div", null, [el("button", { class: "btn small", type: "button", text: "Analyze the sample", onclick: function () { trySample(sample.file); } })]) : null]));
      });
      if (!grid.firstChild) grid.appendChild(el("div", { class: "empty", text: "No formats match." }));
    }
    paint();
  }
  function trySample(file, policy) {
    fetchSample(file).then(function (f) {
      S.draft = { file: f, sampleFile: file, format: "", policy: policy != null ? policy : S.draft.policy, policyFile: null };
      runPipeline(S.draft, false);
    }).catch(showError);
  }

  // ------------------------------------------------------------------ page: rules
  function pageRules(root) {
    root.appendChild(pageHead([{ label: "Library" }, { label: "Rules" }], "Rule pack",
      "Rules configure reviewed detectors. Explain any code from the CLI with: agentlens explain <code>"));
    var body = el("tbody");
    S.rules.forEach(function (rule) {
      var detail = el("tr", { class: "detail" }, [el("td", { colspan: "6", text: rule.explanation })]);
      detail.hidden = true;
      var row = el("tr", { class: "clickable", tabindex: "0", "aria-expanded": "false" }, [
        el("td", null, [el("code", { text: rule.id })]), el("td", { text: rule.name }), el("td", { text: rule.category }),
        el("td", null, [el("span", { class: "tag k-" + rule.severity, text: rule.severity })]), el("td", { text: rule.requires_policy ? "yes" : "" }),
        el("td", { text: rule.description })]);
      function toggle() { detail.hidden = !detail.hidden; row.setAttribute("aria-expanded", String(!detail.hidden)); }
      row.addEventListener("click", toggle);
      row.addEventListener("keydown", function (e) { if (e.key === "Enter") toggle(); });
      body.appendChild(row); body.appendChild(detail);
    });
    root.appendChild(el("p", { class: "note", text: "Click a rule to read its plain-language explanation." }));
    root.appendChild(el("div", { class: "table-wrap" }, [el("table", null, [el("thead", null, [el("tr", null,
      ["Rule", "Name", "Category", "Default severity", "Needs policy", "What it checks"].map(function (h) { return el("th", { text: h }); }))]), body])]));
  }

  // ------------------------------------------------------------------ page: policies
  function pagePolicies(root) {
    root.appendChild(pageHead([{ label: "Library" }, { label: "Policies" }], "Tool policies",
      "A policy says which tools an agent may, must, or must never use. Without one, policy checks report 'not evaluated'."));
    var pick = el("div", { class: "list-pick" }), pane = el("div"), current = null;
    root.appendChild(el("div", { class: "split" }, [pick, pane]));
    function show(name) {
      current = name;
      Array.prototype.forEach.call(pick.children, function (b) { b.setAttribute("aria-pressed", String(b.getAttribute("data-name") === name)); });
      getJSON("/policy-templates/" + encodeURIComponent(name)).then(function (t) {
        clear(pane);
        pane.appendChild(el("div", { class: "step-card" }, [el("h2", { text: name }),
          el("pre", { text: t.yaml }),
          el("div", { class: "pipe-actions" }, [
            el("button", { class: "btn primary", type: "button", text: "Use in a new analysis", onclick: function () {
              S.draft.policy = "template:" + name; location.hash = "#/analyze"; UI.toast({ tone: "info", title: "Policy selected", text: name + " template" }); } }),
            el("button", { class: "btn", type: "button", text: "Download YAML", onclick: function () { download(name + ".yaml", t.yaml, "text/yaml"); } })])]));
        pane.appendChild(validateCard());
      }).catch(showError);
    }
    S.templates.forEach(function (t) {
      pick.appendChild(el("button", { type: "button", "data-name": t.name, "aria-pressed": "false", onclick: function () { show(t.name); } },
        [t.name, el("small", { text: t.description })]));
    });
    function validateCard() {
      var out = el("div"), input = el("input", { type: "file", accept: ".yaml,.yml", "aria-label": "Policy file to validate" });
      var useTrace = el("input", { type: "checkbox", id: "use-trace", disabled: S.draft.file ? null : "" });
      var card = el("div", { class: "step-card" }, [el("h2", { text: "Validate a policy file" }),
        el("p", { class: "note", text: "Checks structure (with line numbers) and warns about common mistakes." }), input,
        el("div", { class: "toolbar" }, [el("label", null, [useTrace, " Also check tool names against " + (S.draft.file ? S.draft.file.name : "the chosen trace (choose one in Analyze)")])]),
        el("button", { class: "btn", type: "button", text: "Validate", onclick: function () {
          if (!input.files[0]) { UI.toast({ tone: "warning", title: "Choose a policy file first" }); return; }
          var form = new FormData(); form.append("policy", input.files[0], input.files[0].name);
          if (useTrace.checked && S.draft.file) form.append("trace", S.draft.file, S.draft.file.name);
          post("/policy/validate", form).then(function (res) {
            clear(out);
            out.appendChild(el("div", { class: "callout k-pass" }, [el("span", { class: "tagpill", text: "VALID" }), el("div", { class: "co-body" }, [el("div", { class: "co-title", text: "Policy " + res.policy.policy_id + " is valid" })])]));
            res.warnings.forEach(function (w) { out.appendChild(el("div", { class: "callout k-medium" }, [el("span", { class: "tagpill", text: "WARNING" }), el("div", { class: "co-body" }, [el("div", { class: "co-text", text: w })])])); });
            if (!res.warnings.length) out.appendChild(el("p", { class: "note", text: "No common mistakes found." }));
          }).catch(function (err) { clear(out); showError(err); });
        } }), out]);
      return card;
    }
    if (S.templates.length) show(S.templates[0].name);
    void current;
  }

  // ------------------------------------------------------------------ boot
  function applyDeepLink() {
    var q = new URLSearchParams(window.location.search);
    if (q.get("sample")) {
      var file = q.get("sample");
      if (S.samples.some(function (s) { return s.file === file; })) {
        S.draft.format = q.get("format") || ""; S.draft.policy = q.get("policy") || "";
        trySample(file, S.draft.policy);
      }
    } else if (q.get("view")) location.hash = "#/" + q.get("view");
  }
  function init() {
    $("theme").addEventListener("click", function () {
      var root = document.documentElement;
      var dark = root.getAttribute("data-theme") ? root.getAttribute("data-theme") === "dark" : window.matchMedia("(prefers-color-scheme: dark)").matches;
      root.setAttribute("data-theme", dark ? "light" : "dark");
      try { localStorage.setItem("agentlens-theme", dark ? "light" : "dark"); } catch (e) { /* storage may be blocked */ }
    });
    try { var saved = localStorage.getItem("agentlens-theme"); if (saved) document.documentElement.setAttribute("data-theme", saved); } catch (e) { /* ignore */ }
    $("menu-btn").addEventListener("click", function () {
      var open = document.body.classList.toggle("nav-open"); $("menu-btn").setAttribute("aria-expanded", String(open));
    });
    document.addEventListener("click", function (e) {
      document.querySelectorAll("details.menu[open]").forEach(function (m) { if (!m.contains(e.target)) m.open = false; });
    });
    window.addEventListener("hashchange", routeChanged);

    Promise.all([getJSON("/health"), getJSON("/adapters"), getJSON("/samples"), getJSON("/rules"), getJSON("/policy-templates")])
      .then(function (r) {
        $("version").textContent = "AgentLens v" + r[0].version;
        S.adapters = r[1]; S.samples = r[2]; S.rules = r[3].rules; S.templates = r[4];
        S.rules.forEach(function (rule) { S.rulesMap[rule.id] = { name: rule.name, explanation: rule.explanation }; });
        $("formats-count").textContent = String(S.adapters.length); $("rules-count").textContent = String(S.rules.length);
        return fetchSample("sample-policy.yaml").then(function (f) { S.samplePolicy = f; });
      })
      .then(function () { routeChanged(); applyDeepLink(); })
      .catch(function (err) {
        showError(err);
        $("view").appendChild(el("div", { class: "empty-state" }, [el("h2", { text: "Cannot reach the AgentLens API" }),
          el("p", { text: "Start the server with `agentlens serve`, then reload this page." })]));
      });
  }
  init();
})();
