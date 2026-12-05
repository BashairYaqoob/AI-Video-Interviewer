"""Load the five eval personas into an interview store so the recruiter UI has data to show.

    python scripts/seed_demo.py                       # into output/ (alongside real interviews)
    python scripts/seed_demo.py --out output-demo     # a separate store; then run the server with
                                                      # FIRSTROUND_OUTPUT_DIR=output-demo

These are the SYNTHETIC eval transcripts from evals/personas (one candidate profile,
five answer styles), scored by the offline baseline scorer. Every seeded interview is
marked ``"demo": true`` in meta.json and the UI labels it "Eval persona", so it can
never be mistaken for a real candidate. Use --remove to delete them again.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.agents.gap_analyzer import analyze_gap  # noqa: E402
from src.agents.scorer import BaselineScorer  # noqa: E402
from src.schemas import GitHubEvidence, JobDescription, QuestionPlan, Resume, Transcript  # noqa: E402
from src.storage import InterviewStore  # noqa: E402

PERSONAS = ROOT / "evals" / "personas"
NAMES = ["strong", "nervous", "average", "bluffer", "weak"]


def _write(store: InterviewStore, iid: str, name: str, model) -> None:
    # Straight into the interview folder: store.save_bytes would also overwrite the §6 mirror
    # files (output/prep/*.json, output/transcript.json...) that belong to the latest REAL interview.
    (store.interview_dir(iid) / name).write_text(model.model_dump_json(indent=2), encoding="utf-8")


def seed(store: InterviewStore) -> list[str]:
    profile = json.loads((PERSONAS / "candidate.json").read_text(encoding="utf-8"))
    jd = JobDescription.model_validate(profile["jd"])
    resume = Resume.model_validate(profile["resume"])
    github = GitHubEvidence.model_validate(profile["github"])
    plan = QuestionPlan.model_validate_json((PERSONAS / "question_plan.json").read_text(encoding="utf-8"))
    gap = analyze_gap(jd, resume, github)
    ids = []
    for name in NAMES:
        data = json.loads((PERSONAS / f"{name}.json").read_text(encoding="utf-8"))
        transcript = Transcript.model_validate(data["transcript"])
        iid = f"eval-persona-{name}"
        if store.exists(iid):
            shutil.rmtree(store.interview_dir(iid))
        label = f"{resume.candidate_name} ({name})"
        store.create(iid, candidate_name=label, role=jd.title, demo=True, persona=name,
                     persona_behaviour=data.get("behaviour", ""), resume_file="evals/personas/candidate.json")
        resume_copy = resume.model_copy(update={"candidate_name": label})
        for artifact, model in (("jd.json", jd), ("resume.json", resume_copy), ("github.json", github),
                                ("gap_analysis.json", gap)):
            _write(store, iid, artifact, model)
        # The eval plan's GitHub questions quote code from the persona's GitHub evidence (candidate.json),
        # so count them as grounded, as validate_plan does for a real plan.
        plan_copy = plan.model_copy(update={"approved_by_human": True, "review_status": "approved",
                                            "interview_id": iid, "candidate_name": label, "role": jd.title,
                                            "github_grounded_count": sum(q.source == "github" for q in plan.questions)})
        _write(store, iid, "question_plan.json", plan_copy)
        _write(store, iid, "transcript.json", transcript)
        card = BaselineScorer().score(transcript, plan.questions, jd, resume, github,
                                      interview_date=transcript.started_at[:10] or "2026-11-28")
        card = card.model_copy(update={"candidate_name": label})
        _write(store, iid, "scorecard.json", card)
        store.update_meta(iid, status="scored", recommendation=card.recommendation,
                          overall_score=card.overall_score)
        ids.append(iid)
    return ids


def remove(store: InterviewStore) -> int:
    count = 0
    for name in NAMES:
        iid = f"eval-persona-{name}"
        if store.exists(iid):
            shutil.rmtree(store.interview_dir(iid))
            count += 1
    return count


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", help="output directory (default: output/)")
    parser.add_argument("--remove", action="store_true", help="delete the seeded eval personas")
    args = parser.parse_args()
    store = InterviewStore(Path(args.out) if args.out else None)
    if args.remove:
        print(f"removed {remove(store)} eval persona interviews")
        return 0
    for iid in seed(store):
        print(f"seeded {iid}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
