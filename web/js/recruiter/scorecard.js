// Scorecard with clickable evidence, and the full transcript.
// The signature: every verified quote is a footnote that jumps to (and highlights) the transcript moment.
import { api, el, svg, toast, recBadge, segs, clock, duration, shortDate } from "/static/js/ui.js";
import { loadArtifact } from "/static/js/recruiter/detail.js";

const REVIEW_CONFIDENCE = 0.6;
const GROUPS = [
  ["Technical skills", /tech|depth|code|python|rag|llm|ml|api|data|engineer|tool|langchain|langgraph|stack/i],
  ["Problem solving", /problem|debug|decompos|reason|design|architect|trade/i],
  ["Delivery", /ship|deliver|own|product|impact|execution|collab/i],
  ["Communication", /communicat|explain|clarity/i],
];
const groupOf = (name) => (GROUPS.find(([, re]) => re.test(name)) || ["Other competencies"])[0];
const NODE_LABEL = {
  intro: "Intro", resume_probe: "Experience", jd_fit: "Role fundamentals", github_deepdive: "GitHub code", scenario: "Scenario",
  follow_up: "Follow-up", verify_claim: "Bluff check", recovery: "Recovery", raise_difficulty: "Harder question",
  candidate_questions: "Candidate's question", candidate_qs: "Candidate's question", recruiter_question: "Recruiter's question", wrap_up: "Wrap-up",
};
const norm = (s) => (s || "").toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();

function findTurn(turns, quote) {
  const q = norm(quote);
  if (!q) return -1;
  return turns.findIndex((t) => t.speaker === "candidate" && norm(t.text).includes(q));
}

// Transcript panel shared by the scorecard and the Transcript tab.
function transcriptView(transcript, { highlight = new Map() } = {}) {
  const turns = transcript?.turns || [];
  const list = el("div", { class: "transcript" });
  let showRoute = false;
  const draw = () => {
    list.replaceChildren(...turns.flatMap((t, i) => {
      const who = t.speaker === "agent" ? "Alex (AI)" : "Candidate";
      const tag = t.speaker === "agent" && NODE_LABEL[t.node] && ["follow_up", "verify_claim", "recovery", "raise_difficulty", "recruiter_question"].includes(t.node)
        ? el("span", { class: "tag" }, NODE_LABEL[t.node]) : null;
      const out = [];
      if (showRoute && t.speaker === "agent") out.push(el("div", { class: "route-step" }, `node: ${t.node || "?"}${t.question_id ? ` · ${t.question_id}` : ""}${t.latency_ms != null ? ` · responded in ${t.latency_ms} ms` : ""}`));
      const fns = highlight.get(i);
      out.push(el("div", { class: `turn ${t.speaker}`, id: `turn-${i}` },
        el("span", { class: "t-time" }, clock(t.timestamp_ms)),
        el("div", {}, el("div", { class: "t-who" }, who, tag, t.interrupted ? el("span", { class: "tag cut" }, "Interrupted") : null,
          fns ? el("span", { class: "fn" }, fns.join(", ")) : null),
          el("p", { class: "t-text" }, t.text))));
      return out;
    }));
  };
  const toggle = el("label", { class: "switch" }, el("input", { type: "checkbox", onchange: (e) => { showRoute = e.target.checked; draw(); } }), "Show routing steps");
  draw();
  return { list, toggle, count: turns.length };
}

function flashTurn(container, index) {
  const node = container.querySelector(`#turn-${index}`);
  if (!node) return;
  node.scrollIntoView({ behavior: "smooth", block: "center" });
  node.classList.remove("flash");
  void node.offsetWidth;
  node.classList.add("flash");
}

export async function renderScorecard(body, id, data, reload) {
  const [card, transcript, plan] = await Promise.all(["scorecard.json", "transcript.json", "question_plan.json"].map((n) => loadArtifact(id, n)));
  if (!card) { body.replaceChildren(el("p", { class: "sheet empty" }, "No scorecard yet.")); return; }
  const turns = transcript?.turns || [];

  // Footnotes: one per competency with a quote found in the transcript.
  const highlight = new Map();
  const comps = card.competencies.map((c, n) => {
    const turn = findTurn(turns, c.evidence_quote);
    if (turn >= 0) highlight.set(turn, [...(highlight.get(turn) || []), n + 1]);
    return { ...c, n: n + 1, turn };
  });
  const tv = transcriptView(transcript, { highlight });
  const tPanel = el("aside", { class: "sheet sc-transcript", "aria-labelledby": "tr-title" },
    el("div", { class: "sheet-head" }, el("h2", { id: "tr-title" }, "Transcript"), el("span", { class: "spacer" }), tv.toggle), tv.list);

  const evidenced = comps.filter((c) => c.turn >= 0).length;
  const planned = [...new Set((plan?.questions || []).map((q) => q.competency))];
  const scoredNames = new Set(comps.map((c) => c.name.toLowerCase()));
  const notAssessed = planned.filter((p) => !scoredNames.has(p.toLowerCase()));

  const rescore = async (scorer) => {
    try { toast(scorer === "llm" ? "Re-scoring with Gemini…" : "Re-scoring with the offline baseline…"); await api(`/api/interviews/${encodeURIComponent(id)}/score?scorer=${scorer}`, { method: "POST" }); await reload(); toast("Scorecard updated"); }
    catch (err) { toast(err.message, { error: true, ms: 8000 }); }
  };
  const hasReport = data.artifacts.includes("report.pdf");

  const hero = el("section", { class: "sheet sheet-pad stack", "aria-labelledby": "score-title" },
    el("div", { class: "score-hero" },
      el("div", {}, el("h2", { id: "score-title", class: "sr-only" }, "Overall score"),
        el("div", { class: "big-score" }, card.overall_score.toFixed(2), el("small", {}, " / 5"))),
      el("div", { class: "stack", style: { gap: "var(--s3)" } },
        el("div", { class: "btn-group" }, recBadge(card.recommendation),
          el("span", { class: "muted", style: { fontSize: "14px" } }, `Confidence ${card.confidence.toFixed(2)} · ${evidenced} of ${comps.length} competencies quoted in the transcript · hire at 3.8 or above, no hire below 2.8`)),
        el("p", {}, card.recommendation_reasoning),
        el("p", { class: "muted", style: { fontSize: "14px" } },
          `${shortDate(card.interview_date)} · ${duration(card.duration_seconds)} · ${card.github_grounded_questions_asked} GitHub-grounded questions asked · scored by ${card.scorer?.startsWith("baseline") ? "the offline baseline" : card.scorer || "the scorer"}`))),
    el("div", { class: "legend", "aria-label": "Evidence legend" },
      el("span", {}, el("i", { class: "lg-verified" }), "Verified quote: found word for word"),
      el("span", {}, el("i", { class: "lg-ai" }), "AI reasoning"),
      el("span", {}, el("i", { class: "lg-review" }), `Needs review: confidence under ${REVIEW_CONFIDENCE} or a flag`)),
    el("div", { class: "btn-group" },
      hasReport ? el("a", { class: "btn btn-primary btn-sm", href: `/api/interviews/${id}/artifacts/report.pdf`, target: "_blank" }, svg("download"), "Download report.pdf") : null,
      el("button", { class: "btn btn-sm", onclick: () => rescore("llm") }, "Re-score with Gemini"),
      el("button", { class: "btn btn-quiet btn-sm", onclick: () => rescore("baseline") }, "Re-score offline")));

  const byGroup = new Map();
  for (const c of comps) { const g = groupOf(c.name); byGroup.set(g, [...(byGroup.get(g) || []), c]); }
  const compSection = el("section", { class: "sheet", "aria-labelledby": "comp-title" },
    el("div", { class: "sheet-head" }, el("h2", { id: "comp-title" }, "Competencies"), el("span", { class: "muted", style: { fontSize: "13.5px" } }, "Select a quote to see it in the transcript")),
    [...byGroup].map(([g, cs]) => el("div", { class: "comp-group" }, el("h3", {}, g), cs.map((c) => competency(c)))));

  function competency(c) {
    const review = c.confidence < REVIEW_CONFIDENCE;
    const found = c.turn >= 0;
    const quote = found
      ? el("button", { class: "quote said", type: "button", "aria-label": `Show quote ${c.n} in the transcript at ${clock(turns[c.turn].timestamp_ms)}`, onclick: () => flashTurn(tPanel, c.turn) },
        "“", el("mark", {}, c.evidence_quote), "”", el("sup", {}, c.n))
      : el("p", { class: "said", style: { color: "var(--ink-2)" } }, `“${c.evidence_quote}”`);
    return el("div", { class: "comp" },
      el("div", { class: "comp-head" }, el("h4", {}, c.name), segs(c.score), el("span", { class: "meta" }, `${c.score}/5 · confidence ${c.confidence.toFixed(2)}`)),
      el("div", {}, quote,
        found ? el("div", { class: "quote-meta" }, svg("check"), `Verified · ${clock(turns[c.turn].timestamp_ms)}`)
          : el("div", { class: "quote-meta", style: { color: "var(--warning-ink)" } }, svg("alert"), "Not found word for word in this transcript")),
      c.reasoning ? el("div", { class: "reasoning" }, el("b", {}, "AI reasoning: "), c.reasoning) : null,
      review || !found ? el("div", { class: "needs-review" }, svg("alert"),
        el("span", {}, !found ? "Needs review: the quote could not be matched to a candidate turn." : `Needs review: confidence ${c.confidence.toFixed(2)} is below ${REVIEW_CONFIDENCE}. Read this answer in the transcript before relying on the score.`)) : null);
  }

  const extras = [];
  extras.push(el("section", { class: "sheet sheet-pad stack", "aria-labelledby": "na-title" }, el("h2", { id: "na-title", style: { fontSize: "17px" } }, "Not assessed"),
    notAssessed.length
      ? el("div", {}, el("p", { class: "muted" }, "These competencies were in the plan but had no usable quote, so they get no score rather than a low one:"),
        el("ul", { class: "list-plain", style: { marginTop: "var(--s2)" } }, notAssessed.map((n) => el("li", {}, n))))
      : el("p", { class: "muted" }, "None. Every competency in the plan had at least one verbatim quote. When evidence is missing, the competency appears here instead of getting a low score.")));
  if (card.strengths?.length || card.concerns?.length) extras.push(el("section", { class: "sheet sheet-pad grid-2" },
    el("div", {}, el("h2", { style: { fontSize: "17px", marginBottom: "var(--s2)" } }, "Strengths"), card.strengths.length ? el("ul", { class: "list-plain" }, card.strengths.map((s) => el("li", {}, s))) : el("p", { class: "muted" }, "None listed.")),
    el("div", {}, el("h2", { style: { fontSize: "17px", marginBottom: "var(--s2)" } }, "Concerns"), card.concerns.length ? el("ul", { class: "list-plain" }, card.concerns.map((s) => el("li", {}, s))) : el("p", { class: "muted" }, "None listed."))));
  if (card.guardrail_flags?.length) extras.push(el("div", { class: "needs-review" }, svg("alert"),
    el("div", {}, el("b", {}, "Guardrail flags. "), card.guardrail_flags.join(" · "))));
  const fb = data.meta.candidate_feedback;
  if (fb) extras.push(el("p", { class: "muted", style: { fontSize: "14px" } }, `Candidate rated the interview experience ${fb.rating}/5${fb.comment ? `: “${fb.comment}”` : "."} (Not used in scoring.)`));

  body.replaceChildren(el("div", { class: "sc-layout" }, el("div", { class: "stack" }, hero, compSection, ...extras), tPanel));
}

export async function renderTranscriptTab(body, id) {
  const transcript = await loadArtifact(id, "transcript.json");
  if (!transcript) { body.replaceChildren(el("p", { class: "sheet empty" }, "No transcript yet.")); return; }
  const tv = transcriptView(transcript);
  const interruptions = transcript.turns.filter((t) => t.interrupted).length;
  body.replaceChildren(el("section", { class: "sheet", "aria-labelledby": "full-tr" },
    el("div", { class: "sheet-head" }, el("h2", { id: "full-tr" }, "Full transcript"),
      el("span", { class: "muted", style: { fontSize: "13.5px" } }, `${tv.count} turns · ${interruptions} interruption${interruptions === 1 ? "" : "s"}${transcript.started_at ? ` · started ${shortDate(transcript.started_at)}` : ""}`),
      el("span", { class: "spacer" }), tv.toggle,
      el("a", { class: "btn btn-sm", href: `/api/interviews/${id}/artifacts/transcript.json`, target: "_blank" }, svg("download"), "transcript.json")),
    el("div", { style: { padding: "var(--s2)" } }, tv.list)));
}
