from pydantic import BaseModel, Field


class PlanMilestone(BaseModel):
    concept_id: str
    objective: str = Field(min_length=1, max_length=500)
    activities: list[str] = Field(min_length=1, max_length=6)
    estimated_minutes: int = Field(ge=5, le=180)


class LearningPlan(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    overview: str = Field(min_length=1, max_length=1200)
    milestones: list[PlanMilestone] = Field(min_length=1, max_length=50)


class PlanGenerateIn(BaseModel):
    reason: str | None = Field(default=None, max_length=500)
    goal: str | None = Field(default=None, max_length=200)
    daily_minutes: int | None = Field(default=None, ge=5, le=240)


class PlanOut(BaseModel):
    id: str
    status: str
    reason: str | None = None
    goal: str | None = None
    daily_minutes: int | None = None
    plan: LearningPlan


class PlanAcceptOut(BaseModel):
    acknowledgment: str
    plan: PlanOut
