// Candidate interview: lobby (device checks + consent) -> LiveKit call with the AI interviewer -> end screen.
//
// What arrives from the agent:
//   participant attribute lk.agent.state      initializing | listening | thinking | speaking
//   text stream lk.transcription              live captions for both speakers
//   data topic "avatar"                       non-verbal cues for the 3D face
//   data topic "interview"                    section, current question, the code it cites (never scores)
// What the candidate sends:
//   data topic "candidate"                    {type: "repeat"} | {type: "moment"}
import { Room, RoomEvent, Track } from "livekit-client";
import { InterviewerAvatar } from "/static/js/avatar.js";
import { el, api, postJSON, toast, confirmDialog, clock, firstName, initials, sourceChip } from "/static/js/ui.js";

const byId = (id) => document.getElementById(id);
const interviewId = decodeURIComponent(location.pathname.split("/interview/")[1] || "").replace(/\/$/, "")
  || new URLSearchParams(location.search).get("interview");

let previewStream, meterCtx, room, avatar, recorder, recChunks = [], recDest = null;
let startedAt = 0, timerId, levelRaf, finished = false;
let micOn = true, camOn = true, captionsOn = true, agentState = "initializing", candidateName = "";
const SECTIONS = 6;

// ------------------------------------------------------------------ helpers
function show(screen) {
  for (const id of ["lobby", "room", "done"]) byId(id).classList.toggle("hidden", id !== screen);
  window.scrollTo(0, 0);
}
function check(id, state, text) {
  const li = byId(id);
  li.dataset.state = state;
  if (text) li.querySelector(".chk-text").textContent = text;
}
function lobbyMessage(text, error = false) {
  const m = byId("lobbyMsg");
  m.textContent = text;
  m.classList.toggle("error", error);
}

// ------------------------------------------------------------------ lobby
async function lobby() {
  setupSpeakerTest();
  if (!interviewId) {
    byId("hello").textContent = "No interview selected";
    check("chkNet", "bad", "Open the link your recruiter sent you.");
    ["chkCam", "chkMic"].forEach((c) => check(c, "idle", "Checked once the interview opens"));
    return;
  }
  let info;
  try { info = await api(`/api/interviews/${encodeURIComponent(interviewId)}/public`); }
  catch { ["chkCam", "chkMic"].forEach((c) => check(c, "idle", "Checked once the interview opens")); byId("hello").textContent = "Interview not found"; check("chkNet", "bad", "This link doesn't match an interview. Check it with your recruiter."); return; }

  candidateName = info.candidate_name || "";
  byId("hello").textContent = `Hi ${firstName(info.candidate_name)}`;
  byId("roleLine").textContent = info.role ? `First-round interview · ${info.role}` : "First-round interview";
  byId("callRole").textContent = info.role || "";
  byId("selfInitials").textContent = initials(info.candidate_name);
  const notYet = () => ["chkCam", "chkMic"].forEach((c) => check(c, "idle", "Checked once the interview opens"));
  if (info.finished) { notYet(); check("chkNet", "bad", "This interview has already been completed."); lobbyMessage("This interview has already been completed. Thank you!"); return; }
  if (!info.ready) { notYet(); check("chkNet", "bad", "Not open yet: the recruiter still needs to approve it."); lobbyMessage("This interview isn't open yet. Try the link again later."); return; }
  check("chkNet", "ok", "Ready. Your recruiter approved this interview.");

  try {
    previewStream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true }, video: { width: 640, height: 480 } });
  } catch {
    try { previewStream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } }); camOn = false; }
    catch {
      check("chkMic", "bad", "Microphone blocked. Allow it in your browser's address bar, then reload.");
      check("chkCam", "bad", "Camera blocked.");
      lobbyMessage("The interview needs your microphone. Allow access and reload the page.", true);
      return;
    }
  }
  if (previewStream.getVideoTracks().length) {
    byId("preview").srcObject = previewStream;
    byId("preview").parentElement.classList.add("live");
    check("chkCam", "ok", "Working. You can turn it off during the call.");
  } else {
    check("chkCam", "bad", "No camera found. You can still do the interview with audio only.");
  }
  meterCtx = new AudioContext();
  const analyser = meterCtx.createAnalyser();
  meterCtx.createMediaStreamSource(previewStream).connect(analyser);
  const data = new Uint8Array(analyser.fftSize);
  let heard = false;
  const tick = () => {
    if (!previewStream?.active) return;
    analyser.getByteTimeDomainData(data);
    const peak = data.reduce((m, v) => Math.max(m, Math.abs(v - 128)), 0) / 128;
    byId("micLevel").style.width = `${Math.min(100, peak * 160)}%`;
    if (!heard && peak > 0.12) { heard = true; check("chkMic", "ok", "We can hear you."); }
    requestAnimationFrame(tick);
  };
  tick();
  check("chkMic", "wait", "Say something to test it");

  byId("consent").addEventListener("change", (e) => { byId("joinBtn").disabled = !e.target.checked; });
  byId("joinBtn").addEventListener("click", join);
}

function setupSpeakerTest() {
  const btn = byId("speakerBtn");
  btn.textContent = "Play sample";
  let audio = null;
  btn.addEventListener("click", async () => {
    btn.disabled = true;
    try {
      audio ??= new Audio("/api/voice-sample");
      audio.currentTime = 0;
      await audio.play();
      check("chkSpk", "ok", "Playing Alex's voice. Did you hear it?");
      audio.onended = () => { btn.disabled = false; btn.textContent = "Play again"; };
    } catch {
      // No Deepgram key on this server (or autoplay refused): play a short test tone instead.
      const ctx = new AudioContext();
      const osc = new OscillatorNode(ctx, { frequency: 523.25 });
      const gain = new GainNode(ctx, { gain: 0 });
      osc.connect(gain).connect(ctx.destination);
      gain.gain.linearRampToValueAtTime(0.18, ctx.currentTime + 0.05);
      gain.gain.linearRampToValueAtTime(0, ctx.currentTime + 0.7);
      osc.start(); osc.stop(ctx.currentTime + 0.75);
      check("chkSpk", "ok", "Played a test tone. Did you hear it?");
      setTimeout(() => { btn.disabled = false; btn.textContent = "Play again"; ctx.close(); }, 800);
    }
  });
}

// ------------------------------------------------------------------ call
async function join() {
  byId("joinBtn").disabled = true;
  lobbyMessage("Connecting to the interview room…");
  let cfg, token;
  try {
    [cfg, token] = await Promise.all([api("/api/config"), api(`/api/token?interview_id=${encodeURIComponent(interviewId)}`)]);
  } catch (err) {
    lobbyMessage(err.message || "Could not start the interview.", true);
    byId("joinBtn").disabled = false;
    return;
  }
  previewStream?.getTracks().forEach((t) => t.stop());
  meterCtx?.close();
  buildProgress();
  show("room");
  setAgentState("initializing");

  avatar = new InterviewerAvatar(byId("avatar"));
  const avatarReady = avatar.init(cfg.avatar, (pct) => { byId("avatarLoadingText").textContent = `Loading the interviewer… ${pct}%`; })
    .then(() => byId("avatarLoading").classList.add("hidden"))
    .catch((err) => {
      console.error("Avatar failed at:", avatar.stage, err);
      byId("avatarLoading").classList.add("failed");
      byId("avatarLoadingText").textContent = "The 3D interviewer couldn't load on this device. You'll still hear Alex and see captions.";
    });

  room = new Room({ adaptiveStream: true, dynacast: true });
  room.on(RoomEvent.TrackSubscribed, async (track) => {
    if (track.kind !== Track.Kind.Audio) return;
    const audioEl = track.attach();      // Chrome only feeds WebRTC audio into Web Audio while an element plays it,
    audioEl.muted = true;                // so keep a muted element and play the sound through the avatar's graph.
    document.body.appendChild(audioEl);
    await avatarReady;
    try {
      if (!avatar.ready) throw new Error("avatar not ready");
      await avatar.resume();
      startRecorderTap(avatar.attachAgentAudio(track.mediaStreamTrack));
    } catch (err) {
      console.warn("Playing interviewer audio directly:", err.message);
      audioEl.muted = false;             // never leave the candidate without sound
      audioEl.play?.().catch(() => toast("Click anywhere to turn on the interviewer's audio."));
    }
  });
  room.on(RoomEvent.DataReceived, (payload, _p, _k, topic) => {
    let msg;
    try { msg = JSON.parse(new TextDecoder().decode(payload)); } catch { return; }
    if (topic === "avatar") avatar?.cue(msg);
    if (topic === "interview" && msg.type === "progress") showProgress(msg);
  });
  room.on(RoomEvent.ParticipantAttributesChanged, (attrs) => {
    if (attrs["lk.agent.state"]) setAgentState(attrs["lk.agent.state"]);
  });
  room.on(RoomEvent.ParticipantDisconnected, (p) => { if (p.isAgent || p.identity.startsWith("agent")) finish(); });
  room.on(RoomEvent.Disconnected, () => finish());

  // One line per speech segment: interim updates for a segment replace its text.
  const segments = new Map();
  room.registerTextStreamHandler("lk.transcription", async (reader, participantInfo) => {
    const fromAgent = participantInfo.identity !== room.localParticipant.identity;
    const segId = reader.info.attributes?.["lk.segment_id"] || reader.info.id;
    let line = segments.get(segId);
    if (!line) { line = addLine(fromAgent ? "Alex" : "You", fromAgent); segments.set(segId, line); }
    let text = "";
    for await (const chunk of reader) {
      text += chunk;
      line.textContent = text;
      byId("log").scrollTop = byId("log").scrollHeight;
      if (fromAgent) showCaption(text);
    }
    if (fromAgent) setTimeout(() => { if (byId("caption").textContent === text) byId("caption").classList.add("hidden"); }, 2500);
  });
  room.on(RoomEvent.LocalTrackPublished, (pub) => {
    if (pub.source === Track.Source.Camera && pub.track) pub.track.attach(byId("selfView"));
  });

  try {
    await room.connect(token.url, token.token);
    await avatar.resume?.();
    await room.localParticipant.setMicrophoneEnabled(true, { echoCancellation: true, noiseSuppression: true });
    if (camOn) await room.localParticipant.setCameraEnabled(true).catch(() => { camOn = false; });
    byId("selfPip").classList.toggle("off", !camOn);
    byId("camBtn").setAttribute("aria-pressed", String(!camOn));
  } catch (err) {
    console.error(err);
    toast("Couldn't connect to the interview room. Check your connection and reload.", { error: true, ms: 8000 });
    return;
  }
  startedAt = Date.now();
  timerId = setInterval(() => { byId("timer").textContent = clock(Date.now() - startedAt); }, 1000);
  animateLevel();
}

// ------------------------------------------------------------------ interviewer state
const STATE_COPY = {
  initializing: ["Connecting", "Alex is joining the call"],
  listening: ["Listening", "Your turn. Take your time."],
  thinking: ["Thinking", "Alex is preparing the next question"],
  speaking: ["Alex is speaking", "You can interrupt any time"],
  idle: ["Listening", "Your turn. Take your time."],
};
function setAgentState(state) {
  agentState = state === "idle" ? "listening" : state;
  const [title, text] = STATE_COPY[state] || [state, ""];
  const panel = byId("statePanel");
  panel.dataset.state = agentState;
  byId("stateTitle").textContent = title;
  byId("stateText").textContent = text;
  byId("repeatBtn").disabled = agentState === "speaking";
  avatar?.setListening(agentState === "listening");
}
function animateLevel() {
  const bars = [...document.querySelectorAll("#statePanel .viz-bars i")];
  const shape = [0.55, 0.85, 1, 0.8, 0.6];
  const frame = () => {
    if (finished) return;
    if (agentState === "speaking" && avatar?.analyser) {
      const lvl = avatar.level();
      bars.forEach((b, i) => { b.style.height = `${6 + lvl * 22 * shape[i] * (0.75 + Math.random() * 0.5)}px`; });
    } else if (agentState === "speaking") {
      bars.forEach((b, i) => { b.style.height = `${8 + 14 * shape[i] * Math.abs(Math.sin(Date.now() / 180 + i))}px`; });
    } else {
      bars.forEach((b) => { b.style.height = ""; });
    }
    levelRaf = requestAnimationFrame(frame);
  };
  frame();
}

// ------------------------------------------------------------------ progress + question card
function buildProgress() {
  byId("progressSegs").replaceChildren(...Array.from({ length: SECTIONS }, () => el("i")));
}
function showProgress(p) {
  const total = p.section_total || SECTIONS;
  byId("sectionLabel").textContent = p.section_label;
  byId("sectionCount").textContent = `Section ${p.section} of ${total}`;
  [...byId("progressSegs").children].forEach((seg, i) => {
    seg.className = i < p.section - 1 ? "seg-done" : i === p.section - 1 ? "seg-now" : "";
  });
  const card = byId("qcard");
  if (p.kind === "answer_candidate") return;              // keep the question on screen while Alex answers theirs
  if (!p.question_text || p.kind === "wrap_up") { card.hidden = true; return; }
  card.hidden = false;
  byId("qText").textContent = p.question_text;
  byId("qSource").replaceChildren(p.source ? sourceChip(p.source) : "");
  if (p.source === "github" && p.cited_snippet) {
    byId("qCode").hidden = false;
    byId("qPath").textContent = p.source_reference || "";
    // Zero-width break after "(" and "," so a long call wraps at its arguments, not mid-name.
    byId("qSnippet").textContent = p.cited_snippet.replace(/([(,])(?=\S)/g, "$1\u200B");
  } else {
    byId("qCode").hidden = true;
  }
}

// ------------------------------------------------------------------ captions + log
function addLine(who, fromAgent) {
  const text = el("p");
  const line = el("div", { class: `line${fromAgent ? "" : " you"}` }, el("b", {}, who), text);
  byId("log").append(line);
  byId("log").scrollTop = byId("log").scrollHeight;
  return text;
}
function showCaption(text) {
  if (!captionsOn) return;
  byId("caption").textContent = text;
  byId("caption").classList.remove("hidden");
}

// ------------------------------------------------------------------ controls
async function toggleMic() {
  if (!room) return;
  micOn = !micOn;
  await room.localParticipant.setMicrophoneEnabled(micOn);
  byId("micBtn").setAttribute("aria-pressed", String(!micOn));
  byId("micBtn").querySelector(".ctl-label").textContent = micOn ? "Mute" : "Unmute";
  toast(micOn ? "Microphone on" : "Microphone muted. Alex can't hear you.");
}
async function toggleCam() {
  if (!room) return;
  camOn = !camOn;
  await room.localParticipant.setCameraEnabled(camOn);
  byId("camBtn").setAttribute("aria-pressed", String(!camOn));
  byId("selfPip").classList.toggle("off", !camOn);
}
function toggleCaptions() {
  captionsOn = !captionsOn;
  byId("capBtn").setAttribute("aria-pressed", String(captionsOn));
  if (!captionsOn) byId("caption").classList.add("hidden");
  toast(captionsOn ? "Captions on" : "Captions off");
}
function sendToAgent(type) {
  room?.localParticipant.publishData(new TextEncoder().encode(JSON.stringify({ type })), { reliable: true, topic: "candidate" });
}
function repeatQuestion() {
  if (!room || agentState === "speaking") return;
  sendToAgent("repeat");
  toast("Asking Alex to repeat the question");
}
function needMoment() {
  if (!room) return;
  sendToAgent("moment");
  toast("Take your time. Alex will wait about a minute before checking in.");
}
async function endInterview() {
  const yes = await confirmDialog({
    title: "End the interview now?",
    body: "Your answers so far are saved. If you leave by mistake, open the same link to continue where you stopped.",
    confirm: "End interview", cancel: "Keep going", danger: true,
  });
  if (yes) finish();
}

byId("micBtn").addEventListener("click", toggleMic);
byId("camBtn").addEventListener("click", toggleCam);
byId("capBtn").addEventListener("click", toggleCaptions);
byId("repeatBtn").addEventListener("click", repeatQuestion);
byId("momentBtn").addEventListener("click", needMoment);
byId("recBtn").addEventListener("click", toggleRecording);
byId("leaveBtn").addEventListener("click", endInterview);
byId("endTop").addEventListener("click", endInterview);
document.addEventListener("keydown", (e) => {
  if (byId("room").classList.contains("hidden") || e.metaKey || e.ctrlKey || e.altKey) return;
  if (["INPUT", "TEXTAREA", "SELECT"].includes(e.target.tagName) || document.querySelector("dialog[open]")) return;
  const actions = { m: toggleMic, v: toggleCam, c: toggleCaptions, r: repeatQuestion, p: needMoment };
  const fn = actions[e.key.toLowerCase()];
  if (fn) { e.preventDefault(); fn(); }
});

// ------------------------------------------------------------------ local recording (avatar + both voices)
function startRecorderTap(agentOut) {
  const ctx = avatar.head.audioCtx;
  recDest = ctx.createMediaStreamDestination();
  agentOut.connect(recDest);
  const mic = room.localParticipant.getTrackPublication(Track.Source.Microphone)?.track?.mediaStreamTrack;
  if (mic) ctx.createMediaStreamSource(new MediaStream([mic])).connect(recDest);
}
function toggleRecording() {
  if (recorder?.state === "recording") { recorder.stop(); return; }
  const canvas = avatar?.canvas;
  if (!canvas || !recDest) { toast("Recording can start once Alex has spoken."); return; }
  const stream = new MediaStream([...canvas.captureStream(30).getVideoTracks(), ...recDest.stream.getAudioTracks()]);
  recChunks = [];
  const mime = MediaRecorder.isTypeSupported("video/webm;codecs=vp9,opus") ? "video/webm;codecs=vp9,opus" : "video/webm";
  recorder = new MediaRecorder(stream, { mimeType: mime });
  recorder.ondataavailable = (e) => e.data.size && recChunks.push(e.data);
  recorder.onstop = () => {
    byId("recChip").classList.add("hidden");
    byId("recBtn").setAttribute("aria-pressed", "false");
    byId("downloadRec").href = URL.createObjectURL(new Blob(recChunks, { type: "video/webm" }));
    byId("downloadRec").classList.remove("hidden");
    if (!finished) toast("Recording saved. You can download it at the end.");
  };
  recorder.start(1000);
  byId("recChip").classList.remove("hidden");
  byId("recBtn").setAttribute("aria-pressed", "true");
  toast("Recording a copy on this device only. Nothing extra is uploaded.");
}

// ------------------------------------------------------------------ end
function finish() {
  if (finished) return;
  finished = true;
  clearInterval(timerId);
  cancelAnimationFrame(levelRaf);
  if (recorder?.state === "recording") recorder.stop();
  room?.disconnect();
  const minutes = startedAt ? Math.max(1, Math.round((Date.now() - startedAt) / 60000)) : 0;
  byId("doneLede").textContent = minutes
    ? `You spoke with Alex for about ${minutes} minute${minutes === 1 ? "" : "s"}. Your answers have been saved${candidateName ? `, ${firstName(candidateName)}` : ""}.`
    : "Your answers have been saved.";
  show("done");
}

byId("feedback").addEventListener("submit", async (e) => {
  e.preventDefault();
  const form = new FormData(e.target);
  const rating = Number(form.get("rating"));
  if (!rating) { byId("feedbackMsg").textContent = "Pick a rating from 1 to 5 first."; return; }
  try {
    await postJSON(`/api/interviews/${encodeURIComponent(interviewId)}/feedback`, { rating, comment: form.get("comment") || "" });
    e.target.replaceChildren(el("p", { class: "muted" }, "Thanks, your feedback was sent to the hiring team."));
  } catch (err) {
    byId("feedbackMsg").textContent = `Couldn't send feedback: ${err.message}`;
  }
});

lobby();
