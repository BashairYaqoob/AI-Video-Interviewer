"""report.pdf: one-page summary + competency table + transcript appendix (fpdf2)."""

from __future__ import annotations

from fpdf import FPDF

from src.schemas import Scorecard, Transcript

INK = (28, 33, 41)
MUTED = (100, 110, 125)
REC_COLORS = {"hire": (22, 128, 61), "borderline": (180, 120, 0), "no_hire": (185, 28, 28)}

_REPLACEMENTS = {"’": "'", "‘": "'", "“": '"', "”": '"', "–": "-", "—": "-",
                 "…": "...", "→": "->", " ": " ", "•": "-"}


def _latin1(text: str) -> str:
    """Core PDF fonts are Latin-1 only; transliterate common punctuation, drop the rest."""
    for k, v in _REPLACEMENTS.items():
        text = text.replace(k, v)
    return text.encode("latin-1", "replace").decode("latin-1")


class _Report(FPDF):
    def footer(self):
        self.set_y(-12)
        self.set_font("Helvetica", "", 8)
        self.set_text_color(*MUTED)
        self.cell(0, 8, _latin1(f"FirstRound AI interview report - page {self.page_no()}"), align="C")


def _mmss(ms: int) -> str:
    seconds = max(0, ms // 1000)
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


def build_report(scorecard: Scorecard, transcript: Transcript) -> bytes:
    pdf = _Report(format="A4")
    pdf.set_auto_page_break(auto=True, margin=16)
    pdf.set_margins(16, 16, 16)
    pdf.add_page()
    width = pdf.w - pdf.l_margin - pdf.r_margin

    def text(size, value, style="", color=INK, h=6, align="L"):
        pdf.set_font("Helvetica", style, size)
        pdf.set_text_color(*color)
        pdf.multi_cell(width, h, _latin1(value), align=align, new_x="LMARGIN", new_y="NEXT")

    text(18, f"{scorecard.candidate_name} - {scorecard.role}", "B", h=9)
    minutes = scorecard.duration_seconds // 60
    text(10, f"Interview {scorecard.interview_date}  |  {minutes} min {scorecard.duration_seconds % 60} s  |  "
             f"{scorecard.github_grounded_questions_asked} GitHub-grounded questions  |  scorer: {scorecard.scorer}",
         color=MUTED)
    pdf.ln(3)

    color = REC_COLORS.get(scorecard.recommendation, INK)
    pdf.set_fill_color(*color)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 13)
    pdf.cell(width, 11, _latin1(f"  {scorecard.recommendation.upper().replace('_', '-')}   "
                                f"overall {scorecard.overall_score:.2f} / 5   confidence {scorecard.confidence:.2f}"),
             fill=True, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)
    text(10, scorecard.recommendation_reasoning, h=5)
    pdf.ln(3)

    text(12, "Competencies", "B", h=7)
    for c in scorecard.competencies:
        pdf.set_draw_color(220, 224, 230)
        pdf.line(pdf.l_margin, pdf.get_y(), pdf.l_margin + width, pdf.get_y())
        pdf.ln(1)
        text(11, f"{c.name}:  {c.score}/5   (confidence {c.confidence:.2f})", "B", h=6)
        text(9.5, f'"{c.evidence_quote}"', "I", h=5)
        if c.reasoning:
            text(9.5, c.reasoning, color=MUTED, h=5)
        pdf.ln(1.5)

    for title, items in (("Strengths", scorecard.strengths), ("Concerns", scorecard.concerns),
                         ("Guardrail flags", scorecard.guardrail_flags)):
        if items:
            pdf.ln(1)
            text(12, title, "B", h=7)
            for item in items:
                text(9.5, f"- {item}", h=5)

    pdf.add_page()
    text(12, "Transcript", "B", h=7)
    start = transcript.turns[0].timestamp_ms if transcript.turns else 0
    for t in transcript.turns:
        who = "AI" if t.speaker == "agent" else "Candidate"
        flag = "  [interrupted]" if t.interrupted else ""
        pdf.set_font("Helvetica", "B", 8.5)
        pdf.set_text_color(*MUTED)
        pdf.cell(width, 4.5, _latin1(f"{_mmss(t.timestamp_ms - start)}  {who}  ({t.node}){flag}"),
                 new_x="LMARGIN", new_y="NEXT")
        text(9.5, t.text, h=4.8)
        pdf.ln(1)
    return bytes(pdf.output())
