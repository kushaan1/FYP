"""Stage-labelled pipeline errors.

Every failure in the end-to-end flow carries the stage that produced
it, so the frontend can tell the user exactly where things broke:
generation, validation, execution, or answer.
"""

from __future__ import annotations

from typing import Literal

Stage = Literal["generation", "validation", "execution", "answer", "configuration"]


class PipelineError(Exception):
    def __init__(self, stage: Stage, message: str, *, cypher: str | None = None):
        super().__init__(message)
        self.stage: Stage = stage
        self.message = message
        self.cypher = cypher

    def to_dict(self) -> dict:
        return {"stage": self.stage, "message": self.message, "cypher": self.cypher}
