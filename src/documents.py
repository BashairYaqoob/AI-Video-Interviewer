"""Document ingestion: .txt / .md / .pdf / .docx -> normalized plain text.

No LLM here. Also redacts phone numbers and national ID numbers before any
text leaves the machine (brief §10: "Redact national ID, home address and
phone numbers"). Addresses are free text and cannot be redacted reliably
with patterns; that limitation is stated in ARCHITECTURE.md.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from pathlib import Path

SUPPORTED_EXTENSIONS = (".txt", ".md", ".pdf", ".docx")

# Pakistani CNIC (12345-1234567-1) and generic 13-digit IDs.
_NATIONAL_ID = re.compile(r"\b\d{5}-?\d{7}-?\d\b")
# Phone numbers: +92 300 1234567, 0300-1234567, (021) 1234 5678, +1 415 555 0100 ...
_PHONE = re.compile(r"(?<![\w/])(?:\+\d{1,3}[\s.-]?)?(?:\(?\d{2,4}\)?[\s.-]?){2,4}\d{3,4}(?![\w/])")


@dataclass
class ParsedDocument:
    doc_type: str
    filename: str
    source_format: str
    text: str
    char_count: int
    redactions: int = 0

    def to_dict(self) -> dict:
        return asdict(self)


def normalize_text(raw_text: str) -> str:
    lines = [line.strip() for line in raw_text.replace("\x00", "").splitlines()]
    return "\n".join(line for line in lines if line).strip()


def redact_pii(text: str) -> tuple[str, int]:
    """Returns (redacted_text, number_of_redactions)."""
    count = 0

    def _sub(pattern: re.Pattern, label: str, value: str) -> str:
        nonlocal count

        def repl(match: re.Match) -> str:
            nonlocal count
            digits = re.sub(r"\D", "", match.group(0))
            if len(digits) < 9:  # years, versions, small numbers stay
                return match.group(0)
            count += 1
            return f"[{label} REDACTED]"

        return pattern.sub(repl, value)

    text = _sub(_NATIONAL_ID, "ID", text)
    text = _sub(_PHONE, "PHONE", text)
    return text, count


def _read_pdf(path: Path) -> str:
    import pdfplumber

    parts = []
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            parts.append(page.extract_text() or "")
            # Hyperlinks are often only in annotations (e.g. a "GitHub" label
            # linking to the profile); keep their targets as text.
            for link in page.hyperlinks or []:
                uri = link.get("uri")
                if uri:
                    parts.append(uri)
    return "\n".join(parts)


def _read_docx(path: Path) -> str:
    from docx import Document

    return "\n".join(p.text for p in Document(str(path)).paragraphs)


def extract_text(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in (".txt", ".md"):
        return path.read_text(encoding="utf-8", errors="ignore")
    if ext == ".pdf":
        return _read_pdf(path)
    if ext == ".docx":
        return _read_docx(path)
    raise ValueError(f"Unsupported file format {ext!r}. Supported: {SUPPORTED_EXTENSIONS}")


def parse_document(file_path: str | Path, doc_type: str = "other", redact: bool = True) -> ParsedDocument:
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"Input document not found: {path}")
    text = normalize_text(extract_text(path))
    redactions = 0
    if redact:
        text, redactions = redact_pii(text)
    if not text:
        raise ValueError(f"{path.name}: no extractable text (scanned image PDF?)")
    return ParsedDocument(doc_type, path.name, path.suffix.lower(), text, len(text), redactions)


def find_input(stem: str, inputs_dir: Path) -> Path:
    for ext in SUPPORTED_EXTENSIONS:
        candidate = inputs_dir / f"{stem}{ext}"
        if candidate.exists():
            return candidate
    raise FileNotFoundError(f"No {inputs_dir}/{stem}.(txt|md|pdf|docx) found")
