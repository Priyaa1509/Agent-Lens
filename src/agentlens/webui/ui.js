/*
 * Small UI kit for the web app: toast notifications and modal dialogs.
 *
 * toast({tone, title, text, sticky, action})  tone: success | info | warning | error
 *   success/info fade after 5 s, warnings after 10 s, errors stay until closed.
 * modal({title, tone, body, actions})          resolves nothing; actions run callbacks.
 *
 * Text is always inserted with textContent. Built on the native <dialog> element,
 * which traps focus and closes on Esc.
 */
(function () {
  "use strict";
  var el = window.AgentLensDom.el;
  var TONE_CLASS = { success: "k-pass", info: "k-info", warning: "k-medium", error: "k-high" };
  var TONE_TAG = { success: "DONE", info: "INFO", warning: "ATTENTION", error: "ERROR" };
  var host = null;

  function toastHost() {
    if (!host) {
      host = el("div", { class: "toasts", "aria-live": "polite" });
      document.body.appendChild(host);
    }
    return host;
  }

  function toast(opts) {
    var tone = opts.tone || "info";
    var node = el("div", { class: "toast " + TONE_CLASS[tone], role: tone === "error" || tone === "warning" ? "alert" : "status" });
    function close() { if (node.parentNode) node.parentNode.removeChild(node); }
    var body = el("div", { class: "toast-body" }, [
      el("div", { class: "toast-title" }, [el("span", { class: "tagpill", text: TONE_TAG[tone] }), " " + (opts.title || "")]),
      opts.text ? el("div", { class: "toast-text", text: opts.text }) : null
    ]);
    if (opts.action) {
      body.appendChild(el("button", { class: "btn small", type: "button", text: opts.action.label, onclick: function () { close(); opts.action.onclick(); } }));
    }
    node.appendChild(body);
    node.appendChild(el("button", { class: "toast-x", type: "button", "aria-label": "Dismiss", text: "×", onclick: close }));
    toastHost().appendChild(node);
    var life = opts.sticky || tone === "error" ? 0 : (tone === "warning" ? 10000 : 5000);
    if (life) setTimeout(close, life);
    return { close: close };
  }

  function modal(opts) {
    var tone = opts.tone || "info";
    var dlg = el("dialog", { class: "modal " + TONE_CLASS[tone], "aria-labelledby": "modal-title" });
    function close() { if (dlg.open) dlg.close(); }
    var actions = el("div", { class: "modal-actions" }, (opts.actions || [{ label: "Close" }]).map(function (a) {
      return el("button", { class: "btn" + (a.primary ? " primary" : ""), type: "button", text: a.label, onclick: function () {
        var keep = a.onclick ? a.onclick(close) === false : false;
        if (!keep) close();
      } });
    }));
    var body = typeof opts.body === "string" ? el("p", { text: opts.body }) : opts.body;
    dlg.appendChild(el("div", { class: "modal-head" }, [el("span", { class: "tagpill", text: TONE_TAG[tone] }),
      el("h2", { id: "modal-title", text: opts.title })]));
    dlg.appendChild(el("div", { class: "modal-body" }, [body]));
    dlg.appendChild(actions);
    dlg.addEventListener("close", function () { if (dlg.parentNode) dlg.parentNode.removeChild(dlg); });
    dlg.addEventListener("click", function (e) { if (e.target === dlg) close(); });
    document.body.appendChild(dlg);
    dlg.showModal();
    return { close: close };
  }

  window.AgentLensUI = { toast: toast, modal: modal };
})();
