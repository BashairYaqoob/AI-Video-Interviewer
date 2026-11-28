"""Reset a (practice) interview so the same approved plan can be run again.

    python scripts/reset_interview.py --id <interview_id>

Deletes the live-call checkpoint and the transcript/scorecard/report for that
interview and sets it back to "approved". The prep (parsed resume, GitHub
evidence, approved question plan) is kept, so no Gemini calls are needed.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.checkpointing import sqlite_saver  # noqa: E402
from src.storage import InterviewStore  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--id", required=True)
    args = parser.parse_args()
    store = InterviewStore()
    if not store.exists(args.id):
        print(f"unknown interview {args.id!r}")
        return 1
    with sqlite_saver() as saver:
        saver.delete_thread(f"interview-{args.id}")
    for name in ("transcript.json", "scorecard.json", "report.pdf"):
        path = store.artifact_path(args.id, name)
        if path.exists():
            path.unlink()
    store.update_meta(args.id, status="approved", room=None, latency=None, recommendation=None, overall_score=None)
    print(f"{args.id} reset. Open http://127.0.0.1:8000/?interview={args.id} for a fresh run.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
