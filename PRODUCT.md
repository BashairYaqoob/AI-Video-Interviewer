# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

- **Recruiters / hiring managers** (primary operator): upload a candidate's resume and the job description, review and approve the AI's interview plan, optionally watch a live call silently and inject a question, then read an evidence-backed scorecard and compare candidates for the same role. Desktop, during a working day.
- **Candidates**: join from a link, talk to an AI interviewer on camera for 8–12 minutes. Often nervous; may be on a laptop or phone, with earbuds, at home.
- **Technical evaluators / portfolio viewers**: read the landing page, architecture and eval results to judge the engineering.

## Product Purpose

FirstRound runs a real first-round technical interview by video: an AI interviewer whose questions come from the candidate's resume, the job description and their actual GitHub code, which adapts to the answers (probes shallow ones, verifies bluffs, raises difficulty), and which ends with a hiring scorecard where every score is backed by a verbatim quote from the transcript. Success: a candidate believes they were interviewed, and a recruiter can defend the recommendation from the evidence.

## Positioning

Questions are verified against the candidate's real code and commits before a human approves them; scores without a transcript quote are rejected; the AI never speaks a line the interview graph did not compose and the banned-question guardrail did not check. Fairness is measured (a nervous-but-correct candidate must score near a strong one).

## Operating Context

- Built for the AI Season final test (FirstRound brief); also a portfolio project.
- Flow: prep (recruiter uploads) -> plan review (approve / edit / reject) -> candidate link -> live call -> scorecard + report.pdf -> MCP server for Claude Desktop.
- Recruiters can monitor a live call as a hidden participant and inject a question, pause or end.

## Capabilities and Constraints

- Stack (existing, keep): FastAPI serving static HTML/CSS/vanilla JS from `web/`; LiveKit (WebRTC); Deepgram nova-3 STT + Aura-2 TTS; Gemini text (prep, scoring, answering candidate questions); LangGraph + SQLite checkpoints; TalkingHead 3D avatar + HeadAudio lip-sync in the browser; fastmcp MCP server; fpdf2 report.
- Gemini Live and Simli were used earlier and replaced after live tests (improvisation, delays; flat 2D avatar). Show the current stack.
- Data is per interview under `output/interviews/<id>/` (meta, jd, resume, github, gap_analysis, question_plan, transcript, scorecard, report.pdf). No database, no accounts, no auth, no scheduling.
- No real hiring customers, testimonials, pricing or benchmarks exist; never invent them. Eval results exist (5 synthetic personas) and live-call latency was measured (p50 1.85 s in test call 3).
- Demo video: not recorded yet; "Try a demo interview" plays it once it exists and is hidden until then (decided 2026-12-05).

## Brand Commitments

- Name: FirstRound.
- Light, predominantly white/warm-white interface; no dark theme as the primary UI (user brief).
- Palette direction pinned by the user: deep plum anchors, lavender personality, warm ivory/white grounds, success green, warning amber; refine, do not replace.
- No glassmorphism, glowing elements, excessive gradients or generic AI aesthetics (user brief).

## Evidence on Hand

- Real screenshots possible from the running app (recruiter console, call room with the Avaturn interviewer).
- `evals/results.md`, `docs/graph.md` (generated LangGraph diagrams), `ARCHITECTURE.md`, GitHub repo URL.
- Synthetic eval persona "Sam Rivera" (strong/average/weak/bluffer/nervous transcripts and baseline scorecards) — usable as clearly-labelled sample data.
