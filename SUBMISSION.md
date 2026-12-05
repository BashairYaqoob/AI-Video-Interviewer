# SUBMISSION: FirstRound AI Video Interviewer

> Fill in every `TODO` after the recorded interview. Leave nothing claimed that you haven't seen work.

| | |
|---|---|
| Repo | https://github.com/BashairYaqoob/AI-Video-Interviewer |
| Code explanation video (1 min) | TODO link (unlisted) |
| Live demo video (1 min 30 s) | TODO link (unlisted) |
| Raw recording (8+ min, one take) | TODO link (unlisted) |
| MCP proof | TODO `docs/mcp_claude_desktop.png` (screenshot of the tools in Claude Desktop) |
| JD chosen | **1. Junior AI Engineer**, Northwind Labs (`inputs/jd.txt`) |
| Avatar used | TalkingHead 3D (three.js), Avaturn business-dressed model, HeadAudio audio-driven lip-sync, in-browser, free (replaced Simli) |
| Stack | LiveKit Cloud + Agents · Deepgram nova-3 STT + Aura-2 TTS · Gemini (prep, scoring, candidate Q&A) · Silero VAD · LangGraph + SQLite · fastmcp · fpdf2 |
| Measured latency | TODO from `python scripts/latency_report.py`: p50 ___ ms, p90 ___ ms |
| Barge-in timestamp | TODO `mm:ss` in the raw recording (`scripts/latency_report.py` lists every barge-in) |
| Bonus attempted | Recruiter live-join (hidden monitor + inject question / pause / end) · Multi-candidate ranking (partial: MCP `compare_candidates`, no written calibration rationale) |

## What works (verified)
- Prep graph with a real HITL `interrupt()`: approve / edit / reject all work and survive a process restart (tests).
- ≥3 GitHub questions verified against fetched code or commits, with planner retry on failure (tests).
- Live graph: 15 nodes, 3 conditional-edge routers, follow-up cap 2, difficulty escalation, bluff verification, silence/repeat recovery, time budget, SQLite resume (tests + simulation).
- Both guardrails, with tests showing each fires.
- Scorecard / transcript / question plan in the §6 schemas; report.pdf.
- MCP server: 8 tools, tested through a real MCP client over stdio.
- Evals: 5 personas, baseline scorer ranks correctly, one honest failure (see `evals/results.md`).
- 3D avatar loads and lip-syncs from a live audio track (headless Chromium check).

## What is broken or unverified
- TODO after the live run: anything that misbehaved in the real interview.
- The LLM scorer has not been run on the 5 personas yet (`python evals/run_evals.py --scorer llm`).
- Baseline scorer rates the Average persona no_hire instead of borderline.
- Code-switched Urdu-English speech may be transcribed in Devanagari by Gemini.
- See ARCHITECTURE.md, "Known limitations".

## Candidate consent
TODO: paste the candidate's written consent line here, e.g.
> "I, ____, agree to be interviewed by an AI system, to have the interview recorded, and to
> have the recording, transcript and AI assessment submitted for grading. ____ (date)"
