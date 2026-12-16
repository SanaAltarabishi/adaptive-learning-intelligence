from pydantic import BaseModel, Field


class PlacementStatusOut(BaseModel):
    state: str  # unavailable | not_started | active | done | skipped
    session_id: str | None = None
    max_questions: int = 0


class PlacementQuestionOut(BaseModel):
    id: str
    stem: str
    options: list[str]


class PlacementResultOut(BaseModel):
    placed_out: int  # stages treated as already mastered
    total: int
    level: float  # 0..1
    correct: int
    asked: int


class PlacementNextOut(BaseModel):
    phase: str  # preparing | question | done
    question: PlacementQuestionOut | None = None
    answered: int
    max_questions: int
    result: PlacementResultOut | None = None


class PlacementAnswerIn(BaseModel):
    question_id: str
    selected_index: int = Field(ge=0, le=9)


class PlacementAnswerOut(BaseModel):
    correct: bool
    correct_index: int
    explanation: str | None
    done: bool
    result: PlacementResultOut | None = None
