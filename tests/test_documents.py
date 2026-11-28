"""Document ingestion and PII redaction."""

from pathlib import Path

import pytest

from src.documents import parse_document, redact_pii

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.mark.parametrize("name", ["sample_jd.txt", "sample_jd.md", "sample_resume.pdf", "sample_resume.docx"])
def test_all_supported_formats_parse(name):
    doc = parse_document(FIXTURES / name)
    assert doc.char_count > 50 and "\n\n" not in doc.text


def test_pdf_keeps_github_link():
    assert "github.com/example-candidate" in parse_document(FIXTURES / "sample_resume.pdf").text


def test_phone_and_national_id_are_redacted_but_numbers_that_matter_are_kept():
    text, count = redact_pii("Phone: +92 300 1234567 | CNIC 42101-1234567-1 | 2024 | k=4 | 5000 req/hr | v1.2.3")
    assert count == 2
    assert "1234567" not in text
    assert "2024" in text and "5000 req/hr" in text and "v1.2.3" in text


def test_unsupported_and_missing_files(tmp_path):
    bad = tmp_path / "cv.png"
    bad.write_bytes(b"x")
    with pytest.raises(ValueError):
        parse_document(bad)
    with pytest.raises(FileNotFoundError):
        parse_document(tmp_path / "nope.pdf")
