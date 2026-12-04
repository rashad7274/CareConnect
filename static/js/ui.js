/*
 * Small interface effects shared by every page (no page logic lives here).
 *  - Ripple on button clicks.
 *  - Marks the page "settled" after the first load, so table rows animate in once
 *    and automatic refreshes do not re-animate them.
 *  - Numbers in summary cards count up when they change.
 *  - The EWS score "pops" when it changes.
 *  - Clicking the dark area around a dialog closes it (user management).
 * Everything is skipped when the user prefers reduced motion.
 */
(function () {
  "use strict";

  const reduceMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  // --- settled flag --------------------------------------------------------------
  window.addEventListener("load", () => {
    setTimeout(() => document.body.classList.add("settled"), 1600);
  });

  if (reduceMotion) {
    document.addEventListener("DOMContentLoaded", () => document.body.classList.add("settled"));
  }

  // --- ripple ----------------------------------------------------------------------
  const RIPPLE = ".btn, .add-btn, .save-btn, .cancel-btn, .btn-login, .btn-link, .action-btn, .cc-logout";
  document.addEventListener("pointerdown", event => {
    if (reduceMotion) return;
    const target = event.target.closest(RIPPLE);
    if (!target || target.disabled) return;
    const rect = target.getBoundingClientRect();
    const dot = document.createElement("span");
    dot.className = "cc-ripple";
    dot.style.left = (event.clientX - rect.left) + "px";
    dot.style.top = (event.clientY - rect.top) + "px";
    target.appendChild(dot);
    setTimeout(() => dot.remove(), 650);
  });

  // --- count-up numbers and score pop -----------------------------------------------
  const COUNTERS = "#patientCount, #alertCount, #noteCount, #criticalCount, #pendingCount";
  const running = new WeakMap();

  function countUp(element, from, to) {
    if (reduceMotion || from === to) return;
    const start = performance.now();
    const duration = 600;
    running.set(element, true);
    function frame(now) {
      const t = Math.min(1, (now - start) / duration);
      const eased = 1 - Math.pow(1 - t, 3);
      element.textContent = String(Math.round(from + (to - from) * eased));
      if (t < 1) requestAnimationFrame(frame);
      else running.delete(element);
    }
    requestAnimationFrame(frame);
  }

  function watchNumbers() {
    document.querySelectorAll(COUNTERS).forEach(element => {
      let last = Number(element.textContent) || 0;
      new MutationObserver(() => {
        if (running.has(element)) return;
        const value = Number(element.textContent);
        if (!Number.isFinite(value)) return;
        const previous = last;
        last = value;
        countUp(element, previous, value);
      }).observe(element, { childList: true, characterData: true, subtree: true });
    });

    const score = document.getElementById("scoreNumber");
    if (score) {
      let previous = score.textContent;
      new MutationObserver(() => {
        if (score.textContent === previous || reduceMotion) return;
        previous = score.textContent;
        score.classList.remove("pop");
        void score.offsetWidth;   // restart the animation
        score.classList.add("pop");
      }).observe(score, { childList: true, characterData: true, subtree: true });
    }
  }

  // --- close dialogs by clicking outside -----------------------------------------------
  document.addEventListener("click", event => {
    if (event.target.classList && event.target.classList.contains("modal") && typeof window.closeModal === "function") {
      window.closeModal();
    }
  });

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", watchNumbers);
  else watchNumbers();
})();
