from pydantic import BaseModel, Field


class AskRequest(BaseModel):
    course_id: str
    question: str = Field(min_length=1, max_length=2000)


class SourceOut(BaseModel):
    index: int
    chunk_id: str
    document_id: str
    heading_path: list[str]
    page: int | None


class AskResponse(BaseModel):
    answer: str
    sources: list[SourceOut]


# class AnswerRequest(BaseModel):
#     question_id: str
#     selected_index: int = Field(ge=0, le=9)


# class AnswerResponse(BaseModel):
#     correct: bool
#     correct_index: int
#     explanation: str | None
#     p_known: float
#     mastered: bool
#     next_review_days: int


class QuestionOut(BaseModel):
    id: str
    concept_id: str
    stem: str
    options: list[str]
    difficulty: float


# class NextResponse(BaseModel):
#     action: str
#     concept_id: str | None
#     question: QuestionOut | None


class CourseIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    language: str = "en"


# class ConceptIn(BaseModel):
#     course_id: str
#     name: str = Field(min_length=1, max_length=200)
#     description: str | None = None
#     prerequisite_ids: list[str] = []


# class GenerateQuestionIn(BaseModel):
#     concept_id: str
#     chunk_ids: list[str] = Field(min_length=1, max_length=5)
#     target_difficulty: float = Field(0.5, ge=0, le=1)


