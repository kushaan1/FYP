"""Audit trail for evaluation: one JSON object per line (JSONL).

Every question / Cypher run appends one record to
backend/logs/audit.jsonl (override with AUDIT_LOG_PATH in .env),
capturing exactly what the evaluation needs to reproduce a run:

  timestamp, request_id, endpoint, question, generation_mode,
  generation_source, model, prompt sent to the model, the model's
  raw output, generated_cypher (untouched baseline), executed_cypher,
  optimised, warnings, row_count, generation/execution/total ms,
  Ollama token/timing stats, and -- on failure -- the stage and
  error message with the offending Cypher.

JSONL because it appends safely, survives crashes mid-write, and
loads straight into pandas (pd.read_json(..., lines=True)) for the
baseline-vs-optimiser comparison. Logging must never break a query:
any failure to write is swallowed.
"""

from __future__ import annotations

import json
import os
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
_lock = threading.Lock()


def audit_path() -> Path:
    configured = os.getenv("AUDIT_LOG_PATH", "").strip()
    if configured:
        path = Path(configured).expanduser()
        return path if path.is_absolute() else BACKEND_DIR / path
    return BACKEND_DIR / "logs" / "audit.jsonl"


def record(event: dict) -> None:
    """Append one audit record. Never raises."""
    try:
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "request_id": uuid.uuid4().hex[:12],
            **event,
        }
        path = audit_path()
        with _lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")
    except Exception:
        pass
