"""Placement test orchestration: DB + question availability + generation requests.
The algorithm itself lives in app.learning.placement (pure)."""

import logging

from app.core.config import Settings
from app.core.errors import ConflictError, NotFoundError, ValidationFailed
from app.learning.decisions import pick_question
from app.learning.placement import (
    PROBE_DIFFICULTY,
    PlacementState,
    decide,
    lookahead,
    max_questions,
    next_probe,
    record,
    skip_confirmation,
)
from app.learning.stages import stable_order
from app.repositories.jobs_repo import PRIORITY_PREFETCH, PRIORITY_QUESTIONS

log = logging.getLogger(__name__)

MIN_STAGES_FOR_PLACEMENT = 4
PRIORITY_CURRENT = PRIORITY_QUESTIONS  # the student is waiting for this one
PRIORITY_AHEAD = PRIORITY_PREFETCH  # likely next probe, generated in the background


class PlacementService:
    def __init__(self, placements, learning, content, jobs, settings: Settings) -> None:
        self._p, self._l, self._c, self._jobs, self._s = (
            placements,
            learning,
            content,
            jobs,
            settings,
        )

    # ------------------------------------------------------------------ status
    def _check_owner(self, user_id: str, course_id: str) -> None:
        if not self._l.owns_course(user_id, course_id):
            raise NotFoundError("Course not found")

    def status(self, user_id: str, course_id: str) -> dict:
        self._check_owner(user_id, course_id)
        row = self._p.latest(user_id, course_id)
        if row:
            return {
                "state": row["status"],
                "max_questions": self._max_for(row),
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
        return {"state": "not_started", "max_questions": 0, "session_id": None}

    @staticmethod
    def _max_for(row: dict) -> int:
        st = row.get("state") or {}
        return max_questions(PlacementState.from_dict(st)) if st.get("order") else 0

    # ------------------------------------------------------------------- start
    def start(self, user_id: str, course_id: str) -> dict:
        current = self.status(user_id, course_id)
        if current["state"] == "active":
            return current
        if current["state"] != "not_started":
            raise ConflictError("A placement test is not available for this course")
        concepts = self._l.concepts(course_id)
        order = stable_order(
            [c["id"] for c in concepts], self._l.prerequisites(course_id)
        )
        state = PlacementState(order)
        row = self._p.create(user_id, course_id, state.to_dict())
        self._advance(row, state)  # picks the first probe and requests its questions
        return {
            "state": "active",
            "session_id": row["id"],
            "max_questions": max_questions(state),
        }

    def skip(self, user_id: str, course_id: str) -> None:
        self._check_owner(user_id, course_id)
        if self._p.latest(user_id, course_id) and not self._p.has_active(
            user_id, course_id
        ):
            return
        self._p.skip(user_id, course_id)

    # -------------------------------------------------------------------- next
    def next(self, user_id: str, session_id: str) -> dict:
        row = self._owned(user_id, session_id)
        state = PlacementState.from_dict(row["state"])
        if row["status"] == "done":
            return self._view("done", state, None, self._result_view(state))
        if row["status"] != "active":
            raise ConflictError("This placement test was skipped")
        phase, question = self._advance(row, state)
        if phase == "done":
            return self._view("done", state, None, self._result_view(state))
        return self._view(phase, state, question, None)

    # ------------------------------------------------------------------ answer
    def answer(
        self, user_id: str, session_id: str, question_id: str, selected: int
    ) -> dict:
        row = self._owned(user_id, session_id)
        if row["status"] != "active":
            raise ConflictError("This placement test is already finished")
        state = PlacementState.from_dict(row["state"])
        cur = state.current
        if not cur or cur["question_id"] != question_id:
            raise ConflictError("That question is not the current placement question")
        q = self._l.get_question(question_id)
        if not 0 <= selected < len(q.options):
            raise ValidationFailed("Option index out of range")
        correct = selected == q.correct_index  # deterministic grading, never the LLM
        record(state, cur["concept_id"], correct)
        state.current = None
        done = next_probe(state) is None
        result = None
        if done:
            result = self._finish(row, state)
        else:
            self._p.save(row["id"], state.to_dict(), row["version"])
            self._request_lookahead(row["course_id"], state)
        return {
            "correct": correct,
            "correct_index": q.correct_index,
            "explanation": q.explanation,
            "done": done,
            "result": result,
        }

    # ---------------------------------------------------------------- internals
    def _owned(self, user_id: str, session_id: str) -> dict:
        row = self._p.get(session_id)
        if not row or row["user_id"] != user_id:
            raise NotFoundError("Placement session not found")
        return row

    def _advance(self, row: dict, state: PlacementState) -> tuple[str, dict | None]:
        """Make sure the state has a current question. Returns (phase, question dict)."""
        changed = False
        while True:
            if state.current:
                q = self._question_view(state.current["question_id"])
                if q:
                    break
                state.current = None  # quarantined meanwhile: pick another
                changed = True
            cid = next_probe(state)
            if cid is None:
                self._finish(row, state)
                return "done", None
            qs = self._l.questions_for_concept(cid)
            confirming = cid in state.answers
            fresh = [x for x in qs if x.id not in state.used]
            if confirming and not fresh:
                skip_confirmation(state, cid)  # only one question exists for it
                changed = True
                continue
            if fresh:
                qid = pick_question(
                    [(x.id, x.difficulty) for x in fresh], PROBE_DIFFICULTY
                )
                state.current = {"concept_id": cid, "question_id": qid}
                state.used.append(qid)
                changed = True
                continue
            status = self._content_status(row["course_id"]).get(cid, "pending")
            if status == "failed" or status == "ready":
                # no usable questions will ever come for this concept: count it as unknown
                log.warning(
                    "placement: no questions for concept %s (%s), counted as unknown",
                    cid,
                    status,
                )
                record(state, cid, False)
                changed = True
                continue
            self._request(cid, PRIORITY_CURRENT)
            if changed:
                state.current = None
                row["version"] = self._p.save(
                    row["id"], state.to_dict(), row["version"]
                )
            self._request_lookahead(row["course_id"], state)
            return "preparing", None
        if changed:
            row["version"] = self._p.save(row["id"], state.to_dict(), row["version"])
            self._request_lookahead(row["course_id"], state)
        return "question", self._question_view(state.current["question_id"])

    def _finish(self, row: dict, state: PlacementState) -> dict:
        res = decide(state, self._s.placement_min_correct_to_place_out)
        self._l.apply_placement(row["user_id"], res.priors, set(res.placed_out))
        self._p.finish(row["id"], state.to_dict(), res.level, row["version"])
        row["status"] = "done"
        return self._result_view(state)

    def _result_view(self, state: PlacementState) -> dict:
        res = decide(state, self._s.placement_min_correct_to_place_out)
        return {
            "placed_out": len(res.placed_out),
            "total": len(state.order),
            "level": round(res.level, 2),
            "correct": res.correct_probes,
            "asked": state.asked,
        }

    @staticmethod
    def _view(
        phase: str, state: PlacementState, question: dict | None, result: dict | None
    ) -> dict:
        return {
            "phase": phase,
            "question": question,
            "answered": state.asked,
            "max_questions": max_questions(state),
            "result": result,
        }

    def _question_view(self, question_id: str) -> dict | None:
        try:
            q = self._l.get_question(question_id)
        except NotFoundError:
            return None
        return {"id": q.id, "stem": q.stem, "options": q.options}  # never the answer

    def _content_status(self, course_id: str) -> dict[str, str]:
        return {
            c["id"]: c.get("content_status", "pending")
            for c in self._l.concepts(course_id)
        }

    def _enqueue_probe(self, concept_id: str, priority: int) -> None:
        if callable(getattr(type(self._jobs), "enqueue_placement_probe", None)):
            self._jobs.enqueue_placement_probe(concept_id, priority=priority)
        else:
            self._jobs.enqueue_concept(concept_id, priority=priority)

    def _request(self, concept_id: str, priority: int) -> None:
        status = self._content_status_of(concept_id)
        if status in ("pending", "failed"):
            self._c.set_concept_status(concept_id, "queued", None)
        if status != "ready":
            self._enqueue_probe(concept_id, priority)

    def _content_status_of(self, concept_id: str) -> str:
        info = self._l.concept_info(concept_id)
        return self._content_status(info.course_id).get(concept_id, "pending")

    def _request_lookahead(self, course_id: str, state: PlacementState) -> None:
        if not self._s.placement_prefetch:
            return
        statuses = self._content_status(course_id)
        candidates = (
            lookahead(state, depth=2)
            if hasattr(lookahead, "__code__") and lookahead.__code__.co_argcount >= 2
            else lookahead(state)
        )
        for idx, cid in enumerate(candidates):
            if (
                statuses.get(cid, "pending") == "pending"
                and len(self._l.questions_for_concept(cid)) < 2
            ):
                self._c.set_concept_status(cid, "queued", None)
                prio = (
                    max(PRIORITY_AHEAD, PRIORITY_CURRENT - 2)
                    if idx < 2
                    else PRIORITY_AHEAD
                )
                self._enqueue_probe(cid, prio)
