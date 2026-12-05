// InterviewerAvatar: TalkingHead 3D face lip-synced to the agent's live WebRTC audio by HeadAudio.
//
//   agent audio track ─► MediaStreamSource ─┬─► DelayNode (90 ms) ─► speakers
//                                           └─► HeadAudio worklet ─► Oculus visemes ─► face blend shapes
//
// The delay compensates for HeadAudio's ~50-100 ms analysis latency so lips and voice line up.
// When barge-in stops the agent's audio, the visemes fall to silence in the same frame.
import { TalkingHead } from "talkinghead";
import { HeadAudio } from "headaudio";

const HEADAUDIO = "https://cdn.jsdelivr.net/npm/@met4citizen/headaudio@1.1.0/dist/";

export class InterviewerAvatar {
  constructor(container) {
    this.container = container;
    this.head = null;
    this.headaudio = null;
    this.source = null;
    this.speaking = false;
    this.lastEnded = 0;
    this.ready = false;     // true only once the 3D model is on screen
    this.lipsync = false;   // true only if HeadAudio loaded
    this.stage = "starting";
  }

  async init(config, onProgress) {
    this.stage = "3D engine";
    this.head = new TalkingHead(this.container, {
      ttsEndpoint: null,
      lipsyncModules: ["en"],
      cameraView: "upper",
      cameraRotateEnable: false,
      modelFPS: 30,
      avatarMood: config.mood || "neutral",
      avatarIdleEyeContact: 0.6,   // an interviewer looks at you while you talk
      avatarIdleHeadMove: 0.4,
      avatarSpeakingEyeContact: 0.7,
      avatarSpeakingHeadMove: 0.5,
      lightAmbientIntensity: 2.2,
    });
    this.stage = "avatar model (" + config.url + ")";
    await this.head.showAvatar({
      url: config.url,
      body: config.body || "F",
      avatarMood: config.mood || "neutral",
      lipsyncLang: config.lipsyncLang || "en",
      ...(config.baseline ? { baseline: config.baseline } : {}),
    }, (ev) => {
      if (onProgress && ev.lengthComputable) onProgress(Math.round((ev.loaded / ev.total) * 100));
    });

    const ctx = this.head.audioCtx;
    this.delay = new DelayNode(ctx, { delayTime: 0.09 });
    this.delay.connect(ctx.destination);
    this.ready = true;

    // Lip-sync is optional: if it fails, the face still shows and the voice still plays.
    try {
      this.stage = "lip-sync worklet";
      await ctx.audioWorklet.addModule(HEADAUDIO + "headworklet.min.mjs");
      this.headaudio = new HeadAudio(ctx, {
        visemeMinMs: 90,
        parameterData: { vadGateActiveDb: -45, vadGateInactiveDb: -58 },
      });
      await this.headaudio.loadModel(HEADAUDIO + "model-en-mixed.bin");
      this.headaudio.onvalue = (key, value) => {
        const mt = this.head.mtAvatar[key];
        if (mt) Object.assign(mt, { newvalue: value, needsUpdate: true });
      };
      this.headaudio.onstarted = () => {
        this.speaking = true;
        if (Date.now() - this.lastEnded > 400) {  // new sentence: look at the candidate, talk with hands
          this.head.lookAtCamera(600);
          if (Math.random() < 0.35) this.head.speakWithHands();
        }
      };
      this.headaudio.onended = () => { this.speaking = false; this.lastEnded = Date.now(); };
      this.head.opt.update = this.headaudio.update.bind(this.headaudio);
      this.lipsync = true;
    } catch (err) {
      console.error("Lip-sync unavailable, avatar will not move its mouth:", err);
    }
    this.stage = "ready";
  }

  async resume() {
    if (this.head?.audioCtx?.state === "suspended") await this.head.audioCtx.resume();
  }

  // Route the agent's remote audio track through the avatar's audio graph.
  attachAgentAudio(mediaStreamTrack) {
    const ctx = this.head.audioCtx;
    if (this.source) this.source.disconnect();
    this.source = ctx.createMediaStreamSource(new MediaStream([mediaStreamTrack]));
    if (this.lipsync) this.source.connect(this.headaudio);
    this.source.connect(this.delay);
    this.analyser = ctx.createAnalyser();   // drives the "Speaking" bars from the real voice level
    this.analyser.fftSize = 512;
    this.delay.connect(this.analyser);
    return this.delay;  // recorder taps the delayed (what-you-hear) signal
  }

  // 0..1 loudness of what the candidate hears right now.
  level() {
    if (!this.analyser) return 0;
    const data = this._levelBuf ??= new Uint8Array(this.analyser.fftSize);
    this.analyser.getByteTimeDomainData(data);
    let sum = 0;
    for (const v of data) sum += (v - 128) ** 2;
    return Math.min(1, Math.sqrt(sum / data.length) / 40);
  }

  // Non-verbal cues sent by the agent on the "avatar" data channel (src/realtime/avatar.py).
  cue(msg) {
    if (!this.head) return;
    try {
      if (msg.mood) this.head.setMood(msg.mood);
      if (msg.gesture) this.head.playGesture(msg.gesture, 2.2);
      if (msg.look === "camera") this.head.lookAtCamera(1500);
      if (msg.nod) this.nod();
    } catch (err) { console.debug("avatar cue ignored", err); }
  }

  // Small listening nod: the candidate finished a thought.
  nod() {
    this.head.lookAtCamera(1200);
    this.head.makeEyeContact(1500);
  }

  setListening(listening) {
    if (!this.head) return;
    if (listening) this.head.makeEyeContact(4000);
  }

  get canvas() { return this.container.querySelector("canvas"); }
}
