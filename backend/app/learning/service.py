from dataclasses import dataclass

from app.core.config import Settings
from app.core.errors import (
    ConflictError,
    NotFoundError,
    StageLockedError,
    ValidationFailed,
)
from app.learning.bkt import BKTParams, update_mastery
from app.learning.decisions import Action, choose_next
from app.learning.quiz import (
    QuizOutcome,
    QuizPolicy,
    evaluate_session,
    next_question_id,
    stars_for,
)
from app.learning.sm2 import ReviewState, next_due, quality_from_outcome, review
from app.learning.stages import (
    Stage,
    StageStatus,
    compute_stages,
    effective_prereqs,
    is_playable,
)
from app.repositories.learning_repo import (
    ConceptInfo,
    LearningRepo,
    QuestionRow,
    utcnow,
)
from app.repositories.quiz_repo import QuizRepo


@dataclass
class StageView:
    concept_id: str
    name: str
    description: str | None
    status: str
    p_known: float
    order: int
    due_review: bool
    content_status: str = "pending"


@dataclass
class QuizStep:
    outcome: str  # continue | passed | failed
    question: QuestionRow | None = None
    stars: int = 0


@dataclass
class AnswerResult:
    correct: bool
    correct_index: int
    explanation: str | None
    p_known: float
    outcome: str
    stars: int
    attempts: int
    mastered: bool


class LearningService:
    def __init__(self, repo: LearningRepo, quiz: QuizRepo, s: Settings) -> None:
        self._repo, self._quiz, self._s = repo, quiz, s
        self._params = BKTParams(
            s.bkt_p_init, s.bkt_p_learn, s.bkt_p_slip, s.bkt_p_guess
        )
        self._policy = QuizPolicy(
            s.quiz_min_attempts, s.quiz_max_attempts, s.mastery_threshold
        )

    # --- stage map
    def _stages(self, user_id: str, course_id: str) -> list[Stage]:
        concepts = self._repo.concepts(course_id)
        mastery = self._repo.mastery(user_id, course_id)
        return compute_stages(
            [c["id"] for c in concepts],
            self._repo.prerequisites(course_id),
            {k: v[0] for k, v in mastery.items()},
            {k: v[1] for k, v in mastery.items()},
            self._repo.active_question_counts(course_id),
            self._s.mastery_threshold,
            self._s.min_questions_per_stage,
        )

    def stage_map(self, user_id: str, course_id: str) -> tuple[list[StageView], Action]:
        stages = self._stages(user_id, course_id)
        meta = {c["id"]: c for c in self._repo.concepts(course_id)}
        due = set(self._repo.due_concepts(user_id, course_id))
        views = [
            StageView(
                s.concept_id,
                meta[s.concept_id]["name"],
                meta[s.concept_id]["description"],
                s.status.value,
                s.p_known,
                s.order,
                s.concept_id in due,
                meta[s.concept_id].get("content_status", "pending"),
            )
            for s in stages
        ]
        return views, choose_next(stages, [c for c in due])

    def content_requests(
        self, course_id: str, views: list[StageView]
    ) -> tuple[list[str], list[str]]:
        """Which concepts need their questions generated: (urgent, prefetch).
        urgent   = the student can open the stage now but its content was never requested;
        prefetch = still locked, but every prerequisite is open or done, i.e. it is the next
                   stage after the one in progress (one step ahead only, never the whole course).
        'failed' concepts are not retried automatically - only on an explicit retry."""
        by_id = {v.concept_id: v for v in views}
        prereqs = effective_prereqs(
            [v.concept_id for v in views], self._repo.prerequisites(course_id)
        )
        urgent = [
            v.concept_id
            for v in views
            if v.status == StageStatus.PREPARING.value and v.content_status == "pending"
        ]
        open_states = {
            StageStatus.MASTERED.value,
            StageStatus.AVAILABLE.value,
            StageStatus.IN_PROGRESS.value,
        }
        # , StageStatus.PREPARING.value}
        ahead = [
            v.concept_id
            for v in views
            if v.status == StageStatus.LOCKED.value
            and v.content_status == "pending"
            and all(
                by_id[d].status in open_states for d in prereqs.get(v.concept_id, ())
            )
        ]
        return urgent, ahead[: self._s.stage_prefetch_limit]

    def assert_unlocked(
        self, user_id: str, concept_id: str, allow_preparing: bool = False
    ) -> ConceptInfo:
        """Server-side gate: the client can never reach a stage whose prerequisites are unmet.
        allow_preparing: the learning phase (explanations/chat) needs no questions, so a stage
        whose quiz is still being generated can already be studied."""
        info = self._repo.concept_info(concept_id)
        stage = next(
            (
                s
                for s in self._stages(user_id, info.course_id)
                if s.concept_id == concept_id
            ),
            None,
        )
        if (
            stage is not None
            and allow_preparing
            and stage.status == StageStatus.PREPARING
        ):
            return info
        if stage is None or not is_playable(stage.status):
            reason = (
                "locked"
                if stage and stage.status == StageStatus.LOCKED
                else "not available yet"
            )
            raise StageLockedError(f"This stage is {reason}")
        return info

    # --- quiz
    def start_quiz(self, user_id: str, concept_id: str) -> dict:
        self.assert_unlocked(user_id, concept_id)
        return self._quiz.active_session(
            user_id, concept_id
        ) or self._quiz.create_session(user_id, concept_id)

    def _owned_active_session(self, user_id: str, session_id: str) -> dict:
        s = self._quiz.get_session(session_id)
        if not s or s["user_id"] != user_id:
            raise NotFoundError("Quiz session not found")
        if s["status"] != "active":
            raise ConflictError("Quiz session already finished")
        return s

    def next_question(self, user_id: str, session_id: str) -> QuizStep:
        s = self._owned_active_session(user_id, session_id)
        asked = self._quiz.asked_question_ids(session_id)
        p = self._repo.get_mastery(user_id, s["concept_id"])
        qs = self._repo.questions_for_concept(s["concept_id"])
        qid = next_question_id(
            [(q.id, q.difficulty) for q in qs],
            asked,
            self._params.p_init if p is None else p,
        )
        if qid is None:
            self._quiz.finish(session_id, "failed", 0)
            return QuizStep("failed")
        return QuizStep("continue", next(q for q in qs if q.id == qid))

    def answer(
        self, user_id: str, session_id: str, question_id: str, selected: int
    ) -> AnswerResult:
        s = self._owned_active_session(user_id, session_id)
        q = self._repo.get_question(question_id)
        if q.concept_id != s["concept_id"]:
            raise ValidationFailed("Question does not belong to this stage")
        asked = self._quiz.asked_question_ids(session_id)
        if q.id in asked:
            raise ConflictError("Question already answered in this session")
        if not 0 <= selected < len(q.options):
            raise ValidationFailed("Option index out of range")

        correct = selected == q.correct_index  # deterministic grading, never the LLM
        prior = self._repo.get_mastery(user_id, q.concept_id)
        p = update_mastery(
            self._params.p_init if prior is None else prior, correct, self._params
        )
        stored = self._repo.get_review(user_id, q.concept_id)
        new_state = review(
            ReviewState(*stored) if stored else ReviewState(),
            quality_from_outcome(correct, q.difficulty),
        )
        self._repo.record_attempt(
            user_id,
            q,
            session_id,
            selected,
            correct,
            p,
            new_state.easiness,
            new_state.interval_days,
            new_state.repetitions,
            next_due(utcnow(), new_state),
        )

        attempts = s["attempts"] + 1
        correct_total = s["correct"] + (1 if correct else 0)
        remaining = len(self._repo.questions_for_concept(q.concept_id)) - len(asked) - 1
        outcome = evaluate_session(p, attempts, remaining, self._policy)
        stars = 0
        if outcome != QuizOutcome.CONTINUE:
            stars = (
                stars_for(correct_total, attempts)
                if outcome == QuizOutcome.PASSED
                else 0
            )
            self._quiz.finish(session_id, outcome.value, stars)
        return AnswerResult(
            correct,
            q.correct_index,
            q.explanation,
            p,
            outcome.value,
            stars,
            attempts,
            p >= self._s.mastery_threshold,
        )
