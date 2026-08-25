# AI Video Interviewer

An AI-powered live video interviewer that conducts evidence-grounded
technical interviews using a candidate's job description, resume, and
GitHub projects — producing a defensible, evidence-backed hiring
scorecard.

Full architecture, design decisions, and known limitations live in
[ARCHITECTURE.md](./ARCHITECTURE.md). This file is a quick orientation
and run guide.

## Status

Hackathon build in progress. Live voice interview loop (LiveKit +
Gemini Realtime + LangGraph), persistence, HITL controls, plan
approval gate, and a visible AI avatar (Simli) are all working
end-to-end. GitHub grounding, guardrails, scoring/scorecard, MCP
server, and evaluations are in progress — see ARCHITECTURE.md's status
table for the current breakdown.

## Quick start

Prep pipeline (run once per candidate, before any live interview):

```
..venv\Scripts\python.exe scripts\run_prep_pipeline.py
..venv\Scripts\python.exe scripts\approve_plan.py
```

This parses `inputs/jd.<ext>` + `inputs/resume.<ext>`, collects GitHub
evidence, runs gap analysis, generates and validates the question
plan, and gates it behind recruiter approval.

## Live interview (three terminals):
Terminal 1: python -m src.realtime.agent dev
Terminal 2: python -m uvicorn src.token_server:app --reload --port 8000
Terminal 3: python -m uvicorn src.interview.hitl_api:app --reload --port 8001

#### Browser: 
http://127.0.0.1:8000/

Open the client at `http://127.0.0.1:8000/`, not a Live Server port —
same-origin with the token server avoids a CORS/reload issue documented
in ARCHITECTURE.md.

## Tests
python -m pytest -v


## Environment

See `.env.example` for required variables: Gemini API, LiveKit Cloud,
Simli (avatar), and an optional `GITHUB_TOKEN` (raises the GitHub API
rate limit from 60 to 5000 req/hr — recommended, since GitHub grounding
now fetches real source files per repo, not just README metadata).

## Project structure

See ARCHITECTURE.md's repository layout section — it's kept in sync
with the actual codebase, this file isn't.

AI_Video_Interviewer/
│
├── .env
├── .env.example
├── .gitignore
├── Readme.md
├── Architecture.md
├── requirements.txt
│
├── src/
│   ├── test_gemini.py
│   ├── test_gemini_live.py
│   ├── test_gemini_live_text.py
│   │
│   └── realtime/
│       └── agent.py
│
├── inputs/
├── output/
├── prompts/
├── evals/
├── mcp_server/
└── tests/
