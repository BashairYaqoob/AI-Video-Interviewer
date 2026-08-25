"""
run_prep_pipeline.py

Runs the full offline prep pipeline against REAL input files, producing
all output/ artifacts needed before a live interview can run:

  inputs/jd.<ext> + inputs/resume.<ext>
    -> output/jd.json, output/resume.json        (Milestone 3B)
    -> output/github.json                         (Milestone 3C)
    -> output/gap_analysis.json                   (Milestone 3D)
    -> output/interview_plan.json                  (Milestone 4B)
    -> GitHub grounding validation report          (Phase 6)

Run once before starting a live interview:
    .\.venv\Scripts\python.exe scripts\run_prep_pipeline.py

Looks for inputs/jd.* and inputs/resume.* (.txt/.md/.pdf/.docx).

Exit code is non-zero if GitHub grounding validation fails (fewer than
MIN_GROUNDED_QUESTIONS verifiable questions) — interview_plan.json is
still written either way, since a recruiter needs to be able to inspect
and manually edit a failing plan via approve_plan.py rather than have
it silently disappear. The failure is a loud signal to fix the prep
pipeline or edit the plan by hand, not a silent pass.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.ingestion.document_parser import parse_document, SUPPORTED_EXTENSIONS
from src.ingestion.structured_extractor import extract_jd, extract_resume, save_jd, save_resume
from src.ingestion.github import extract_github_username, build_github_evidence, save_github_evidence
from src.ingestion.gap_analysis import analyze_gap, save_gap_analysis
from src.interview.question_planner import build_question_plan, save_interview_plan
from src.interview.github_grounding import validate_github_grounding, MIN_GROUNDED_QUESTIONS

INPUTS_DIR = Path(__file__).parent.parent / "inputs"


def _find_input(stem: str) -> Path:
    for ext in SUPPORTED_EXTENSIONS:
        candidate = INPUTS_DIR / f"{stem}{ext}"
        if candidate.exists():
            return candidate
    raise FileNotFoundError(
        f"No inputs/{stem}.(txt|md|pdf|docx) found. "
        f"Place the job description as inputs/jd.<ext> and the candidate's "
        f"resume as inputs/resume.<ext>, then re-run."
    )


def _print_grounding_report(result) -> None:
    print(f"\nStep 6/6: GitHub grounding validation "
          f"(need >= {MIN_GROUNDED_QUESTIONS} verified questions)...")
    if not result.checks:
        print("  No 'github' question_type questions found in the plan at all.")
    for check in result.checks:
        mark = "PASS" if check.grounded else "FAIL"
        print(f"  [{mark}] {check.question_id}: {check.reason}")
    print(f"  -> {result.grounded_count}/{len(result.checks)} github questions verified "
          f"against real fetched evidence.")
    if result.passed:
        print("  Grounding requirement SATISFIED.")
    else:
        print("  Grounding requirement NOT satisfied.")
        print("  interview_plan.json was still saved for inspection/manual editing "
              "via scripts/approve_plan.py, but this plan should not be approved "
              "as-is for a submission-grade interview.")


def main():
    print("Step 1/6: Parsing JD and resume...")
    jd_doc = parse_document(_find_input("jd"), doc_type="job_description")
    resume_doc = parse_document(_find_input("resume"), doc_type="resume")

    print("Step 2/6: Structured extraction (Gemini)...")
    jd = extract_jd(jd_doc.text)
    resume = extract_resume(resume_doc.text)
    save_jd(jd)
    save_resume(resume)
    print("  -> output/jd.json, output/resume.json saved")

    print("Step 3/6: GitHub ingestion (repos, languages, README, source files)...")
    username = extract_github_username(resume.github_url or resume_doc.text)
    if not username:
        raise RuntimeError(
            "No GitHub username found in the resume. Add a github.com/<username> "
            "link to inputs/resume.<ext> and re-run."
        )
    github_evidence = build_github_evidence(username)
    save_github_evidence(github_evidence)
    total_files = sum(len(r.code_snippets) for r in github_evidence.repositories)
    print(f"  -> output/github.json saved "
          f"({len(github_evidence.repositories)} repos, {total_files} source files fetched)")

    print("Step 4/6: Gap analysis...")
    gap = analyze_gap(jd, resume, github_evidence)
    save_gap_analysis(gap)
    print(f"  -> output/gap_analysis.json saved "
          f"({len(gap.matched)} matched, {len(gap.weak_unverified)} weak, {len(gap.missing)} missing)")

    print("Step 5/6: Question plan (Gemini)...")
    plan = build_question_plan(jd, resume, github_evidence, gap)
    save_interview_plan(plan)
    print(f"  -> output/interview_plan.json saved ({len(plan.questions)} questions)")

    grounding_result = validate_github_grounding(plan, github_evidence)
    _print_grounding_report(grounding_result)

    print("\nPrep pipeline complete. Next step: recruiter approval")
    print(r"  .\.venv\Scripts\python.exe scripts\approve_plan.py")

    if not grounding_result.passed:
        sys.exit(1)


if __name__ == "__main__":
    main()