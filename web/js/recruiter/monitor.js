// Live monitor: join the call as a HIDDEN participant (the candidate can't see or hear you),
// watch both sides, read the live transcript and the graph's routing decisions, and steer
// (inject a question, pause, resume, end) over the existing "recruiter" data topic.
import { Room, RoomEvent, Track } from "livekit-client";
import { InterviewerAvatar } from "/static/js/avatar.js";
import { api, el, svg, toast, confirmDialog, SOURCE_LABEL } from "/static/js/ui.js";
import { CONFIG } from "/static/js/recruiter/app.js";

const PHASES = { intro: "Introduction", resume_probe: "Experience", jd_fit: "Role fundamentals", github_deepdive: "GitHub code", scenario: "Scenario", candidate_qs: "Candidate's questions", wrap_up: "Wrap-up" };

export async function renderMonitor(body, id, meta) {
  if (meta.status !== "in_progress") {
    body.replaceChildren(el("div", { class: "sheet empty" }, el("h3", {}, "No call is live right now"),
      el("p", {}, meta.status === "approved" ? "The monitor opens once the candidate joins from their link." : "This interview's call has ended. The transcript and scorecard have the full record."),
      el("a", { class: "btn btn-sm", href: `/recruiter/interviews/${id}/transcript`, "data-link": "" }, "Read the transcript")));
    return;
  }

  let room = null, avatar = null, livePoll = null, seenDecisions = 0;
  const monitorAudio = [];
  const candTile = el("div", { class: "tile" }, el("span", {}, "Candidate video appears after you join"), el("span", { class: "badge label" }, "Candidate"));
  const aiHost = el("div", { class: "ai-host" });
  const aiTile = el("div", { class: "tile ai" }, aiHost, el("span", { class: "badge badge-plum label" }, "Alex · AI interviewer"));
  const log = el("div", { class: "transcript live-log", "aria-live": "off" }, el("p", { class: "muted", style: { padding: "var(--s3)" } }, "The live transcript starts when you join."));
  const stateBox = el("div", { class: "stack", style: { gap: "var(--s2)" } }, el("p", { class: "muted" }, "Waiting for the interview state…"));
  const decisions = el("div", {});
  const showRouting = el("input", { type: "checkbox", checked: true });
  showRouting.addEventListener("change", () => { decisions.hidden = !showRouting.checked; });

  const send = (msg) => room?.localParticipant.publishData(new TextEncoder().encode(JSON.stringify(msg)), { reliable: true, topic: "recruiter" });
  const question = el("input", { class: "input", type: "text", placeholder: "A question for Alex to ask after the current topic", "aria-label": "Question to inject" });
  const controls = [];
  const control = (label, cls, fn) => { const b = el("button", { class: `btn btn-sm ${cls}`, disabled: true, onclick: fn }, label); controls.push(b); return b; };
  const injectBtn = control("Inject question", "btn-secondary", () => {
    if (!question.value.trim()) { question.focus(); return; }
    send({ type: "inject", question: question.value.trim() });
    toast("Queued. Alex asks it after the current topic, if it passes the banned-question guardrail.");
    question.value = "";
  });
  const pauseBtn = control("Pause", "", () => { send({ type: "pause" }); toast("Paused. Alex tells the candidate there's a short pause."); });
  const resumeBtn = control("Resume", "", () => { send({ type: "resume" }); toast("Resumed"); });
  const endBtn = control("End interview", "btn-danger", async () => {
    if (await confirmDialog({ title: "End this interview now?", body: "Alex wraps up politely and the call ends. Scoring runs on what was said so far.", confirm: "End interview", danger: true })) send({ type: "end" });
  });
  const audioBtn = el("button", { class: "btn btn-sm", disabled: true }, svg("volume"), "Unmute audio");
  audioBtn.addEventListener("click", async () => {
    const unmute = audioBtn.textContent.includes("Unmute");
    if (unmute && !(await confirmDialog({ title: "Unmute the call audio?", body: "Only do this on a different computer from the candidate's. On the same computer their microphone picks up your speakers: they hear an echo and the transcript gets garbled.", confirm: "Unmute" }))) return;
    monitorAudio.forEach((a) => { a.muted = !unmute; });
    audioBtn.replaceChildren(svg("volume"), unmute ? "Mute audio" : "Unmute audio");
  });

  const joinBtn = el("button", { class: "btn btn-primary" }, svg("eye"), "Join silently");
  joinBtn.addEventListener("click", async () => {
    joinBtn.disabled = true;
    try {
      const { token, url } = await api(`/api/interviews/${encodeURIComponent(id)}/monitor-token`);
      avatar = new InterviewerAvatar(aiHost);
      const ready = avatar.init(CONFIG.avatar || (await api("/api/config")).avatar).catch(() => null);
      room = new Room();
      room.on(RoomEvent.TrackSubscribed, async (track, _pub, participant) => {
        if (track.kind === Track.Kind.Video) { candTile.firstChild.replaceWith(track.attach()); }
        if (track.kind === Track.Kind.Audio) {
          // Muted by default: monitoring from the candidate's own computer would feed their voice back into their mic.
          const a = track.attach(); a.muted = true; monitorAudio.push(a); document.body.append(a);
          if (participant.isAgent || participant.identity.startsWith("agent")) {
            await ready;
            if (avatar.ready) avatar.attachAgentAudio(track.mediaStreamTrack).disconnect();
          }
        }
      });
      room.on(RoomEvent.DataReceived, (payload, _p, _k, topic) => {
        if (topic === "avatar") { try { avatar.cue(JSON.parse(new TextDecoder().decode(payload))); } catch { /* ignore */ } }
      });
      const segments = new Map();
      room.registerTextStreamHandler("lk.transcription", async (reader, info) => {
        if (segments.size === 0) log.replaceChildren();
        const segId = reader.info.attributes?.["lk.segment_id"] || reader.info.id;
        let text = segments.get(segId);
        if (!text) {
          const fromCandidate = info.identity.startsWith("candidate");
          text = el("p", { class: "t-text" });
          log.append(el("div", { class: `turn ${fromCandidate ? "candidate" : "agent"}`, style: { gridTemplateColumns: "1fr" } },
            el("div", {}, el("div", { class: "t-who" }, fromCandidate ? "Candidate" : "Alex (AI)"), text)));
          segments.set(segId, text);
        }
        let s = "";
        for await (const chunk of reader) { s += chunk; text.textContent = s; log.scrollTop = log.scrollHeight; }
      });
      room.on(RoomEvent.Disconnected, () => { controls.forEach((b) => { b.disabled = true; }); toast("The call ended."); });
      await room.connect(url, token);
      controls.forEach((b) => { b.disabled = false; });
      audioBtn.disabled = false;
      joinBtn.replaceChildren(el("span", { class: "live-dot", "aria-hidden": "true" }), "Watching silently");
      toast("You're in the call as a hidden observer. The candidate can't see or hear you.");
    } catch (err) {
      toast(err.message, { error: true, ms: 8000 });
      joinBtn.disabled = false;
    }
  });

  // Interview state from the graph checkpoint (recruiter-only endpoint): phase, question, routing decisions.
  async function pollLive() {
    try {
      const s = await api(`/api/interviews/${encodeURIComponent(id)}/live`);
      if (!s.available) return;
      const q = s.current_question;
      stateBox.replaceChildren(
        el("div", { class: "btn-group" }, el("span", { class: "badge badge-plum" }, PHASES[s.phase] || s.phase),
          el("span", { class: "muted", style: { fontSize: "13.5px" } }, `${s.asked_ids.length} plan questions asked · difficulty ${s.target_difficulty}`)),
        q ? el("div", {}, el("div", { class: "eyebrow" }, `Current question · ${SOURCE_LABEL[q.source] || q.source} · ${q.competency}`), el("p", { class: "said", style: { fontSize: "16px" } }, q.text)) : null,
        s.guardrail_flags.length ? el("div", { class: "needs-review" }, svg("alert"), el("span", {}, s.guardrail_flags.at(-1))) : null);
      if (s.decisions.length > seenDecisions) {
        decisions.append(...s.decisions.slice(seenDecisions).map((d) => el("div", { class: "decision" }, d)));
        seenDecisions = s.decisions.length;
        decisions.lastElementChild?.scrollIntoView({ block: "nearest" });
      }
    } catch { /* retry next tick */ }
  }
  pollLive();
  livePoll = setInterval(pollLive, 2500);

  body.replaceChildren(el("div", { class: "grid-main-side" },
    el("section", { class: "sheet", "aria-labelledby": "live-title" },
      el("div", { class: "sheet-head" }, el("h2", { id: "live-title" }, "Live call"), el("span", { class: "spacer" }), audioBtn, joinBtn),
      el("div", { class: "sheet-body stack" },
        el("p", { class: "muted", style: { fontSize: "13.5px" } }, "Audio starts muted. If you're testing on the same computer as the candidate, keep it muted."),
        el("div", { class: "monitor-grid" }, candTile, aiTile),
        log),
      el("div", { class: "review-bar" }, el("div", { style: { flex: "1", minWidth: "220px" } }, question), injectBtn, pauseBtn, resumeBtn, endBtn)),
    el("aside", { class: "stack" },
      el("section", { class: "sheet sheet-pad stack", "aria-labelledby": "now-title" }, el("h2", { id: "now-title", style: { fontSize: "17px" } }, "Where the interview is"), stateBox),
      el("section", { class: "sheet", "aria-labelledby": "route-title" },
        el("div", { class: "sheet-head" }, el("h2", { id: "route-title" }, "Routing decisions"), el("span", { class: "spacer" }),
          el("label", { class: "switch" }, showRouting, "Show")),
        el("div", { class: "sheet-body", style: { maxHeight: "360px", overflowY: "auto", paddingTop: "var(--s2)" } }, decisions,
          el("p", { class: "muted", style: { fontSize: "13px", marginTop: "var(--s2)" } }, "Follow-ups, bluff checks and difficulty changes as the graph makes them. Never shown to the candidate."))))));

  return async () => {
    clearInterval(livePoll);
    monitorAudio.forEach((a) => a.remove());
    await room?.disconnect();
  };
}
