# output/

Fixed §6 paths, always holding the **most recent** interview:

| Path | Written by |
|---|---|
| `prep/jd.json`, `prep/resume.json`, `prep/github.json`, `prep/question_plan.json` (+ `prep/gap_analysis.json`) | prep graph (`scripts/run_prep.py` or the recruiter console) |
| `transcript.json` | live agent, flushed after every turn |
| `scorecard.json`, `report.pdf` | scorer, when the call ends (or `scripts/score_interview.py`) |

`interviews/<interview_id>/` keeps every interview (read by the MCP server) and is gitignored
because it holds candidate data. Commit the files above from the graded interview, with the
candidate's consent and with phone, address and ID numbers redacted.
