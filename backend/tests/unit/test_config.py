import pytest

from factureflow.config import DEV_JWT_SECRET, Settings


@pytest.mark.parametrize(
    ("environment", "secret"), [("production", DEV_JWT_SECRET), ("development", "trop-court")]
)
def test_weak_secrets_are_refused(environment, secret):
    with pytest.raises(ValueError, match="FF_JWT_SECRET"):
        Settings(_env_file=None, environment=environment, jwt_secret=secret)


def test_empty_variables_keep_the_default_value(monkeypatch):
    monkeypatch.setenv("FF_JWT_SECRET", "")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    settings = Settings(_env_file=None)
    assert settings.jwt_secret.get_secret_value() == DEV_JWT_SECRET
    assert settings.anthropic_api_key is None
