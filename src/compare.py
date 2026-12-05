"""Side-by-side comparison of scored candidates.

Shared by the MCP tool ``compare_candidates`` and the web endpoint ``GET /api/compare``.
Rows are ordered by overall score, but every row keeps its per-competency scores,
confidence and evidence so the UI never has to reduce a candidate to one number.
"""

from __future__ import annotations

from typing import Optional

from src.schemas import Scorecard
from src.storage import InterviewStore


def compare_candidates(store: InterviewStore, role: Optional[str] = None) -> list[dict]:
    rows = []
    for item in store.list_interviews():
        if not item["has_scorecard"] or (role and role.lower() not in (item.get("role") or "").lower()):
            continue
        card = store.load_model(item["interview_id"], "scorecard.json", Scorecard)
        if card is None:
            continue
        best = max(card.competencies, key=lambda c: c.score * c.confidence, default=None)
        rows.append({
            "interview_id": item["interview_id"],
            "candidate_name": card.candidate_name,
            "role": card.role,
            "overall_score": card.overall_score,
            "recommendation": card.recommendation,
            "confidence": card.confidence,
            "best_evidence": f"{best.name} {best.score}/5: \"{best.evidence_quote}\"" if best else "",
            "best_competency": best.name if best else "",
            "best_quote": best.evidence_quote if best else "",
            "competencies": [{"name": c.name, "score": c.score, "confidence": c.confidence} for c in card.competencies],
            "demo": bool(item.get("demo")),
        })
    return sorted(rows, key=lambda r: r["overall_score"], reverse=True)
