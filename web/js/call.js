// Candidate call page: lobby (devices + consent) -> LiveKit room with the AI interviewer -> end screen.
import { Room, RoomEvent, Track } from "livekit-client";
import { InterviewerAvatar } from "/static/js/avatar.js";

const $ = (id) => document.getElementById(id);
const interviewId = new URLSearchParams(location.search).get("interview");
let previewStream, room, avatar, recorder, recChunks = [], startedAt = 0, timerId, meterCtx;
let micOn = true, camOn = true;

function toast(text, ms = 4000) {
  const el = $("toast");
  el.textContent = text;
  el.classList.remove("hidden");
  clearTimeout(el._t);
  el._t = setTimeout(() => el.classList.add("hidden"), ms);
}

function show(screen) {
  for (const id of ["lobby", "room", "done"]) $(id).classList.toggle("hidden", id !== screen);
}

function setAgentState(state) {
  const labels = { speaking: "AI is speaking", listening: "Your turn", thinking: "Thinking…", initializing: "Connecting", idle: "Listening" };
  const chip = $("agentState");
  chip.classList.remove("hidden");
  chip.classList.toggle("live", state === "listening" || state === "idle");
  chip.lastElementChild.textContent = labels[state] || state;
  avatar?.setListening(state === "listening");
}

function addLog(who, text) {
  const div = document.createElement("div");
  div.className = "turn";
  div.innerHTML = `<div class="who"></div><div></div>`;
  div.firstChild.textContent = who;
  div.lastChild.textContent = text;
  $("log").appendChild(div);
  $("log").scrollTop = $("log").scrollHeight;
  return div.lastChild;
}

// ---------------------------------------------------------------- lobby
async function lobby() {
  if (!interviewId) {
    $("hello").textContent = "No interview selected";
    $("lobbyMsg").textContent = "Open the link your recruiter sent you (it ends in ?interview=…).";
    return;
  }
  const info = await fetch(`/api/interviews/${interviewId}/public`).then((r) => r.ok ? r.json() : null);
  if (!info) { $("hello").textContent = "Interview not found"; return; }
  $("hello").textContent = `Hi ${(info.candidate_name || "there").split(" ")[0]}`;
  $("roleLine").textContent = `First-round interview · ${info.role || ""}`;
  if (info.finished) { $("lobbyMsg").textContent = "This interview has already been completed."; return; }
  if (!info.ready) { $("lobbyMsg").textContent = "This interview isn't open yet. The recruiter still needs to approve it."; return; }

  try {
    previewStream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true }, video: { width: 640, height: 480 } });
    $("preview").srcObject = previewStream;
    meterCtx = new AudioContext();
    const analyser = meterCtx.createAnalyser();
    meterCtx.createMediaStreamSource(previewStream).connect(analyser);
    const data = new Uint8Array(analyser.fftSize);
    const tick = () => {
      if (!previewStream?.active) return;
      analyser.getByteTimeDomainData(data);
      const peak = data.reduce((m, v) => Math.max(m, Math.abs(v - 128)), 0) / 128;
      $("micLevel").style.width = `${Math.min(100, peak * 160)}%`;
      requestAnimationFrame(tick);
    };
    tick();
  } catch (err) {
    $("lobbyMsg").textContent = "Camera or microphone is blocked. Allow access in your browser and reload.";
    return;
  }
  $("consent").addEventListener("change", (e) => { $("joinBtn").disabled = !e.target.checked; });
  $("joinBtn").addEventListener("click", join);
}

// ---------------------------------------------------------------- call
async function join() {
  $("joinBtn").disabled = true;
  $("lobbyMsg").textContent = "Connecting…";
  const [cfg, tokenRes] = await Promise.all([
    fetch("/api/config").then((r) => r.json()),
    fetch(`/api/token?interview_id=${encodeURIComponent(interviewId)}`),
  ]);
  const token = await tokenRes.json();
  if (!tokenRes.ok) { $("lobbyMsg").textContent = token.detail || "Could not start the interview."; $("joinBtn").disabled = false; return; }

  previewStream.getTracks().forEach((t) => t.stop());
  meterCtx?.close();
  show("room");

  avatar = new InterviewerAvatar($("avatar"));
  const avatarReady = avatar.init(cfg.avatar, (pct) => { $("avatarLoading").textContent = `Loading interviewer… ${pct}%`; })
    .then(() => $("avatarLoading").classList.add("hidden"))
    .catch((err) => {
      console.error("Avatar failed at:", avatar.stage, err);
      $("avatarLoading").textContent = `3D interviewer unavailable (${avatar.stage}: ${err?.message || err}). Audio still works.`;
    });

  room = new Room({ adaptiveStream: true, dynacast: true });
  room.on(RoomEvent.TrackSubscribed, async (track, _pub, participant) => {
    if (track.kind !== Track.Kind.Audio) return;
    const el = track.attach();           // Chrome only feeds WebRTC audio into Web Audio while an element plays it,
    el.muted = true;                     // so keep a muted element and play the sound through the avatar's audio graph.
    document.body.appendChild(el);
    await avatarReady;
    try {
      if (!avatar.ready) throw new Error("avatar not ready");
      await avatar.resume();
      const out = avatar.attachAgentAudio(track.mediaStreamTrack);
      startRecorderTap(out);
    } catch (err) {
      console.warn("Playing interviewer audio directly:", err.message);
      el.muted = false;                  // never leave the candidate without sound
      el.play?.().catch(() => toast("Click anywhere to enable the interviewer's audio."));
    }
  });
  room.on(RoomEvent.DataReceived, (payload, _p, _k, topic) => {
    if (topic !== "avatar") return;
    try { avatar?.cue(JSON.parse(new TextDecoder().decode(payload))); } catch { /* ignore */ }
  });
  room.on(RoomEvent.ParticipantAttributesChanged, (attrs, participant) => {
    if (attrs["lk.agent.state"]) setAgentState(attrs["lk.agent.state"]);
  });
  room.on(RoomEvent.ParticipantDisconnected, (p) => { if (p.isAgent || p.identity.startsWith("agent")) finish(); });
  room.on(RoomEvent.Disconnected, () => finish());

  // One transcript line per speech segment: interim updates for the same segment replace its text
  // instead of adding a new line each time.
  const segments = new Map();
  room.registerTextStreamHandler("lk.transcription", async (reader, participantInfo) => {
    const fromAgent = participantInfo.identity !== room.localParticipant.identity;
    const segId = reader.info.attributes?.["lk.segment_id"] || reader.info.id;
    let line = segments.get(segId);
    if (!line) { line = addLog(fromAgent ? "Interviewer" : "You", ""); segments.set(segId, line); }
    let text = "";
    for await (const chunk of reader) {
      text += chunk;
      line.textContent = text;
      $("log").scrollTop = $("log").scrollHeight;
      if (fromAgent) { $("caption").textContent = text; $("caption").classList.remove("hidden"); }
    }
    if (fromAgent) setTimeout(() => { if ($("caption").textContent === text) $("caption").classList.add("hidden"); }, 2500);
  });
  room.on(RoomEvent.LocalTrackPublished, (pub) => {
    if (pub.source === Track.Source.Camera && pub.track) pub.track.attach($("selfView"));
  });

  try {
    await room.connect(token.url, token.token);
    await avatar.resume?.();
    await room.localParticipant.setMicrophoneEnabled(true, { echoCancellation: true, noiseSuppression: true });
    await room.localParticipant.setCameraEnabled(true);
    const cam = room.localParticipant.getTrackPublication(Track.Source.Camera)?.track;
    if (cam) cam.attach($("selfView"));
  } catch (err) {
    console.error(err);
    toast("Could not connect to the interview room.");
    return;
  }
  setAgentState("initializing");
  startedAt = Date.now();
  $("timer").classList.remove("hidden");
  timerId = setInterval(() => {
    const s = Math.floor((Date.now() - startedAt) / 1000);
    $("timer").textContent = `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
  }, 1000);
}

// ------------------------------------------------- local recording (avatar + both voices)
let recDest = null;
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
  if (!canvas || !recDest) { toast("Recording starts once the interviewer is speaking."); return; }
  const stream = new MediaStream([...canvas.captureStream(30).getVideoTracks(), ...recDest.stream.getAudioTracks()]);
  recChunks = [];
  recorder = new MediaRecorder(stream, { mimeType: MediaRecorder.isTypeSupported("video/webm;codecs=vp9,opus") ? "video/webm;codecs=vp9,opus" : "video/webm" });
  recorder.ondataavailable = (e) => e.data.size && recChunks.push(e.data);
  recorder.onstop = () => {
    $("recChip").classList.add("hidden");
    $("recBtn").classList.remove("off");
    const url = URL.createObjectURL(new Blob(recChunks, { type: "video/webm" }));
    $("downloadRec").href = url;
    $("downloadRec").classList.remove("hidden");
    toast("Recording saved. Download it from the end screen.");
  };
  recorder.start(1000);
  $("recChip").classList.remove("hidden");
  $("recBtn").classList.add("off");
  toast("Recording the interviewer and both voices locally (for a full-screen recording use OBS).");
}

function finish() {
  if (!$("done").classList.contains("hidden")) return;
  clearInterval(timerId);
  if (recorder?.state === "recording") recorder.stop();
  room?.disconnect();
  show("done");
}

$("micBtn").addEventListener("click", async () => {
  micOn = !micOn;
  await room.localParticipant.setMicrophoneEnabled(micOn);
  $("micBtn").classList.toggle("off", !micOn);
});
$("camBtn").addEventListener("click", async () => {
  camOn = !camOn;
  await room.localParticipant.setCameraEnabled(camOn);
  $("camBtn").classList.toggle("off", !camOn);
});
$("recBtn").addEventListener("click", toggleRecording);
$("leaveBtn").addEventListener("click", () => { if (confirm("Leave the interview? You can rejoin from the same link.")) finish(); });

lobby();
