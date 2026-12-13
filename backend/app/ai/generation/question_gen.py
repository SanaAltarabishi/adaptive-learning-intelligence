import json
import logging

from pydantic import BaseModel, Field, ValidationError, model_validator

from app.ai.llm.base import LLMProvider
from app.core.errors import ValidationFailed

log = logging.getLogger(__name__)

SYSTEM = (
    "You write multiple-choice questions strictly from the provided source text. "
    "Return JSON: {\"stem\": str, \"options\": [4 strings], \"correct_index\": 0-3, "
    "\"difficulty\": number 0-1, \"explanation\": str}. Exactly one option is correct."
)


class GeneratedMCQ(BaseModel):
    stem: str = Field(min_length=5)
    options: list[str] = Field(min_length=4, max_length=4)
    correct_index: int = Field(ge=0, le=3)
    difficulty: float = Field(ge=0, le=1)
    explanation: str = ""

    @model_validator(mode="after")
    def _distinct(self):
        if len({o.strip().lower() for o in self.options}) != 4:
            raise ValueError("options must be distinct")
        return self


async def generate_mcq(llm: LLMProvider, source_text: str, target_difficulty: float,
                       retries: int = 2) -> GeneratedMCQ:
    """The LLM only drafts. Output is schema-validated; stored as 'draft' until approved.
    Grading later uses the stored correct_index, never the LLM."""
    user = f"Target difficulty: {target_difficulty:.2f}\n\nSource text:\n{source_text}"
    last: Exception | None = None
    for _ in range(retries + 1):
        raw = await llm.generate(SYSTEM, user, json_mode=True)
        try:
            return GeneratedMCQ.model_validate(json.loads(raw))
        except (json.JSONDecodeError, ValidationError) as exc:
            last = exc
            log.warning("MCQ validation failed: %s", exc)
    raise ValidationFailed(f"Could not generate a valid question: {last}")
