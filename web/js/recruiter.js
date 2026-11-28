// Recruiter console: create interviews, review the plan (approve / edit / reject), monitor live, read scorecards.
import { Room, RoomEvent, Track } from "livekit-client";
import { InterviewerAvatar } from "/static/js/avatar.js";

const $ = (id) => document.getElementById(id);
let selected = null, pollId = null, monitorRoom = null, config = null;

// Safe DOM builder: text is always set with textContent.
function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (v !== false && v != null) node.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) if (c != null) node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  return node;
}
const chip = (text, cls = "") => el("span", { class: `chip ${cls}` }, el("span", { class: "dot" }), text);
function toast(text, ms = 4000) {
  const t = $("toast"); t.textContent = text; t.classList.remove("hidden");
  clearTimeout(t._t); t._t = setTimeout(() => t.classList.add("hidden"), ms);
}
async function api(path, opts = {}) {
  const res = await fetch(path, opts);
  const body = res.headers.get("content-type")?.includes("json") ? await res.json() : null;
  if (!res.ok) throw new Error(body?.detail || `${res.status} ${res.statusText}`);
  return body;
}

const STATUS = {
  prepping: ["Preparing…", ""], awaiting_review: ["Needs review", "borderline"], approved: ["Approved", "live"],
  rejected: ["Rejected", "no_hire"], in_progress: ["Live now", "live"], completed: ["Completed", ""],
  scored: ["Scored", "hire"], failed: ["Failed", "no_hire"],
};

// ---------------------------------------------------------------- list
async function refreshList() {
  const items = await api("/api/interviews");
  $("list").replaceChildren(...items.map((i) => {
    const [label, cls] = STATUS[i.status] || [i.status, ""];
    return el("button", { class: i.interview_id === selected ? "active" : "", onclick: () => select(i.interview_id) },
      el("span", { class: "name" }, i.candidate_name || i.interview_id),
      el("span", { class: "sub" }, i.role || "Role pending"),
      el("span", {}, chip(i.recommendation ? i.recommendation.replace("_", "-") : label, i.recommendation || cls)));
  }));
}

$("newForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const form = new FormData(e.target);
  if (!form.get("jd")?.size) form.delete("jd");
  try {
    const { interview_id } = await api("/api/interviews", { method: "POST", body: form });
    e.target.reset();
    toast("Preparing: parsing documents, reading GitHub, drafting questions…");
    await refreshList();
    select(interview_id);
  } catch (err) { toast(err.message); }
});

// ---------------------------------------------------------------- detail
async function select(id) {
  selected = id;
  clearInterval(pollId);
  await render();
  await refreshList();
  pollId = setInterval(async () => {
    const status = (await api(`/api/interviews/${id}`)).meta.status;
    if (["prepping", "in_progress", "completed"].includes(status) || status !== $("main").dataset.status) {
      if (!monitorRoom) await render();
      refreshList();
    }
  }, 3000);
}

async function render() {
  const data = await api(`/api/interviews/${selected}`);
  const { meta } = data;
  $("main").dataset.status = meta.status;
  const [label, cls] = STATUS[meta.status] || [meta.status, ""];
  const header = el("div", { class: "row" },
    el("div", {}, el("h2", {}, meta.candidate_name || "New candidate"), el("div", { class: "muted" }, meta.role || "", " · ", el("span", { class: "mono" }, selected))),
    el("span", { class: "spacer" }), chip(label, cls));
  const blocks = [header];

  if (meta.status === "failed") blocks.push(el("div", { class: "issues" }, `Preparation failed: ${meta.error || "unknown error"}`));
  if (meta.status === "prepping") blocks.push(el("div", { class: "card panel muted" }, "Parsing the JD and resume, reading GitHub, drafting and validating questions. This takes about a minute."));
  if (data.review) blocks.push(reviewPanel(data.review));
  if (["approved", "in_progress", "completed", "scored"].includes(meta.status)) blocks.push(linkPanel(meta));
  if (meta.status === "in_progress") blocks.push(monitorPanel());
  if (meta.status === "completed") blocks.push(el("div", { class: "card panel" }, "Interview finished. Scoring…",
    el("button", { class: "btn", onclick: () => rescore() }, "Score now")));
  if (data.artifacts.includes("scorecard.json")) blocks.push(await scorecardPanel());
  if (data.plan && !data.review && data.plan.approved_by_human) blocks.push(planSummary(data.plan));
  $("main").replaceChildren(...blocks);
}

// ---------------------------------------------------------------- review (HITL)
function reviewPanel(review) {
  const rows = review.questions.map((q) => questionEditor(q));
  const list = el("div", { style: "display:grid;gap:10px" }, rows);
  const note = el("input", { type: "text", placeholder: "Why are you rejecting? (sent to the planner)" });
  const collect = () => [...list.children].map((row) => row._value());
  const decide = async (action) => {
    const body = { action, note: note.value };
    if (action === "edit") body.questions = collect();
    if (action === "reject" && !note.value.trim()) { toast("Add a note so the planner knows what to change."); return; }
    try {
      const res = await api(`/api/interviews/${selected}/review`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
      if (res.review?.error) toast(res.review.error, 7000);
      else toast(action === "reject" ? "Rejected. Regenerating the plan with your note…" : "Plan approved. The interview link is ready.");
      render(); refreshList();
    } catch (err) { toast(err.message, 7000); }
  };
  const grounded = review.github_grounded_count;
  return el("section", { class: "card panel" },
    el("div", { class: "row" }, el("strong", {}, "Review the question plan"), el("span", { class: "spacer" }),
      chip(`${grounded} verified GitHub questions`, grounded >= 3 ? "hire" : "no_hire")),
    review.error ? el("div", { class: "issues" }, review.error) : null,
    review.issues?.length ? el("div", { class: "issues" }, el("strong", {}, "Validator notes: "), review.issues.join(" · ")) : null,
    list,
    el("button", { class: "btn", onclick: () => list.append(questionEditor({ id: "", text: "", competency: "General", source: "jd", source_reference: "added by recruiter", difficulty: "medium" })) }, "+ Add question"),
    el("div", { class: "row" },
      el("button", { class: "btn btn-primary", onclick: () => decide("approve") }, "Approve as is"),
      el("button", { class: "btn", onclick: () => decide("edit") }, "Save edits & approve"),
      el("span", { class: "spacer" }), el("div", { style: "flex:1;min-width:220px" }, note),
      el("button", { class: "btn btn-danger", onclick: () => decide("reject") }, "Reject & regenerate")));
}

function questionEditor(q) {
  const text = el("textarea", { rows: 2 }); text.value = q.text;
  const diff = el("select", {}, ["easy", "medium", "hard"].map((d) => el("option", { value: d, selected: d === q.difficulty }, d)));
  const row = el("div", { class: "q" },
    el("div", { class: "qid" }, q.id || "new"),
    el("div", { style: "display:grid;gap:8px;min-width:0" },
      text,
      el("div", { class: "meta" }, chip(q.source, `src-${q.source}`), el("span", {}, q.competency), diff,
        el("span", { class: "spacer" }), el("button", { class: "btn", style: "padding:4px 10px", onclick: () => row.remove() }, "Remove")),
      el("div", { class: "ref" }, q.source_reference),
      q.cited_snippet ? el("pre", {}, q.cited_snippet) : null));
  row._value = () => ({ ...q, text: text.value.trim(), difficulty: diff.value });
  return row;
}

function planSummary(plan) {
  return el("details", { class: "card panel" },
    el("summary", {}, `Approved plan: ${plan.questions.length} questions, ${plan.github_grounded_count} GitHub-grounded`,
      plan.edits_made.length ? ` · ${plan.edits_made.length} recruiter edits` : ""),
    plan.questions.map((q) => el("div", { class: "q" }, el("div", { class: "qid" }, q.id),
      el("div", {}, el("div", {}, q.text), el("div", { class: "meta" }, chip(q.source, `src-${q.source}`), q.difficulty, " · ", q.competency)))));
}

function linkPanel(meta) {
  const url = `${location.origin}/?interview=${selected}`;
  return el("section", { class: "card panel" },
    el("strong", {}, "Candidate link"),
    el("div", { class: "row" }, el("input", { type: "text", value: url, readonly: true, style: "flex:1" }),
      el("button", { class: "btn", onclick: () => navigator.clipboard.writeText(url).then(() => toast("Link copied")) }, "Copy"),
      el("a", { class: "btn", href: url, target: "_blank" }, "Open")),
    meta.latency?.turns_measured ? el("div", { class: "muted" },
      `Measured latency (candidate stops → AI starts): p50 ${meta.latency.p50_ms} ms, p90 ${meta.latency.p90_ms} ms over ${meta.latency.turns_measured} turns · ${meta.latency.interruptions} barge-ins`) : null);
}

// ---------------------------------------------------------------- live monitor (hidden participant)
function monitorPanel() {
  const candTile = el("div", { class: "tile" }, el("span", { class: "label chip" }, "Candidate"));
  const aiTile = el("div", { class: "tile" }, el("div", { style: "position:absolute;inset:0" }), el("span", { class: "label chip live" }, "AI interviewer"));
  const transcript = el("div", { class: "log card", style: "max-height:260px" });
  const question = el("input", { type: "text", placeholder: "Ask the AI to put a question to the candidate next…" });
  const send = (msg) => monitorRoom?.localParticipant.publishData(new TextEncoder().encode(JSON.stringify(msg)), { reliable: true, topic: "recruiter" });
  const monitorAudio = []; let avatarOut = null;
  const audioBtn = el("button", { class: "btn" }, "Unmute audio");
  audioBtn.onclick = () => {
    const unmute = audioBtn.textContent === "Unmute audio";
    if (unmute && !confirm("Only unmute on a different computer from the candidate's, or they will hear an echo. Unmute?")) return;
    monitorAudio.forEach((a) => { a.muted = !unmute; });
    audioBtn.textContent = unmute ? "Mute audio" : "Unmute audio";
  };
  const joinBtn = el("button", { class: "btn btn-primary" }, "Monitor silently");
  joinBtn.onclick = async () => {
    joinBtn.disabled = true;
    try {
      const { token, url } = await api(`/api/interviews/${selected}/monitor-token`);
      config ??= await api("/api/config");
      const avatar = new InterviewerAvatar(aiTile.firstChild);
      const ready = avatar.init(config.avatar).catch(() => null);
      monitorRoom = new Room();
      monitorRoom.on(RoomEvent.TrackSubscribed, async (track, _pub, participant) => {
        if (track.kind === Track.Kind.Video) candTile.prepend(track.attach());
        if (track.kind === Track.Kind.Audio) {
          // Muted by default: monitoring from the same computer as the candidate plays their own voice
          // back into their microphone (echo, and garbage transcripts). Unmute only on another device.
          const elx = track.attach();
          elx.muted = true;
          monitorAudio.push(elx);
          document.body.append(elx);
          const isAgent = participant.isAgent || participant.identity.startsWith("agent");
          if (isAgent) { await ready; if (avatar.ready) { avatarOut = avatar.attachAgentAudio(track.mediaStreamTrack); avatarOut.disconnect(); } }
        }
      });
      monitorRoom.on(RoomEvent.DataReceived, (payload, _p, _k, topic) => {
        if (topic === "avatar") try { avatar.cue(JSON.parse(new TextDecoder().decode(payload))); } catch { /* ignore */ }
      });
      monitorRoom.registerTextStreamHandler("lk.transcription", async (reader, info) => {
        const line = el("div", { class: "turn" }, el("div", { class: "who" }, info.identity.startsWith("candidate") ? "Candidate" : "Interviewer"), el("div"));
        transcript.append(line);
        let text = ""; for await (const chunk of reader) { text += chunk; line.lastChild.textContent = text; transcript.scrollTop = transcript.scrollHeight; }
      });
      await monitorRoom.connect(url, token);
      toast("You're in the call as a hidden observer. The candidate can't see or hear you.");
    } catch (err) { toast(err.message); joinBtn.disabled = false; }
  };
  return el("section", { class: "card panel" },
    el("div", { class: "row" }, el("strong", {}, "Live call"), el("span", { class: "spacer" }), audioBtn, joinBtn),
    el("div", { class: "muted", style: "font-size:13px" }, "Audio starts muted. Testing on one computer? Keep it muted, or you'll hear (and transcribe) yourself twice."),
    el("div", { class: "monitor" }, candTile, aiTile), transcript,
    el("div", { class: "row" }, el("div", { style: "flex:1;min-width:220px" }, question),
      el("button", { class: "btn", onclick: () => { if (question.value.trim()) { send({ type: "inject", question: question.value.trim() }); toast("Queued: the AI asks it after the current topic (if it passes the guardrail)."); question.value = ""; } } }, "Inject question"),
      el("button", { class: "btn", onclick: () => send({ type: "pause" }) }, "Pause"),
      el("button", { class: "btn", onclick: () => send({ type: "resume" }) }, "Resume"),
      el("button", { class: "btn btn-danger", onclick: () => confirm("End the interview now?") && send({ type: "end" }) }, "End interview")));
}

// ---------------------------------------------------------------- scorecard
async function rescore(scorer = "llm") {
  try { toast("Scoring…"); await api(`/api/interviews/${selected}/score?scorer=${scorer}`, { method: "POST" }); render(); refreshList(); }
  catch (err) { toast(err.message); }
}

async function scorecardPanel() {
  const card = await api(`/api/interviews/${selected}/artifacts/scorecard.json`);
  const minutes = `${Math.floor(card.duration_seconds / 60)}m ${card.duration_seconds % 60}s`;
  return el("section", { class: "card panel" },
    el("div", { class: "score-head" },
      el("div", { class: "big-score" }, card.overall_score.toFixed(2), el("span", { class: "muted", style: "font-size:18px" }, " / 5")),
      el("div", { style: "display:grid;gap:6px" },
        el("div", { class: "row" }, chip(card.recommendation.replace("_", "-").toUpperCase(), card.recommendation),
          el("span", { class: "muted" }, `confidence ${card.confidence.toFixed(2)} · ${minutes} · ${card.github_grounded_questions_asked} GitHub questions asked`)),
        el("div", { class: "muted" }, card.recommendation_reasoning))),
    card.competencies.map((c) => el("div", { class: "comp" },
      el("div", { class: "row" }, el("strong", {}, c.name), el("span", { class: "spacer" }),
        el("div", { class: "bar" }, el("i", { style: `width:${c.score * 20}%` })), el("span", { class: "mono" }, `${c.score}/5 · conf ${c.confidence.toFixed(2)}`)),
      el("blockquote", {}, `"${c.evidence_quote}"`),
      el("div", { class: "muted" }, c.reasoning))),
    card.strengths.length ? el("div", {}, el("strong", {}, "Strengths"), el("ul", {}, card.strengths.map((s) => el("li", {}, s)))) : null,
    card.concerns.length ? el("div", {}, el("strong", {}, "Concerns"), el("ul", {}, card.concerns.map((s) => el("li", {}, s)))) : null,
    card.guardrail_flags.length ? el("div", { class: "issues" }, el("strong", {}, "Guardrail flags"), el("ul", {}, card.guardrail_flags.map((s) => el("li", {}, s)))) : null,
    el("div", { class: "row" },
      el("a", { class: "btn btn-primary", href: `/api/interviews/${selected}/artifacts/report.pdf`, target: "_blank" }, "Open report.pdf"),
      el("a", { class: "btn", href: `/api/interviews/${selected}/artifacts/transcript.json`, target: "_blank" }, "transcript.json"),
      el("button", { class: "btn", onclick: () => rescore("llm") }, "Re-score (Gemini)"),
      el("button", { class: "btn", onclick: () => rescore("baseline") }, "Re-score (offline baseline)")));
}

// ---------------------------------------------------------------- boot
(async () => {
  try {
    config = await api("/api/config");
    $("health").replaceChildren(
      chip(config.gemini_configured ? "Gemini key set" : "Gemini key missing", config.gemini_configured ? "hire" : "no_hire"),
      chip(config.livekit_configured ? "LiveKit set" : "LiveKit missing", config.livekit_configured ? "hire" : "no_hire"));
  } catch { /* server down */ }
  await refreshList();
  const first = new URLSearchParams(location.search).get("interview");
  if (first) select(first);
})();
