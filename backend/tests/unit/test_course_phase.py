from app.core.course_phase import derive_phase


def info(**kw):
    base = dict(status="ready", concepts=8, ready_concepts=0, generating_concepts=0,
                failed_concepts=0, job=None)
    base.update(kw)
    return base


def test_phase_walks_forward():
    assert derive_phase(info(status="empty", concepts=0))["phase"] == "empty"
    assert derive_phase(info(status="processing", concepts=0))["phase"] == "analyzing"
    running = {"status": "running"}
    assert derive_phase(info(status="processing", job=running))["phase"] == "planning"
    assert derive_phase(info(status="processing", job={"status": "done"}))["phase"] == "preparing_level_test"
    assert derive_phase(info(generating_concepts=2))["phase"] == "generating_stages"
    assert derive_phase(info())["phase"] == "ready"


def test_placement_ready_only_when_the_course_is_ready():
    assert derive_phase(info(status="processing"))["placement_ready"] is False
    assert derive_phase(info())["placement_ready"] is True


def test_failed_course_has_no_active_step():
    out = derive_phase(info(status="failed"))
    assert out["phase"] == "failed" and all(s["state"] == "pending" for s in out["steps"])
