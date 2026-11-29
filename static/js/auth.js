/*
 * Shared login/session helper, included by every page except login.html.
 *
 *  - Shows the logged-in user in the element with id="currentUser" and adds a Log out button.
 *  - Adds a navigation bar under the page header with only the pages the user's role may open
 *    (the list comes from /api/me; the server enforces the same rules). For doctors the bar
 *    shows badges: open critical alerts (Dashboard) and notes waiting for them (Note Review).
 *  - Warns before the 15-minute inactivity logout, with a countdown and "Stay signed in".
 *  - CareConnect.ready  -> Promise that resolves to the current user.
 *  - CareConnect.api()  -> fetch wrapper for the JSON API; sends the user back to login if the
 *                          session has ended. Pass {background: true} for automatic refreshes:
 *                          they do not count as activity, so an open tab still times out.
 *  - CareConnect.temp() -> temperature for display with one decimal (37 -> "37.0").
 *  - CareConnect.ago()  -> "just now", "5 min ago", "3 h ago", "2 d ago".
 *  - CareConnect.isStale(iso) -> true when older than 24 hours.
 *  - CareConnect.departments() -> cached list of departments from /api/departments.
 *  - CareConnect.fillDepartments(select, options) -> fills a <select> with departments.
 *    Staff may VIEW any clinical department but only ACT in their own (checked on the server).
 */
(function () {
  "use strict";

  const SESSION_CHECK_MS = 60 * 1000;
  const WARN_BEFORE_MS = 2 * 60 * 1000;
  const STALE_MS = 24 * 60 * 60 * 1000;
  const BACKGROUND_HEADER = "X-CareConnect-Background";

  // Display order and labels for the navigation bar.
  const NAV_ITEMS = [
    ["doctor.html", "Dashboard"],
    ["admission.html", "Admission & Beds"],
    ["vitals.html", "Vital Signs"],
    ["soap.html", "SOAP Notes"],
    ["review.html", "Note Review"],
    ["handover.html", "Handover"],
    ["admin.html", "User Management"],
    ["beds.html", "Bed Management"]
  ];

  const session = { deadline: null, idleMs: null };

  function goToLogin(expired) {
    window.location.href = expired ? "/?expired=1" : "/";
  }

  async function api(url, options = {}) {
    const { background, ...rest } = options;
    const settings = { credentials: "same-origin", ...rest };
    settings.headers = { ...(rest.headers || {}) };
    if (background) settings.headers[BACKGROUND_HEADER] = "1";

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
    // A real user action restarts the inactivity timer on the server.
    if (!background && session.idleMs) session.deadline = Date.now() + session.idleMs;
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
    // All styling lives in css/app.css; make sure it is loaded even if a page forgets the link.
    if (document.querySelector('link[href$="css/app.css"]')) return;
    const link = document.createElement("link");
    link.rel = "stylesheet";
    link.href = "css/app.css";
    document.head.appendChild(link);
  }

  function initials(name) {
    const words = name.replace(/^Dr\.?\s+/i, "").split(/\s+/).filter(Boolean);
    return ((words[0] || "?")[0] + (words.length > 1 ? words[words.length - 1][0] : "")).toUpperCase();
  }

  function showUser(user) {
    const target = document.getElementById("currentUser");
    if (!target) return;

    const name = document.createElement("div");
    name.className = "cc-user";
    name.title = describe(user);
    const avatar = document.createElement("div");
    avatar.className = "cc-avatar";
    avatar.setAttribute("aria-hidden", "true");
    avatar.textContent = initials(user.full_name);
    const text = document.createElement("div");
    text.className = "cc-user-text";
    const full = document.createElement("span");
    full.className = "cc-user-name";
    full.textContent = user.full_name;
    const role = document.createElement("span");
    role.className = "cc-user-role";
    role.textContent = user.role + (user.rank ? " · Rank " + user.rank : "") + " · " + user.department;
    text.append(full, role);
    name.append(avatar, text);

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

  function showNav(pages) {
    const header = document.querySelector("header");
    if (!header || !Array.isArray(pages)) return;
    const allowed = NAV_ITEMS.filter(([page]) => pages.includes(page));
    if (allowed.length < 2) return;

    const current = window.location.pathname.split("/").pop();
    const nav = document.createElement("nav");
    nav.className = "cc-nav";
    nav.setAttribute("aria-label", "Main navigation");
    allowed.forEach(([page, label]) => {
      const link = document.createElement("a");
      link.href = page;
      link.dataset.page = page;
      const text = document.createElement("span");
      text.textContent = label;
      link.appendChild(text);
      if (page === current) link.setAttribute("aria-current", "page");
      nav.appendChild(link);
    });
    header.insertAdjacentElement("afterend", nav);
  }

  // --- navigation badges -------------------------------------------------------

  const BADGE_TITLES = {
    "doctor.html": count => `${count} unacknowledged critical alert${count === 1 ? "" : "s"}`,
    "review.html": count => `${count} note${count === 1 ? "" : "s"} waiting for your review`
  };

  async function updateBadges() {
    try {
      const { counts } = await api("/api/nav-counts", { background: true });
      document.querySelectorAll(".cc-nav a").forEach(link => {
        const old = link.querySelector(".cc-badge");
        if (old) old.remove();
        const count = counts[link.dataset.page];
        if (!count) return;
        const badge = document.createElement("span");
        badge.className = "cc-badge" + (link.dataset.page === "review.html" ? " info" : "");
        badge.textContent = count > 99 ? "99+" : String(count);
        const title = BADGE_TITLES[link.dataset.page](count);
        badge.title = title;
        badge.setAttribute("aria-label", title);
        link.appendChild(badge);
      });
    } catch (_) { /* badges are a convenience; ignore failures */ }
  }

  // --- inactivity warning ----------------------------------------------------------

  let banner = null;

  function buildBanner() {
    banner = document.createElement("div");
    banner.className = "cc-timeout";
    banner.setAttribute("role", "alert");
    banner.hidden = true;
    const text = document.createElement("span");
    const stay = document.createElement("button");
    stay.type = "button";
    stay.textContent = "Stay signed in";
    stay.addEventListener("click", async () => {
      try { await api("/api/me"); await checkSession(); } catch (_) { /* handled by api() */ }
    });
    banner.append(text, stay);
    document.body.appendChild(banner);
  }

  async function checkSession() {
    try {
      const response = await fetch("/api/session", { credentials: "same-origin" });
      if (response.status === 401) { goToLogin(true); return; }
      const data = await response.json();
      const remaining = data.seconds_remaining * 1000;
      if (!session.idleMs) session.idleMs = remaining;
      session.deadline = Date.now() + remaining;
    } catch (_) {
      /* Server unreachable - try again next time. */
    }
  }

  function tick() {
    if (!session.deadline || !banner) return;
    const left = session.deadline - Date.now();
    if (left <= 0) { checkSession(); return; }
    if (left > WARN_BEFORE_MS) { banner.hidden = true; return; }
    const seconds = Math.ceil(left / 1000);
    banner.firstChild.textContent =
      `You will be logged out in ${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")} ` +
      "because of inactivity.";
    banner.hidden = false;
  }

  function watchSession() {
    buildBanner();
    checkSession();
    setInterval(() => { checkSession(); updateBadges(); }, SESSION_CHECK_MS);
    setInterval(tick, 1000);
  }

  // --- small display helpers ---------------------------------------------------------

  // JSON turns 37.0 into 37; clinical displays should always show one decimal.
  function temp(value) {
    const number = Number(value);
    return Number.isFinite(number) ? number.toFixed(1) : "—";
  }

  function ago(iso) {
    const time = new Date(iso).getTime();
    if (!Number.isFinite(time)) return "";
    const minutes = Math.round((Date.now() - time) / 60000);
    if (minutes < 1) return "just now";
    if (minutes < 60) return `${minutes} min ago`;
    const hours = Math.floor(minutes / 60);
    if (hours < 48) return `${hours} h ago`;
    return `${Math.floor(hours / 24)} d ago`;
  }

  function isStale(iso) {
    const time = new Date(iso).getTime();
    return Number.isFinite(time) && Date.now() - time > STALE_MS;
  }

  const ready = api("/api/me").then(data => {
    addStyles();
    showUser(data.user);
    showNav(data.pages);
    watchSession();
    updateBadges();
    return data.user;
  });

  let departmentList = null;
  function departments() {
    if (!departmentList) {
      departmentList = api("/api/departments").then(data => data.departments)
        .catch(error => { departmentList = null; throw error; });
    }
    return departmentList;
  }

  // options: {clinicalOnly: true, selected: "Medicine", markMine: true, includeAdministration: false}
  async function fillDepartments(select, options = {}) {
    const { clinicalOnly = true, selected = null, markMine = true } = options;
    const list = (await departments()).filter(d => !clinicalOnly || d.is_clinical);
    const current = selected || select.value;
    select.replaceChildren(...list.map(d => {
      const label = d.name + (markMine && d.is_mine ? " (your department)" : "");
      return new Option(label, d.name);
    }));
    const mine = list.find(d => d.is_mine);
    select.value = list.some(d => d.name === current) ? current : (mine ? mine.name : (list[0] || {}).name);
    return select.value;
  }

  window.CareConnect = { api, ready, temp, ago, isStale, departments, fillDepartments, refreshBadges: updateBadges };
})();
