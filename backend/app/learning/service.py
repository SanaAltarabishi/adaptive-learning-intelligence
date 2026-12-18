from dataclasses import dataclass, field
from app.core.config import Settings
from app.core.errors import ConflictError, StageLockedError, ValidationFailed
from app.learning.rules import BKTParams, update_mastery_weighted
from app.learning.rules import Action, choose_next, pick_question
from app.learning.rules import GAP_FOR_TOPUP, staircase_target
from app.learning.placement import start_difficulty
from app.learning.rules import (
    QuizOutcome,
    QuizPolicy,
    evaluate_review,
    evaluate_session,
    stars_for,
)
from app.learning.rules import ReviewState, next_due, quality_from_session, review
from app.learning.rules import (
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
from app.repositories.plan_quiz_repo import QuizRepo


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
    level: int = 0
    requires: list[str] = field(default_factory=list)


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

    def stage_map(
        self, user_id: str, course_id: str
    ) -> tuple[str, list[StageView], Action, dict[str, list[str]], bool]:
        """Course status, stage views, recommended action, prerequisites, active placement.
        One database round trip; raises NotFoundError unless the user owns the course.
        """
        b = self._repo.stage_map_bundle(user_id, course_id)
        concepts, prereqs, mastery = b["concepts"], b["prerequisites"], b["mastery"]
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
        eff = effective_prereqs([c["id"] for c in concepts], prereqs)
        level: dict[str, int] = {}
        requires: dict[str, list[str]] = {}
        for s in stages:  # topological order
            deps = [d for d in eff.get(s.concept_id, ()) if d in level]
            level[s.concept_id] = 1 + max(level[d] for d in deps) if deps else 0
            requires[s.concept_id] = [meta[d]["name"] for d in deps]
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
                level[s.concept_id],
                requires[s.concept_id],
            )
            for s in stages
        ]
        return (
            b["course"]["status"],
            views,
            choose_next(stages, b["due"]),
            prereqs,
            b.get("placement_pending", False),
        )

    def content_requests(
        self,
        course_id: str,
        views: list[StageView],
        prereqs_map: dict[str, list[str]] | None = None,
    ) -> tuple[list[str], list[str]]:
        by_id = {v.concept_id: v for v in views}
        raw_prereqs = (
            prereqs_map
            if prereqs_map is not None
            else self._repo.prerequisites(course_id)
        )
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
    ) -> tuple[ConceptInfo, StageView]:
        info = self._repo.concept_info(concept_id)
        _, views, *_ = self.stage_map(user_id, info.course_id)  # also proves ownership
        view = next((v for v in views if v.concept_id == concept_id), None)
        status = StageStatus(view.status) if view else None
        if status == StageStatus.PREPARING and allow_preparing:
            return info, view
        if status is None or not is_playable(status):
            reason = "locked" if status == StageStatus.LOCKED else "not available yet"
            raise StageLockedError(f"This stage is {reason}")
        return info, view

    def assert_unlocked(
        self, user_id: str, concept_id: str, allow_preparing: bool = False
    ) -> ConceptInfo:
        return self._assert_unlocked_view(user_id, concept_id, allow_preparing)[0]

    def start_quiz(self, user_id: str, concept_id: str) -> dict:
        _, view = self._assert_unlocked_view(user_id, concept_id)
        active = self._quiz.active_session(user_id, concept_id)
        if active:
            return active
        mastered = view.status == StageStatus.MASTERED.value
        p = view.p_known
        if (
            p == 0.0
        ):  # first quiz of this stage: the level test only picks the difficulty
            placed = self._repo.placement_estimate(user_id, concept_id)
            p = start_difficulty(placed[0]) if placed else self._params.p_init
        return self._quiz.create_session(
            user_id, concept_id, p, "review" if mastered else "quiz"
        )

    def _initial_p(self, user_id: str, concept_id: str) -> float:
        """BKT prior of a stage nobody has answered yet: the level test's p_init for this concept."""
        placed = self._repo.placement_estimate(user_id, concept_id)
        return placed[1] if placed else self._params.p_init

    def next_question(self, user_id: str, session_id: str) -> QuizStep:
        ctx = self._repo.next_question_context(user_id, session_id)
        s, asked, qs, seen = ctx["session"], ctx["asked"], ctx["questions"], ctx["seen"]
        fresh = [(q.id, q.difficulty) for q in qs if q.id not in seen]
        pool = fresh or [(q.id, q.difficulty) for q in qs]
        start_p = s.get("start_p")
        target = staircase_target(
            float(start_p if start_p is not None else self._params.p_init),
            ctx["outcomes"],
        )
        qid = pick_question([c for c in pool if c[0] not in asked], target)
        if qid is None:
            self._quiz.finish(session_id, "failed", 0)
            return QuizStep("failed")
        chosen = next(q for q in qs if q.id == qid)
        gap = abs(chosen.difficulty - target)
        room = len(qs) < 2 * self._s.stage_target_questions
        return QuizStep(
            "continue",
            chosen,
            wanted_difficulty=target if gap > GAP_FOR_TOPUP and room else None,
        )

    def answer(
        self, user_id: str, session_id: str, question_id: str, selected: int
    ) -> AnswerResult:
        ctx = self._repo.answer_context(user_id, session_id, question_id)
        s, q, asked = ctx["session"], ctx["question"], ctx["asked"]
        if q.concept_id != s["concept_id"]:
            raise ValidationFailed("Question does not belong to this stage")
        if q.id in asked:
            raise ConflictError("Question already answered in this session")
        if not 0 <= selected < len(q.options):
            raise ValidationFailed("Option index out of range")

        correct = selected == q.correct_index
        prior = ctx["prior"]
        p_before = self._initial_p(user_id, q.concept_id) if prior is None else prior
        p = update_mastery_weighted(
            p_before,
            correct,
            self._params,
            self._s.repeat_question_weight if q.id in ctx["seen"] else 1.0,
        )
        is_review = s.get("kind") == "review"
        self._repo.record_attempt(
            user_id,
            q,
            session_id,
            selected,
            correct,
            p,
            p_before=p_before,
            max_attempts=3 if is_review else self._policy.max_attempts,
        )

        attempts = s["attempts"] + 1
        correct_total = s["correct"] + (1 if correct else 0)
        remaining = ctx["active_count"] - len(asked) - 1
        outcome = (
            evaluate_review(correct_total, attempts, remaining)
            if is_review
            else evaluate_session(p, attempts, remaining, self._policy)
        )
        stars = 0
        if outcome != QuizOutcome.CONTINUE:
            stars = self._finish(
                user_id,
                q.concept_id,
                session_id,
                outcome,
                is_review,
                correct_total,
                attempts,
                ctx["review"],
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

    def _finish(
        self,
        user_id,
        concept_id,
        session_id,
        outcome,
        is_review,
        correct_total,
        attempts,
        stored_review,
    ) -> int:
        """Close the session, schedule the next review (SM-2) and, if passed, mark mastery."""
        passed = outcome == QuizOutcome.PASSED
        stars = stars_for(correct_total, attempts) if passed else 0
        new_state = review(
            ReviewState(*stored_review) if stored_review else ReviewState(),
            quality_from_session(correct_total, attempts, passed),
        )
        self._repo.finalize_quiz(
            user_id,
            concept_id,
            session_id,
            outcome.value,
            stars,
            mark_mastered=passed and not is_review,
            easiness=new_state.easiness,
            interval=new_state.interval_days,
            reps=new_state.repetitions,
            due_at=next_due(utcnow(), new_state),
        )
        return stars
