from dataclasses import dataclass

from app.core.config import Settings
from app.core.errors import (
    ConflictError,
    NotFoundError,
    StageLockedError,
    ValidationFailed,
)
from app.learning.bkt import BKTParams, update_mastery_weighted
from app.learning.decisions import Action, choose_next, pick_question
from app.learning.difficulty import GAP_FOR_TOPUP, staircase_target
from app.learning.quiz import (
    QuizOutcome,
    QuizPolicy,
    evaluate_review,
    evaluate_session,
    stars_for,
)
from app.learning.sm2 import ReviewState, next_due, quality_from_session, review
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
    outcome: str
    question: QuestionRow | None = None
    stars: int = 0
    wanted_difficulty: float | None = None


@dataclass
class AnswerResult:
    correct: bool
    correct_index: int
    explanation: str | None
    p_before: float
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

    def _stages(self, user_id: str, course_id: str) -> list[Stage]:
        if not self._repo.owns_course(user_id, course_id):
            raise NotFoundError("Course not found")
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
            mastered=self._repo.mastered_ids(user_id, course_id),
        )

    def stage_map_fast(self, user_id: str, course_id: str) -> tuple[str, list[StageView], Action, dict[str, list[str]], bool]:
        if callable(getattr(type(self._repo), "stage_map_bundle", None)):
            b = self._repo.stage_map_bundle(user_id, course_id)
            concepts = b["concepts"]
            prereqs = b["prerequisites"]
            mastery = b["mastery"]
            stages = compute_stages(
                [c["id"] for c in concepts],
                prereqs,
                {k: v[0] for k, v in mastery.items()},
                {k: v[1] for k, v in mastery.items()},
                b["question_counts"],
                self._s.mastery_threshold,
                self._s.min_questions_per_stage,
                mastered=b["mastered"],
            )
            meta = {c["id"]: c for c in concepts}
            due = set(b["due"])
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
            return (
                b["course"]["status"],
                views,
                choose_next(stages, b["due"]),
                prereqs,
                b["has_active_placement"],
            )
        views, action = self.stage_map(user_id, course_id)
        return "ready", views, action, self._repo.prerequisites(course_id), False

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
        self,
        course_id: str,
        views: list[StageView],
        prereqs_map: dict[str, list[str]] | None = None,
    ) -> tuple[list[str], list[str]]:
        by_id = {v.concept_id: v for v in views}
        raw_prereqs = prereqs_map if prereqs_map is not None else self._repo.prerequisites(course_id)
        prereqs = effective_prereqs([v.concept_id for v in views], raw_prereqs)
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

    def _assert_unlocked_view(
        self, user_id: str, concept_id: str, allow_preparing: bool = False
    ) -> tuple[ConceptInfo, StageView | None]:
        info = self._repo.concept_info(concept_id)
        if callable(getattr(type(self._repo), "stage_map_bundle", None)):
            _, views, _, _, _ = self.stage_map_fast(user_id, info.course_id)
            view = next((v for v in views if v.concept_id == concept_id), None)
            status = StageStatus(view.status) if view else None
        else:
            stage = next(
                (s for s in self._stages(user_id, info.course_id) if s.concept_id == concept_id),
                None,
            )
            view = None
            status = stage.status if stage else None

        if status is not None and allow_preparing and status == StageStatus.PREPARING:
            return info, view
        if status is None or not is_playable(status):
            reason = (
                "locked"
                if status == StageStatus.LOCKED
                else "not available yet"
            )
            raise StageLockedError(f"This stage is {reason}")
        return info, view

    def assert_unlocked(
        self, user_id: str, concept_id: str, allow_preparing: bool = False
    ) -> ConceptInfo:
        info, _ = self._assert_unlocked_view(user_id, concept_id, allow_preparing)
        return info

    def start_quiz(self, user_id: str, concept_id: str) -> dict:
        info, view = self._assert_unlocked_view(user_id, concept_id)
        active = self._quiz.active_session(user_id, concept_id)
        if active:
            return active
        if view is not None:
            mastered = view.status == StageStatus.MASTERED.value
            p = self._params.p_init if view.p_known == 0.0 else view.p_known
        else:
            mastered = concept_id in self._repo.mastered_ids(user_id, info.course_id)
            raw_p = self._repo.get_mastery(user_id, concept_id)
            p = self._params.p_init if raw_p is None else raw_p
        return self._quiz.create_session(
            user_id, concept_id, p, "review" if mastered else "quiz"
        )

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
        qs = self._repo.questions_for_concept(s["concept_id"])
        seen = self._repo.seen_question_ids(user_id, s["concept_id"])
        fresh = [(q.id, q.difficulty) for q in qs if q.id not in seen]
        pool = fresh or [(q.id, q.difficulty) for q in qs]
        target = staircase_target(
            float(s.get("start_p") if s.get("start_p") is not None else self._params.p_init),
            self._quiz.session_outcomes(session_id))
        qid = pick_question([c for c in pool if c[0] not in asked], target)
        if qid is None:
            self._quiz.finish(session_id, "failed", 0)
            return QuizStep("failed")
        chosen = next(q for q in qs if q.id == qid)
        gap = abs(chosen.difficulty - target)
        room = len(qs) < 2 * self._s.stage_target_questions
        return QuizStep("continue", chosen,
                        wanted_difficulty=target if gap > GAP_FOR_TOPUP and room else None)

    def answer(
        self, user_id: str, session_id: str, question_id: str, selected: int
    ) -> AnswerResult:
        fast = callable(getattr(type(self._repo), "answer_context", None))
        if fast:
            ctx = self._repo.answer_context(user_id, session_id, question_id)
            s = ctx["session"]
            q = ctx["question"]
            asked = ctx["asked"]
            seen = ctx["seen"]
            prior = ctx["prior"]
            active_count = ctx["active_count"]
            stored_review = ctx["review"]
        else:
            s = self._owned_active_session(user_id, session_id)
            q = self._repo.get_question(question_id)
            asked = self._quiz.asked_question_ids(session_id)
            prior = self._repo.get_mastery(user_id, q.concept_id)
            seen = self._repo.seen_question_ids(user_id, q.concept_id)
            active_count = None
            stored_review = None

        if q.concept_id != s["concept_id"]:
            raise ValidationFailed("Question does not belong to this stage")
        if q.id in asked:
            raise ConflictError("Question already answered in this session")
        if not 0 <= selected < len(q.options):
            raise ValidationFailed("Option index out of range")

        correct = selected == q.correct_index
        p_before = self._params.p_init if prior is None else prior
        seen_before = q.id in seen
        p = update_mastery_weighted(
            p_before,
            correct,
            self._params,
            self._s.repeat_question_weight if seen_before else 1.0,
        )
        is_review = s.get("kind") == "review"
        max_att = 3 if is_review else self._policy.max_attempts
        self._repo.record_attempt(
            user_id, q, session_id, selected, correct, p, p_before=p_before, max_attempts=max_att
        )

        attempts = s["attempts"] + 1
        correct_total = s["correct"] + (1 if correct else 0)
        total_active = active_count if active_count is not None else self._repo.active_question_count(q.concept_id)
        remaining = total_active - len(asked) - 1
        outcome = (evaluate_review(correct_total, attempts, remaining) if is_review
                   else evaluate_session(p, attempts, remaining, self._policy))
        stars = 0
        if outcome != QuizOutcome.CONTINUE:
            passed = outcome == QuizOutcome.PASSED
            stars = stars_for(correct_total, attempts) if passed else 0
            stored = stored_review if fast else self._repo.get_review(user_id, q.concept_id)
            new_state = review(
                ReviewState(*stored) if stored else ReviewState(),
                quality_from_session(correct_total, attempts, passed),
            )
            if fast:
                self._repo.finalize_quiz(
                    user_id,
                    q.concept_id,
                    session_id,
                    outcome.value,
                    stars,
                    mark_mastered=(passed and not is_review),
                    easiness=new_state.easiness,
                    interval=new_state.interval_days,
                    reps=new_state.repetitions,
                    due_at=next_due(utcnow(), new_state),
                )
            else:
                self._quiz.finish(session_id, outcome.value, stars)
                if passed and not is_review:
                    self._repo.mark_mastered(user_id, q.concept_id)
                self._repo.save_review(
                    user_id, q.concept_id, new_state.easiness, new_state.interval_days,
                    new_state.repetitions, next_due(utcnow(), new_state),
                )
        return AnswerResult(
            correct,
            q.correct_index,
            q.explanation,
            p_before,
            p,
            outcome.value,
            stars,
            attempts,
            outcome == QuizOutcome.PASSED,
        )
