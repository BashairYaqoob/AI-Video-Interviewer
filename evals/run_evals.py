"""Run the scoring pipeline on the 5 eval personas and write evals/results.md.

    python evals/run_evals.py                 # baseline scorer (offline, no key needed)
    python evals/run_evals.py --scorer llm    # Gemini scorer (needs GEMINI_API_KEY)
    python evals/run_evals.py --scorer both

Each scorer's raw scorecards are saved to evals/results/<scorer>/<persona>.json.
results.md is regenerated from every scorer that has results on disk, plus the
hand-written analysis in evals/analysis_notes.md.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.agents.scorer import BaselineScorer, LLMScorer  # noqa: E402
from src.schemas import GitHubEvidence, JobDescription, QuestionPlan, Resume, Scorecard, Transcript  # noqa: E402

EVALS = Path(__file__).resolve().parent
PERSONAS = ["strong", "nervous", "average", "bluffer", "weak"]
SCORERS = {"baseline": BaselineScorer, "llm": LLMScorer}


def load_persona(name: str) -> tuple[dict, Transcript]:
    data = json.loads((EVALS / "personas" / f"{name}.json").read_text(encoding="utf-8"))
    return data, Transcript.model_validate(data["transcript"])


def run(scorer_name: str) -> dict[str, Scorecard]:
    plan = QuestionPlan.model_validate_json((EVALS / "personas" / "question_plan.json").read_text(encoding="utf-8"))
    profile = json.loads((EVALS / "personas" / "candidate.json").read_text(encoding="utf-8"))
    jd = JobDescription.model_validate(profile["jd"])
    resume = Resume.model_validate(profile["resume"])
    github = GitHubEvidence.model_validate(profile["github"])
    scorer = SCORERS[scorer_name]()
    out_dir = EVALS / "results" / scorer_name
    out_dir.mkdir(parents=True, exist_ok=True)
    cards = {}
    for name in PERSONAS:
        _, transcript = load_persona(name)
        card = scorer.score(transcript, plan.questions, jd, resume, github, interview_date="2026-11-28")
        (out_dir / f"{name}.json").write_text(card.model_dump_json(indent=2), encoding="utf-8")
        cards[name] = card
        print(f"[{scorer_name}] {name:<8} overall={card.overall_score:.2f} {card.recommendation:<10} conf={card.confidence:.2f}")
    return cards


def checks(cards: dict[str, Scorecard]) -> list[tuple[str, bool, str]]:
    s = {k: v.overall_score for k, v in cards.items()}
    return [
        ("Strong > Average > Weak", s["strong"] > s["average"] > s["weak"],
         f"{s['strong']:.2f} > {s['average']:.2f} > {s['weak']:.2f}"),
        ("Bluffer lands below Average", s["bluffer"] < s["average"], f"{s['bluffer']:.2f} < {s['average']:.2f}"),
        ("Nervous lands near Strong (|diff| <= 0.5)", abs(s["nervous"] - s["strong"]) <= 0.5,
         f"|{s['nervous']:.2f} - {s['strong']:.2f}| = {abs(s['nervous'] - s['strong']):.2f}"),
        ("Nervous above Average", s["nervous"] > s["average"], f"{s['nervous']:.2f} > {s['average']:.2f}"),
        ("Strong is 'hire'", cards["strong"].recommendation == "hire", cards["strong"].recommendation),
        ("Weak is 'no_hire'", cards["weak"].recommendation == "no_hire", cards["weak"].recommendation),
        ("Average is 'borderline'", cards["average"].recommendation == "borderline", cards["average"].recommendation),
        ("Every accepted score has a verbatim quote (guardrail)", all(c.evidence_quote for v in cards.values() for c in v.competencies),
         f"{sum(len(v.competencies) for v in cards.values())} scores"),
    ]


def load_saved(scorer_name: str) -> dict[str, Scorecard] | None:
    folder = EVALS / "results" / scorer_name
    if not all((folder / f"{p}.json").exists() for p in PERSONAS):
        return None
    return {p: Scorecard.model_validate_json((folder / f"{p}.json").read_text(encoding="utf-8")) for p in PERSONAS}


def section(scorer_name: str, cards: dict[str, Scorecard]) -> str:
    personas = {p: load_persona(p)[0] for p in PERSONAS}
    ranked = sorted(PERSONAS, key=lambda p: cards[p].overall_score, reverse=True)
    lines = [f"## Scorer: `{cards['strong'].scorer}`", "",
             "| Rank | Persona | Overall | Recommendation | Confidence | Expected | Per-competency scores |",
             "|---|---|---|---|---|---|---|"]
    for rank, p in enumerate(ranked, 1):
        c = cards[p]
        comps = ", ".join(f"{x.name} {x.score}" for x in c.competencies)
        lines.append(f"| {rank} | {p} | {c.overall_score:.2f} | {c.recommendation} | {c.confidence:.2f} | "
                     f"{personas[p]['expected']} (rank {personas[p]['expected_rank']}) | {comps} |")
    lines += ["", "| Check | Result | Values |", "|---|---|---|"]
    for name, ok, detail in checks(cards):
        lines.append(f"| {name} | {'PASS' if ok else '**FAIL**'} | {detail} |")
    flags = {p: cards[p].guardrail_flags for p in PERSONAS if cards[p].guardrail_flags}
    if flags:
        lines += ["", "Guardrail flags raised:"]
        lines += [f"- {p}: {f}" for p, fs in flags.items() for f in fs]
    concerns = {p: cards[p].concerns for p in ("bluffer", "nervous")}
    lines += ["", "Concerns recorded for the two hard cases:"]
    lines += [f"- **{p}**: " + ("; ".join(c) if c else "(none)") for p, c in concerns.items()]
    return "\n".join(lines)


def write_results() -> None:
    parts = ["# Eval results: 5 personas", "",
             "Generated by `python evals/run_evals.py`. Personas live in `evals/personas/` (synthetic transcripts "
             "in the §6 transcript format, all answering the same 8-question plan). Raw scorecards: "
             "`evals/results/<scorer>/`.", ""]
    for scorer_name in SCORERS:
        cards = load_saved(scorer_name)
        if cards:
            parts += [section(scorer_name, cards), ""]
        else:
            parts += [f"## Scorer: `{scorer_name}`", "", "Not run yet in this checkout "
                      f"(`python evals/run_evals.py --scorer {scorer_name}`).", ""]
    notes = EVALS / "analysis_notes.md"
    if notes.exists():
        parts += [notes.read_text(encoding="utf-8")]
    (EVALS / "results.md").write_text("\n".join(parts).rstrip() + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scorer", choices=["baseline", "llm", "both"], default="baseline")
    args = parser.parse_args()
    for name in (["baseline", "llm"] if args.scorer == "both" else [args.scorer]):
        cards = run(name)
        for check, ok, detail in checks(cards):
            print(f"   {'PASS' if ok else 'FAIL'}  {check}: {detail}")
    write_results()
    print(f"wrote {EVALS / 'results.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
