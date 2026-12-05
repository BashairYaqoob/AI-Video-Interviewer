// Recruiter app shell: client-side routes under /recruiter, sidebar state, service health.
//   /recruiter                          overview
//   /recruiter/scorecards               scored interviews
//   /recruiter/compare                  side-by-side comparison
//   /recruiter/new                      new interview
//   /recruiter/interviews/<id>[/<tab>]  plan | profile | live | scorecard | transcript
import { api, el } from "/static/js/ui.js";
import { renderOverview } from "/static/js/recruiter/overview.js";
import { renderNew } from "/static/js/recruiter/new.js";
import { renderDetail } from "/static/js/recruiter/detail.js";
import { renderCompare } from "/static/js/recruiter/compare.js";

const view = document.getElementById("view");
let cleanup = null;
export let CONFIG = {};

export function navigate(path, { replace = false } = {}) {
  if (path === location.pathname + location.search) return;
  history[replace ? "replaceState" : "pushState"]({}, "", path);
  route();
}

// Each page returns an optional cleanup function (stop polling, leave a monitored call).
async function route() {
  if (typeof cleanup === "function") { try { await cleanup(); } catch { /* ignore */ } }
  cleanup = null;
  const parts = location.pathname.replace(/^\/recruiter\/?/, "").split("/").filter(Boolean);
  // links sent before the redesign: /recruiter?interview=<id>
  const legacy = new URLSearchParams(location.search).get("interview");
  if (!parts.length && legacy) return navigate(`/recruiter/interviews/${legacy}`, { replace: true });

  let nav = "overview";
  view.replaceChildren(el("div", { class: "skeleton", style: { height: "40px", width: "40%" } }));
  try {
    if (!parts.length) cleanup = await renderOverview(view, { mode: "all" });
    else if (parts[0] === "scorecards") { nav = "scorecards"; cleanup = await renderOverview(view, { mode: "scored" }); }
    else if (parts[0] === "compare") { nav = "compare"; cleanup = await renderCompare(view); }
    else if (parts[0] === "new") { nav = "new"; cleanup = await renderNew(view); }
    else if (parts[0] === "interviews" && parts[1]) { nav = ""; cleanup = await renderDetail(view, decodeURIComponent(parts[1]), parts[2] || ""); }
    else view.replaceChildren(notFound());
  } catch (err) {
    console.error(err);
    view.replaceChildren(el("div", { class: "sheet empty" }, el("h2", {}, "Something went wrong"), el("p", {}, err.message),
      el("a", { class: "btn", href: "/recruiter", "data-link": "" }, "Back to overview")));
  }
  document.querySelectorAll("[data-nav]").forEach((a) => {
    if (a.dataset.nav === nav) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
  });
  document.querySelector(".app-nav").classList.remove("open");
  document.getElementById("navToggle").setAttribute("aria-expanded", "false");
}

function notFound() {
  return el("div", { class: "sheet empty" }, el("h2", {}, "Page not found"),
    el("p", {}, "That address doesn't match a recruiter page."), el("a", { class: "btn", href: "/recruiter", "data-link": "" }, "Back to overview"));
}

// In-app links: <a data-link href="/recruiter/...">
document.addEventListener("click", (e) => {
  const a = e.target.closest("a[data-link]");
  if (!a || e.metaKey || e.ctrlKey || e.shiftKey || a.target === "_blank") return;
  e.preventDefault();
  navigate(a.getAttribute("href"));
  view.focus({ preventScroll: true });
  window.scrollTo(0, 0);
});
window.addEventListener("popstate", route);
document.getElementById("navToggle").addEventListener("click", (e) => {
  const nav = document.querySelector(".app-nav");
  const open = nav.classList.toggle("open");
  e.currentTarget.setAttribute("aria-expanded", String(open));
});

(async () => {
  try {
    CONFIG = await api("/api/config");
    const item = (ok, on, off) => el("div", { class: `health${ok ? "" : " off"}` }, el("i"), ok ? on : off);
    document.getElementById("health").replaceChildren(
      item(CONFIG.gemini_configured, "Gemini key set", "Gemini key missing"),
      item(CONFIG.livekit_configured, "LiveKit connected", "LiveKit not configured"),
      item(CONFIG.deepgram_configured, "Deepgram voice set", "Voice via LiveKit Inference"));
  } catch { /* server offline: pages show their own errors */ }
  route();
})();
