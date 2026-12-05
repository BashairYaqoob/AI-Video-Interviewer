"""Latency from a real call: candidate stops speaking -> agent starts speaking.

    python scripts/latency_report.py                 # latest interview with a transcript
    python scripts/latency_report.py --id <interview_id>

Reads per-turn ``latency_ms`` recorded by the live agent in transcript.json
(and the summary in meta.json). Paste the result into ARCHITECTURE.md.
"""

from __future__ import annotations

import argparse
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.schemas import Transcript  # noqa: E402
from src.storage import InterviewStore  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--id")
    args = parser.parse_args()
    store = InterviewStore()
    iid = args.id or next((i["interview_id"] for i in store.list_interviews() if i["has_transcript"]), None)
    if not iid:
        print("no interview with a transcript yet")
        return 1
    transcript = store.load_model(iid, "transcript.json", Transcript)
    values = sorted(t.latency_ms for t in transcript.turns if t.speaker == "agent" and t.latency_ms is not None)
    interrupted = [t for t in transcript.turns if t.interrupted]
    if not values:
        print("no latency samples in this transcript")
        return 1
    p90 = values[min(len(values) - 1, round(0.9 * (len(values) - 1)))]
    print(f"interview {iid}: {len(values)} agent turns measured")
    print(f"  p50 {int(statistics.median(values))} ms | p90 {p90} ms | min {values[0]} ms | max {values[-1]} ms")
    print(f"  under 1200 ms: {100 * sum(v < 1200 for v in values) / len(values):.0f}% of turns")
    parts = {}
    for t in transcript.turns:
        for key, value in t.metrics.items():
            parts.setdefault(key, []).append(value * 1000)
    if parts:
        print("  where the time goes (median ms): " + " | ".join(
            f"{k} {int(statistics.median(v))}" for k, v in parts.items()))
    print(f"  barge-ins: {len(interrupted)}" + (f" (first at {interrupted[0].timestamp_ms / 1000:.1f}s)" if interrupted else ""))
    for t in interrupted:
        m, s = divmod(t.timestamp_ms // 1000, 60)
        print(f"    {m:02d}:{s:02d}  agent cut off at node {t.node}: \"{t.text[:70]}\"")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
