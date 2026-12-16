"""Ownership checks: the single place that decides who may touch which course.

A course belongs to the user who created it (courses.owner_id); documents, concepts,
questions, stages and quizzes inherit that ownership through their course. Every
"not yours" answer is a 404, never a 403, so ids of other people's data cannot be probed."""
import uuid

from app.core.errors import NotFoundError


def is_uuid(value: str) -> bool:
    try:
        uuid.UUID(str(value))
    except (ValueError, AttributeError, TypeError):
        return False
    return True


class Access:
    def __init__(self, pool) -> None:
        self._pool = pool

    def _one(self, sql: str, user_id: str, ident: str, what: str) -> str:
        if not is_uuid(ident) or not is_uuid(user_id):
            raise NotFoundError(f"{what} not found")
        with self._pool.connection() as c:
            r = c.execute(sql, (ident, user_id)).fetchone()
        if not r:
            raise NotFoundError(f"{what} not found")
        return str(r["course_id"])

    def course(self, user_id: str, course_id: str) -> str:
        return self._one("select id::text as course_id from courses where id=%s and owner_id=%s",
                         user_id, course_id, "Course")

    def concept(self, user_id: str, concept_id: str) -> str:
        """Returns the course id of one of the user's concepts (stages)."""
        return self._one(
            "select k.course_id::text as course_id from concepts k "
            "join courses c on c.id=k.course_id where k.id=%s and c.owner_id=%s",
            user_id, concept_id, "Stage")

    def question(self, user_id: str, question_id: str) -> str:
        return self._one(
            "select k.course_id::text as course_id from questions q "
            "join concepts k on k.id=q.concept_id join courses c on c.id=k.course_id "
            "where q.id=%s and c.owner_id=%s", user_id, question_id, "Question")

    def document(self, user_id: str, document_id: str) -> str:
        return self._one(
            "select d.course_id::text as course_id from documents d "
            "join courses c on c.id=d.course_id where d.id=%s and c.owner_id=%s",
            user_id, document_id, "Document")
