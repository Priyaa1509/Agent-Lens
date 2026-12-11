/*
 * AgentLens report view: renders a report into any container element.
 *
 * Used by the web app (webui/app.js) and inlined into the offline HTML report.
 * Tabs: Overview (stats, attention list, charts), Findings, Timeline, Checks,
 * Trace quality, Format detection, Details.
 *
 * API: AgentLensReportView.render(root, {report, rules}, opts)
 *   opts.pipeline   [{label, detail, ms}]  shown on the Details tab
 *   opts.actions    {addPolicy: fn}         optional host callbacks
 * Returns {select(tab)}.
 *
 * Security: trace-derived text is inserted with textContent only; styles use
 * classes or the CSSOM, so a strict Content-Security-Policy works.
 */
(function () {
  "use strict";
  var D = window.AgentLensDom, C = window.AgentLensCharts;
  var el = D.el, clear = D.clear;
  var SEVS = ["critical", "high", "medium", "low", "info"];
  var CHECK_LABELS = { pass: "Pass", warning: "Warning", fail: "Fail", not_evaluated: "Not evaluated" };
  var TAB_DEFS = [["overview", "Overview"], ["findings", "Findings"], ["timeline", "Timeline"], ["checks", "Checks"],
    ["quality", "Trace quality"], ["detection", "Format detection"], ["about", "Details"]];

  function sect(title, content) { return el("div", { class: "sect" }, [el("h4", { text: title }), content]); }
  function list(items) { return el("ul", null, items.map(function (t) { return el("li", { text: t }); })); }
  function fmtMs(ms) {
    if (ms == null) return "n/a";
    if (ms >= 60000) return (ms / 60000).toFixed(1) + " min";
    if (ms >= 1000) return (ms / 1000).toFixed(1) + " s";
    return Math.round(ms) + " ms";
  }
  function plural(n, word) { return n + " " + word + (n === 1 ? "" : "s"); }

  function render(root, data, opts) {
    opts = opts || {};
    var R = data.report, RULES = data.rules || {};
    var actions = opts.actions || {};
    var rs = R.run_summary;
    var findingById = {};
    R.findings.forEach(function (f) { findingById[f.finding_id] = f; });
    var state = { sev: {}, search: "", category: "", status: "", tSearch: "", tType: "", tFlagged: false };
    var refs = { rows: {} };
    var panels = {}, tabButtons = {}, counts = {};
    clear(root);

    // ------------------------------------------------------------ tabs
    var nav = el("nav", { class: "tabs", role: "tablist", "aria-label": "Report sections" });
    TAB_DEFS.forEach(function (t) {
      counts[t[0]] = el("span", { class: "count" });
      tabButtons[t[0]] = el("button", { role: "tab", type: "button", "aria-selected": "false", onclick: function () { select(t[0]); } },
        [t[1], counts[t[0]]]);
      nav.appendChild(tabButtons[t[0]]);
      panels[t[0]] = el("section", { role: "tabpanel", "aria-label": t[1], class: "tabpanel" });
      panels[t[0]].hidden = true;
    });
    root.appendChild(nav);
    TAB_DEFS.forEach(function (t) { root.appendChild(panels[t[0]]); });
    function select(name) {
      TAB_DEFS.forEach(function (t) {
        tabButtons[t[0]].setAttribute("aria-selected", String(t[0] === name));
        panels[t[0]].hidden = t[0] !== name;
      });
    }

    // ------------------------------------------------------------ navigation helpers
    function openFindings(filter) {
      filter = filter || {};
      state.sev = {}; if (filter.sev) state.sev[filter.sev] = true;
      state.category = filter.category || ""; state.status = ""; state.search = filter.search || "";
      refs.fSearch.value = state.search; refs.fCategory.value = state.category; refs.fStatus.value = "";
      renderChips(); renderFindings(!!filter.search); select("findings");
    }
    function openTimeline(filter) {
      filter = filter || {};
      state.tSearch = ""; state.tType = filter.type || ""; state.tFlagged = !!filter.flagged;
      refs.tSearch.value = ""; refs.tType.value = state.tType; refs.tFlagged.checked = state.tFlagged;
      renderTimeline(); select("timeline");
    }
    function jumpToEvent(id) {
      openTimeline({});
      var row = refs.rows[id];
      if (!row) return;
      Object.keys(refs.rows).forEach(function (k) { refs.rows[k].classList.remove("hl"); });
      row.classList.add("hl"); row.open = true;
      row.scrollIntoView({ block: "center", behavior: "smooth" });
    }
    function evLink(id, label) {
      return el("button", { class: "evlink", type: "button", text: label || id, title: "Show in timeline", onclick: function () { jumpToEvent(id); } });
    }
    function evidenceList(items) {
      return el("div", null, items.map(function (ref) {
        return el("div", { class: "ev" }, [evLink(ref.event_id), el("span", { class: "tag", text: ref.role }),
          ref.excerpt ? el("code", { class: "excerpt", text: ref.excerpt }) : null]);
      }));
    }
    function worstSev(ids) {
      var best = null;
      ids.forEach(function (id) {
        var f = findingById[id];
        if (f && (best === null || SEVS.indexOf(f.severity) < SEVS.indexOf(best))) best = f.severity;
      });
      return best;
    }

    // ------------------------------------------------------------ OVERVIEW
    (function buildOverview() {
      var host = panels.overview;
      var sevCounts = R.at_a_glance.severity_counts;
      var worst = SEVS.filter(function (s) { return sevCounts[s] > 0; })[0] || null;
      var checkCounts = { pass: 0, warning: 0, fail: 0, not_evaluated: 0 };
      R.checks.forEach(function (c) { checkCounts[c.status] += 1; });
      var det = R.analysis.detection;
      var chosen = det ? det.candidates.filter(function (c) { return c.adapter === det.adapter.name; })[0] : null;
      var categories = {};
      R.findings.forEach(function (f) { categories[f.category] = (categories[f.category] || 0) + 1; });

      function stat(label, value, sub, cls, onclick) {
        var card = el(onclick ? "button" : "div", { class: "stat " + (cls || ""), type: onclick ? "button" : null }, [
          el("span", { class: "stat-label", text: label }),
          el("span", { class: "stat-value" + (String(value).length > 12 ? " long" : ""), text: String(value) }),
          el("span", { class: "stat-sub", text: sub || "" })]);
        if (onclick) card.addEventListener("click", onclick);
        return card;
      }
      host.appendChild(el("div", { class: "stat-row" }, [
        stat("Findings", R.findings.length, worst ? "highest: " + worst : "none from the checks that ran", worst ? "k-" + worst : "k-pass",
          function () { openFindings({}); }),
        stat("Outcome", rs.outcome, "completeness: " + rs.completeness, rs.outcome === "failure" ? "k-high" : (rs.outcome === "success" ? "k-pass" : "k-na")),
        stat("Events", R.trace.event_count, plural(Object.keys(rs.event_type_counts).length, "event type"), "k-neutral",
          function () { openTimeline({}); }),
        stat("Duration", fmtMs(rs.duration_ms), rs.duration_ms == null ? "no timing data" : "wall clock", "k-neutral"),
        stat("Checks", checkCounts.pass + "/" + R.checks.length, plural(checkCounts.fail + checkCounts.warning, "check") + " flagged, " +
          checkCounts.not_evaluated + " not evaluated", checkCounts.fail ? "k-medium" : "k-pass", function () { select("checks"); }),
        stat("Read as", det ? det.adapter.title : R.analysis.detected_format, chosen ? "match score " + chosen.score : "", "k-neutral",
          function () { select("detection"); })
      ]));

      // attention list
      var items = [];
      R.findings.filter(function (f) { return f.severity === "critical" || f.severity === "high"; }).forEach(function (f) {
        items.push({ tone: f.severity, tag: f.severity.toUpperCase(), title: f.finding_id + "  " + f.title, text: f.observation,
          label: "Open finding", go: function () { openFindings({ search: f.finding_id }); } });
      });
      var mediums = R.findings.filter(function (f) { return f.severity === "medium"; });
      if (mediums.length) {
        items.push({ tone: "medium", tag: "MEDIUM", title: plural(mediums.length, "medium finding"),
          text: mediums.slice(0, 3).map(function (f) { return f.finding_id + " " + f.title; }).join("; ") + (mediums.length > 3 ? "; ..." : ""),
          label: "Review", go: function () { openFindings({ sev: "medium" }); } });
      }
      var skipped = R.checks.filter(function (c) { return c.status === "not_evaluated" && /No policy supplied/.test(c.reason); });
      if (skipped.length) {
        items.push({ tone: "info", tag: "ACTION", title: plural(skipped.length, "policy check") + " not evaluated",
          text: skipped.map(function (c) { return c.check_id; }).join(", ") + " need a tool policy. Without one they report 'not evaluated', never 'pass'.",
          label: actions.addPolicy ? "Add a policy" : null, go: actions.addPolicy ||
            null, hint: actions.addPolicy ? null : "Run: agentlens init --template minimal" });
      }
      if (R.trace_quality.issues.length) {
        items.push({ tone: "low", tag: "NOTE", title: plural(R.trace_quality.issues.length, "trace-quality note"),
          text: R.trace_quality.issues.slice(0, 3).map(function (i) { return i.code; }).join(", ") + " describe how the file was read.",
          label: "See notes", go: function () { select("quality"); } });
      }
      if (rs.completeness !== "complete") {
        items.push({ tone: "low", tag: "NOTE", title: "Trace completeness: " + rs.completeness, text: rs.completeness_basis,
          label: null, go: null });
      }
      var attention = el("div", { class: "card2 span2" }, [el("h3", { text: "Needs attention" })]);
      attention.appendChild(el("div", { class: "callout k-info" }, [el("span", { class: "tagpill", text: "NEXT STEP" }),
        el("div", { class: "co-body" }, [el("div", { class: "co-text", text: R.at_a_glance.next_step })])]));
      if (!items.length) {
        attention.appendChild(el("div", { class: "callout k-pass" }, [el("span", { class: "tagpill", text: "OK" }),
          el("div", { class: "co-body" }, [el("div", { class: "co-title", text: "Nothing needs attention" }),
            el("div", { class: "co-text", text: "No high-severity findings and no gaps in the checks that ran." })])]));
      }
      items.forEach(function (it) {
        var body = el("div", { class: "co-body" }, [el("div", { class: "co-title", text: it.title }), el("div", { class: "co-text", text: it.text })]);
        if (it.hint) body.appendChild(el("div", { class: "co-text", text: it.hint }));
        var node = el("div", { class: "callout k-" + it.tone }, [el("span", { class: "tagpill", text: it.tag }), body]);
        if (it.go && it.label) node.appendChild(el("button", { class: "btn small", type: "button", text: it.label, onclick: it.go }));
        attention.appendChild(node);
      });

      // severity donut
      var sevCard = el("div", { class: "card2" }, [el("h3", { text: "Findings by severity" })]);
      C.donut(sevCard, SEVS.map(function (s) {
        return { label: s, value: sevCounts[s] || 0, cls: "k-" + s, onclick: sevCounts[s] ? function () { openFindings({ sev: s }); } : null };
      }), { label: "Findings by severity", centerLabel: "findings" });
      if (R.findings.length) {
        var byRule = {};
        R.findings.forEach(function (f) { byRule[f.rule_id] = (byRule[f.rule_id] || 0) + 1; });
        sevCard.appendChild(el("h3", { class: "subhead", text: "Findings by rule" }));
        C.hbars(sevCard, Object.keys(byRule).sort(function (a, b) { return byRule[b] - byRule[a]; }).map(function (id) {
          return { label: id + " " + ((RULES[id] || {}).name || ""), value: byRule[id], cls: "k-neutral",
            onclick: function () { openFindings({ search: id }); } };
        }));
      }

      // checks
      var checkCard = el("div", { class: "card2" }, [el("h3", { text: "Check results" })]);
      C.stacked(checkCard, ["pass", "warning", "fail", "not_evaluated"].map(function (k) {
        return { label: CHECK_LABELS[k], value: checkCounts[k], cls: "k-" + k, onclick: checkCounts[k] ? function () { select("checks"); } : null };
      }), { label: "Check results" });
      checkCard.appendChild(el("p", { class: "note", text: "'Not evaluated' means a required input (such as a policy) was missing. It is never counted as a pass." }));

      // categories
      var catCard = el("div", { class: "card2" }, [el("h3", { text: "Findings by category" })]);
      if (R.findings.length) {
        C.hbars(catCard, Object.keys(categories).sort().map(function (c) {
          return { label: c, value: categories[c], cls: "k-neutral", onclick: function () { openFindings({ category: c }); } };
        }));
      } else catCard.appendChild(el("p", { class: "note", text: "No findings." }));

      // event types
      var typeCard = el("div", { class: "card2" }, [el("h3", { text: "Event types" })]);
      var typeRows = Object.keys(rs.event_type_counts).sort(function (a, b) { return rs.event_type_counts[b] - rs.event_type_counts[a]; });
      if (typeRows.length) {
        C.hbars(typeCard, typeRows.map(function (t) {
          return { label: t, value: rs.event_type_counts[t], cls: "k-t-" + t, onclick: function () { openTimeline({ type: t }); } };
        }));
      } else typeCard.appendChild(el("p", { class: "note", text: "The trace has no events." }));

      // timeline strip
      var stripCard = el("div", { class: "card2 span3" }, [el("h3", { text: "Run at a glance" }),
        el("p", { class: "note", text: "One block per event, in order. A bar under a block means a finding cites it. Click a block to open it." })]);
      var strip = el("div", { class: "strip", role: "list", "aria-label": "Events in order" });
      R.timeline.forEach(function (e) {
        var sev = worstSev(e.finding_ids);
        var block = el("button", { type: "button", role: "listitem", class: "k-t-" + e.event_type + (sev ? " flag fl-" + sev : ""),
          "aria-label": "Event " + e.event_id + ", " + e.event_type, onclick: function () { jumpToEvent(e.event_id); } });
        C.attachTip(block, "#" + e.position + " " + e.event_type + ": " + e.label + " (" + e.event_id + ")" + (e.finding_ids.length ? "  findings: " + e.finding_ids.join(", ") : ""));
        strip.appendChild(block);
      });
      if (!R.timeline.length) strip.appendChild(el("span", { class: "note", text: "No events." }));
      stripCard.appendChild(strip);
      var legend = el("div", { class: "legend-row" });
      Object.keys(rs.event_type_counts).forEach(function (t) {
        legend.appendChild(el("span", { class: "lg-item k-t-" + t }, [el("span", { class: "swatch" }), el("span", { class: "lg-label", text: t })]));
      });
      stripCard.appendChild(legend);

      // detection summary
      var detCard = el("div", { class: "card2 span3" }, [el("h3", { text: "How this file was read" })]);
      if (det) {
        detCard.appendChild(el("p", null, [el("b", { text: det.adapter.title }), "  ",
          el("span", { class: "badge " + (det.adapter.origin === "agentdebugx" ? "ported" : "native"),
            text: det.adapter.origin === "agentdebugx" ? "ported from AgentDebugX" : "AgentLens native" }), " ",
          el("span", { class: "badge", text: det.forced ? "chosen by you" : "auto-detected" })]));
        var matched = det.candidates.filter(function (c) { return c.matched; });
        C.hbars(detCard, matched.map(function (c) {
          return { label: c.adapter, value: c.score, display: c.score, cls: c.adapter === det.adapter.name ? "k-pass" : "k-neutral" };
        }), { max: 100 });
        detCard.appendChild(el("button", { class: "btn small", type: "button", text: "Why this format?", onclick: function () { select("detection"); } }));
      } else detCard.appendChild(el("p", { class: "note", text: "Read as " + R.analysis.detected_format + "." }));

      host.appendChild(el("div", { class: "ov-grid" }, [attention, sevCard, checkCard, catCard, typeCard, stripCard, detCard]));
    })();

    // ------------------------------------------------------------ FINDINGS
    refs.chips = el("div", { class: "chips", role: "group", "aria-label": "Filter findings by severity" });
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
    panels.findings.appendChild(refs.chips);
    panels.findings.appendChild(el("div", { class: "toolbar" }, [refs.fSearch, refs.fCategory, refs.fStatus, expandBtn]));
    panels.findings.appendChild(refs.findings);

    function renderChips() {
      clear(refs.chips);
      SEVS.forEach(function (s) {
        var n = R.at_a_glance.severity_counts[s] || 0;
        var chip = el("button", { class: "chip k-" + s, type: "button", "aria-pressed": String(!!state.sev[s]), title: "Show only " + s + " findings" },
          [el("span", { class: "swatch" }), el("span", { class: "n", text: String(n) }), s]);
        if (!n) chip.disabled = true;
        chip.addEventListener("click", function () { state.sev[s] = !state.sev[s]; renderChips(); renderFindings(); });
        refs.chips.appendChild(chip);
      });
    }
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
      counts.findings.textContent = String(R.findings.length);
      if (!R.findings.length) { host.appendChild(el("div", { class: "empty", text: "No findings from the checks that ran. See Checks for anything that was not evaluated." })); return; }
      if (!shown.length) { host.appendChild(el("div", { class: "empty", text: "No findings match these filters." })); return; }
      shown.forEach(function (f, index) {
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
        var card = el("details", { class: "card k-" + f.severity }, [
          el("summary", null, [el("span", { class: "sev", text: f.severity }), el("span", { class: "fid", text: f.finding_id }),
            el("span", { class: "ttl", text: f.title })].concat(tags)),
          el("div", { class: "body" }, body)
        ]);
        if (openAll || shown.length === 1 || (index === 0 && !anySev && !q && !state.category && !state.status)) card.open = true;
        host.appendChild(card);
      });
    }

    // ------------------------------------------------------------ TIMELINE
    refs.tSearch = el("input", { type: "search", placeholder: "Search events (IDs, tools, text)...", "aria-label": "Search events",
      oninput: function (e) { state.tSearch = e.target.value; renderTimeline(); } });
    refs.tType = el("select", { "aria-label": "Event type", onchange: function (e) { state.tType = e.target.value; renderTimeline(); } },
      [el("option", { value: "", text: "All event types" })]);
    refs.tFlagged = el("input", { type: "checkbox", onchange: function (e) { state.tFlagged = e.target.checked; renderTimeline(); } });
    refs.timeline = el("div");
    panels.timeline.appendChild(el("div", { class: "toolbar" }, [refs.tSearch, refs.tType, el("label", null, [refs.tFlagged, " Only events with findings"])]));
    panels.timeline.appendChild(refs.timeline);
    Object.keys(rs.event_type_counts).forEach(function (t) {
      refs.tType.appendChild(el("option", { value: t, text: t + " (" + rs.event_type_counts[t] + ")" }));
    });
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
          return el("button", { class: "fbadge k-" + (f ? f.severity : "info"), type: "button", text: fid, title: f ? f.title : fid,
            onclick: function (ev) { ev.preventDefault(); openFindings({ search: fid }); } });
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
            el("span", { class: "etype k-t-" + e.event_type }, [el("span", { class: "swatch" }), e.event_type]),
            el("span", { class: "lbl" }, [e.label, el("small", { text: e.event_id })]),
            el("span", { class: "right" }, right)
          ]),
          el("div", { class: "details" }, details)
        ]);
        refs.rows[e.event_id] = row;
        host.appendChild(row);
      });
    }

    // ------------------------------------------------------------ CHECKS
    var tbody = el("tbody");
    panels.checks.appendChild(el("p", { class: "note", text: "Every rule reports a status. 'Not evaluated' means the inputs it needs (for example a policy) were not supplied. It never counts as a pass." }));
    panels.checks.appendChild(el("table", null, [el("thead", null, [el("tr", null, ["Check", "Name", "Status", "Reason"].map(function (h) { return el("th", { text: h }); }))]), tbody]));
    R.checks.forEach(function (c) {
      var ids = c.finding_ids.map(function (fid) { return el("button", { class: "evlink", type: "button", text: fid, onclick: function () { openFindings({ search: fid }); } }); });
      tbody.appendChild(el("tr", null, [el("td", null, [el("code", { text: c.check_id })]), el("td", { text: c.name }),
        el("td", null, [el("span", { class: "pill " + c.status, text: CHECK_LABELS[c.status] })]),
        el("td", null, [c.reason].concat(ids.length ? [el("div", null, ids)] : []))]));
    });
    counts.checks.textContent = String(R.checks.length);

    // ------------------------------------------------------------ QUALITY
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

    // ------------------------------------------------------------ DETECTION + DETAILS
    renderDetection(panels.detection, R.analysis.detection, R.analysis.detected_format);
    counts.detection.textContent = R.analysis.detection ? String(R.analysis.detection.candidates.filter(function (c) { return c.matched; }).length) : "";
    var v = R.versions;
    panels.about.appendChild(el("div", { class: "panel" }, [el("h3", { text: "Limitations of this analysis" }), list(R.limitations)]));
    if (opts.pipeline && opts.pipeline.length) {
      panels.about.appendChild(el("div", { class: "panel" }, [el("h3", { text: "Pipeline for this run" }),
        list(opts.pipeline.map(function (s) { return s.label + ": " + s.detail + (s.ms != null ? "  (" + s.ms + " ms)" : ""); }))]));
    }
    panels.about.appendChild(el("div", { class: "panel" }, [el("h3", { text: "Run summary" }), list([
      "Outcome: " + rs.outcome + " (" + rs.outcome_basis + ")",
      "Completeness: " + rs.completeness + " (" + rs.completeness_basis + ")",
      "Duration: " + fmtMs(rs.duration_ms) + " (" + rs.duration_basis + ")",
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

    renderChips(); renderFindings(); renderTimeline();
    counts.overview.textContent = "";
    select("overview");
    return { select: select };
  }

  function renderDetection(host, det, fallbackName) {
    clear(host);
    if (!det) { host.appendChild(el("div", { class: "empty", text: "Read as " + fallbackName + " (no detection details recorded)." })); return; }
    var a = det.adapter;
    host.appendChild(el("div", { class: "panel" }, [
      el("div", { class: "det-head" }, [
        el("span", { class: "ttl", text: a.title }),
        el("code", { text: a.name }),
        el("span", { class: "badge " + (a.origin === "agentdebugx" ? "ported" : "native"), text: a.origin === "agentdebugx" ? "ported from AgentDebugX" : "AgentLens native" }),
        el("span", { class: "badge", text: det.forced ? "chosen by you" : "auto-detected" })
      ]),
      el("p", { text: a.description }),
      el("p", { class: "note", text: "Framework: " + a.framework + "  |  Mapping source: " + a.provenance })
    ]));
    function table(rows) {
      var tbody = el("tbody");
      rows.forEach(function (c) {
        var fill = el("span", { vars: { width: Math.max(0, Math.min(100, c.score)) + "%" } });
        var bar = el("span", { class: "scorebar" }, [fill]);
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
