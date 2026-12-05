// Interview detail: header, candidate link, tabs (Plan review · Candidate profile · Live monitor · Scorecard · Transcript).
import { api, postJSON, el, svg, toast, confirmDialog, statusBadge, recBadge, initials, shortDate, sourceChip, SOURCE_LABEL } from "/static/js/ui.js";
import { navigate } from "/static/js/recruiter/app.js";
import { renderMonitor } from "/static/js/recruiter/monitor.js";
import { renderScorecard, renderTranscriptTab } from "/static/js/recruiter/scorecard.js";

const MOVING = ["prepping", "rejected", "in_progress", "completed"];

export async function loadArtifact(id, name) {
  try { return await api(`/api/interviews/${encodeURIComponent(id)}/artifacts/${name}`); } catch { return null; }
}

export async function renderDetail(view, id, tab) {
  let data = await api(`/api/interviews/${encodeURIComponent(id)}`);
  let tabCleanup = null, dirty = false, stopped = false;
  const has = (name) => data.artifacts.includes(name);

  const tabsFor = () => {
    const t = [{ id: "plan", label: data.meta.status === "awaiting_review" ? "Plan review" : "Question plan" }];
    if (has("resume.json")) t.push({ id: "profile", label: "Candidate profile" });
    if (data.meta.status === "in_progress" || data.meta.room) t.push({ id: "live", label: "Live monitor" });
    if (has("scorecard.json")) t.push({ id: "scorecard", label: "Scorecard" });
    if (has("transcript.json")) t.push({ id: "transcript", label: "Transcript" });
    return t;
  };
  const pickDefault = () => {
    const s = data.meta.status;
    if (s === "in_progress") return "live";
    if (has("scorecard.json")) return "scorecard";
    return "plan";
  };

  async function draw() {
    if (typeof tabCleanup === "function") { await tabCleanup(); tabCleanup = null; }
    const tabs = tabsFor();
    if (!tabs.some((t) => t.id === tab)) tab = pickDefault();
    const body = el("div");
    view.replaceChildren(el("div", {},
      el("div", { class: "crumbs" }, el("a", { href: "/recruiter", "data-link": "" }, "Overview"), ` / ${data.meta.candidate_name || id}`),
      header(data),
      linkPanel(data),
      el("nav", { class: "tabs detail-tabs", role: "tablist", "aria-label": "Interview sections" },
        tabs.map((t) => el("a", { role: "tab", href: `/recruiter/interviews/${id}/${t.id}`, "data-link": "", "aria-selected": String(t.id === tab) }, t.label))),
      body));
    dirty = false;
    tabCleanup = await renderTab(body);
  }

  async function renderTab(body) {
    if (tab === "plan") return planTab(body, data, id, { setDirty: (v) => { dirty = v; }, reload });
    if (tab === "profile") return profileTab(body, id);
    if (tab === "live") return renderMonitor(body, id, data.meta);
    if (tab === "scorecard") return renderScorecard(body, id, data, reload);
    if (tab === "transcript") return renderTranscriptTab(body, id);
  }

  async function reload() {
    data = await api(`/api/interviews/${encodeURIComponent(id)}`);
    await draw();
  }

  await draw();
  if (location.pathname.split("/").length < 5) history.replaceState({}, "", `/recruiter/interviews/${id}/${tab}`);

  // Poll while something is changing; never redraw under an edit in progress or a monitored call.
  const poll = setInterval(async () => {
    if (stopped || !MOVING.includes(data.meta.status)) return;
    try {
      const next = await api(`/api/interviews/${encodeURIComponent(id)}`);
      const changed = next.meta.status !== data.meta.status || next.artifacts.length !== data.artifacts.length || !!next.review !== !!data.review;
      data = next;
      if (changed && !dirty && tab !== "live") await draw();
    } catch { /* retry */ }
  }, 3000);
  return async () => { stopped = true; clearInterval(poll); if (typeof tabCleanup === "function") await tabCleanup(); };
}

// ------------------------------------------------------------------ header + link
function header(data) {
  const m = data.meta;
  return el("header", { class: "detail-head" },
    el("div", { class: "avatar-initials", "aria-hidden": "true" }, initials(m.candidate_name)),
    el("div", {}, el("h1", {}, m.candidate_name || "New candidate"),
      el("div", { class: "meta" }, m.role || "Role pending", el("span", { "aria-hidden": "true" }, "·"), `Created ${shortDate(m.created_at)}`,
        m.demo ? el("span", { class: "demo-tag" }, "Eval persona") : null)),
    el("span", { class: "spacer" }),
    m.recommendation ? recBadge(m.recommendation) : null,
    statusBadge(m.status));
}

function linkPanel(data) {
  const m = data.meta;
  if (!["approved", "in_progress", "completed", "scored"].includes(m.status) || m.demo) return null;
  const url = `${location.origin}/interview/${m.interview_id}`;
  const lat = m.latency;
  return el("section", { class: "sheet sheet-pad", style: { marginTop: "var(--s5)", display: "grid", gap: "var(--s3)" } },
    el("div", { class: "eyebrow" }, m.status === "approved" ? "Send this link to the candidate" : "Candidate link"),
    el("div", { class: "link-row" }, el("input", { class: "input", type: "text", value: url, readonly: true, "aria-label": "Candidate interview link" }),
      el("button", { class: "btn btn-sm", onclick: () => navigator.clipboard.writeText(url).then(() => toast("Link copied")) }, svg("copy"), "Copy"),
      el("a", { class: "btn btn-sm", href: url, target: "_blank", rel: "noopener" }, svg("external"), "Open")),
    lat?.turns_measured ? el("p", { class: "muted", style: { fontSize: "13.5px" } },
      `Measured response time (candidate stops → interviewer starts): median ${lat.p50_ms} ms, 90th percentile ${lat.p90_ms} ms over ${lat.turns_measured} turns · ${lat.interruptions ?? 0} interruptions`) : null);
}

// ------------------------------------------------------------------ plan tab
async function planTab(body, data, id, { setDirty, reload }) {
  const m = data.meta;
  if (m.status === "failed") {
    body.replaceChildren(el("div", { class: "alert", role: "alert" }, svg("alert"),
      el("div", {}, el("b", {}, "Preparation failed. "), m.error || "Unknown error. Check the server log.")));
    return;
  }
  if (m.status === "prepping" || m.status === "rejected" || (!data.review && !data.plan)) {
    body.replaceChildren(prepProgress(data));
    return;
  }
  const gap = await loadArtifact(id, "gap_analysis.json");
  if (data.review) return reviewEditor(body, data, id, gap, { setDirty, reload });
  body.replaceChildren(el("div", { class: "grid-main-side" }, approvedPlan(data.plan), gapPanel(gap)));
}

function prepProgress(data) {
  const has = (n) => data.artifacts.includes(n);
  const steps = [
    ["Reading the job description", has("jd.json")],
    ["Parsing the resume", has("resume.json")],
    ["Reviewing the candidate's GitHub code", has("github.json")],
    ["Comparing skills with the job", has("gap_analysis.json")],
    ["Drafting and checking 12 questions", !!data.review],
  ];
  const now = steps.findIndex(([, done]) => !done);
  return el("section", { class: "sheet sheet-pad stack", "aria-live": "polite" },
    el("div", {}, el("h2", {}, data.meta.status === "rejected" ? "Regenerating the plan with your note" : "Preparing the interview"),
      el("p", { class: "muted" }, "This usually takes about a minute. The page updates on its own.")),
    el("ol", { class: "prep-steps" }, steps.map(([label, done], i) =>
      el("li", { class: done ? "done" : i === now ? "now" : "" }, el("span", { class: "mark", "aria-hidden": "true" }, done ? svg("check") : null),
        label, el("span", { class: "sr-only" }, done ? " (done)" : i === now ? " (in progress)" : " (waiting)")))));
}

function gapEntryFor(q, gap) {
  if (!gap?.entries) return null;
  const hay = `${q.text} ${q.competency} ${q.evidence_sought || ""}`.toLowerCase();
  return gap.entries.find((e) => e.requirement.toLowerCase().split(/[^a-z0-9+#.]+/).filter((w) => w.length > 3).some((w) => hay.includes(w))) || null;
}

const GAP = {
  verified: { label: "Verified", icon: "check" },
  claimed_only: { label: "Claimed only", icon: "alert" },
  github_only: { label: "Only in GitHub", icon: "code" },
  missing: { label: "Missing", icon: "x" },
};
function gapState(status) {
  const g = GAP[status] || { label: status, icon: "dot" };
  return el("span", { class: `gap-state gap-${status}` }, svg(g.icon), g.label);
}
function gapPanel(gap) {
  if (!gap?.entries?.length) return el("aside", { class: "sheet sheet-pad muted" }, "No skills-gap analysis for this interview.");
  const order = ["missing", "claimed_only", "github_only", "verified"];
  const entries = [...gap.entries].sort((a, b) => order.indexOf(a.status) - order.indexOf(b.status));
  return el("aside", { class: "sheet", "aria-labelledby": "gap-title" },
    el("div", { class: "sheet-head" }, el("h2", { id: "gap-title" }, "Skills gap"),
      el("span", { class: "muted", style: { fontSize: "13px" } }, "Job requirement vs resume vs GitHub")),
    el("div", { class: "sheet-body", style: { paddingBlock: "var(--s2)" } }, el("ul", { class: "gap-list" },
      entries.map((e) => el("li", {}, el("span", {}, e.requirement), gapState(e.status))))));
}

function approvedPlan(plan) {
  return el("section", { class: "sheet", "aria-labelledby": "plan-title" },
    el("div", { class: "sheet-head" }, el("h2", { id: "plan-title" }, "Approved plan"),
      el("span", { class: "badge badge-success" }, svg("check"), "Approved by a recruiter"),
      el("span", { class: "spacer" }),
      el("span", { class: "muted", style: { fontSize: "13.5px" } }, `${plan.questions.length} questions · ${plan.github_grounded_count} from GitHub code`)),
    plan.edits_made?.length ? el("div", { class: "alert alert-info", style: { margin: "var(--s4) var(--s5) 0" } },
      el("div", {}, el("b", {}, "Recruiter edits: "), plan.edits_made.join(" · "))) : null,
    el("ol", { class: "qlist" }, plan.questions.map((q, i) => el("li", { class: "qitem", style: { gridTemplateColumns: "44px minmax(0,1fr)" } },
      el("span", { class: "qnum", style: { paddingTop: "2px" } }, `Q${i + 1}`),
      el("div", { class: "qbody" }, el("p", { class: "said" }, q.text),
        el("div", { class: "qmeta" }, sourceChip(q.source), el("span", {}, q.competency), "·", el("span", {}, q.difficulty)),
        q.cited_snippet ? el("pre", { class: "code-block" }, q.cited_snippet) : null)))));
}

function reviewEditor(body, data, id, gap, { setDirty, reload }) {
  const review = data.review;
  const checks = Object.fromEntries((review.grounding_checks || []).map((c) => [c.question_id, c]));
  const list = el("ol", { class: "qlist", "aria-label": "Questions, in the order they will be asked" });
  const markDirty = () => setDirty(true);
  const renumber = () => [...list.children].forEach((li, i) => { li.querySelector(".qnum").textContent = `Q${i + 1}`; });

  function item(q) {
    const text = el("textarea", { class: "input", rows: 2, "aria-label": "Question text" });
    text.value = q.text;
    text.addEventListener("input", markDirty);
    const diff = el("select", { class: "input", "aria-label": "Difficulty", onchange: markDirty },
      ["easy", "medium", "hard"].map((d) => el("option", { value: d, selected: d === q.difficulty }, d[0].toUpperCase() + d.slice(1))));
    const check = checks[q.id];
    const ground = q.source === "github"
      ? (check ? el("span", { class: `ground ${check.grounded ? "ok" : "bad"}`, title: check.reason }, svg(check.grounded ? "check" : "alert"), check.grounded ? "Code verified in repo" : "Not verified")
        : el("span", { class: "ground" }, "Grounding not checked"))
      : null;
    const entry = gapEntryFor(q, gap);
    const why = el("details", { class: "why-q" }, el("summary", {}, "Why this question"),
      el("dl", {},
        q.evidence_sought ? [el("dt", {}, "Listening for"), el("dd", {}, q.evidence_sought)] : null,
        q.follow_up_triggers?.length ? [el("dt", {}, "Follows up if"), el("dd", {}, q.follow_up_triggers.join("; "))] : null,
        [el("dt", {}, "Source"), el("dd", {}, `${SOURCE_LABEL[q.source] || q.source}: ${q.source_reference}`)],
        entry ? [el("dt", {}, "Skills gap"), el("dd", {}, `${entry.requirement}: `, gapState(entry.status))] : null));
    const up = el("button", { type: "button", "aria-label": "Move question up" }, svg("up"));
    const down = el("button", { type: "button", "aria-label": "Move question down" }, svg("down"));
    const li = el("li", { class: "qitem", draggable: "true" },
      el("div", { class: "grip" }, up, el("span", { class: "handle", title: "Drag to reorder", "aria-hidden": "true" }, svg("grip")), down),
      el("span", { class: "qnum" }),
      el("div", { class: "qbody" }, text,
        el("div", { class: "qmeta" }, sourceChip(q.source), el("span", {}, q.competency), diff, ground,
          el("button", { type: "button", class: "btn btn-quiet btn-sm remove", onclick: () => { li.remove(); renumber(); markDirty(); } }, "Remove")),
        q.cited_snippet ? el("div", {}, el("div", { class: "code-path" }, svg("code", 14), q.source_reference), el("pre", { class: "code-block", style: { marginTop: "6px" } }, q.cited_snippet)) : null,
        why));
    const move = (dir) => {
      const sib = dir < 0 ? li.previousElementSibling : li.nextElementSibling;
      if (!sib) return;
      dir < 0 ? sib.before(li) : sib.after(li);
      renumber(); markDirty();
      (dir < 0 ? up : down).focus();
    };
    up.addEventListener("click", () => move(-1));
    down.addEventListener("click", () => move(1));
    li.addEventListener("dragstart", (e) => { li.classList.add("dragging"); e.dataTransfer.effectAllowed = "move"; });
    li.addEventListener("dragend", () => { li.classList.remove("dragging"); list.querySelectorAll(".drop-above").forEach((n) => n.classList.remove("drop-above")); renumber(); });
    li.addEventListener("dragover", (e) => {
      e.preventDefault();
      const dragging = list.querySelector(".dragging");
      if (!dragging || dragging === li) return;
      const after = e.clientY > li.getBoundingClientRect().top + li.offsetHeight / 2;
      after ? li.after(dragging) : li.before(dragging);
      markDirty();
    });
    li._value = () => ({ ...q, text: text.value.trim(), difficulty: diff.value });
    return li;
  }

  list.append(...review.questions.map(item));
  renumber();

  const addBtn = el("button", { type: "button", class: "btn btn-sm", onclick: () => {
    const li = item({ id: "", text: "", competency: "General", source: "jd", source_reference: "added by recruiter", difficulty: "medium" });
    list.append(li); renumber(); markDirty(); li.querySelector("textarea").focus();
  } }, svg("plus"), "Add a question");

  async function decide(action) {
    let note = "";
    if (action === "reject") {
      note = await confirmDialog({ title: "Reject and regenerate the plan?", body: "Tell the planner what to change. It drafts a new plan using your note, and you review it again.",
        confirm: "Reject and regenerate", danger: true, input: { label: "Note for the planner", placeholder: "e.g. Too many resume questions; ask more about their LangGraph code.", required: true } });
      if (note == null) return;
    }
    const payload = { action, note };
    if (action === "edit") payload.questions = [...list.children].map((li) => li._value()).filter((q) => q.text);
    buttons.forEach((b) => { b.disabled = true; });
    try {
      const res = await postJSON(`/api/interviews/${encodeURIComponent(id)}/review`, payload);
      if (res.review?.error) { toast(res.review.error, { error: true, ms: 8000 }); buttons.forEach((b) => { b.disabled = false; }); return; }
      setDirty(false);
      toast(action === "reject" ? "Rejected. Drafting a new plan with your note." : "Plan approved. The candidate link is ready to send.");
      await reload();
    } catch (err) {
      toast(err.message, { error: true, ms: 8000 });
      buttons.forEach((b) => { b.disabled = false; });
    }
  }
  const approve = el("button", { class: "btn btn-primary", onclick: () => decide("approve") }, svg("check"), "Approve as is");
  const save = el("button", { class: "btn btn-secondary", onclick: () => decide("edit") }, "Save edits and approve");
  const reject = el("button", { class: "btn btn-danger reject", onclick: () => decide("reject") }, "Reject with a note");
  const buttons = [approve, save, reject];

  const grounded = review.github_grounded_count;
  body.replaceChildren(el("div", { class: "grid-main-side" },
    el("section", { class: "sheet", "aria-labelledby": "review-title" },
      el("div", { class: "sheet-head" }, el("h2", { id: "review-title" }, "Review the question plan"),
        el("span", { class: `badge ${grounded >= 3 ? "badge-success" : "badge-warning"}` }, svg(grounded >= 3 ? "check" : "alert"), `${grounded} questions from GitHub code`),
        el("span", { class: "spacer" }), el("span", { class: "muted", style: { fontSize: "13.5px" } }, "Drag or use the arrows to reorder")),
      review.error ? el("div", { class: "alert", style: { margin: "var(--s4) var(--s5) 0" }, role: "alert" }, svg("alert"), review.error) : null,
      review.issues?.length ? el("div", { class: "alert alert-warning", style: { margin: "var(--s4) var(--s5) 0" } }, svg("alert"),
        el("div", {}, el("b", {}, "Validator notes: "), review.issues.join(" · "))) : null,
      list,
      el("div", { style: { padding: "var(--s4) var(--s5)" } }, addBtn),
      el("div", { class: "review-bar" }, approve, save, reject)),
    el("div", { class: "stack" }, gapPanel(gap),
      el("aside", { class: "quiet-panel", style: { fontSize: "14px" } },
        el("b", {}, "Nothing runs until you decide. "), "Approving opens the candidate link. Edits pass the banned-question guardrail before they are saved."))));
}

// ------------------------------------------------------------------ profile tab
async function profileTab(body, id) {
  const [resume, github, gap] = await Promise.all(["resume.json", "github.json", "gap_analysis.json"].map((n) => loadArtifact(id, n)));
  const blocks = [];
  if (resume) {
    blocks.push(el("section", { class: "sheet", "aria-labelledby": "cv-title" },
      el("div", { class: "sheet-head" }, el("h2", { id: "cv-title" }, "Resume"), el("span", { class: "muted", style: { fontSize: "13.5px" } }, "Parsed from the uploaded file")),
      el("div", { class: "sheet-body stack" },
        resume.headline ? el("p", { style: { fontSize: "17px" } }, resume.headline) : null,
        el("dl", { class: "kv" },
          resume.skills?.length ? [el("dt", {}, "Skills"), el("dd", { class: "tagline" }, resume.skills.map((s) => el("span", { class: "chip" }, s)))] : null,
          resume.education?.length ? [el("dt", {}, "Education"), el("dd", {}, resume.education.join(" · "))] : null,
          resume.experience?.length ? [el("dt", {}, "Experience"), el("dd", { class: "stack", style: { gap: "var(--s2)" } },
            resume.experience.map((x) => el("div", {}, el("b", {}, x.role), x.organization ? ` · ${x.organization}` : "", x.period ? el("span", { class: "muted" }, ` · ${x.period}`) : null,
              x.description ? el("div", { class: "muted", style: { fontSize: "14px" } }, x.description) : null)))] : null,
          resume.projects?.length ? [el("dt", {}, "Projects"), el("dd", { class: "stack", style: { gap: "var(--s2)" } },
            resume.projects.map((p) => el("div", {}, el("b", {}, p.name), p.technologies?.length ? el("span", { class: "muted" }, ` · ${p.technologies.join(", ")}`) : null,
              p.description ? el("div", { class: "muted", style: { fontSize: "14px" } }, p.description) : null)))] : null,
          resume.github_url ? [el("dt", {}, "GitHub"), el("dd", {}, el("a", { href: resume.github_url, target: "_blank", rel: "noopener" }, resume.github_url))] : null))));
  }
  if (gap?.entries?.length) {
    blocks.push(el("section", { class: "sheet", "aria-labelledby": "mx-title" },
      el("div", { class: "sheet-head" }, el("h2", { id: "mx-title" }, "Claimed, verified or missing"),
        el("span", { class: "muted", style: { fontSize: "13.5px" } }, "Each job requirement checked against the resume and the code")),
      el("div", { class: "table-wrap" }, el("table", { class: "matrix" },
        el("thead", {}, el("tr", {}, el("th", {}, "Requirement"), el("th", {}, "Status"), el("th", {}, "Resume says"), el("th", {}, "GitHub shows"))),
        el("tbody", {}, gap.entries.map((e) => el("tr", {}, el("td", {}, e.requirement), el("td", {}, gapState(e.status)),
          el("td", { class: "ev" }, e.resume_evidence?.join("; ") || "—"), el("td", { class: "ev" }, e.github_evidence?.join("; ") || "—"))))))));
  }
  if (github) {
    const repos = github.repositories || [];
    blocks.push(el("section", { class: "sheet", "aria-labelledby": "gh-title" },
      el("div", { class: "sheet-head" }, el("h2", { id: "gh-title" }, "GitHub repositories reviewed"),
        github.profile_url ? el("a", { href: github.profile_url, target: "_blank", rel: "noopener", style: { fontSize: "14px" } }, `@${github.username}`) : null,
        el("span", { class: "spacer" }), el("span", { class: "muted", style: { fontSize: "13.5px" } }, `${repos.length} repositor${repos.length === 1 ? "y" : "ies"}${github.fetched_at ? ` · fetched ${shortDate(github.fetched_at)}` : ""}`)),
      github.warnings?.length ? el("div", { class: "alert alert-warning", style: { margin: "var(--s4) var(--s5) 0" } }, svg("alert"), github.warnings.join(" · ")) : null,
      repos.length ? repos.map(repoRow) : el("p", { class: "empty" }, "No public repositories were found for this candidate.")));
  }
  body.replaceChildren(blocks.length ? el("div", { class: "stack" }, blocks) : el("p", { class: "sheet empty" }, "The profile appears once the resume has been parsed."));
}

function repoRow(r) {
  const c = r.cadence || {};
  return el("div", { class: "repo" },
    el("div", { class: "repo-head" }, svg("code", 16), r.url ? el("a", { href: r.url, target: "_blank", rel: "noopener" }, r.name) : el("b", {}, r.name),
      r.mentioned_in_resume ? el("span", { class: "chip" }, "On the resume") : null,
      r.languages?.length ? el("span", { class: "muted", style: { fontSize: "13.5px" } }, r.languages.join(", ")) : null),
    r.description ? el("p", { class: "muted", style: { fontSize: "14px" } }, r.description) : null,
    el("div", { class: "repo-stats" },
      el("span", {}, el("b", {}, r.files?.length ?? 0), " files read"),
      el("span", {}, el("b", {}, c.commits_sampled ?? r.commits?.length ?? 0), " commits sampled"),
      c.active_weeks ? el("span", {}, el("b", {}, c.active_weeks), " active weeks") : null,
      c.commits_per_active_week ? el("span", {}, el("b", {}, c.commits_per_active_week.toFixed(1)), " commits per active week") : null,
      c.last_commit || r.pushed_at ? el("span", {}, "Last commit ", el("b", {}, shortDate(c.last_commit || r.pushed_at))) : null),
    r.files?.length ? el("div", { class: "repo-files" }, r.files.slice(0, 8).map((f) => el("code", {}, f.path))) : null);
}

export { navigate };
