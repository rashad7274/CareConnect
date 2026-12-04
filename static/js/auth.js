/*
 * Shared login/session helper, included by every page except login.html.
 *
 *  - Shows the logged-in user in the element with id="currentUser" and adds a Log out button.
 *  - Adds a navigation bar under the page header with only the pages the user's role may open
 *    (the list comes from /api/me; the server enforces the same rules). For doctors the bar
 *    shows badges: open critical alerts (Dashboard) and notes waiting for them (Note Review).
 *  - Warns before the 15-minute inactivity logout, with a countdown and "Stay signed in".
 *  - Notification bell in the header (/api/notifications): unread count, a list that opens on
 *    click, and pop-up toasts for new ones. Checked every 30 s as a background request.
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
    return user.full_name + " | " + user.role + " | " + user.department;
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
    // e.g. "role-nurse": lets the stylesheet give each role its own look (nurse background).
    document.body.classList.add("role-" + user.role.toLowerCase());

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
    role.textContent = user.role + " · " + user.department;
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

    target.replaceChildren(buildBell(), name, logout);
  }

  // --- notifications (bell, list and pop-up toasts) ---------------------------------

  const NOTIFY_POLL_MS = 30 * 1000;
  const TOAST_MS = 8000;
  const notices = { list: [], unread: 0, lastId: null, wrap: null, count: null, panel: null, toasts: null };

  const BELL_SVG =
    '<svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true" fill="none" stroke="currentColor" ' +
    'stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9"/>' +
    '<path d="M13.73 21a2 2 0 0 1-3.46 0"/></svg>';

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function buildBell() {
    const wrap = el("div", "cc-notify");
    const button = el("button", "cc-bell");
    button.type = "button";
    button.innerHTML = BELL_SVG;
    button.setAttribute("aria-label", "Notifications");
    button.setAttribute("aria-haspopup", "true");
    button.setAttribute("aria-expanded", "false");
    const count = el("span", "cc-bell-count");
    count.hidden = true;
    button.appendChild(count);

    const panel = el("div", "cc-notify-panel");
    panel.hidden = true;
    panel.setAttribute("role", "dialog");
    panel.setAttribute("aria-label", "Notifications");

    button.addEventListener("click", event => {
      event.stopPropagation();
      togglePanel(panel.hidden);
    });
    panel.addEventListener("click", event => event.stopPropagation());
    document.addEventListener("click", () => togglePanel(false));
    document.addEventListener("keydown", event => { if (event.key === "Escape") togglePanel(false); });

    wrap.append(button, panel);
    notices.wrap = wrap;
    notices.count = count;
    notices.panel = panel;
    return wrap;
  }

  function togglePanel(open) {
    if (!notices.panel) return;
    notices.panel.hidden = !open;
    notices.wrap.querySelector(".cc-bell").setAttribute("aria-expanded", String(open));
    if (open) renderPanel();
  }

  function renderCount() {
    if (!notices.count) return;
    notices.count.hidden = notices.unread === 0;
    notices.count.textContent = notices.unread > 99 ? "99+" : String(notices.unread);
    notices.wrap.querySelector(".cc-bell").setAttribute("aria-label",
      notices.unread ? `Notifications, ${notices.unread} unread` : "Notifications");
  }

  function noticeItem(n, onClick) {
    const item = el("button", `cc-notice kind-${n.kind}` + (n.read ? "" : " unread"));
    item.type = "button";
    const text = el("span", "cc-notice-text");
    text.append(el("strong", "cc-notice-title", n.title));
    if (n.body) text.append(el("span", "cc-notice-body", n.body));
    text.append(el("span", "cc-notice-time", ago(n.created_at)));
    item.append(el("span", "cc-notice-dot"), text);
    item.addEventListener("click", onClick);
    return item;
  }

  function renderPanel() {
    const panel = notices.panel;
    if (!panel || panel.hidden) return;
    const head = el("div", "cc-notify-head");
    head.append(el("strong", "", "Notifications"));
    const markAll = el("button", "cc-mark-all", "Mark all as read");
    markAll.type = "button";
    markAll.disabled = notices.unread === 0;
    markAll.addEventListener("click", markAllRead);
    head.append(markAll);

    const list = el("div", "cc-notify-list");
    if (!notices.list.length) {
      list.append(el("p", "cc-notify-empty", "No notifications yet."));
    }
    notices.list.forEach(n => list.append(noticeItem(n, () => openNotice(n))));
    panel.replaceChildren(head, list);
  }

  async function openNotice(n) {
    if (!n.read) {
      try {
        await api(`/api/notifications/${n.id}/read`, { method: "POST" });
        n.read = true;
        notices.unread = Math.max(0, notices.unread - 1);
        renderCount();
      } catch (_) { /* still open the page */ }
    }
    if (n.link) window.location.href = n.link;
    else renderPanel();
  }

  async function markAllRead() {
    try {
      await api("/api/notifications/read-all", { method: "POST" });
      notices.list.forEach(n => { n.read = true; });
      notices.unread = 0;
      renderCount();
      renderPanel();
    } catch (_) { /* try again next time */ }
  }

  function showToast(n) {
    if (!notices.toasts) {
      notices.toasts = el("div", "cc-toasts");
      notices.toasts.setAttribute("aria-live", "polite");
      document.body.appendChild(notices.toasts);
    }
    const toast = el("div", `cc-toast kind-${n.kind}`);
    const open = noticeItem(n, () => { toast.remove(); openNotice(n); });
    const close = el("button", "cc-toast-close", "×");
    close.type = "button";
    close.setAttribute("aria-label", "Dismiss");
    close.addEventListener("click", () => toast.remove());
    toast.append(open, close);
    notices.toasts.appendChild(toast);
    setTimeout(() => toast.remove(), TOAST_MS);
  }

  async function loadNotifications() {
    try {
      const data = await api("/api/notifications?limit=20", { background: true });
      const first = notices.lastId === null;
      const fresh = first ? [] : data.notifications.filter(n => !n.read && n.id > notices.lastId);
      notices.list = data.notifications;
      notices.unread = data.unread;
      notices.lastId = data.notifications.reduce((max, n) => Math.max(max, n.id), notices.lastId || 0);
      renderCount();
      renderPanel();
      // Pop up what arrived since the last check (oldest first, at most three).
      fresh.reverse().slice(-3).forEach(showToast);
    } catch (_) { /* notifications are a convenience; ignore failures */ }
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
    loadNotifications();
    setInterval(loadNotifications, NOTIFY_POLL_MS);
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

  window.CareConnect = { api, ready, temp, ago, isStale, departments, fillDepartments, refreshBadges: updateBadges,
                         refreshNotifications: loadNotifications };
})();
