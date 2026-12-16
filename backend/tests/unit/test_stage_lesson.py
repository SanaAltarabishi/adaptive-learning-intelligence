from app.api.v1.stages import stage_lesson
from app.core.security import CurrentUser
from app.learning.lesson_service import LessonOutData, LessonService
from app.repositories.learning_repo import ConceptInfo


class _Content:
    def concept_chunks_rich(self, concept_id, limit=6):
        return [{"content": "Source paragraph."}]


class _Learning:
    def __init__(self, lessons):
        self.lessons = lessons

    def lesson_context_bundle(self, user_id, concept_id):
        return {
            "concept": ConceptInfo("k1", "c1", "Loops", None),
            "concept_order": ["k1"], "prerequisites": {}, "mastery": {}, "mastered": set(),
            "question_counts": {}, "lessons_by_mode": self.lessons, "job_running": False,
        }


class _Jobs:
    def __init__(self):
        self.calls = []

    def enqueue_lesson(self, concept_id, priority=0):
        self.calls.append(concept_id)


def _call(lessons, jobs):
    service = LessonService(_Content(), _Learning(lessons), llm=None, jobs_repo=jobs)
    user = CurrentUser.__new__(CurrentUser)
    object.__setattr__(user, "id", "u1")
    return stage_lesson("k1", user=user, lessons=service)


def test_missing_lesson_returns_excerpt_and_queues_generation():
    jobs = _Jobs()
    out = _call({}, jobs)
    assert (out.status, out.content) == ("preparing", "Source paragraph.")
    assert jobs.calls == ["k1"]


def test_cached_lesson_is_returned_without_a_job():
    jobs = _Jobs()
    out = _call({"practice": {"title": "Loops", "content": "Lesson", "sources": []}}, jobs)
    assert (out.status, out.content) == ("ready", "Lesson")
    assert jobs.calls == []



def test_legacy_lesson_is_shown_and_upgraded_in_background():
    jobs = _Jobs()
    row = {"title": "Loops", "content": "old", "sources": [], "quality": "legacy"}
    out = _call({"practice": row}, jobs)
    assert (out.status, out.content, out.quality) == ("ready", "old", "legacy")
    assert jobs.calls == ["k1"]
