"""A user can only see and change their own courses, and every route proves it BEFORE it
touches any data. The 'intruder' below owns nothing; the data layer explodes if reached."""
import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.api import deps
from app.core.access import Access, is_uuid
from app.core.config import get_settings
from app.core.errors import NotFoundError
from app.core.security import CurrentUser, current_user
from app.learning.placement_service import PlacementService
from app.learning.service import LearningService
from app.main import app

ID = str(uuid.uuid4())


class Boom:
    """Stands in for every repository: touching it means ownership was not checked first."""

    def __getattr__(self, name):
        raise AssertionError(f"data layer touched before the ownership check: {name}")


class DenyAll:
    def _no(self, *_a, **_k):
        raise NotFoundError("not found")

    course = concept = question = document = _no


class NoCourses(Boom):
    def owns_course(self, user_id, course_id):  # used by PlacementService
        return False

    def stage_map_bundle(self, user_id, course_id):  # used by LearningService
        raise NotFoundError("Course not found")


@pytest.fixture()
def intruder():
    get_settings.cache_clear()
    s = get_settings()
    overrides = {
        current_user: lambda: CurrentUser("intruder"),
        deps.get_access: lambda: DenyAll(),
        deps.get_learning: lambda: LearningService(NoCourses(), Boom(), s),
        deps.get_placement: lambda: PlacementService(Boom(), NoCourses(), Boom(), Boom(), s),
    }
    for dep in (deps.get_repo, deps.get_content_repo, deps.get_jobs_repo, deps.get_store,
                deps.get_pipeline, deps.get_tutor, deps.get_stage_tutor,
                deps.get_placement_repo):
        overrides[dep] = lambda: Boom()
    app.dependency_overrides.update(overrides)
    yield TestClient(app, raise_server_exceptions=False)
    app.dependency_overrides.clear()


ROUTES = [
    ("GET", f"/api/v1/courses/{ID}/stages", None),
    ("GET", f"/api/v1/courses/{ID}/profile", None),
    ("GET", f"/api/v1/courses/{ID}/status", None),
    ("GET", f"/api/v1/courses/{ID}/documents", None),
    ("DELETE", f"/api/v1/courses/{ID}", None),
    ("DELETE", f"/api/v1/courses/{ID}/documents/{ID}", None),
    ("POST", f"/api/v1/courses/{ID}/process", None),
    ("POST", f"/api/v1/courses/{ID}/reprocess", None),
    ("GET", f"/api/v1/courses/{ID}/placement", None),
    ("POST", f"/api/v1/courses/{ID}/placement/start", None),
    ("POST", f"/api/v1/courses/{ID}/placement/skip", None),
    ("POST", f"/api/v1/stages/{ID}/retry", None),
    ("GET", f"/api/v1/stages/{ID}", None),
    ("POST", f"/api/v1/questions/{ID}/report", {"json": {"reason": "other"}}),
    ("POST", "/api/v1/tutor/ask", {"json": {"course_id": ID, "question": "hi"}}),
    ("POST", f"/api/v1/courses/{ID}/documents", {"files": {"file": ("a.md", b"# x")}}),
]


@pytest.mark.parametrize("method,path,kwargs", ROUTES)
def test_foreign_ids_are_404_and_data_is_never_touched(intruder, method, path, kwargs):
    r = intruder.request(method, path, **(kwargs or {}))
    assert r.status_code == 404, (method, path, r.status_code, r.text)


def test_quiz_and_chat_on_a_foreign_stage_are_404(intruder):
    # these go through the service, whose single choke point is the owner-scoped stage_map_bundle
    class Repo(NoCourses):
        def concept_info(self, concept_id):
            return SimpleNamespace(course_id=ID, name="n", description=None)

    app.dependency_overrides[deps.get_learning] = lambda: LearningService(
        Repo(), Boom(), get_settings())
    assert intruder.post(f"/api/v1/stages/{ID}/quiz/start").status_code == 404
    assert intruder.post(f"/api/v1/stages/{ID}/chat", json={"message": "hi"}).status_code == 404


def test_no_route_is_open_to_anonymous_users():
    app.dependency_overrides.clear()
    client = TestClient(app, raise_server_exceptions=False)
    for path, methods in app.openapi()["paths"].items():
        if path.endswith("/health") or path.endswith("/live") or "/health" in path:
            continue
        for method in methods:
            r = client.request(method.upper(), path.replace("{", "").replace("}", ""))
            assert r.status_code in (401, 404, 405, 422), (method, path, r.status_code)


# ------------------------------------------------------------------ Access itself
class _Pool:
    def __init__(self, courses):
        self.courses = courses                # course_id -> owner_id

    def connection(self):
        pool = self

        class _Conn:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def execute(self, sql, params):
                ident, user = params
                ok = pool.courses.get(ident) == user
                return SimpleNamespace(
                    fetchone=lambda: {"course_id": ident} if ok else None)
        return _Conn()


def test_access_allows_the_owner_and_hides_everything_else():
    mine, theirs = str(uuid.uuid4()), str(uuid.uuid4())
    me, other = str(uuid.uuid4()), str(uuid.uuid4())
    access = Access(_Pool({mine: me, theirs: other}))
    assert access.course(me, mine) == mine
    for bad in (theirs, str(uuid.uuid4()), "not-a-uuid", "", "1; drop table courses"):
        with pytest.raises(NotFoundError):
            access.course(me, bad)
    with pytest.raises(NotFoundError):
        access.course("not-a-uuid", mine)


def test_is_uuid():
    assert is_uuid(str(uuid.uuid4())) and not is_uuid("x") and not is_uuid(None)
