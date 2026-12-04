/* Email gate for posts with `gated: true` (see _layouts/post.html).
   The head of the page (_layouts/default.html) decides who skips the gate
   and adds `unlocked` to <html> before first paint, so those readers never
   see the fade. This script handles the form and the unlock. */
(function () {
  "use strict";
  var SUB_KEY = "kjm_sub";
  var rest = document.getElementById("gated-rest");
  var gate = document.querySelector(".gate");
  if (!rest || !gate) return;

  function unlock(moveFocus) {
    document.documentElement.classList.add("unlocked");
    rest.inert = false;
    if (moveFocus) {
      var first = rest.querySelector("h2, h3, p");
      if (first) { first.tabIndex = -1; first.focus({ preventScroll: true }); }
    }
  }

  // The head script (_layouts/default.html) has already decided: a known
  // subscriber or an emailed link (?ref=email) adds html.unlocked.
  if (document.documentElement.classList.contains("unlocked")) { unlock(false); return; }

  var form = gate.querySelector("form");
  var status = gate.querySelector(".gate-status");
  var path = location.pathname.match(/^\/([a-z0-9][a-z0-9/-]*)\/$/);
  var slug = path ? path[1] : "";
  function say(msg, err) { status.textContent = msg; status.classList.toggle("err", !!err); }

  form.addEventListener("submit", async function (e) {
    e.preventDefault();
    var email = form.email.value.trim();
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(email)) {
      say("That email doesn't look right. Check it and try again.", true);
      form.email.focus();
      return;
    }
    var btn = form.querySelector("button[type=submit]");
    btn.disabled = true;
    say("Opening the post...");
    try {
      var turnstile = window.kjmTurnstile ? await window.kjmTurnstile.token(form, function () { say("Tick the box above to open the post. It opens as soon as you do."); }) : "";
      say("Opening the post...");
      var res = await fetch("/api/subscribe", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ email: email, company: form.company.value, source: slug, medium: "gate", turnstile: turnstile }),
      });
      if (res.ok) {
        try { localStorage.setItem(SUB_KEY, "1"); } catch (err) {}
        say("");
        unlock(true);
        return;
      }
      say(res.status === 400 ? "That email doesn't look right. Check it and try again." : res.status === 403 ? "The bot check didn't go through. Wait a few seconds and try again, or refresh the page." : "Something went wrong on my end. Try again in a minute.", true);
    } catch (err) {
      say("Something went wrong on my end. Try again in a minute.", true);
    }
    if (window.kjmTurnstile) window.kjmTurnstile.reset(form);
    btn.disabled = false;
  });
})();
