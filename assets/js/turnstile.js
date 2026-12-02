/* Cloudflare Turnstile for every email signup on kevinjmagnan.com.
   Load once per page: <script src="/assets/js/turnstile.js" defer></script>
   A signup form's submit code asks for a token and sends it as `turnstile`
   to /api/subscribe, which verifies it with Cloudflare before touching Plunk
   (src/worker/subscribe.ts):

     const turnstile = await window.kjmTurnstile.token(form);
     ... fetch("/api/subscribe", { body: JSON.stringify({ email, turnstile, ... }) })
     window.kjmTurnstile.reset(form);   // tokens are single-use

   The widget renders into the form the first time it's needed (first focus,
   or the first token request) and stays invisible unless Turnstile wants the
   visitor to click. On localhost it uses Cloudflare's always-pass test key. */
(function () {
  "use strict";
  var LOCAL = /^(localhost|127\.0\.0\.1)$/.test(location.hostname);
  var SITEKEY = LOCAL ? "1x00000000000000000000AA" : "0x4AAAAAAGdN4NDEjFU1XL-F";
  var ACTION = "subscribe";
  var widgets = new WeakMap();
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

  function attach(form) {
    if (widgets.has(form)) return widgets.get(form);
    var p = load().then(function (ts) {
      var slot = document.createElement("div");
      slot.className = "kjm-turnstile";
      slot.style.marginTop = "8px";
      form.appendChild(slot);
      return ts.render(slot, { sitekey: SITEKEY, action: ACTION, appearance: "interaction-only", size: "flexible" });
    });
    widgets.set(form, p);
    p.catch(function () { widgets.delete(form); });
    return p;
  }

  /* Resolves to the form's token, waiting up to 15 s for Turnstile to finish
     (longer only if the visitor is answering a challenge). "" if none came. */
  function token(form) {
    return attach(form).then(function (id) {
      return new Promise(function (resolve) {
        var waited = 0;
        (function poll() {
          var t = window.turnstile.getResponse(id);
          if (t) return resolve(t);
          if ((waited += 250) >= 15000) return resolve("");
          setTimeout(poll, 250);
        })();
      });
    }).catch(function () { return ""; });
  }

  function reset(form) {
    var p = widgets.get(form);
    if (p) p.then(function (id) { window.turnstile.reset(id); }).catch(function () {});
  }

  document.addEventListener("focusin", function (e) {
    var form = e.target && e.target.form;
    if (form && form.dataset && "turnstile" in form.dataset) attach(form);
  });

  window.kjmTurnstile = { token: token, reset: reset, attach: attach };
})();
