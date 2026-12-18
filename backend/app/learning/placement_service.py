"""placement_service (merged module).
- placement_prep: Starts (or resumes) the generation of the placement-test questions of a course.
- placement_service: Placement test orchestration: a FIXED test, fully generated before the student starts.
"""
import logging
from app.core.config import (Settings)
from app.core.errors import (ConflictError, NotFoundError, ValidationFailed)
from app.learning.placement import (MIN_STAGES_FOR_PLACEMENT, QUESTIONS_PER_CONCEPT, estimate, grade, level_of, select_concepts)
from app.learning.rules import (stable_order)
from app.repositories.jobs_repo import (PRIORITY_QUESTIONS)


# ==================== placement_prep ====================
log = logging.getLogger(__name__)


def prepare_placement(content, jobs, course_id: str, order: list[str]) -> list[str]:
    """`order` = concept ids in topological order. Returns the concepts of the test (empty when
    the course is too small for one)."""
    chosen = select_concepts(order)
    if not chosen:
        return []
    selected = content.save_placement_concepts(course_id, chosen)  # keeps an earlier choice
    for concept_id in content.concepts_missing_probe_questions(selected, QUESTIONS_PER_CONCEPT):
        content.set_concept_status(concept_id, "queued", None)
        jobs.enqueue_placement_probe(concept_id, PRIORITY_QUESTIONS)
    log.info("placement test of course %s: %s concepts", course_id, len(selected))
    return selected


# ==================== placement_service ====================
class PlacementService:
    def __init__(self, placements, learning, content, jobs, settings: Settings) -> None:
        self._p, self._l, self._c, self._jobs, self._s = (
            placements, learning, content, jobs, settings,
        )

    # ------------------------------------------------------------------ status
    def _check_owner(self, user_id: str, course_id: str) -> None:
        if not self._l.owns_course(user_id, course_id):
            raise NotFoundError("Course not found")

    def _order(self, course_id: str) -> list[str]:
        concepts = self._l.concepts(course_id)  # ordered by order_index, name
        return stable_order([c["id"] for c in concepts], self._l.prerequisites(course_id))

    def status(self, user_id: str, course_id: str) -> dict:
        """state: unavailable | preparing | not_started | active | done | skipped."""
        self._check_owner(user_id, course_id)
        row = self._p.latest(user_id, course_id)
        if row:
            total = len((row.get("state") or {}).get("question_ids") or [])
            return {
                "state": row["status"],
                "max_questions": total,
                "session_id": row["id"] if row["status"] == "active" else None,
            }
        info = self._c.course_status(course_id)
        if not info:
            raise NotFoundError("Course not found")
        if (
            info["status"] != "ready"
            or len(self._l.concepts(course_id)) < MIN_STAGES_FOR_PLACEMENT
            or self._l.has_progress(user_id, course_id)
        ):
            return {"state": "unavailable", "max_questions": 0, "session_id": None}
        items = self._p.items(course_id)
        if not items:
            # A course processed before the fixed test existed: prepare it now (idempotent).
            self._prepare_legacy(course_id)
            return {"state": "preparing", "max_questions": 0, "session_id": None}
        return {"state": "not_started", "max_questions": len(items), "session_id": None}

    def _prepare_legacy(self, course_id: str) -> None:
        self._c.set_course_status(course_id, "processing", "Preparing your level test")
        prepare_placement(self._c, self._jobs, course_id, self._order(course_id))
        self._c.finalize_course_readiness(course_id, None)

    # ------------------------------------------------------------------- start
    def start(self, user_id: str, course_id: str) -> dict:
        current = self.status(user_id, course_id)
        if current["state"] == "active":
            return current
        if current["state"] != "not_started":
            raise ConflictError("A placement test is not available for this course")
        items = self._p.items(course_id)
        state = {
            "order": self._order(course_id),
            "question_ids": [i["question_id"] for i in items],
            "answers": {},
        }
        row = self._p.create(user_id, course_id, state)  # double tap -> the running one
        return {
            "state": "active" if row["status"] == "active" else row["status"],
            "session_id": row["id"] if row["status"] == "active" else None,
            "max_questions": len(state["question_ids"]),
        }

    def skip(self, user_id: str, course_id: str) -> None:
        self._check_owner(user_id, course_id)
        if self._p.latest(user_id, course_id) and not self._p.has_active(user_id, course_id):
            return
        self._p.skip(user_id, course_id)
        self._start_first_stage(course_id, self._order(course_id))

    # -------------------------------------------------------------------- test
    def test(self, user_id: str, session_id: str) -> dict:
        """The complete test, no answers included. One query for all questions."""
        row = self._owned(user_id, session_id)
        if row["status"] == "skipped":
            raise ConflictError("This placement test was skipped")
        result = self._result_view(row) if row["status"] == "done" else None
        ids = (row["state"] or {}).get("question_ids") or []
        names = {c["id"]: c["name"] for c in self._l.concepts(row["course_id"])}
        by_id = {q.id: q for q in self._l.questions_by_ids(ids)}
        questions = [
            {"id": q.id, "stem": q.stem, "options": q.options,
             "concept": names.get(q.concept_id, "")}
            for qid in ids if (q := by_id.get(qid))
        ]
        return {"session_id": row["id"], "status": row["status"], "questions": questions,
                "result": result}

    # ------------------------------------------------------------------ submit
    def submit(self, user_id: str, session_id: str, answers: list[dict]) -> dict:
        row = self._owned(user_id, session_id)
        if row["status"] == "done":
            return self._result_view(row)  # duplicate submit: the stored result, nothing recomputed
        if row["status"] != "active":
            raise ConflictError("This placement test was skipped")
        state = row["state"] or {}
        if not state.get("question_ids"):
            raise ConflictError("This placement test is outdated. Skip it or start again.")
        chosen = {a["question_id"]: int(a["selected_index"]) for a in answers}
        unknown = set(chosen) - set(state["question_ids"])
        if unknown:
            raise ValidationFailed("Answer does not belong to this placement test")
        questions = self._l.questions_by_ids(state["question_ids"])  # a quarantined one is dropped
        if not questions:
            raise ConflictError("This placement test has no usable questions. Skip it or retry.")
        missing = [q.id for q in questions if q.id not in chosen]
        if missing:
            raise ValidationFailed("Answer every question before submitting")
        for q in questions:
            if not 0 <= chosen[q.id] < len(q.options):
                raise ValidationFailed("Option index out of range")
        tested = grade([(q.concept_id, q.id, q.correct_index) for q in questions], chosen)
        order = state["order"]
        results = estimate(order, tested, self._s.bkt_p_init)  # deterministic, never the LLM
        level = level_of(results)
        state = {**state, "answers": chosen}
        try:
            self._p.submit(row["id"], user_id, row["course_id"], state, level, results,
                           row["version"])
        except ConflictError:
            latest = self._p.get(session_id)
            if latest and latest["status"] == "done":  # concurrent submit won: same result
                return self._result_view(latest)
            raise
        self._start_first_stage(row["course_id"], order)
        return self._result_view({**row, "status": "done", "level": level})

    # ---------------------------------------------------------------- internals
    def _owned(self, user_id: str, session_id: str) -> dict:
        row = self._p.get(session_id)
        if not row or row["user_id"] != user_id:
            raise NotFoundError("Placement session not found")
        return row

    def _result_view(self, row: dict) -> dict:
        rows = self._p.results(row["user_id"], row["course_id"])
        tested = [r for r in rows if r["tested"]]
        return {
            "level": round(float(row.get("level") or 0.0), 2),
            "correct": sum(r["correct"] for r in tested),
            "total": sum(r["total"] for r in tested),
            "concepts": [
                {"concept_id": r["concept_id"], "name": r["name"], "correct": r["correct"],
                 "total": r["total"], "score": round(float(r["score"]), 2),
                 "p_init": round(float(r["p_init"]), 2)}
                for r in tested
            ],
        }

    def _start_first_stage(self, course_id: str, order: list[str]) -> None:
        """The level is known (or the test was skipped): only now build the first stage, so its
        question count and difficulty follow the level."""
        if not order:
            return
        cid = order[0]
        status = {c["id"]: c.get("content_status", "pending")
                  for c in self._l.concepts(course_id)}.get(cid, "pending")
        if status in ("pending", "failed"):
            self._c.set_concept_status(cid, "queued", None)
            self._jobs.enqueue_concept(cid, priority=PRIORITY_QUESTIONS)
