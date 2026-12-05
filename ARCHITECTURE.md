# Architecture

```
                         PHASE 1: PREP (LangGraph, offline)                              PHASE 3: SCORING
 recruiter ──upload──► parse_jd ─────────────────┐                                     transcript.json
 (web / CLI)           parse_resume ─► github_agent ─► gap_analysis ─► question_planner        │
                                                                          │   ▲              scorer (Gemini)
                                                                   validate_plan│ retry          │
                                                                          ▼   │ w/ feedback  evidence_check ──► reject
                                                          ┌──── recruiter_review ◄── reject     │   (no quote, no score)
                                                          │      [interrupt()]   ─── edit ✓     ▼
                                                  approve │                               scorecard.json
                                                          ▼                               report.pdf ──► MCP server
                                                   finalize_plan ── question_plan.json           (Claude Desktop)
                                                                        │ approved_by_human
          PHASE 2: LIVE CALL                                            ▼
 candidate browser ◄──WebRTC──► LiveKit Cloud ◄──► agent worker (src/realtime/agent.py)
  TalkingHead 3D face              │                 Silero VAD: turns + barge-in
  + HeadAudio lip-sync             │                 Deepgram STT ─► graph ─► Directive.say ─► Deepgram TTS
  (from the agent's audio)         │                 InterviewDriver ──► interview graph (SQLite checkpoint)
 recruiter (hidden) ◄──────────────┘                 TranscriptRecorder ──► transcript.json (every turn)
```

The generated diagrams of both graphs (from the compiled code, never hand-drawn) are in
[docs/graph.md](docs/graph.md). Regenerate them with `python scripts/export_graph.py`.

## The graphs

### Phase 1: prep graph (`build_prep_graph` in `src/graph.py`)

| Node | Does | Writes |
|---|---|---|
| `parse_jd` | JD → title, must-haves, competencies, seniority (Gemini structured output) | `output/prep/jd.json` |
| `parse_resume` | PDF → text (phones/IDs redacted) → roles, skills, projects, claims with verbatim source lines | `output/prep/resume.json` |
| `github_agent` | GitHub REST: non-fork repos (resume-linked first), languages, README, 3 real source files, 30 commits + cadence | `output/prep/github.json` |
| `gap_analysis` | each JD requirement → verified / claimed_only / github_only / missing (deterministic) | `gap_analysis.json` |
| `question_planner` | 12 questions, `{competency, source, source_reference, difficulty, follow_up_triggers}` | |
| `validate_plan` | proves each github question against fetched code (verbatim snippet) or a fetched commit SHA; removes banned questions | `question_plan.json` (unapproved) |
| `recruiter_review` | **`interrupt()`**: checkpointed to SQLite; resumes only on approve / edit / reject | |
| `finalize_plan` | marks `approved_by_human: true`; only now can a candidate token be issued | `question_plan.json` |

`parse_jd` and `parse_resume` run in parallel, and `gap_analysis` joins them. There are two
conditional edges:
- `route_after_validation`: grounding failed → back to the planner with the validator's exact
  reasons (max 3 attempts), otherwise → recruiter.
- `route_after_review`: approve/edit → finalize; reject → planner with the recruiter's note;
  an invalid edit (for example a banned question) → ask the recruiter again.

### Phase 2: live interview graph (`build_interview_graph`)

`intro → listen → assess →` *(route)* `→ resume_probe | jd_fit | github_deepdive | scenario →
listen → … → candidate_questions → wrap_up`, plus `follow_up`, `verify_claim`, `recovery`,
`raise_difficulty`, `advance` and `recruiter_question`: **15 nodes, one file each** in
`src/nodes/interview/`.

`listen` calls `interrupt()` for every candidate turn. The realtime layer resumes it with a
`CandidateEvent` (`answer | silence | end`, timestamp, `interrupted_agent`, recruiter
questions).

**Conditional edges**

| Edge | Decision |
|---|---|
| `route_after_assess` | shallow → `follow_up` (cap `MAX_FOLLOW_UPS = 2`, then move on) · strong → `raise_difficulty` · bluff → `verify_claim` ("walk me through that file/commit", once per topic, shares the cap) · silence / off-topic / "repeat that" → `recovery` (cap 2) · time spent or end requested → `wrap_up` |
| `route_next` | after a topic closes: recruiter question queued → `recruiter_question`; time budget gone → `wrap_up`; 90 s left → `candidate_questions`; otherwise the next phase with quota and time window left |
| `route_after_ask` | a question blocked by the guardrail is never spoken → `advance` |

Nothing can loop forever: every loop is bounded by a per-topic counter, and a topic always ends
in `advance`. `test_shallow_answer_gets_max_two_probes_then_moves_on` checks this.

**Phase time windows.** `route_next` skips a phase once its share of the budget has passed
(resume 25%, jd 42%, github 82%, scenario 88%). This exists because an early simulation with
45-second answers ran out of time after only 2 GitHub questions. The test
`test_at_least_three_github_questions_asked_even_with_slow_answers` now guards it.

### State: `InterviewState` (`src/state.py`)

| Field | Why it is in state, not in process memory |
|---|---|
| `jd, resume, github, plan` | nodes ground their questions in them, and a resumed process needs them |
| `phase, asked_ids, phase_counts, current_question` | where we are; a dropped call resumes at the exact topic |
| `follow_up_count, recovery_count, verified_topics` | the caps that make the conditional edges terminate |
| `target_difficulty` | raised by strong answers and lowered after a topic ends shallow; question selection uses it |
| `directive` | what the voice model must say next; re-spoken with "welcome back" after a reconnect |
| `last_answer, last_event_kind, last_assessment` | input to and output of `assess`, read by the routers |
| `injected_queue` | recruiter live-join questions, already guardrail-checked |
| `turns, decisions, guardrail_flags` | logical Q/A log, routing audit trail ("follow_up 2/2 on q5: code"), flags for the scorecard |
| `started_at_ms, now_ms, time_budget_s` | the clock comes from event timestamps, so routing is deterministic and testable |

`PrepState` holds the parsed artifacts, the planner's drafts, the attempt and regeneration
counters, and the review action.

### Checkpointer

Both graphs use SQLite (`output/checkpoints.sqlite`). The prep graph uses `SqliteSaver`, the
live graph uses `AsyncSqliteSaver`, and the serializer allow-lists exactly our own Pydantic
classes. Thread ids are `prep-<interview_id>` and `interview-<interview_id>`, and
`interview_id` travels in the agent dispatch metadata. When a dropped candidate rejoins they
get a new room and a new agent job, but the same thread id. The driver finds the paused
`listen` node, says "welcome back", repeats the pending question, and the transcript appends.
Tests: `test_dropped_call_resumes_at_last_node_from_sqlite` and
`test_paused_review_survives_process_restart`.

## Realtime design

- **The agent speaks exactly what the graph wrote.** The pipeline is a cascade: Deepgram nova-3
  speech-to-text (with keyterms from the resume and repos, so "MindHaven" and "Supabase" are
  heard correctly), then the graph, then Deepgram Aura-2 text-to-speech. Every directive carries
  `say`, the exact sentence a node composed from the approved plan and already passed through the
  banned-question guardrail. The agent plays it with `session.say()`. The one exception is
  answering the candidate's own questions about the role: there Gemini text generates two or
  three sentences from JD facts only. `on_user_turn_completed` raises `StopResponse`, so nothing
  replies on its own. If `DEEPGRAM_API_KEY` is not set, the same Deepgram models run through
  LiveKit Inference on the LiveKit project's credits.
- **Why not Gemini Live** (the August design, and the first two test calls). In manual-turn mode
  LiveKit sends Gemini an `activity_end` when the candidate stops, and Gemini answers that by
  itself; `StopResponse` cannot cancel it. In test call 2 that produced questions that are not in
  the plan ("When reviewing pull requests, what key things do you look for?", "Which repository
  are you most proud of?", "Is the interview complete, or is there a problem?"), two responses
  queued against each other, 1–2 minute waits, and **0 GitHub questions asked** in 12 minutes.
  The cascade removes the second speaker entirely and makes the guardrail a guarantee rather
  than a request, at the cost of the model's spontaneous phrasing.
- **Answer assessment is local** (`src/agents/answer_assessor.py`, well under 1 ms): it counts
  numbers, technical terms, code identifiers, reasoning and ownership language, hedges, and
  anchors from the cited code. An LLM call here would cost a full round-trip on every turn.
  That is what made the original code move analysis off the critical path, which left the
  live router able only to advance.
- **Barge-in.** LiveKit's Silero VAD runs locally. 0.4 s of candidate speech while the agent
  talks cancels the agent's speech handle and stops playout. The interrupted assistant message
  carries `interrupted=true`, and `TurnTracker` passes `interrupted_agent` into the graph, so
  `transcript.json` marks that agent turn. Resuming after a "false interruption" is disabled,
  because it asks the model for an un-instructed reply. In the browser HeadAudio follows the audio, so the mouth stops when the audio stops.
- **Silence.** `user_away_timeout = 15 s` (`SILENCE_TIMEOUT_S`). When nobody has spoken for 15 s
  and a question is pending, a `silence` event goes to `recovery`: "take your time, shall I
  rephrase?". A second silence is followed by moving on.
- **Duplicates and races.** One `asyncio.Lock`, an `awaiting_answer` flag and a 4 s
  duplicate-transcript window mean that a late transcript, the silence timer and a recruiter
  command can never advance the graph twice.

### Latency (target < 1.2 s, candidate stops → agent starts)

**How it is measured.** `TurnTracker` takes the candidate's end of speech from LiveKit's
per-message metrics (`stopped_speaking_at`, backdated by the VAD to the real end of speech) and
the agent's `agent_state_changed → speaking` timestamp. Every agent turn stores `latency_ms` in
`transcript.json`, and `meta.json` stores the p50/p90 summary. `python scripts/latency_report.py`
prints the numbers.

**Measured result:** `TODO (fill in after the recorded interview)`: p50 ___ ms · p90 ___ ms ·
___% of turns under 1.2 s, over ___ turns. *No number is given here yet because no live call has
been run with this version. The sandbox it was built in had no LiveKit or Gemini keys, and the
brief asks for a measured number, not a guessed one.*

**Expected budget** (to compare the measurement against, not a measurement): end-of-turn
silence `ENDPOINTING_MIN_DELAY_S` 0.8 s, final transcript, graph step + SQLite write about
5–15 ms, then Deepgram Aura-2 time-to-first-audio (no LLM in between for directed turns). If
p50 is over 1.2 s, the first knob is `ENDPOINTING_MIN_DELAY_S` (0.8 → 0.5 s), at the cost of
cutting in on candidates who pause mid-sentence; test call 1 at 0.5 s split answers into fragments.

### What the browser sees (data channels)

| Channel | Direction | Carries |
|---|---|---|
| participant attribute `lk.agent.state` | agent → everyone | initializing / listening / thinking / speaking (drives the room's state panel) |
| text stream `lk.transcription` | agent → everyone | live captions for both speakers |
| data topic `avatar` | agent → everyone | non-verbal cues for the 3D face |
| data topic `interview` | agent → everyone | section (1–6), current question text, and the cited code for GitHub questions. Never scores, assessments or routing |
| data topic `candidate` | candidate → agent | `repeat` (say the current question again) and `moment` (hold the silence prompt for 60 s). Neither advances the graph |
| data topic `recruiter` | hidden recruiter → agent | inject / pause / resume / end |
| `GET /api/interviews/{id}/live` | server → recruiter page | phase, current question and the routing decisions, read from the SQLite checkpoint. Kept off the room so a candidate can't read it in devtools |

## Avatar: why TalkingHead instead of Simli

The August build used Simli, a hosted 2D service that lip-syncs a single photo. It looked flat,
it consumed trial credits, and it added a network hop between the voice and the face.
TalkingHead (three.js, MIT) renders a rigged 3D human in the browser, with blinking, idle head
movement, eye contact, moods and hand gestures. **HeadAudio** turns the agent's WebRTC audio
into Oculus visemes in an AudioWorklet, so there are no text timestamps and no vendor. The audio
plays through a 90 ms delay that matches HeadAudio's analysis latency, which keeps the lips in
sync. The agent sends non-verbal cues over the data channel: wave at the greeting, eye contact
on questions, a nod when the candidate finishes. Cues never reveal a judgement.
Checked in headless Chromium: the avatar loads (about 3–7 s on first visit) and visemes reach
0.65 from a live audio track.

## Guardrails

- **(a) Banned questions** (`src/guardrails/banned_questions.py`): regexes for 8 categories,
  written to target questions *about the candidate* (so "health check endpoint" and "cache age"
  pass). They are applied at five points: planner output, recruiter edits, recruiter live
  injection, every graph directive before it is spoken, and (after the fact) the agent's actual
  speech, which is flagged into `guardrail_flags`. Tests: `tests/test_guardrails.py`, plus graph
  tests showing that a banned plan question and an injected "How old are you?" are never spoken.
- **(b) No score without a quote** (`src/guardrails/evidence_check.py`): a quote must appear in
  a *candidate* turn. Matching ignores case and punctuation, needs at least 4 words, and accepts
  `...`-joined fragments if they appear in order. Rejected scores get one LLM retry; whatever is
  still unquoted is dropped and flagged. The MCP `save_score` tool applies the same rule to
  humans.

## Scoring and evals

The LLM scorer (`prompts/scorer_v1.txt`) scores each competency with a quote. **The
recommendation is computed in code**: confidence-weighted mean, hire ≥ 3.8, no_hire < 2.8.
A deterministic baseline scorer is the offline fallback and the eval control. Eval results for
the 5 personas are in [evals/results.md](evals/results.md). The baseline passes
Strong > Average > Weak, Bluffer < Average and Nervous ≈ Strong, after three documented
iterations. It still scores Average as no_hire instead of borderline, and that failure is
reported rather than tuned away. The LLM scorer has not been run on the personas yet.

## First live test (2026-11-28): what broke and what changed

The first real call (9 min, transcript in `docs/evidence/2026-11-28_first_test_call_transcript.json`)
exercised the whole stack and failed in instructive ways:

| Symptom | Root cause | Fix |
|---|---|---|
| No interviewer voice in the browser | The 3D avatar failed to load, but `avatar.head` already existed, so the audio was routed into a lip-sync node that was never created; the muted `<audio>` element stayed muted | `avatar.ready` is set only when the model is on screen; any failure falls back to plain audio; lip-sync is optional; the UI shows *which* stage failed |
| Answers transcribed in Devanagari / Gujarati / kana | Gemini Live auto-detects language per utterance | first `language="en-US"`; then Gemini Live was replaced by Deepgram STT with `language=en-US` |
| `<noise>`, `.`, `nicht` answered questions and used up follow-ups | every final transcript advanced the graph | `clean_transcript()` drops noise tags and anything without a real word |
| Answers split into fragments | 0.5 s end-of-turn silence | `ENDPOINTING_MIN_DELAY_S` = 0.8 s (trade-off: +0.3 s latency) |
| Recruiter-injected question never asked | a hidden participant is not in the agent's participant list, so its data packets arrive with `participant=None`, and the agent rejected them | accept `topic="recruiter"` from anyone who is not a candidate |
| Candidate heard their own voice twice | the monitor tab on the same PC played the candidate's audio back into their mic | monitor audio starts muted |
| Candidate turns tagged with the *next* question; latency values repeated / 18 s | turns were recorded when Gemini's transcript arrived (after the graph had moved on); a mid-answer pause started the latency clock | the driver records each answer against the question it answers; the clock resets when the candidate resumes, and each sample is used once |
| Agent said lines nobody directed | `resume_false_interruption` triggers an un-instructed model reply | disabled |
| Transcript panel showed one line per interim word | each interim update was a new stream | lines are keyed by LiveKit segment id |

Measured in that call (before the fixes, so indicative only): turns after the first minute took
1.7–3.7 s from candidate stop to agent start, **above the 1.2 s target**. The 17–18 s values in the
first minute were the measurement bug above, not real latency.

### Test call 2 (same day): still two speakers

After the fixes above, the avatar loaded and audio worked, but the report showed agent lines no
graph node produced, waits of 1–2 minutes after the candidate finished, and 0 GitHub questions.
Root cause and fix: see "Why not Gemini Live" under Realtime design. Also fixed: the female
avatar spoke with a male voice (`TTS_VOICE` now follows `AVATAR_BODY`), and the casual
cartoon-style default avatar was replaced with a business-dressed Avaturn model.

### Test call 3 (2026-12-05): first run on the cascade pipeline

The face, female voice and verbatim plan questions worked. `latency_report.py`: p50 1850 ms,
p90 3417 ms over 6 turns (33% under 1.2 s), still above target. Three barge-ins in the first
minute, one 3.8 s into the greeting: false interruptions from 0.4 s of any sound. Fixed: an
interruption now needs 0.6 s *and* two recognised words (`INTERRUPT_MIN_*`). "MindHaven" was
heard as "my cabin" because the STT keyterms only had the dashed repo name; distinctive name
parts are now keyterms too. Each agent turn now stores a timing breakdown (`metrics`:
end-of-turn wait, transcription delay, TTS first byte), so the next run shows where the 1.85 s goes.
The scorer failure from this call is in prompts/ITERATION_NOTES.md (scorer v1 -> v2).

## Known limitations

- **No live end-to-end run of this version yet.** Everything except the call itself is covered
  by 90 offline tests and a headless-browser avatar check. Latency, real barge-in timing and
  Gemini's adherence to directives must be confirmed in the recorded interview.
- **Gemini input transcription and code-switching:** Urdu-English speech has come back in
  Devanagari script (first live call log). The graph and scorer then see text the candidate
  wouldn't recognise, and quotes from those turns are hard to verify.
- **Phrasing is templated.** Directed turns are spoken verbatim, so acknowledgements and probes
  come from small fixed sets ("Got it.", "Can you give me one specific example…"). That is what
  makes them guaranteed and fast, but it is less varied than an LLM-phrased turn. Only answers
  to the candidate's own questions are LLM-generated, and those are re-checked after the fact.
- **The answer assessor is a feature count.** It judges specificity, not correctness: a
  specific but wrong answer reads as strong for routing purposes. The final score comes from
  the LLM scorer, which judges correctness.
- **GitHub evidence is shallow by design:** 5 repos × 3 files × 2,500 characters. A candidate
  whose best work is deep in a monorepo may get questions about the wrong file. Private repos
  are invisible.
- **Address redaction:** phones and national IDs are redacted by pattern; street addresses are
  free text and are not.
- **Single-machine state:** SQLite plus files under `output/`. Two agent workers on different
  machines would not share checkpoints. Postgres would fix this, but it isn't needed at this scale.
- **The browser recording** captures the avatar canvas and both voices, but not the candidate's
  camera. Use OBS for the full-screen raw recording the brief asks for.

## Decisions worth defending

1. **LiveKit over a hand-rolled Gemini WebSocket.** The August prototype hit `1011` errors and
   keepalive drops on continuous mic streaming. LiveKit provides WebRTC, VAD, interruption
   handling and agent dispatch.
2. **Graph decides, model speaks.** Content and control live in typed, tested Python. The LLM
   only phrases the next line. That is what makes the follow-up cap, grounding and banned-topic
   rules provable.
3. **Deterministic assessor on the hot path, LLM for the final judgement.** This keeps
   adaptivity within the latency budget without asking a fast heuristic to make the hiring decision.
4. **Recommendation thresholds in code.** They are auditable and stable across prompt versions.
   The LLM supplies evidence and reasoning only.
5. **Recruiter controls over LiveKit data, not a polling API.** The August version polled
   SQLite every 3 s from a separate process for pause/skip. The live-join recruiter is now a
   hidden participant whose inject / pause / end messages arrive instantly, and whose injected
   questions go through the guardrail like everything else.
