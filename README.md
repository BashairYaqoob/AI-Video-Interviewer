# FirstRound: AI Video Interviewer

An AI that joins a live video call as a 3D interviewer and runs a real first-round
technical interview. Its questions come from the candidate's resume, the job description
and **the candidate's actual GitHub code**. It ends with a hiring scorecard where every
score is backed by a quote from the transcript.

- **Prep (LangGraph):** parses the JD and resume, reads real source files and commits
  over the GitHub API, and plans 12 questions (≥3 verified against real code). It then
  **pauses** until a recruiter approves, edits or rejects the plan.
- **Live call (LiveKit + Deepgram speech + TalkingHead):** the AI greets the candidate by name,
  says it is an AI, and interviews for 8–12 min. It probes shallow answers (max 2 follow-ups
  per topic), raises difficulty after strong ones, asks "walk me through that commit" when an
  answer sounds bluffed, and recovers from silence or "can you repeat that?". It stops talking
  the moment the candidate interrupts, and resumes where it left off if the call drops.
- **Scoring:** 1–5 per competency, each with a verbatim evidence quote. A score without a
  quote is rejected. Output: hire / borderline / no_hire with confidence, `scorecard.json`,
  `transcript.json` and `report.pdf`. An MCP server lets a recruiter query all of it from
  Claude Desktop.

![Scorecard: each competency score with its verified quote, linked to the transcript turn](docs/screenshots/scorecard.webp)
*Scorecard for a synthetic eval persona: selecting a quote jumps to its transcript turn.*

Architecture, state, latency and limitations: [ARCHITECTURE.md](ARCHITECTURE.md) ·
graph diagrams: [docs/graph.md](docs/graph.md) · evals: [evals/results.md](evals/results.md) ·
prompt history: [prompts/ITERATION_NOTES.md](prompts/ITERATION_NOTES.md)

## Run it (4 steps)

Needs Python 3.11+, a free [Gemini API key](https://aistudio.google.com/apikey), a free
[LiveKit Cloud](https://cloud.livekit.io) project and a free [Deepgram](https://console.deepgram.com)
key (speech in and out; without it LiveKit's small included credit is used). A GitHub token is
optional but recommended.

**1. Install**
```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env                                     # then fill in the keys
```

**2. Start the web server and the agent** (two terminals)
```bash
uvicorn src.realtime.transport:app --port 8000
```
```bash
python -m src.realtime.agent dev
```

**3. Prepare and approve the interview.** Open <http://127.0.0.1:8000/recruiter>, upload the
resume (the JD defaults to `inputs/jd.txt`) and review the 12 questions. Approve, edit, or
reject with a note. The CLI does the same: `python scripts/run_prep.py`.

**4. Interview.** Send the candidate link shown in the console
(`http://127.0.0.1:8000/interview/<id>`; older `/?interview=<id>` links still work). When the
call ends, the scorecard and `report.pdf` appear in the console and in `output/`.

Offline checks (no keys needed): `pytest` (99 tests) and `python evals/run_evals.py`.

**See the UI without a call:** `python scripts/seed_demo.py --out output-demo`, then start the
server with `FIRSTROUND_OUTPUT_DIR=output-demo`. This loads the five synthetic eval personas,
labelled "Eval persona" everywhere, so the overview, scorecards and comparison have data.
`DEMO_VIDEO_URL=<link>` shows the "Play the demo video" button on the landing page.

## Web app

| Page | What it does |
|---|---|
| `/` | Landing page: one annotated interview moment, how it works, what is enforced in code, architecture |
| `/interview/<id>` | Candidate lobby (camera, mic, speaker test, consent), call with the 3D interviewer, section progress, current question with the code it cites, captions, Repeat question / I need a moment buttons, end screen with an optional rating |
| `/recruiter` | Overview: stat strip, searchable candidate table, recent activity, CSV export |
| `/recruiter/new` | Upload resume + JD |
| `/recruiter/interviews/<id>/plan` | Plan review: reorder (drag or arrows), edit, add, remove; grounding check and "why this question" per question; skills gap; approve / save edits / reject with a note |
| `…/profile` | Parsed resume, claimed vs verified vs missing matrix, GitHub repositories reviewed |
| `…/live` | Silent monitor: both video tiles, live transcript, phase and routing decisions, inject / pause / resume / end |
| `…/scorecard` | Score, recommendation, confidence; every verified quote is a footnote that jumps to the transcript turn; needs-review and not-assessed sections |
| `…/transcript` | Full transcript with timestamps, interruptions and optional routing steps |
| `/recruiter/compare` | 2–4 scored candidates per competency with their strongest quote |

### Screenshots

Captured from a local server loaded with `scripts/seed_demo.py`. The "Sam Rivera" rows are the
synthetic eval personas, not real candidates.

![The candidate room during an interview](docs/screenshots/interview.webp)

**Candidate room, mid-interview.** The interviewer is the real TalkingHead avatar and every word
on screen is the strong eval persona's transcript at 02:34, when Alex asks about code from the
candidate's GitHub. The picture is rendered from the real room page without a live LiveKit call,
so it is not a capture of a real interview.

| | |
|---|---|
| ![Landing page](docs/screenshots/landing.webp) | ![Candidate lobby](docs/screenshots/candidate-lobby.webp) |
| **Landing page** (`/`) | **Candidate lobby**: device checks, agenda, consent |
| ![Recruiter overview](docs/screenshots/recruiter-overview.webp) | ![Question plan](docs/screenshots/question-plan.webp) |
| **Recruiter overview**: stats, candidates, activity | **Question plan**: each question's source, with the code it cites |
| ![Candidate profile](docs/screenshots/candidate-profile.webp) | ![Compare candidates](docs/screenshots/compare.webp) |
| **Candidate profile**: claimed vs verified vs missing | **Compare**: scores per competency, low confidence shown paler |

![Plan review editor](docs/screenshots/plan-review.webp)

**Plan review editor**: prep pauses here until a recruiter approves, edits or rejects the plan.
The GitHub questions carry a "Code verified in repo" check, and the panel under each question
explains why it was asked. This run used the eval persona's 8-question plan, so the validator
flags it as short of the 12 it needs.

Light theme only, vanilla HTML/CSS/ES modules with no build step. Design tokens are in
`web/css/tokens.css`; the design rationale is in [docs/design/redesign-proposal.md](docs/design/redesign-proposal.md).

## MCP server (Claude Desktop)

Add this to `claude_desktop_config.json` (Settings → Developer → Edit config), using absolute paths:

```json
{
  "mcpServers": {
    "firstround": {
      "command": "/ABSOLUTE/PATH/TO/AI-Video-Interviewer/.venv/bin/python",
      "args": ["/ABSOLUTE/PATH/TO/AI-Video-Interviewer/mcp_server/server.py"]
    }
  }
}
```

Tools: `list_interviews`, `get_candidate`, `get_question_plan`, `get_transcript`,
`get_scorecard`, `save_score` (guarded: needs a verbatim candidate quote), `score_interview`,
`compare_candidates`. Try asking Claude: *"List my interviews and show the evidence behind
Sam's Debugging score."*

## Repository layout

```
src/
  graph.py              both LangGraph graphs: nodes, conditional edges (routers), checkpointer wiring
  state.py              typed state (PrepState, InterviewState)
  schemas.py            §6 output schemas (question_plan / transcript / scorecard) + all artifacts
  nodes/prep/           one file per prep node (parse_jd … recruiter_review … finalize_plan)
  nodes/interview/      one file per interview node (intro, resume_probe, jd_fit, github_deepdive, …)
  agents/               github_agent, resume_parser, jd_parser, question_planner, plan_validator,
                        answer_assessor, scorer, report
  realtime/             agent (LiveKit worker), transport (web server), avatar, barge_in,
                        driver (events -> graph), transcript_recorder
  guardrails/           banned_questions, evidence_check
mcp_server/server.py    MCP server (stdio)
prompts/                every prompt, versioned, + ITERATION_NOTES.md
evals/                  personas/, run_evals.py, results.md
web/                    index.html (landing), interview.html (candidate), recruiter.html (app),
                        css/ tokens + components + per-page, js/ui.js helpers, js/recruiter/ pages
scripts/seed_demo.py    load the synthetic eval personas so the UI has data to show
inputs/                 jd.txt, resume.pdf
output/                 prep/*.json, transcript.json, scorecard.json, report.pdf (+ interviews/ archive)
```

## Credits and reuse

- [TalkingHead](https://github.com/met4citizen/TalkingHead) and
  [HeadAudio](https://github.com/met4citizen/HeadAudio) by Mika Suominen (MIT): 3D avatar and
  audio-driven lip-sync, loaded from jsDelivr. Default avatar `brunette.glb` is from the
  TalkingHead repo (Ready Player Me, CC BY-NC 4.0, non-commercial use). Set `AVATAR_URL` to use your own.
- [LiveKit Agents](https://github.com/livekit/agents) (Apache-2.0), [LangGraph](https://github.com/langchain-ai/langgraph) (MIT),
  [FastMCP](https://github.com/jlowin/fastmcp) (Apache-2.0), [fpdf2](https://github.com/py-pdf/fpdf2) (LGPL).
- AI assistance (Claude) was used while building this; every design decision is explained in
  ARCHITECTURE.md.
