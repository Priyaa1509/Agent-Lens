/*
 * AgentLens report view: renders a report into any container element.
 *
 * Used in two places:
 *  - the single-file HTML report (inlined by agentlens/reporting/html.py), and
 *  - the web UI (loaded as a normal script by webui/index.html).
 *
 * Security: every piece of trace-derived text is inserted with textContent,
 * never as HTML. Styles are set through the CSSOM (style.setProperty), so the
 * view also works under a strict Content-Security-Policy with no inline styles.
 *
 * API: window.AgentLensReportView.render(rootElement, {report, rules})
 */
(function () {
  "use strict";
  var SEVS = ["critical", "high", "medium", "low", "info"];
  var TYPE_COLORS = {
    model_call: "var(--t-model)", tool_call: "var(--t-tool)", tool_result: "var(--t-result)",
    retrieval: "var(--t-retrieval)", error: "var(--t-error)", final: "var(--t-final)"
  };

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
  function clear(node) { while (node.firstChild) node.removeChild(node.firstChild); }
  function sevVar(s) { return "var(--sev-" + s + ")"; }
  function typeVar(t) { return TYPE_COLORS[t] || "var(--t-other)"; }
  function sect(title, content) { return el("div", { class: "sect" }, [el("h4", { text: title }), content]); }
  function list(items) { return el("ul", null, items.map(function (t) { return el("li", { text: t }); })); }

  function render(root, data) {
    var R = data.report, RULES = data.rules || {};
    var findingById = {};
    R.findings.forEach(function (f) { findingById[f.finding_id] = f; });
    var state = { sev: {}, search: "", category: "", status: "", tSearch: "", tType: "", tFlagged: false };
    var rs = R.run_summary;
    var refs = {};
    clear(root);

    function worstSev(ids) {
      var best = null;
      ids.forEach(function (id) {
        var f = findingById[id];
        if (f && (best === null || SEVS.indexOf(f.severity) < SEVS.indexOf(best))) best = f.severity;
      });
      return best;
    }

    // ---------- glance ----------
    var chips = el("div", { class: "chips", role: "group", "aria-label": "Filter findings by severity" });
    var adapter = R.analysis.detection ? R.analysis.detection.adapter : null;
    var glance = el("section", { class: "glance" }, [
      el("h1", { text: R.trace.trace_id }),
      el("p", { class: "result", text: R.at_a_glance.result }),
      el("div", { class: "glance-grid" }, [
        el("div", { class: "next" }, [el("div", { class: "label", text: "Next step" }), el("div", { text: R.at_a_glance.next_step })]),
        el("div", null, [
          el("div", { class: "label", text: "Run" }),
          el("div", { text: "Outcome: " + rs.outcome + "  |  Completeness: " + rs.completeness +
            "  |  Duration: " + (rs.duration_ms == null ? "not calculated" : Math.round(rs.duration_ms) + " ms") +
            "  |  Policy: " + (R.analysis.policy ? R.analysis.policy.policy_id : "none") }),
          el("div", { class: "label", text: "Read as" }),
          el("div", { text: adapter ? adapter.title + " (" + adapter.name + ")" : R.analysis.detected_format })
        ])
      ]),
      chips
    ]);
    root.appendChild(glance);

    SEVS.forEach(function (s) {
      var n = R.at_a_glance.severity_counts[s] || 0;
      var chip = el("button", { class: "chip", type: "button", "aria-pressed": "false", title: "Show only " + s + " findings" },
        [el("span", { class: "dot", vars: { background: sevVar(s) } }), el("span", { class: "n", text: String(n) }), s]);
      if (!n) { chip.disabled = true; chip.style.opacity = ".5"; }
      chip.addEventListener("click", function () {
        state.sev[s] = !state.sev[s];
        chip.setAttribute("aria-pressed", String(!!state.sev[s]));
        selectTab("findings"); renderFindings();
      });
      chips.appendChild(chip);
    });

    // ---------- tabs ----------
    var TABS = [["findings", "Findings"], ["timeline", "Timeline"], ["checks", "Checks"],
      ["quality", "Trace quality"], ["detection", "Format detection"], ["about", "Limitations & details"]];
    var nav = el("nav", { class: "tabs", role: "tablist", "aria-label": "Report sections" });
    var panels = {}, tabButtons = {}, counts = {};
    TABS.forEach(function (t) {
      counts[t[0]] = el("span", { class: "count" });
      tabButtons[t[0]] = el("button", { role: "tab", type: "button", "aria-selected": "false",
        onclick: function () { selectTab(t[0]); } }, [t[1], counts[t[0]]]);
      nav.appendChild(tabButtons[t[0]]);
      panels[t[0]] = el("section", { role: "tabpanel", "aria-label": t[1] });
      panels[t[0]].hidden = true;
    });
    root.appendChild(nav);
    TABS.forEach(function (t) { root.appendChild(panels[t[0]]); });
    function selectTab(name) {
      TABS.forEach(function (t) {
        tabButtons[t[0]].setAttribute("aria-selected", String(t[0] === name));
        panels[t[0]].hidden = t[0] !== name;
      });
    }

    function jumpToEvent(id) {
      state.tSearch = ""; state.tType = ""; state.tFlagged = false;
      refs.tSearch.value = ""; refs.tType.value = ""; refs.tFlagged.checked = false;
      renderTimeline(); selectTab("timeline");
      var row = refs.rows[id];
      if (!row) return;
      Object.keys(refs.rows).forEach(function (k) { refs.rows[k].classList.remove("hl"); });
      row.classList.add("hl"); row.open = true;
      row.scrollIntoView({ block: "center", behavior: "smooth" });
    }
    function jumpToFinding(fid) {
      state.sev = {}; state.category = ""; state.status = ""; state.search = fid;
      refs.fSearch.value = fid; refs.fCategory.value = ""; refs.fStatus.value = "";
      Array.prototype.forEach.call(chips.children, function (c) { c.setAttribute("aria-pressed", "false"); });
      selectTab("findings"); renderFindings(true);
    }
    function evLink(id, label) {
      return el("button", { class: "evlink", type: "button", text: label || id, title: "Show in timeline",
        onclick: function () { jumpToEvent(id); } });
    }
    function evidenceList(items) {
      return el("div", null, items.map(function (ref) {
        return el("div", { class: "ev" }, [evLink(ref.event_id), el("span", { class: "tag", text: ref.role }),
          ref.excerpt ? el("code", { class: "excerpt", text: ref.excerpt }) : null]);
      }));
    }

    // ---------- findings panel ----------
    refs.fSearch = el("input", { type: "search", placeholder: "Search findings, event IDs, tools...", "aria-label": "Search findings",
      oninput: function (e) { state.search = e.target.value; renderFindings(); } });
    refs.fCategory = el("select", { "aria-label": "Category", onchange: function (e) { state.category = e.target.value; renderFindings(); } },
      [el("option", { value: "", text: "All categories" }), el("option", { text: "security" }), el("option", { text: "reliability" }), el("option", { text: "evaluation" })]);
    refs.fStatus = el("select", { "aria-label": "Evidence status", onchange: function (e) { state.status = e.target.value; renderFindings(); } },
      [el("option", { value: "", text: "Any evidence status" }), el("option", { value: "observed", text: "observed" }),
        el("option", { value: "supported_hypothesis", text: "supported hypothesis" }), el("option", { value: "inconclusive", text: "inconclusive" })]);
    var expandBtn = el("button", { class: "btn", type: "button", text: "Expand all", onclick: function () {
      var cards = refs.findings.querySelectorAll("details.card");
      var open = Array.prototype.some.call(cards, function (c) { return !c.open; });
      Array.prototype.forEach.call(cards, function (c) { c.open = open; });
      expandBtn.textContent = open ? "Collapse all" : "Expand all";
    } });
    refs.findings = el("div");
    panels.findings.appendChild(el("div", { class: "toolbar" }, [refs.fSearch, refs.fCategory, refs.fStatus, expandBtn]));
    panels.findings.appendChild(refs.findings);
    var firstRender = true;

    function findingText(f) {
      return [f.finding_id, f.title, f.observation, f.interpretation, f.category, f.severity]
        .concat(f.evidence.map(function (e) { return e.event_id + " " + (e.excerpt || ""); })).join(" ").toLowerCase();
    }
    function renderFindings(openAll) {
      var host = refs.findings; clear(host);
      var anySev = SEVS.some(function (s) { return state.sev[s]; });
      var q = state.search.trim().toLowerCase();
      var shown = R.findings.filter(function (f) {
        return (!anySev || state.sev[f.severity]) && (!state.category || f.category === state.category) &&
          (!state.status || f.evidence_status === state.status) && (!q || findingText(f).indexOf(q) !== -1);
      });
      counts.findings.textContent = shown.length === R.findings.length ? String(R.findings.length) : shown.length + "/" + R.findings.length;
      if (!R.findings.length) { host.appendChild(el("div", { class: "empty", text: "No findings from the checks that ran. See Checks for anything that was not evaluated." })); return; }
      if (!shown.length) { host.appendChild(el("div", { class: "empty", text: "No findings match these filters." })); return; }
      shown.forEach(function (f) {
        var rule = RULES[f.rule_id] || {};
        var tags = [el("span", { class: "tag", text: f.category }), el("span", { class: "tag", text: f.evidence_status.replace("_", " ") })];
        if (f.action_status) tags.push(el("span", { class: "tag", text: "action: " + f.action_status }));
        var body = [
          sect("Observed (fact from the trace)", el("p", { text: f.observation })),
          sect("Interpretation (hypothesis)", el("p", { class: "hyp", text: f.interpretation })),
          sect("Evidence", f.evidence.length ? evidenceList(f.evidence) : el("p", { text: "Evidence unavailable: " + (f.evidence_unavailable_reason || "not stated") }))
        ];
        if (f.counter_evidence.length) body.push(sect("Counter-evidence", evidenceList(f.counter_evidence)));
        body.push(sect("Confidence", el("p", { text: f.confidence.label + ": " + f.confidence.basis })));
        if (f.limitations.length) body.push(sect("Limitations", list(f.limitations)));
        if (f.recommendations.length) body.push(sect("Recommended next steps", list(f.recommendations)));
        if (rule.explanation) body.push(sect("About this rule", el("p", { class: "explain", text: rule.explanation + "  (CLI: agentlens explain " + f.finding_id + ")" })));
        var card = el("details", { class: "card", vars: { "--sev": sevVar(f.severity) } }, [
          el("summary", null, [el("span", { class: "sev", text: f.severity }), el("span", { class: "fid", text: f.finding_id }),
            el("span", { class: "ttl", text: f.title })].concat(tags)),
          el("div", { class: "body" }, body)
        ]);
        if (openAll || shown.length === 1 || (firstRender && f === R.findings[0])) card.open = true;
        host.appendChild(card);
      });
    }

    // ---------- timeline panel ----------
    var strip = el("div", { class: "strip", "aria-label": "Event overview" });
    var legend = el("div", { class: "legend" });
    refs.tSearch = el("input", { type: "search", placeholder: "Search events (IDs, tools, text)...", "aria-label": "Search events",
      oninput: function (e) { state.tSearch = e.target.value; renderTimeline(); } });
    refs.tType = el("select", { "aria-label": "Event type", onchange: function (e) { state.tType = e.target.value; renderTimeline(); } },
      [el("option", { value: "", text: "All event types" })]);
    refs.tFlagged = el("input", { type: "checkbox", onchange: function (e) { state.tFlagged = e.target.checked; renderTimeline(); } });
    refs.timeline = el("div");
    panels.timeline.appendChild(strip);
    panels.timeline.appendChild(legend);
    panels.timeline.appendChild(el("div", { class: "toolbar" }, [refs.tSearch, refs.tType, el("label", null, [refs.tFlagged, " Only events with findings"])]));
    panels.timeline.appendChild(refs.timeline);
    Object.keys(rs.event_type_counts).forEach(function (t) {
      refs.tType.appendChild(el("option", { value: t, text: t + " (" + rs.event_type_counts[t] + ")" }));
      legend.appendChild(el("span", null, [el("span", { class: "dot", vars: { background: typeVar(t) } }), t]));
    });
    if (R.findings.length) legend.appendChild(el("span", { text: "underline = event cited by a finding" }));
    R.timeline.forEach(function (e) {
      var sev = worstSev(e.finding_ids);
      var vars = { "--tc": typeVar(e.event_type) };
      if (sev) vars["--sev"] = sevVar(sev);
      strip.appendChild(el("button", { type: "button", class: sev ? "flag" : "", vars: vars,
        title: "#" + e.position + " " + e.event_type + ": " + e.label + " (" + e.event_id + ")", "aria-label": "Event " + e.event_id,
        onclick: function () { jumpToEvent(e.event_id); } }));
    });
    if (!R.timeline.length) strip.hidden = true;

    function eventText(e) {
      return [e.event_id, e.event_type, e.label, e.actor, e.status, e.input_excerpt, e.output_excerpt, e.arguments_excerpt]
        .concat(e.finding_ids).join(" ").toLowerCase();
    }
    function renderTimeline() {
      var host = refs.timeline; clear(host); refs.rows = {};
      var q = state.tSearch.trim().toLowerCase();
      var shown = R.timeline.filter(function (e) {
        return (!state.tType || e.event_type === state.tType) && (!state.tFlagged || e.finding_ids.length) && (!q || eventText(e).indexOf(q) !== -1);
      });
      counts.timeline.textContent = String(R.timeline.length);
      if (!shown.length) { host.appendChild(el("div", { class: "empty", text: R.timeline.length ? "No events match these filters." : "The trace has no events." })); return; }
      shown.forEach(function (e) {
        var badges = e.finding_ids.map(function (fid) {
          var f = findingById[fid];
          return el("button", { class: "fbadge", type: "button", text: fid, title: f ? f.title : fid,
            vars: { "--sev": sevVar(f ? f.severity : "info") },
            onclick: function (ev) { ev.preventDefault(); jumpToFinding(fid); } });
        });
        var right = [e.status ? el("span", { class: "st " + e.status, text: e.status }) : null].concat(badges);
        var kv = el("div", { class: "kv" });
        [["event_id", e.event_id], ["timestamp", e.timestamp], ["actor", e.actor], ["parent", e.parent_event_id],
          ["duration_ms", e.duration_ms == null ? null : String(e.duration_ms)]].forEach(function (p) {
          if (p[1] == null) return;
          kv.appendChild(el("span", { text: p[0] })); kv.appendChild(el("b", { text: p[1] }));
        });
        var details = [kv];
        if (e.arguments_excerpt != null) details.push(sect("Tool arguments", el("pre", { text: e.arguments_excerpt })));
        if (e.input_excerpt != null) details.push(sect("Input", el("pre", { text: e.input_excerpt })));
        if (e.output_excerpt != null) details.push(sect("Output", el("pre", { text: e.output_excerpt })));
        if (e.parent_event_id) details.push(el("div", null, [evLink(e.parent_event_id, "Go to parent " + e.parent_event_id)]));
        var row = el("details", { class: "ev-row" }, [
          el("summary", null, [
            el("span", { class: "pos", text: String(e.position) }),
            el("span", { class: "etype" }, [el("span", { class: "dot", vars: { background: typeVar(e.event_type) } }), e.event_type]),
            el("span", { class: "lbl" }, [e.label, el("small", { text: e.event_id })]),
            el("span", { class: "right" }, right)
          ]),
          el("div", { class: "details" }, details)
        ]);
        refs.rows[e.event_id] = row;
        host.appendChild(row);
      });
    }

    // ---------- checks panel ----------
    var tbody = el("tbody");
    panels.checks.appendChild(el("p", { class: "note", text: "Every rule reports a status. 'Not evaluated' means the inputs it needs (for example a policy) were not supplied. It never counts as a pass." }));
    panels.checks.appendChild(el("table", null, [el("thead", null, [el("tr", null, ["Check", "Name", "Status", "Reason"].map(function (h) { return el("th", { text: h }); }))]), tbody]));
    R.checks.forEach(function (c) {
      var ids = c.finding_ids.map(function (fid) { return el("button", { class: "evlink", type: "button", text: fid, onclick: function () { jumpToFinding(fid); } }); });
      tbody.appendChild(el("tr", null, [el("td", null, [el("code", { text: c.check_id })]), el("td", { text: c.name }),
        el("td", null, [el("span", { class: "pill " + c.status, text: c.status.replace("_", " ") })]),
        el("td", null, [c.reason].concat(ids.length ? [el("div", null, ids)] : []))]));
    });
    counts.checks.textContent = String(R.checks.length);

    // ---------- quality panel ----------
    var issues = R.trace_quality.issues;
    counts.quality.textContent = String(issues.length);
    panels.quality.appendChild(el("p", { class: "note", text: "These describe the input file itself, not the agent's behavior. AL-W021 notes come from the format adapter." }));
    if (!issues.length) panels.quality.appendChild(el("div", { class: "empty", text: "No trace-quality issues detected." }));
    issues.forEach(function (i) {
      var links = i.event_ids.slice(0, 30).map(function (id) { return evLink(id); });
      if (i.event_ids.length > 30) links.push(el("span", { class: "note", text: " +" + (i.event_ids.length - 30) + " more" }));
      panels.quality.appendChild(el("div", { class: "panel" }, [
        el("h3", null, [el("code", { text: i.code }), "  " + i.message]),
        i.field ? el("div", { class: "note", text: "Field: " + i.field }) : null,
        links.length ? el("div", { class: "ev" }, links) : null
      ]));
    });

    // ---------- detection panel ----------
    renderDetection(panels.detection, R.analysis.detection, R.analysis.detected_format);
    counts.detection.textContent = R.analysis.detection ? String(R.analysis.detection.candidates.filter(function (c) { return c.matched; }).length) : "";

    // ---------- about panel ----------
    var v = R.versions;
    panels.about.appendChild(el("div", { class: "panel" }, [el("h3", { text: "Limitations of this analysis" }), list(R.limitations)]));
    panels.about.appendChild(el("div", { class: "panel" }, [el("h3", { text: "Run summary" }), list([
      "Outcome: " + rs.outcome + " (" + rs.outcome_basis + ")",
      "Completeness: " + rs.completeness + " (" + rs.completeness_basis + ")",
      "Duration: " + (rs.duration_ms == null ? "not calculated" : Math.round(rs.duration_ms) + " ms") + " (" + rs.duration_basis + ")",
      "Ordering: " + rs.ordering_basis,
      "Model-assisted analysis: " + R.analysis.model_assisted
    ])]));
    panels.about.appendChild(el("div", { class: "panel" }, [el("h3", { text: "Reproducibility" }), list([
      "AgentLens " + R.tool.version,
      "Trace schema " + v.trace_schema + ", report schema " + v.report_schema + ", policy format " + v.policy_format,
      "Rule pack " + v.rule_pack,
      "Detected input format: " + R.analysis.detected_format,
      "Policy: " + (R.analysis.policy ? R.analysis.policy.policy_id + " (" + R.analysis.policy.file_name + ")" : "none supplied")
    ])]));

    renderFindings(); firstRender = false; renderTimeline();
    selectTab("findings");
  }

  function renderDetection(host, det, fallbackName) {
    clear(host);
    if (!det) { host.appendChild(el("div", { class: "empty", text: "Read as " + fallbackName + " (no detection details recorded)." })); return; }
    var a = det.adapter;
    host.appendChild(el("div", { class: "panel" }, [
      el("div", { class: "det-head" }, [
        el("span", { class: "ttl", text: a.title }),
        el("code", { text: a.name }),
        el("span", { class: "badge " + (a.origin === "agentdebugx" ? "ported" : "native"),
          text: a.origin === "agentdebugx" ? "ported from AgentDebugX" : "AgentLens native" }),
        el("span", { class: "badge", text: det.forced ? "chosen by you" : "auto-detected" })
      ]),
      el("p", { text: a.description }),
      el("p", { class: "note", text: "Framework: " + a.framework + "  |  Mapping source: " + a.provenance })
    ]));
    function table(rows) {
      var tbody = el("tbody");
      rows.forEach(function (c) {
        var bar = el("span", { class: "scorebar" }, [el("span")]);
        bar.firstChild.style.width = Math.max(0, Math.min(100, c.score)) + "%";
        tbody.appendChild(el("tr", { class: c.adapter === a.name ? "chosen" : (c.matched ? "" : "nomatch") }, [
          el("td", null, [el("code", { text: c.adapter })]), el("td", { text: c.title }),
          el("td", null, [bar, " " + c.score]), el("td", { text: c.reason })
        ]));
      });
      return el("table", null, [el("thead", null, [el("tr", null, ["Format", "Name", "Score", "Why"].map(function (h) { return el("th", { text: h }); }))]), tbody]);
    }
    var matched = det.candidates.filter(function (c) { return c.matched; });
    var rest = det.candidates.filter(function (c) { return !c.matched; });
    host.appendChild(el("p", { class: "note", text: "Every adapter scored the file; the highest unique score wins. A tie is never guessed. " +
      matched.length + " of " + det.candidates.length + " formats matched." }));
    host.appendChild(table(matched));
    if (rest.length) {
      host.appendChild(el("details", { class: "more" }, [
        el("summary", { text: "Show the " + rest.length + " formats that did not match, and why" }), table(rest)]));
    }
  }

  window.AgentLensReportView = { render: render, renderDetection: renderDetection, el: el };
})();
