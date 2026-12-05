# FirstRound frontend redesign: Phase 1 proposal

Status: **approved 2026-12-05 and implemented** (Phase 2). After review the palette roles
were swapped: soft lavender `#EEE9F7` is the page ground and warm ivory `#FAF7F2` fills chips,
tags and quiet panels. Section 2 below is the original proposal; `web/css/tokens.css` is the
source of truth.
Visual mockups: the design canvas linked in the hand-off message (6 boards:
style tile, landing page, recruiter overview, scorecard, interview room desktop and mobile).

Skills used: UI/UX Pro Max (patterns, contrast, chart and a11y rules), Frontend Design
(direction, type and copy discipline), and **Impeccable in place of the Taste skill**,
which is not installed in this environment (agreed 2026-12-05).

---

## 1. Current frontend: what exists today

| Piece | Where | Notes |
|---|---|---|
| Server | `src/realtime/transport.py` (FastAPI) | Serves `/` → `web/index.html`, `/recruiter` → `web/recruiter.html`, `/static/*` → `web/`. |
| Candidate page | `web/index.html`, `web/js/call.js` | Lobby (camera preview, mic meter, consent), LiveKit room, captions from the `lk.transcription` text stream, avatar cues on data topic `avatar`, agent state from participant attribute `lk.agent.state`, optional local recording (canvas + audio), end screen. Interview id comes from `?interview=<id>`. |
| Avatar | `web/js/avatar.js` | TalkingHead 3D + HeadAudio lip-sync fed by the agent's WebRTC audio; Avaturn model by default. |
| Recruiter console | `web/recruiter.html`, `web/js/recruiter.js` | One page: upload form, interview list, plan review (approve / edit / reject), candidate link, hidden live monitor (inject / pause / resume / end over data topic `recruiter`), scorecard view, re-score. |
| Styles | `web/css/app.css` | Dark theme, one stylesheet, no tokens beyond a few CSS variables. |
| Stack | Vanilla HTML/CSS/ES modules, CDN imports (livekit-client, three, TalkingHead, HeadAudio) | No build step. Keep it. |

**API contracts in use** (all preserved): `GET /api/config`, `GET /api/interviews`,
`POST /api/interviews` (multipart resume + jd / jd_text), `GET /api/interviews/{id}`
(meta, review payload, plan, artifacts), `GET /api/interviews/{id}/public`,
`POST /api/interviews/{id}/review`, `GET /api/interviews/{id}/artifacts/{name}`,
`POST /api/interviews/{id}/score`, `GET /api/token?interview_id=`,
`GET /api/interviews/{id}/monitor-token`.

**What reaches the browser during a call today:** audio, the agent's state
(`initializing / listening / thinking / speaking`), live transcription text, avatar cues
(directive kind, e.g. `question`, `follow_up`, `wrap_up`). **What does not:** the current
phase, the current question text, question number, routing decisions. These need a small
backend addition (section 10).

**MCP:** `mcp_server/server.py` is a stdio server for Claude Desktop. A web page cannot
call it. `compare_candidates` is a plain Python function over the same store, so the
comparison screen needs a REST endpoint that reuses it (section 10).

## 2. Palette (refined for WCAG contrast)

| Token | Hex | Use | Contrast |
|---|---|---|---|
| `--ground` | `#FAF7F2` warm ivory | page background | — |
| `--surface` | `#FFFFFF` | sheets, tables, cards | — |
| `--plum` | `#492B52` | nav, primary buttons, headings, footnote numbers | white on it 12.0:1 |
| `--lavender` | `#8871C5` | chart fills, progress, focus ring, "listening" | 4.0:1: **never text** |
| `--lavender-ink` | `#6A52AE` | links, selected text | 5.7:1 on ivory |
| `--highlight` | `#EEE9F7` / `#E3DBF3` | quoted evidence (highlighter), selected rows | — |
| `--mauve` | `#B69ABF` | decorative only ("thinking" ring) | 2.5:1 |
| `--ink` | `#292432` | body text | 14.1:1 |
| `--ink-2` | `#6B6574` | secondary text (**was #777180, 4.4:1: failed**) | 5.3:1 |
| `--success` | `#43876A` fill / `#2F6B51` text | hire, verified | text 5.9:1 |
| `--warning` | `#C28B47` fill / `#8A5A1C` text | borderline, needs review | text 5.5:1 (fill text failed at 2.8:1) |
| `--danger` | `#A8443D` | no hire, End interview (**added**) | 5.5:1 |
| `--rule` / `--field` | `#E4DDEA` / `#8F859C` | dividers / input edges (3:1 for controls) | — |

Chosen against: the generic "AI purple + cyan" the pattern library suggested, and the
cream-and-terracotta look of generated sites. No complementary hue added: the warm ivory
already balances plum, and a third accent would compete with the evidence highlighter.

## 3. Typography

- **Schibsted Grotesk** (400–800): interface, headings, numbers (tabular). Sturdy and
  editorial, not one of the default AI-product faces.
- **Literata** (400–500): only for words people said: questions, answers, evidence quotes,
  transcripts. This split is the core idea of the identity: the interface is the examiner,
  the serif is the testimony.
- **JetBrains Mono**: only for real code from the candidate's repos.
- Scale: 52 / 36 / 24 / 18 / 16 / 13, line heights 1.15–1.6, minimum 13 px for captions,
  16 px body. Sentence case everywhere, no all-caps labels.

## 4. Navigation and structure

| Route | Page |
|---|---|
| `/` | Landing page (new) |
| `/interview/<id>` | Candidate lobby → room → end screen (moved) |
| `/?interview=<id>` | **Kept working**: redirects to `/interview/<id>`, so links already sent still work |
| `/recruiter` | Overview (candidate table, stats, activity) |
| `/recruiter/interviews/<id>` | Interview detail with tabs: Plan review · Candidate profile · Live monitor · Scorecard · Transcript |
| `/recruiter/compare?role=` | Candidate comparison (needs endpoint, section 10) |

The recruiter app gets a plum left sidebar (Overview, Scorecards, Compare candidates,
New interview), which collapses to a top bar on phones.

## 5. Landing page

Headline "First-round interviews that show their work." Primary action: Open recruiter
console. Secondary: Read the evaluation results (a real link). The demo-video button is
**hidden until the video exists** (agreed).

The hero visual is one annotated transcript moment with the real Avaturn interviewer
render:
- a GitHub-grounded question with its code line;
- the candidate's answer with the evidence highlighted;
- margin notes explaining what the system did.

Below the hero:
- three steps (a real sequence, so numbered);
- six differentiators as a ruled definition list (not a card grid), each one enforced
  in code and tested;
- the architecture in three lanes (Prep, Live call, Scoring) with the real
  technologies, plus one honest line on why Gemini Live was replaced.

No invented customers, logos, testimonials or metrics.

## 6. Recruiter dashboard

Overview has the following elements:
- a single stat strip: candidates, plans to review, ready to interview, completed.
  There is no scheduling data, so it says "Ready to interview" rather than "Upcoming".
- a filterable, searchable candidate table showing role, status, recommendation,
  score and date;
- recent activity, derived from `meta.json` timestamps.

Plan review:
- reorderable questions (drag, plus keyboard up/down buttons);
- difficulty, source chip, the cited code snippet and the grounding check per question;
- a "Why this question" note built from `evidence_sought`, `follow_up_triggers` and the
  gap entry;
- a skills-gap panel;
- Approve / Save edits / Reject with a note, with Reject visually separated.

Candidate profile:
- the parsed resume;
- repositories with languages, files reviewed, commit cadence and last commit;
- a claimed versus verified versus missing matrix from `gap_analysis.json`.

Live monitor:
- the candidate video, the avatar and a timer;
- interviewer state;
- the live transcript;
- follow-up and bluff-check markers inline, with routing details behind a toggle;
- inject question, pause, resume and end.

Transcript: speaker-distinct layout, timestamps, interruption markers, and a routing-steps
filter. Exports: report.pdf (exists); CSV of the candidate table (easy, client-side or one
endpoint).

## 7. Candidate interview room

Lobby:
- camera preview and mic meter (exist);
- **test speaker**, playing a short sample in the interviewer's voice (needs a small
  endpoint, section 10);
- a headphone tip;
- permission and connection checklist;
- consent (exists).

Room:
- the avatar dominates;
- interviewer state is a large panel on the stage: Listening (breathing lavender bars),
  Thinking (dashed ring, dots), Speaking (plum panel, bars driven by the real audio
  level);
- section progress ("Section 4 of 6: Your GitHub code") and a timer in the top bar;
- a current-question card (Literata, with the code it cites);
- large captions with an on/off toggle;
- self-view and conversation in the side column;
- labelled controls with keyboard shortcuts (M mute, V camera, C captions, R repeat,
  P moment); End interview stands apart.

Mobile:
- the avatar takes about 55% of the screen with the self-view picture-in-picture;
- the state band sits on the avatar;
- the question card sits under it;
- a 4-button bottom bar: Mute, Repeat, A moment, Captions;
- End sits in the top bar, away from the thumb zone.

End screen:
- what happens next;
- an optional 1–5 rating (needs an endpoint);
- the recording download (exists).

## 8. Scorecard

- **Overall:** score, recommendation badge, confidence and the threshold explained, plus a
  short summary and a legend for the three evidence states.
- **Competencies:** grouped (technical skills, problem solving, delivery, communication),
  each with a 5-segment bar, confidence and its quote.
- **Evidence states, never by colour alone:**
  - **Verified quote**: highlighter plus a plum underline, a footnote number and
    "Verified · 02:40". Clicking it scrolls to the transcript turn and highlights it.
  - **AI reasoning**: a dashed rule and an "AI reasoning:" label.
  - **Needs review**: an amber outlined note for confidence under 0.6 or a guardrail flag.
- **Not assessed** is its own section; when empty, it says why.
- **Transcript panel:** beside the scorecard, with "Show routing steps".
- **Comparison:** 2–4 candidates side by side per competency (grouped bars with direct
  labels, not a radar), their best quote, recommendation and confidence. It is not a
  single-number leaderboard.

## 9. Design system and components

- **Tokens:** colour (above), spacing on a 4-pt scale (8 / 12 / 16 / 24 / 32 / 48 / 72),
  radii (6 controls, 10–12 sheets, 999 badges only), one elevation for the active sheet,
  and motion at 160 ms ease-out, removed under `prefers-reduced-motion`.
- **Components:** buttons (primary plum, secondary outline, quiet text, destructive
  outline), fields with visible labels, status badges with icons, table, stat strip,
  evidence quote, interviewer-state panel, progress segments, toast (polite live region),
  dialog (confirm End or Reject), tooltip, skeleton loading, empty and error states.
- **Brand mark:** a plum tile with an "F" and a lavender footnote dot (the evidence
  footnote). The favicon is the same mark as an SVG, which fixes the `/favicon.ico` 404s.
- **Implementation:** one `tokens.css` and one `components.css`, ES-module helpers
  (`el()`, the existing pattern), no framework and no new dependencies.

## 10. Preserved functionality and backend dependencies

**Preserved, unchanged:**
- the LangGraph prep and interview graphs, SQLite checkpoints and resume;
- the plan-approval gate;
- the LiveKit token and dispatch flow;
- the Deepgram STT/TTS cascade, TalkingHead and HeadAudio;
- the evidence guardrail and scorer;
- report.pdf, the MCP server and every API route listed in section 1.

Gemini Live and Simli are **not** restored. They were replaced after the live tests, and
the design shows the current stack (agreed).

**Backend additions the new UI needed** (all implemented and tested in `tests/test_realtime.py`).
Progress and the candidate buttons use data topics `interview` and `candidate`; routing
decisions are served to the recruiter only, from the graph checkpoint
(`GET /api/interviews/{id}/live`), instead of being sent over the room where a candidate could
read them.

| UI feature | Needs | Size |
|---|---|---|
| Section progress, question number, current question card | Agent sends the directive (phase, question id and text, plan length) on the existing `avatar` data topic, or a new `interview` topic | Small |
| Repeat question / I need a moment buttons | Candidate page sends a data message; driver maps "repeat" to the existing recovery path and "moment" to the existing pause | Small |
| Routing decisions and follow-up/bluff markers in the live monitor | Agent sends `state.decisions` entries on a data topic to the hidden recruiter | Small |
| Comparison screen | `GET /api/compare?role=` reusing `compare_candidates` logic | Small |
| Test-speaker sample | `GET /api/voice-sample` returning a short TTS clip (Deepgram) | Small |
| Feedback rating on the end screen | `POST /api/interviews/{id}/feedback` storing to `meta.json` | Small |
| CSV export | client-side from `/api/interviews`, or one endpoint | Trivial |
| Shareable read-only scorecard | **Deferred**: needs a signed token and an access rule; not reliable without auth | — |

Everything else (landing page, overview, profile, plan-review UI, scorecard, transcript,
mobile room, design system) works with the data the current API already returns.
