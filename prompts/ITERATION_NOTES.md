# Prompt iteration notes

Every prompt is its own versioned file. A new version is created only when an
observed failure calls for it, and older versions stay in place for
comparison. Each entry links the evidence: real model output kept in
`docs/evidence/` or a real eval run in `evals/results.md`. Where a prompt has
**not** yet been tested against real output, the entry says so.

| Prompt | Current | Used by |
|---|---|---|
| `jd_extraction_v1.txt` | v1 | `src/agents/jd_parser.py` |
| `resume_extraction_v2.txt` | v2 | `src/agents/resume_parser.py` |
| `question_planner_v3.txt` | v3 | `src/agents/question_planner.py` |
| `interviewer_system_v2.txt` | v2 | `src/realtime/agent.py`: system prompt of the Gemini text model that answers the candidate's questions (all other turns are spoken verbatim from the graph) |
| `scorer_v2.txt` | v2 | `src/agents/scorer.py` (LLMScorer) |
| `retired/answer_analysis_v1.txt` | retired | replaced by the deterministic answer assessor |

---

## interviewer_system: v1 -> v2

**v1** (`interviewer_system_v1.txt`, first live call on 2026-08-14) was a
static persona: "You are an AI job interviewer… introduce yourself… conduct a
professional job interview."

**What went wrong.** Log: `docs/evidence/2026-08-14_first_live_call_log.md`.
- **Generic, ungrounded questions.** With no plan, the model asked "could you
  provide a brief overview of your professional background and tell me why
  you are interested in this position?" It never referenced the resume, the
  JD or any repository.
- **It followed the candidate instead of the role.** A mis-transcribed answer
  mentioned "frontend developer", so for the rest of the call it asked about
  frontend development for a Junior AI Engineer interview.
- **Praise inflation.** "That's a great foundation." "Managing both sides is
  impressive." Shallow answers ("Yes I do have a certain experiences") got
  praise and a new topic, not a probe.

**Diagnosis.** One prompt cannot be both the interviewer's voice and its
plan. The model chose topics itself, so nothing could guarantee grounding,
follow-up caps or time management.

**v2 fix** (`interviewer_system_v2.txt`). The prompt now only controls
*delivery*: one question per turn, keep repo/file/commit names exactly as
given, no praise for every answer, no verdicts, no invented company facts,
and an explicit banned-topic list. *Content* comes from the LangGraph graph:
each turn the model gets a directive (`render_instructions` in
`src/realtime/driver.py`), and `on_user_turn_completed` raises `StopResponse`
so it cannot free-run. An intermediate inline version (August, commit
`336672f`) already said "you will be given the exact question"; v2 makes that
the only mode and adds the rules above.

**Still open.** Code-switched Urdu-English speech was transcribed in
Devanagari script in that call (Gemini input transcription). The scorer
reads those turns, so quotes from them are hard to verify. See
ARCHITECTURE.md, limitations.

**First real test of v2 (2026-11-28,** `docs/evidence/2026-11-28_first_test_call_transcript.json`**):**
directed turns followed the graph (q1, q5, q11 asked as planned, follow-ups capped), but three
agent lines were never directed: "Great. Let's begin. Could you describe your favorite project…",
"Sorry, I interrupted. Please go ahead." and a duplicated follow-up. Diagnosis: not the prompt,
the runtime. LiveKit's `resume_false_interruption` asks the model for a reply with no instruction
after a noise-triggered interruption, and Gemini fills it in. Fix: disabled in `agent.py`. The rest
of that call's problems were also not prompt issues (no audio in the browser, Devanagari/Gujarati
transcription, echo from monitoring on the same PC, noise transcripts like `<noise>` treated as
answers). They are listed in ARCHITECTURE.md, "First live test".

**Second test call: the prompt could not be the fix.** Even with v2 and
`resume_false_interruption` off, Gemini Live produced questions of its own ("Which repository
are you most proud of?"), because Gemini answers LiveKit's `activity_end` by itself. A
better prompt cannot stop a reply the runtime triggers. The fix was architectural: directed
turns are now spoken verbatim by TTS, and this prompt only governs answers to the candidate's
questions. See ARCHITECTURE.md, "Why not Gemini Live".

---

## resume_extraction: v1 -> v2

**What went wrong.** On the real resume (`inputs/resume.pdf`), v1's output is
in `docs/evidence/2026-08-14_resume_extraction_v1_output.json`:
- **Invented experience.** The resume has no employment history, but v1
  listed the headline "Junior AI / Software Engineer Candidate" as an
  `experience` *role*, so downstream code believed the candidate held that job.
- **Claims were not traceable.** Each claim's `evidence` was just a repo name
  (`"evidence": "Whatsapp-Langchain-Bot"`), not the resume text it came from.
  So "probe a resume claim" could not show the candidate their own words, and
  nothing stopped an invented claim.

**v2 fix.**
- A separate `headline` field, and "Do NOT list projects here" for experience.
- Each claim's `source_line` must be copied character for character, and
  `repair_resume()` deletes any claim whose line is not actually in the
  resume. Test: `test_resume_claims_not_in_the_pdf_are_dropped`.
- PDF hyperlink targets are now extracted too, so a "GitHub" label that only
  links to the profile still yields the username.

**Not yet verified:** v2 has not been re-run on the real resume in this
checkout, because the sandbox had no Gemini key. Re-run `scripts/run_prep.py`
and check `output/prep/resume.json`.

---

## question_planner: v1 -> v2 -> v3

**v1 failure** (real output from 2026-08-14:
`docs/evidence/2026-08-14_question_plan_v1_output.json`):
- 7 questions instead of the 12 the brief requires.
- **0 of 7 cite a file or commit.** The evidence held only README excerpts,
  and the questions paraphrase them ("you designed a shared FastAPI backend
  serving Vapi and Uplift AI voice agents…"). Anyone who skimmed the README
  could answer these, so they prove nothing about the candidate's code.
- Labels were unreliable. Only 2 questions were typed `github`, but 5 of 7
  named a repository.
- Several questions were multi-part ("design state schemas, conditional
  edges, and cyclical l…"), which is hard to follow by voice.

**v2** (your August change): fetch real source files, require a verbatim
`cited_snippet`, and check it deterministically
(`github_grounding.py`, now `src/agents/plan_validator.py`). The repo history
contains no v2 output, so its real-world behaviour is unknown.

**v3** (`question_planner_v3.txt`). These changes come from the brief and the
validator design, **not** from an observed v2 failure:
- Exactly 12 questions with the brief's mix (3 resume, 3 jd, ≥4 github,
  2 scenario) and the §6 fields `source`, `source_reference` and
  `follow_up_triggers`.
- Commit questions (`repo@sha`) are a second form of grounding, checked
  against fetched commits.
- Question text must name the repo or file, so the candidate *hears* the
  grounding. The validator enforces this.
- Spoken style: one question, under 40 words.
- A FEEDBACK section: when validation fails, the prep graph loops back with
  the validator's exact failure reasons. When the recruiter rejects, the
  feedback is their note. Tests: `test_failed_grounding_retries_planner_with_validator_feedback`,
  `test_reject_regenerates_with_recruiter_note`.

---

## scorer: v1 -> v2

**What went wrong** (test call 3, 2026-12-05: a short practice call that was mostly
interruptions). v1 produced:

```
Technical depth          1/5  "Can I just grab a glass of water for this?"
Debugging ...            1/5  "Can I just grab a glass of water for this?"
Problem decomposition    1/5  "Can I just grab a glass of water for this?"
-> no_hire, overall 1.00, confidence 0.20
```

The quotes are verbatim, so the evidence guardrail passed them, but they are not
*evidence* of anything.

**Diagnosis.** Two causes. (1) My retry instruction in code told the model "if there is
no such evidence, give score 1 with confidence 0.2 and quote the closest candidate
sentence". It did exactly that, turning "not assessed" into "assessed and terrible".
(2) Nothing distinguished a too-short interview from a bad candidate: a one-minute
call produced a confident-looking no_hire.

**v2 fix.**
- `scorer_v2.txt`: omit competencies with no relevant evidence; a quote must be about
  the competency it supports; logistics and small talk are never evidence.
- The retry now says "omit" instead of "score 1".
- Code: scores under 0.3 confidence are dropped and listed as "Not assessed".
- With fewer than 120 words of answers to interview questions, the recommendation is
  withheld (`borderline` + an `insufficient_evidence` flag).
- Regression test: `test_short_interview_and_filler_quotes_do_not_produce_a_verdict`.

v2 has **not** yet been run on the 5 personas (`python evals/run_evals.py --scorer llm`).

---

## answer_analysis_v1: retired

v1 ran a Gemini call after every answer to decide whether to follow up. Your
own August notes (`backup: working version before latency refactor`, then
`route_immediate`) moved it off the critical path because it added a full
LLM round-trip to every turn. That also disconnected adaptive follow-up:
the live router only ever advanced. It is now replaced by a deterministic
assessor (`src/agents/answer_assessor.py`, under 1 ms), so follow-ups,
difficulty and bluff checks work live without adding latency.
