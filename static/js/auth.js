/*
 * Shared login/session helper, included by every page except login.html.
 *
 *  - Shows the logged-in user in the element with id="currentUser" and adds a Log out button.
 *  - Checks the session every minute and returns to the login page when it expires.
 *  - CareConnect.ready  -> Promise that resolves to the current user.
 *  - CareConnect.api()  -> fetch wrapper for the JSON API used by later steps;
 *                          sends the user back to login if the session has ended.
 */
(function () {
  "use strict";

  const SESSION_CHECK_MS = 60 * 1000;

  function goToLogin(expired) {
    window.location.href = expired ? "/?expired=1" : "/";
  }

  async function api(url, options = {}) {
    const settings = { credentials: "same-origin", ...options };
    settings.headers = { ...(options.headers || {}) };

    if (settings.body !== undefined && typeof settings.body !== "string") {
      settings.headers["Content-Type"] = "application/json";
      settings.body = JSON.stringify(settings.body);
    }

    const response = await fetch(url, settings);
    let data = null;
    try { data = await response.json(); } catch (_) { /* empty or non-JSON body */ }

    if (response.status === 401) {
      goToLogin(Boolean(data && data.expired));
      throw new Error("Not logged in");
    }
    if (!response.ok) {
      throw new Error((data && data.error) || "Request failed (" + response.status + ")");
    }
    return data;
  }

  function describe(user) {
    const rank = user.rank ? " (Rank " + user.rank + ")" : "";
    return user.full_name + " | " + user.role + rank + " | " + user.department;
  }

  function addStyles() {
    const style = document.createElement("style");
    style.textContent =
      ".cc-logout{margin-left:12px;padding:5px 11px;border:1px solid #b9cddd;border-radius:5px;" +
      "background:transparent;color:inherit;font-size:12px;font-weight:bold;cursor:pointer}" +
      ".cc-logout:hover{background:rgba(255,255,255,.15)}";
    document.head.appendChild(style);
  }

  function showUser(user) {
    const target = document.getElementById("currentUser");
    if (!target) return;

    const name = document.createElement("span");
    name.textContent = describe(user);

    const logout = document.createElement("button");
    logout.type = "button";
    logout.className = "cc-logout";
    logout.textContent = "Log out";
    logout.addEventListener("click", async () => {
      try { await fetch("/api/logout", { method: "POST", credentials: "same-origin" }); }
      finally { goToLogin(false); }
    });

    target.replaceChildren(name, logout);
  }

  function watchSession() {
    setInterval(async () => {
      try {
        const response = await fetch("/api/session", { credentials: "same-origin" });
        if (response.status === 401) goToLogin(true);
      } catch (_) {
        /* Server unreachable - try again next time. */
      }
    }, SESSION_CHECK_MS);
  }

  const ready = api("/api/me").then(data => {
    addStyles();
    showUser(data.user);
    watchSession();
    return data.user;
  });

  window.CareConnect = { api, ready };
})();
