"""Phase 3 from the command line: score a finished interview.

    python scripts/score_interview.py                       # latest interview, Gemini scorer
    python scripts/score_interview.py --id <interview_id>
    python scripts/score_interview.py --scorer baseline     # offline deterministic scorer

Writes output/interviews/<id>/{scorecard.json,report.pdf} and mirrors them to
output/scorecard.json and output/report.pdf.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.agents.finalize_interview import score_interview  # noqa: E402
from src.storage import InterviewStore  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--id")
    parser.add_argument("--scorer", choices=["llm", "baseline"], default="llm")
    args = parser.parse_args()
    store = InterviewStore()
    interview_id = args.id or next((i["interview_id"] for i in store.list_interviews() if i["has_transcript"]), None)
    if not interview_id:
        print("No interview with a transcript found in output/interviews/.")
        return 1
    card = score_interview(interview_id, store, scorer=args.scorer)
    print(f"{card.candidate_name}: {card.recommendation} (overall {card.overall_score:.2f}, confidence {card.confidence:.2f})")
    for c in card.competencies:
        print(f"  {c.name:<24} {c.score}/5  \"{c.evidence_quote[:90]}\"")
    for flag in card.guardrail_flags:
        print(f"  FLAG: {flag}")
    print("Wrote output/scorecard.json and output/report.pdf")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
