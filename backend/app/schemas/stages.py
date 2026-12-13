from typing import Literal

from pydantic import BaseModel, Field


class CourseOut(BaseModel):
    id: str
    title: str
    language: str
    status: str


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


class ReportIn(BaseModel):
    reason: Literal["wrong_answer", "unclear", "off_topic", "other"]
    note: str | None = Field(default=None, max_length=500)


class ReportOut(BaseModel):
    reported: bool
    quarantined: bool


