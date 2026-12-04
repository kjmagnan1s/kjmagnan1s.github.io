/* Cloudflare Turnstile for every email signup on kevinjmagnan.com.
   Load once per page: <script src="/assets/js/turnstile.js" defer></script>
   A signup form (marked data-turnstile) asks for a token in its submit code
   and sends it as `turnstile` to /api/subscribe, which verifies it with
   Cloudflare before touching Plunk (src/worker/subscribe.ts):

     const turnstile = await window.kjmTurnstile.token(form);
     ... fetch("/api/subscribe", { body: JSON.stringify({ email, turnstile, ... }) })
     window.kjmTurnstile.reset(form);   // after a failed attempt: tokens are single-use

   The check starts when the page loads (or when a form added later gets
   focus), so it is usually done before the visitor finishes typing. Most
   visitors never see it. If Turnstile wants a click, the widget appears right
   after the form with a one-line note, and the pending submit waits for the click
   instead of failing. On localhost it uses Cloudflare's always-pass test key. */
(function () {
  "use strict";
  var LOCAL = /^(localhost|127\.0\.0\.1)$/.test(location.hostname);
  // Localhost only: ?tskey= picks one of Cloudflare's test keys
  // (1x...AA passes, 2x...AB fails, 3x...FF asks for a click).
  var testKey = LOCAL && new URLSearchParams(location.search).get("tskey");
  var SITEKEY = LOCAL ? (/^[123]x0{20}[A-F]{2}$/.test(testKey || "") ? testKey : "1x00000000000000000000AA") : "0x4AAAAAAGdN4NDEjFU1XL-F";
  var ACTION = "subscribe";
  var QUIET_WAIT = 15000;      // how long to wait for an invisible check
  var CLICK_WAIT = 180000;     // how long to wait once the visitor is asked to click
  var widgets = new WeakMap(); // form -> Promise<state>
  var ready = null;

  function load() {
    if (ready) return ready;
    ready = new Promise(function (resolve, reject) {
      if (window.turnstile) return resolve(window.turnstile);
      window.kjmTurnstileLoaded = function () { resolve(window.turnstile); };
      var s = document.createElement("script");
      s.src = "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit&onload=kjmTurnstileLoaded";
      s.async = true;
      s.onerror = function () { ready = null; reject(new Error("turnstile failed to load")); };
      document.head.appendChild(s);
    });
    return ready;
  }

  // While the widget asks for a click, an empty status line right under it
  // (signup-status, gate-status) stops reserving its blank row, so the widget
  // doesn't leave a ~60px gap above the "Unsubscribe anytime" note. Once the
  // status line has text it gets its normal spacing back.
  function addStyle() {
    if (document.getElementById("kjm-turnstile-style")) return;
    var css = document.createElement("style");
    css.id = "kjm-turnstile-style";
    css.textContent = ".kjm-turnstile.is-asking + [aria-live]:empty{min-height:0;margin-top:0}";
    document.head.appendChild(css);
  }

  function settle(st, value) {
    var w = st.waiters; st.waiters = [];
    w.forEach(function (fn) { fn(value); });
  }

  function attach(form) {
    if (widgets.has(form)) return widgets.get(form);
    var p = load().then(function (ts) {
      var st = { id: null, token: "", interactive: false, failed: false, waiters: [] };
      // The widget sits on its own line right after the form, never inside it:
      // the page forms are one-row flex layouts, and a widget inside the row
      // squeezed the email box and button (rolled-back deploy, 2026-12-04).
      var slot = document.createElement("div");
      addStyle();
      slot.className = "kjm-turnstile";
      slot.style.maxWidth = getComputedStyle(form).maxWidth;   // match the form's width cap
      var note = document.createElement("p");
      note.className = "kjm-turnstile-note";
      note.setAttribute("aria-live", "polite");
      note.style.cssText = "margin:0 0 6px;font-size:.9rem";
      var box = document.createElement("div");
      slot.appendChild(note);
      slot.appendChild(box);
      form.insertAdjacentElement("afterend", slot);
      st.id = ts.render(box, {
        sitekey: SITEKEY, action: ACTION, appearance: "interaction-only", size: "flexible",
        callback: function (t) { st.token = t; st.failed = false; st.interactive = false; note.textContent = ""; slot.style.margin = ""; slot.classList.remove("is-asking"); settle(st, t); },
        "expired-callback": function () { st.token = ""; },
        "before-interactive-callback": function () {
          st.interactive = true;
          slot.style.margin = "12px 0 0";
          slot.classList.add("is-asking");
          note.textContent = "One more step: tick the box below to confirm you're human.";
        },
        "error-callback": function () { st.token = ""; st.failed = true; st.interactive = false; settle(st, ""); return true; },
        "unsupported-callback": function () { st.failed = true; settle(st, ""); },
      });
      return st;
    });
    widgets.set(form, p);
    p.catch(function () { widgets.delete(form); });
    return p;
  }

  /* Resolves to the form's token, or "" if Turnstile failed or never answered.
     onWait (optional) runs once if the submit has to wait for the visitor to
     tick the box, so the form can show "Tick the box above..." meanwhile.
     Waits QUIET_WAIT for an invisible check, and up to CLICK_WAIT while the
     visitor is being asked to tick the box. */
  function token(form, onWait) {
    return attach(form).then(function (st) {
      if (st.token) return st.token;
      if (st.failed) return "";
      return new Promise(function (resolve) {
        var started = Date.now(), told = false;
        st.waiters.push(resolve);
        (function check() {
          if (st.waiters.indexOf(resolve) < 0) return;            // already settled
          // The visitor pressed send before ticking the box: tell the form so
          // it can say what to do instead of "Sending..." (it sends on the tick).
          if (st.interactive && !told && typeof onWait === "function") { told = true; onWait(); }
          var limit = st.interactive ? CLICK_WAIT : QUIET_WAIT;
          if (Date.now() - started >= limit) {
            st.waiters.splice(st.waiters.indexOf(resolve), 1);
            return resolve(st.token || "");
          }
          setTimeout(check, 500);
        })();
      });
    }).catch(function () { return ""; });
  }

  /* Tokens are single-use: get a fresh one after a failed attempt. */
  function reset(form) {
    var p = widgets.get(form);
    if (!p) return;
    p.then(function (st) {
      st.token = ""; st.failed = false; st.interactive = false;
      window.turnstile.reset(st.id);
    }).catch(function () {});
  }

  function attachAll() {
    document.querySelectorAll("form[data-turnstile]").forEach(function (f) { if (f.getClientRects().length) attach(f); });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", attachAll);
  else attachAll();

  // Forms added later (the leave-behind pop-up) start their check on first focus.
  document.addEventListener("focusin", function (e) {
    var form = e.target && e.target.form;
    if (form && form.dataset && "turnstile" in form.dataset) attach(form);
  });

  window.kjmTurnstile = { token: token, reset: reset, attach: attach };
})();
