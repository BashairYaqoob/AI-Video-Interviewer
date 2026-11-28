"""Phase 1 from the command line: parse JD + resume, research GitHub, plan questions,
then STOP for recruiter review (approve / edit / reject).

    python scripts/run_prep.py                                  # inputs/jd.* + inputs/resume.*, interactive review
    python scripts/run_prep.py --jd my_jd.txt --resume cv.pdf
    python scripts/run_prep.py --id <interview_id> --approve    # resume a paused review later
    python scripts/run_prep.py --id <interview_id> --reject "too generic, add system design"
    python scripts/run_prep.py --id <interview_id> --edit-file edited_questions.json

The review can also be done in the browser at http://127.0.0.1:8000/recruiter.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from langgraph.types import Command  # noqa: E402

from src import config  # noqa: E402
from src.checkpointing import sqlite_saver  # noqa: E402
from src.documents import find_input  # noqa: E402
from src.graph import build_prep_graph  # noqa: E402
from src.state import PrepState  # noqa: E402
from src.storage import InterviewStore  # noqa: E402


def print_plan(payload: dict) -> None:
    print("\n" + "=" * 78)
    print(f"QUESTION PLAN for review  ({payload['github_grounded_count']} verified GitHub-grounded questions)")
    print("=" * 78)
    for q in payload["questions"]:
        print(f"{q['id']:>4} [{q['source']:<8}|{q['difficulty']:<6}] {q['text']}")
        print(f"       competency: {q['competency']} | ref: {q['source_reference']}")
    if payload.get("issues"):
        print("\nVALIDATION ISSUES (planner could not fix them automatically):")
        for issue in payload["issues"]:
            print(f"  - {issue}")
    if payload.get("error"):
        print(f"\nPREVIOUS REVIEW ACTION REFUSED: {payload['error']}")


def edit_interactively(questions: list[dict]) -> list[dict]:
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
        json.dump(questions, f, indent=2)
        path = f.name
    editor = os.environ.get("EDITOR")
    if editor:
        subprocess.call([editor, path])
    else:
        input(f"\nEdit the questions in {path} (change text, delete or add items), save, then press Enter... ")
    return json.loads(Path(path).read_text(encoding="utf-8"))


def ask_decision(payload: dict) -> dict:
    while True:
        choice = input("\n[a]pprove  [e]dit  [r]eject  [q]uit (stay paused) > ").strip().lower()
        if choice == "a":
            return {"action": "approve", "reviewer": "cli"}
        if choice == "e":
            return {"action": "edit", "questions": edit_interactively(payload["questions"]), "reviewer": "cli"}
        if choice == "r":
            return {"action": "reject", "note": input("What should change? > ").strip(), "reviewer": "cli"}
        if choice == "q":
            return {}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--jd", type=Path)
    parser.add_argument("--resume", type=Path)
    parser.add_argument("--id", help="continue the review of an existing interview")
    parser.add_argument("--approve", action="store_true")
    parser.add_argument("--reject", metavar="NOTE")
    parser.add_argument("--edit-file", type=Path, help="JSON list of questions to approve instead")
    args = parser.parse_args()

    store = InterviewStore()
    with sqlite_saver() as saver:
        graph = build_prep_graph(saver)
        if args.id:
            interview_id = args.id
        else:
            jd_path = args.jd or find_input("jd", config.INPUTS_DIR)
            resume_path = args.resume or find_input("resume", config.INPUTS_DIR)
            interview_id = store.new_interview_id(Path(resume_path).stem)
            store.create(interview_id, jd_file=str(jd_path), resume_file=str(resume_path))
            print(f"interview_id: {interview_id}\nRunning prep graph (parse -> GitHub -> gaps -> plan -> validate)...")
            state = PrepState(interview_id=interview_id, jd_path=str(jd_path), resume_path=str(resume_path))
            try:
                graph.invoke(state.model_dump(), {"configurable": {"thread_id": f"prep-{interview_id}"}})
            except Exception as exc:
                print(f"\nPrep stopped: {type(exc).__name__}: {exc}")
                print("Completed steps are checkpointed. Fix the cause, then continue with:")
                print(f"  python scripts/run_prep.py --id {interview_id}")
                return 1

        cfg = {"configurable": {"thread_id": f"prep-{interview_id}"}}
        snapshot = graph.get_state(cfg)
        if args.id and snapshot.next and snapshot.next != ("recruiter_review",):
            # A previous run crashed mid-graph (e.g. network error): continue from the last checkpoint.
            print(f"Resuming interrupted prep at {snapshot.next}...")
            graph.invoke(None, cfg)
        while True:
            snapshot = graph.get_state(cfg)
            if not snapshot.next:
                status = store.meta(interview_id)["status"]
                print(f"\nPrep finished: {status}. Plan: output/prep/question_plan.json")
                if status == "approved":
                    print(f"Start the interview: open http://127.0.0.1:8000/?interview={interview_id}")
                return 0
            payload = snapshot.tasks[0].interrupts[0].value
            print_plan(payload)
            if args.approve:
                decision = {"action": "approve", "reviewer": "cli"}
            elif args.reject is not None:
                decision = {"action": "reject", "note": args.reject, "reviewer": "cli"}
                args.reject = None
            elif args.edit_file:
                decision = {"action": "edit", "reviewer": "cli",
                            "questions": json.loads(args.edit_file.read_text(encoding="utf-8"))}
                args.edit_file = None
            else:
                decision = ask_decision(payload)
            if not decision:
                print(f"Left paused. Continue later with: python scripts/run_prep.py --id {interview_id}")
                return 0
            graph.invoke(Command(resume=decision), cfg)
            if decision["action"] != "approve" and (args.approve or args.reject or args.edit_file):
                return 0


if __name__ == "__main__":
    raise SystemExit(main())
