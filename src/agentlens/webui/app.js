/*
 * AgentLens web UI. A thin client: every action is one call to the HTTP API
 * (/api/v1/...), and the report is drawn by report-view.js. Nothing here
 * analyzes traces, so the UI can be replaced without touching the backend.
 */
(function () {
  "use strict";
  var View = window.AgentLensReportView;
  var el = View.el;
  var meta = document.querySelector('meta[name="agentlens-api"]');
  var API = ((meta && meta.content) || "").replace(/\/$/, "") + "/api/v1";
  var $ = function (id) { return document.getElementById(id); };
  var state = { file: null, policyFile: null, rules: {}, samples: [], adapters: [] };

  // ---------------------------------------------------------------- API helpers
  function apiError(body, status) {
    var e = new Error("API error " + status);
    e.detail = body && body.error ? body.error : { code: "HTTP " + status, title: "Request failed", what: String(status) };
    return e;
  }
  function getJSON(path) {
    return fetch(API + path).then(function (r) {
      return r.json().then(function (b) { if (!r.ok) throw apiError(b, r.status); return b; });
    });
  }
  function post(path, form, asText) {
    return fetch(API + path, { method: "POST", body: form }).then(function (r) {
      if (!r.ok) return r.json().then(function (b) { throw apiError(b, r.status); }, function () { throw apiError(null, r.status); });
      return asText ? r.text() : r.json();
    });
  }
  function traceForm() {
    var form = new FormData();
    form.append("file", state.file, state.file.name);
    var fmt = $("format-select").value;
    if (fmt) form.append("input_format", fmt);
    return form;
  }
  function analysisForm() {
    var form = traceForm();
    var choice = $("policy-select").value;
    if (choice === "upload" && state.policyFile) form.append("policy", state.policyFile, state.policyFile.name);
    else if (choice === "sample" && state.samplePolicy) form.append("policy", state.samplePolicy, "sample-policy.yaml");
    else if (choice && choice.indexOf("template:") === 0) form.append("policy_template", choice.slice(9));
    return form;
  }
  function download(name, content, type) {
    var url = URL.createObjectURL(new Blob([content], { type: type }));
    var a = el("a", { href: url, download: name });
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
  }
  function stem() { return state.file ? state.file.name.replace(/\.[^.]+$/, "") : "trace"; }

  // ---------------------------------------------------------------- UI state
  function setBusy(on) {
    $("busy").hidden = !on;
    $("analyze-btn").disabled = on || !state.file;
    $("detect-btn").disabled = on || !state.file;
  }
  function showError(err) {
    var d = err.detail || { code: "Error", title: "Something went wrong", what: String(err.message || err) };
    var host = $("error");
    while (host.firstChild) host.removeChild(host.firstChild);
    var dl = el("dl");
    [["What", d.what], ["Where", d.where], ["Why", d.why], ["Next", d.next]].forEach(function (p) {
      if (!p[1]) return;
      dl.appendChild(el("dt", { text: p[0] })); dl.appendChild(el("dd", { text: p[1] }));
    });
    host.appendChild(el("div", { class: "alert" }, [el("h3", { text: (d.code || "") + "  " + (d.title || "") }), dl]));
  }
  function clearResults() {
    ["error", "detection-card", "result-actions", "redaction", "report-root"].forEach(function (id) {
      var n = $(id); while (n.firstChild) n.removeChild(n.firstChild);
    });
  }
  function setFile(file) {
    state.file = file;
    $("file-name").textContent = file ? file.name + "  (" + Math.ceil(file.size / 1024) + " KB)" : "No file selected";
    clearResults();
    setBusy(false);
  }

  // ---------------------------------------------------------------- actions
  function showDetection(detection, extraNotes) {
    var host = $("detection-card");
    while (host.firstChild) host.removeChild(host.firstChild);
    var box = el("div");
    View.renderDetection(box, detection, "");
    host.appendChild(el("h2", { text: "Format detection" }));
    host.appendChild(box);
    if (extraNotes && extraNotes.length) {
      host.appendChild(el("div", { class: "panel" }, [el("h3", { text: "Adapter notes and trace-quality warnings" }),
        el("ul", { class: "notes" }, extraNotes.map(function (i) { return el("li", null, [el("code", { text: i.code }), "  " + i.message]); }))]));
    }
  }
  function detectOnly() {
    clearResults(); setBusy(true);
    post("/detect", traceForm()).then(function (res) {
      showDetection(res.detection, res.quality_issues);
      $("result-actions").appendChild(el("div", { class: "result-bar" }, [
        el("span", { class: "label", text: "Detected" }),
        el("span", { text: res.trace.event_count + " events, trace " + res.trace.trace_id + " (" + res.trace.framework + ")" })
      ]));
    }).catch(showError).then(function () { setBusy(false); });
  }
  function analyze() {
    clearResults(); setBusy(true);
    post("/analyze", analysisForm()).then(function (report) {
      showDetection(report.analysis.detection, []);
      renderActions();
      var root = $("report-root");
      root.appendChild(el("h2", { text: "Report" }));
      var view = el("div"); root.appendChild(view);
      View.render(view, { report: report, rules: state.rules });
    }).catch(showError).then(function () { setBusy(false); });
  }
  function renderActions() {
    function act(label, fn) { return el("button", { class: "btn", type: "button", text: label, onclick: fn }); }
    var bar = el("div", { class: "result-bar" }, [
      el("span", { class: "label", text: "Download" }),
      act("Report JSON", function () { fetchReport("json", stem() + ".report.json", "application/json"); }),
      act("Markdown", function () { fetchReport("md", stem() + ".md", "text/markdown"); }),
      act("HTML (offline)", function () { fetchReport("html", stem() + ".html", "text/html"); }),
      act("AgentLens generic JSON", convertTrace),
      el("span", { class: "label", text: "Sharing" }),
      act("Preview redactions", redactPreview),
      act("Sanitized copy", sanitizeTrace)
    ]);
    $("result-actions").appendChild(bar);
  }
  function fetchReport(fmt, name, type) {
    post("/analyze?format=" + fmt, analysisForm(), true).then(function (text) { download(name, text, type); }).catch(showError);
  }
  function convertTrace() {
    post("/convert", traceForm()).then(function (data) {
      download(stem() + ".agentlens.json", JSON.stringify(data, null, 2) + "\n", "application/json");
    }).catch(showError);
  }
  function redactPreview() {
    var form = new FormData(); form.append("file", state.file, state.file.name);
    post("/redact-preview", form).then(function (res) {
      var host = $("redaction"); while (host.firstChild) host.removeChild(host.firstChild);
      var body = el("tbody");
      res.hits.forEach(function (h) {
        body.appendChild(el("tr", null, [el("td", { text: h.kind }), el("td", null, [el("code", { text: h.location })]),
          el("td", { text: String(h.length) }), el("td", null, [el("code", { text: h.placeholder })])]));
      });
      host.appendChild(el("div", { class: "panel" }, [
        el("h3", { text: res.count ? res.count + " value(s) would be redacted (values are never shown)" : "Nothing matched the redaction patterns" }),
        res.count ? el("table", null, [el("thead", null, [el("tr", null, ["Kind", "Location", "Length", "Placeholder"].map(function (t) { return el("th", { text: t }); }))]), body]) : null,
        el("p", { class: "note", text: res.notice })
      ]));
    }).catch(showError);
  }
  function sanitizeTrace() {
    var form = new FormData(); form.append("file", state.file, state.file.name);
    post("/sanitize", form).then(function (res) {
      download(stem() + ".sanitized." + (res.kind === "jsonl" ? "jsonl" : "json"), res.content, "application/json");
    }).catch(showError);
  }

  // ---------------------------------------------------------------- views
  function showView(name) {
    ["analyze", "formats", "rules"].forEach(function (v) { $("view-" + v).hidden = v !== name; });
    document.querySelectorAll(".mainnav button").forEach(function (b) {
      if (b.getAttribute("data-view") === name) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current");
    });
  }
  function loadSample(file) {
    return fetch(API + "/samples/" + encodeURIComponent(file)).then(function (r) {
      if (!r.ok) return r.json().then(function (b) { throw apiError(b, r.status); });
      return r.blob();
    }).then(function (blob) { return new File([blob], file, { type: "application/json" }); });
  }
  function renderFormats() {
    var grid = $("adapter-grid");
    state.adapters.forEach(function (a) {
      var sample = state.samples.filter(function (s) { return s.adapter === a.name; })[0];
      grid.appendChild(el("div", { class: "adapter-card" }, [
        el("div", { class: "meta" }, [el("h3", { class: "grow", text: a.title }),
          el("span", { class: "badge " + (a.origin === "agentdebugx" ? "ported" : "native"),
            text: a.origin === "agentdebugx" ? "ported from AgentDebugX" : "AgentLens native" })]),
        el("div", { class: "meta" }, [el("code", { text: a.name }), el("span", { class: "tag", text: a.framework })]),
        el("p", { text: a.description }),
        el("p", { class: "note", text: "Mapping source: " + a.provenance }),
        sample ? el("div", null, [el("button", { class: "btn", type: "button", text: "Try the sample", onclick: function () {
          showView("analyze"); $("sample-select").value = sample.file; pickSample(sample.file, true);
        } })]) : null
      ]));
    });
  }
  function pickSample(file, run) {
    if (!file) return;
    loadSample(file).then(function (f) { setFile(f); if (run) analyze(); }).catch(showError);
  }

  // ---------------------------------------------------------------- wiring
  function init() {
    var dz = $("dropzone");
    $("file-input").addEventListener("change", function (e) { if (e.target.files[0]) { $("sample-select").value = ""; setFile(e.target.files[0]); } });
    ["dragenter", "dragover"].forEach(function (t) { dz.addEventListener(t, function (e) { e.preventDefault(); dz.classList.add("over"); }); });
    ["dragleave", "drop"].forEach(function (t) { dz.addEventListener(t, function () { dz.classList.remove("over"); }); });
    dz.addEventListener("drop", function (e) {
      e.preventDefault();
      if (e.dataTransfer.files[0]) { $("sample-select").value = ""; setFile(e.dataTransfer.files[0]); }
    });
    $("sample-select").addEventListener("change", function (e) { pickSample(e.target.value, false); });
    $("policy-select").addEventListener("change", function (e) {
      if (e.target.value === "upload") $("policy-input").click();
      $("policy-name").textContent = e.target.value === "upload" && state.policyFile ? state.policyFile.name : "";
    });
    $("policy-input").addEventListener("change", function (e) {
      state.policyFile = e.target.files[0] || null;
      $("policy-name").textContent = state.policyFile ? state.policyFile.name : "No policy file chosen";
    });
    $("analyze-btn").addEventListener("click", analyze);
    $("detect-btn").addEventListener("click", detectOnly);
    document.querySelectorAll(".mainnav button").forEach(function (b) {
      b.addEventListener("click", function () { showView(b.getAttribute("data-view")); });
    });
    var root = document.documentElement;
    try { var saved = localStorage.getItem("agentlens-theme"); if (saved) root.setAttribute("data-theme", saved); } catch (e) { /* blocked */ }
    $("theme").addEventListener("click", function () {
      var dark = root.getAttribute("data-theme") ? root.getAttribute("data-theme") === "dark" : window.matchMedia("(prefers-color-scheme: dark)").matches;
      root.setAttribute("data-theme", dark ? "light" : "dark");
      try { localStorage.setItem("agentlens-theme", dark ? "light" : "dark"); } catch (e) { /* ignore */ }
    });

    Promise.all([getJSON("/health"), getJSON("/adapters"), getJSON("/samples"), getJSON("/rules"), getJSON("/policy-templates")])
      .then(function (r) {
        $("version").textContent = "v" + r[0].version + " | " + r[0].adapters + " formats";
        state.adapters = r[1]; state.samples = r[2];
        r[1].forEach(function (a) { $("format-select").appendChild(el("option", { value: a.name, text: a.title + " (" + a.name + ")" })); });
        r[2].forEach(function (s) { $("sample-select").appendChild(el("option", { value: s.file, text: s.title })); });
        r[3].rules.forEach(function (rule) {
          state.rules[rule.id] = { name: rule.name, explanation: rule.explanation };
          $("rules-body").appendChild(el("tr", null, [el("td", null, [el("code", { text: rule.id })]), el("td", { text: rule.name }),
            el("td", { text: rule.category }), el("td", { text: rule.severity }), el("td", { text: rule.requires_policy ? "yes" : "" }),
            el("td", { text: rule.description })]));
        });
        $("rules-pack").textContent = "Rule pack " + r[3].pack + ". Explain any code from the CLI with: agentlens explain <code>";
        var uploadOpt = $("policy-select").querySelector('option[value="upload"]');
        r[4].forEach(function (t) {
          $("policy-select").insertBefore(el("option", { value: "template:" + t.name, text: "Template: " + t.name }), uploadOpt);
        });
        renderFormats();
        return loadSample("sample-policy.yaml").then(function (f) { state.samplePolicy = f; });
      })
      .then(applyDeepLink)
      .catch(showError);
  }
  // Deep links: ?view=formats, or ?sample=<file>&policy=sample|template:<name>&format=<adapter>
  function applyDeepLink() {
    var q = new URLSearchParams(window.location.search);
    if (q.get("view")) showView(q.get("view"));
    if (q.get("format")) $("format-select").value = q.get("format");
    if (q.get("policy")) $("policy-select").value = q.get("policy");
    var file = q.get("sample");
    if (file && state.samples.some(function (s) { return s.file === file; })) {
      $("sample-select").value = file;
      pickSample(file, true);
    }
  }
  init();
})();
