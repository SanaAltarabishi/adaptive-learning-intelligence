from pydantic import BaseModel, Field


class PlacementStatusOut(BaseModel):
    state: str  # unavailable | preparing | not_started | active | done | skipped
    session_id: str | None = None
    max_questions: int = 0


class PlacementQuestionOut(BaseModel):
    id: str
    stem: str
    options: list[str]
    concept: str = ""


class PlacementConceptResultOut(BaseModel):
    concept_id: str
    name: str
    correct: int
    total: int
    score: float  # 0..1 (guessing-corrected)
    p_init: float  # initial BKT probability the stage starts from


class PlacementResultOut(BaseModel):
    level: float  # 0..1, mean score of the tested concepts
    correct: int
    total: int
    concepts: list[PlacementConceptResultOut]


class PlacementTestOut(BaseModel):
    session_id: str
    status: str  # active | done
    questions: list[PlacementQuestionOut]
    result: PlacementResultOut | None = None


class PlacementAnswerIn(BaseModel):
    question_id: str
    selected_index: int = Field(ge=0, le=9)


class PlacementSubmitIn(BaseModel):
    answers: list[PlacementAnswerIn] = Field(min_length=1, max_length=50)
