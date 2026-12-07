"""Interview artifact storage.

Every interview gets its own folder, ``output/interviews/<interview_id>/``,
so the MCP server can list and query past interviews. Each write is also
mirrored to the fixed §6 path (``output/prep/jd.json``,
``output/transcript.json``, ...) because the grader reads those exact paths:
the §6 paths always hold the most recently written interview.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Type, TypeVar

from pydantic import BaseModel

from src import config

T = TypeVar("T", bound=BaseModel)

PREP_ARTIFACTS = {"jd.json", "resume.json", "github.json", "gap_analysis.json", "question_plan.json"}
OUTPUT_ARTIFACTS = {"transcript.json", "scorecard.json", "report.pdf"}

STATUSES = (
    "prepping",
    "awaiting_review",
    "approved",
    "rejected",
    "in_progress",
    "completed",
    "scored",
    "failed",
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:30] or "candidate"


_META_LOCK = threading.Lock()


class InterviewStore:
    def __init__(self, output_dir: Path | None = None):
        self.output_dir = Path(output_dir or config.OUTPUT_DIR)
        self.interviews_dir = self.output_dir / "interviews"
        self.prep_dir = self.output_dir / "prep"

    # -- ids / metadata -------------------------------------------------
    def new_interview_id(self, label: str = "candidate") -> str:
        date = datetime.now(timezone.utc).strftime("%Y%m%d")
        return f"{_slug(label)}-{date}-{secrets.token_hex(2)}"

    def interview_dir(self, interview_id: str) -> Path:
        if not re.fullmatch(r"[a-z0-9\-]+", interview_id or ""):
            raise ValueError(f"invalid interview id: {interview_id!r}")
        return self.interviews_dir / interview_id

    def exists(self, interview_id: str) -> bool:
        try:
            return (self.interview_dir(interview_id) / "meta.json").exists()
        except ValueError:
            return False

    def create(self, interview_id: str, **meta) -> dict:
        record = {"interview_id": interview_id, "created_at": _now_iso(), "status": "prepping", **meta}
        self._write_meta(interview_id, record)
        return record

    def meta(self, interview_id: str) -> dict:
        path = self.interview_dir(interview_id) / "meta.json"
        if not path.exists():
            raise KeyError(interview_id)
        return json.loads(path.read_text(encoding="utf-8"))

    def update_meta(self, interview_id: str, **fields) -> dict:
        if "status" in fields and fields["status"] not in STATUSES:
            raise ValueError(f"unknown status {fields['status']!r}")
        # Prep nodes run in parallel and the web server writes meta too, so read-modify-write under a lock.
        with _META_LOCK:
            record = self.meta(interview_id)
            record.update(fields, updated_at=_now_iso())
            self._write_meta(interview_id, record)
        return record

    def _write_meta(self, interview_id: str, record: dict) -> None:
        folder = self.interview_dir(interview_id)
        folder.mkdir(parents=True, exist_ok=True)
        # Write then rename, so a reader in another process never sees a half-written file.
        tmp = folder / f"meta.json.{os.getpid()}.{threading.get_ident()}.tmp"
        tmp.write_text(json.dumps(record, indent=2), encoding="utf-8")
        os.replace(tmp, folder / "meta.json")

    def list_interviews(self) -> list[dict]:
        if not self.interviews_dir.exists():
            return []
        items = []
        for meta_path in sorted(self.interviews_dir.glob("*/meta.json")):
            record = json.loads(meta_path.read_text(encoding="utf-8"))
            record["has_scorecard"] = (meta_path.parent / "scorecard.json").exists()
            record["has_transcript"] = (meta_path.parent / "transcript.json").exists()
            items.append(record)
        return sorted(items, key=lambda r: r.get("created_at", ""), reverse=True)

    # -- artifacts ------------------------------------------------------
    def _fixed_path(self, name: str) -> Optional[Path]:
        if name in PREP_ARTIFACTS:
            return self.prep_dir / name
        if name in OUTPUT_ARTIFACTS:
            return self.output_dir / name
        return None

    def save_model(self, interview_id: str, name: str, model: BaseModel) -> Path:
        return self.save_bytes(interview_id, name, model.model_dump_json(indent=2).encode("utf-8"))

    def save_bytes(self, interview_id: str, name: str, data: bytes) -> Path:
        folder = self.interview_dir(interview_id)
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / name
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_bytes(data)
        tmp.replace(path)  # atomic: a crash never leaves a half-written file
        fixed = self._fixed_path(name)
        if fixed is not None:
            fixed.parent.mkdir(parents=True, exist_ok=True)
            fixed.write_bytes(data)
        return path

    def artifact_path(self, interview_id: str, name: str) -> Path:
        return self.interview_dir(interview_id) / name

    def load_model(self, interview_id: str, name: str, schema: Type[T]) -> Optional[T]:
        path = self.artifact_path(interview_id, name)
        if not path.exists():
            return None
        return schema.model_validate_json(path.read_text(encoding="utf-8"))
