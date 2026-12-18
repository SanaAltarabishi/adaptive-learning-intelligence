import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1 import account as auth
from app.core.errors import UnauthorizedError
from app.core.security import CurrentUser, current_user


def client(user):
    app = FastAPI()
    app.include_router(auth.auth_router, prefix="/api/v1")
    if user is not None:
        app.dependency_overrides[current_user] = lambda: user
    return TestClient(app)


def test_me_returns_id_and_email_but_no_role():
    r = client(CurrentUser("u1", "a@b.co")).get("/api/v1/auth/me")
    assert r.status_code == 200 and r.json() == {"id": "u1", "email": "a@b.co"}


def test_me_without_token_is_rejected():
    # The real app turns UnauthorizedError into a 401 via its exception handler; this bare
    # test app has no handler, so the error propagates - either way it is never a 200.
    with pytest.raises(UnauthorizedError):
        client(None).get("/api/v1/auth/me")
