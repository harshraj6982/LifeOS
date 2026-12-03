from hypothesis import given, strategies as st
from fastapi.testclient import TestClient

from lifeos.config import Settings
from lifeos.main import app


def test_health():
    assert TestClient(app).get("/health").json() == {"status": "ok"}


def test_settings_load_from_env(monkeypatch):
    monkeypatch.setenv("LIFEOS_DATABASE_URL", "postgresql://x/y")
    monkeypatch.setenv("LIFEOS_LLM_API_KEY", "sk-secret")
    s = Settings(_env_file=None)
    assert s.database_url == "postgresql://x/y"
    assert s.llm_api_key.get_secret_value() == "sk-secret"
    assert "sk-secret" not in repr(s)


@given(st.text(alphabet=st.characters(blacklist_categories=("Cs",), blacklist_characters="\x00"), min_size=1, max_size=30))
def test_environment_roundtrip(value):
    import os
    os.environ["LIFEOS_ENVIRONMENT"] = value
    try:
        assert Settings(_env_file=None).environment == value
    finally:
        del os.environ["LIFEOS_ENVIRONMENT"]
