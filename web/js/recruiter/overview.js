// Overview (all interviews) and Scorecards (scored only): stat strip, filterable table, recent activity, CSV export.
import { api, el, svg, statusBadge, recBadge, shortDate, relTime, STATUS } from "/static/js/ui.js";

const FILTERS = [
  { id: "all", label: "All", test: () => true },
  { id: "review", label: "Plans to review", test: (i) => i.status === "awaiting_review" },
  { id: "ready", label: "Ready to interview", test: (i) => i.status === "approved" },
  { id: "live", label: "Live", test: (i) => i.status === "in_progress" },
  { id: "scored", label: "Scored", test: (i) => i.has_scorecard },
];

export async function renderOverview(view, { mode }) {
  let items = await api("/api/interviews");
  const scoredOnly = mode === "scored";
  let filter = scoredOnly ? "scored" : "all";
  let query = "";

  const roles = [...new Set(items.map((i) => i.role).filter(Boolean))];
  const head = el("div", { class: "page-head" },
    el("div", {}, el("h1", {}, scoredOnly ? "Scorecards" : "Overview"),
      el("p", { class: "sub" }, roles.length ? roles.join(" · ") : "No roles yet")),
    el("span", { class: "spacer" }),
    el("button", { class: "btn btn-sm", onclick: () => exportCsv(items) }, svg("download"), "Export CSV"),
    el("a", { class: "btn btn-primary btn-sm", href: "/recruiter/new", "data-link": "" }, svg("plus"), "New interview"));

  const tbody = el("tbody");
  const search = el("input", { type: "search", class: "input", placeholder: "Search candidates or roles", "aria-label": "Search candidates or roles" });
  search.addEventListener("input", () => { query = search.value.trim().toLowerCase(); draw(); });
  const filterBtns = FILTERS.filter((f) => !scoredOnly || f.id === "scored").map((f) =>
    el("button", { type: "button", "aria-pressed": String(f.id === filter), onclick: () => { filter = f.id; draw(); } }, f.label));
  const countNote = el("span", { class: "muted", style: { fontSize: "13.5px" } });

  const table = el("section", { class: "sheet", "aria-label": "Candidates" },
    el("div", { class: "toolbar" },
      el("div", { class: "search" }, svg("search"), search),
      scoredOnly ? null : el("div", { class: "filters", role: "group", "aria-label": "Filter by status" }, filterBtns),
      el("span", { class: "spacer" }), countNote),
    el("div", { class: "table-wrap" }, el("table", { class: "table" },
      el("thead", {}, el("tr", {}, el("th", {}, "Candidate"), el("th", {}, "Status"), el("th", {}, "Recommendation"),
        el("th", { class: "right" }, "Score"), el("th", { class: "hide-sm hide-md" }, "Updated"), el("th", { class: "right" }, el("span", { class: "sr-only" }, "Actions")))),
      tbody)));

  function draw() {
    filterBtns.forEach((b, i) => b.setAttribute("aria-pressed", String(FILTERS.filter((f) => !scoredOnly || f.id === "scored")[i].id === filter)));
    const test = FILTERS.find((f) => f.id === filter).test;
    const rows = items.filter((i) => test(i) && (!query || `${i.candidate_name} ${i.role} ${i.interview_id}`.toLowerCase().includes(query)));
    countNote.textContent = `${rows.length} of ${items.length}`;
    if (!items.length) {
      tbody.replaceChildren(el("tr", {}, el("td", { colspan: 6 }, el("div", { class: "empty" },
        el("h3", {}, "No interviews yet"),
        el("p", {}, "Upload a resume and a job description. FirstRound reviews the candidate's GitHub and drafts a question plan for you to approve."),
        el("a", { class: "btn btn-primary", href: "/recruiter/new", "data-link": "" }, "Start the first interview")))));
      return;
    }
    if (!rows.length) {
      tbody.replaceChildren(el("tr", {}, el("td", { colspan: 6 }, el("div", { class: "empty" },
        el("p", {}, "No candidates match. Clear the search or pick another filter."),
        el("button", { class: "btn btn-sm", onclick: () => { search.value = ""; query = ""; filter = scoredOnly ? "scored" : "all"; draw(); } }, "Clear filters")))));
      return;
    }
    tbody.replaceChildren(...rows.map(row));
  }

  function row(i) {
    const href = `/recruiter/interviews/${i.interview_id}${defaultTab(i)}`;
    const score = typeof i.overall_score === "number" ? i.overall_score : null;
    return el("tr", {},
      el("td", {}, el("a", { class: "name", href, "data-link": "" }, i.candidate_name || "Candidate (parsing resume)"),
        el("div", { class: "sub" }, i.role || "Role pending", i.demo ? el("span", { class: "demo-tag", style: { marginLeft: "8px" } }, "Eval persona") : null)),
      el("td", {}, statusBadge(i.status)),
      el("td", {}, i.recommendation ? recBadge(i.recommendation) : el("span", { class: "muted" }, "Not scored")),
      el("td", { class: "right" }, score != null ? el("span", { class: "score-cell", style: { justifyContent: "flex-end" } }, score.toFixed(2), el("span", { class: "muted", style: { fontWeight: 500 } }, "/ 5")) : el("span", { class: "muted" }, "—")),
      el("td", { class: "hide-sm hide-md muted" }, shortDate(i.updated_at || i.created_at)),
      el("td", { class: "right" }, el("a", { class: "btn btn-sm", href, "data-link": "" }, actionLabel(i))));
  }

  const blocks = [head];
  if (items.some((i) => i.demo)) blocks.push(el("p", { class: "demo-note" }, el("span", { class: "demo-tag" }, "Eval persona"),
    "Rows marked like this are the synthetic eval transcripts loaded by scripts/seed_demo.py, not real candidates."));
  if (!scoredOnly) blocks.push(statStrip(items));
  blocks.push(scoredOnly ? table : el("div", { class: "grid-main-side overview-grid" }, table, activity(items)));
  view.replaceChildren(el("div", { class: "stack" }, blocks));
  draw();

  // Keep statuses fresh while something is moving (prep, live call, scoring).
  const poll = setInterval(async () => {
    if (!items.some((i) => ["prepping", "in_progress", "completed", "rejected"].includes(i.status))) return;
    try { items = await api("/api/interviews"); draw(); } catch { /* retry next tick */ }
  }, 4000);
  return () => clearInterval(poll);
}

function defaultTab(i) {
  if (i.status === "awaiting_review") return "/plan";
  if (i.status === "in_progress") return "/live";
  if (i.has_scorecard) return "/scorecard";
  return "";
}
function actionLabel(i) {
  return { awaiting_review: "Review plan", in_progress: "Monitor", approved: "Share link", failed: "See error" }[i.status]
    || (i.has_scorecard ? "Scorecard" : "Open");
}

function statStrip(items) {
  const review = items.filter((i) => i.status === "awaiting_review").length;
  const ready = items.filter((i) => i.status === "approved").length;
  const done = items.filter((i) => i.has_scorecard);
  const borderline = done.filter((i) => i.recommendation === "borderline").length;
  const stat = (label, value, note) => el("div", { class: "stat" }, el("span", { class: "label" }, label), el("span", { class: "value" }, value), el("span", { class: "note" }, note));
  return el("section", { class: "stat-strip", "aria-label": "Summary" },
    stat("Candidates", items.length, roleCount(items)),
    stat("Plans to review", review, review ? "Waiting for your approval" : "You're all caught up"),
    stat("Ready to interview", ready, "Approved, link not used yet"),
    stat("Scored", done.length, borderline ? `${borderline} borderline: worth a closer read` : "With evidence-linked scorecards"));
}

function roleCount(items) {
  const n = new Set(items.map((i) => i.role).filter(Boolean)).size;
  return n ? `For ${n} role${n === 1 ? "" : "s"}` : "No roles yet";
}

function activity(items) {
  const events = [];
  for (const i of items) {
    const name = i.candidate_name || i.interview_id;
    const link = `/recruiter/interviews/${i.interview_id}`;
    if (i.status === "scored" || i.has_scorecard) events.push({ at: i.updated_at, text: `${recLabel(i.recommendation)} · ${(i.overall_score ?? 0).toFixed(2)}`, title: "Scored", name, link: `${link}/scorecard` });
    else if (i.status === "in_progress") events.push({ at: i.updated_at, title: "Interview live now", name, link: `${link}/live` });
    else if (i.status === "awaiting_review") events.push({ at: i.updated_at, title: "Plan ready for review", name, link: `${link}/plan` });
    else if (i.status === "approved") events.push({ at: i.updated_at, title: "Plan approved", name, link });
    else if (i.status === "failed") events.push({ at: i.updated_at, title: "Prep failed", name, link });
    events.push({ at: i.created_at, title: "Interview created", name, link });
  }
  events.sort((a, b) => (b.at || "").localeCompare(a.at || ""));
  const list = events.slice(0, 8);
  return el("section", { class: "sheet", "aria-labelledby": "act-title" },
    el("div", { class: "sheet-head" }, el("h2", { id: "act-title" }, "Recent activity")),
    list.length ? el("ul", { class: "activity" }, list.map((e) => el("li", {}, el("span", { class: "pip", "aria-hidden": "true" }),
      el("div", {}, el("b", {}, e.title), " · ", el("a", { href: e.link, "data-link": "" }, e.name), e.text ? el("div", { class: "muted", style: { fontSize: "13.5px" } }, e.text) : null),
      el("span", { class: "when" }, relTime(e.at)))))
      : el("p", { class: "empty" }, "Nothing has happened yet."));
}
const recLabel = (r) => ({ hire: "Hire", borderline: "Borderline", no_hire: "No hire" }[r] || "Scored");

function exportCsv(items) {
  const cols = ["interview_id", "candidate_name", "role", "status", "recommendation", "overall_score", "created_at", "updated_at", "demo"];
  const esc = (v) => {
    let s = v == null ? "" : String(v);
    if (/^[=+\-@]/.test(s)) s = `'${s}`;            // no spreadsheet formulas from candidate-supplied text
    return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  const csv = [cols.join(","), ...items.map((i) => cols.map((c) => esc(i[c])).join(","))].join("\n");
  const a = el("a", { href: URL.createObjectURL(new Blob([csv], { type: "text/csv" })), download: `firstround-candidates-${new Date().toISOString().slice(0, 10)}.csv` });
  document.body.append(a); a.click(); a.remove();
}

export { STATUS };
