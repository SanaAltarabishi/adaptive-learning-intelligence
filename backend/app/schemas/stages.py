from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class CourseOut(BaseModel):
    id: str
    title: str
    language: str
    status: str
    documents: int = 0


class DocumentOut(BaseModel):
    id: str
    title: str
    source_uri: str | None = None
    created_at: datetime
    chunks: int = 0


class StageOut(BaseModel):
    concept_id: str
    name: str
    description: str | None
    status: str
    p_known: float
    order: int
    due_review: bool
    content_status: str = "pending"


class RecommendedOut(BaseModel):
    type: str
    concept_id: str | None


class StageMapOut(BaseModel):
    course_status: str
    stages: list[StageOut]
    recommended: RecommendedOut
    mastered_count: int = 0
    total_count: int = 0


class StageDetailOut(BaseModel):
    concept_id: str
    name: str
    description: str | None
    status: str
    p_known: float
    content_status: str = "pending"


class QuizStartOut(BaseModel):
    session_id: str


class QuestionOut(BaseModel):
    id: str
    stem: str
    options: list[str]
    difficulty: float


class QuizNextOut(BaseModel):
    outcome: str
    question: QuestionOut | None = None


class AnswerIn(BaseModel):
    question_id: str
    selected_index: int = Field(ge=0, le=9)


class AnswerOut(BaseModel):
    correct: bool
    correct_index: int
    explanation: str | None
    p_before: float
    p_known: float
    outcome: str
    stars: int
    attempts: int
    mastered: bool


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=4000)


class StageChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    history: list[ChatTurn] = Field(default_factory=list, max_length=20)
    active_question_id: str | None = None
    last_question_id: str | None = None
    last_selected_index: int | None = Field(default=None, ge=0, le=9)


class SourceOut(BaseModel):
    index: int
    chunk_id: str
    document_id: str
    heading_path: list[str]
    page: int | None


class StageChatOut(BaseModel):
    answer: str
    sources: list[SourceOut]
    mode: str


class StageLessonOut(BaseModel):
    concept_id: str
    status: str = "ready"  # "ready" | "preparing" (content is a raw course excerpt)
    quality: str = "structured"  # "structured" | "legacy" | "fallback" (see lesson_service)
    title: str
    mode: str
    content: str
    sources: list[SourceOut]


class ConceptProgressOut(BaseModel):
    concept_id: str
    name: str
    p_known: float
    attempts: int
    mastered: bool


class AttemptHistoryOut(BaseModel):
    id: str
    concept_id: str
    concept_name: str
    difficulty: float
    selected_index: int
    correct_index: int
    correct: bool
    p_before: float | None = None
    p_after: float | None = None
    created_at: datetime


class CourseProfileOut(BaseModel):
    total_attempts: int
    correct_attempts: int
    accuracy: float
    current_streak: int
    mastered_count: int
    weak_concepts: list[str]
    concepts: list[ConceptProgressOut]
    history: list[AttemptHistoryOut]


class ReportIn(BaseModel):
    reason: Literal["wrong_answer", "unclear", "off_topic", "other"]
    note: str | None = Field(default=None, max_length=500)


class ReportOut(BaseModel):
    reported: bool
    quarantined: bool



