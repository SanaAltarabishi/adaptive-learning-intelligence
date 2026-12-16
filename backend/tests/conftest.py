import pytest

from app.core.config import get_settings


@pytest.fixture(autouse=True)
def _eager_generation_for_legacy_tests(request, monkeypatch):
    """The legacy whole-course pipeline is still available with LAZY_GENERATION=false and its
    tests exercise it. New lazy-mode tests opt out with @pytest.mark.lazy."""
    if request.node.get_closest_marker("lazy"):
        monkeypatch.setenv("LAZY_GENERATION", "true")
    else:
        monkeypatch.setenv("LAZY_GENERATION", "false")
    monkeypatch.setenv("PRELOAD_MODELS", "false")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()



