"""설정 로딩 테스트.

실제 .env를 읽으면 내 맥에서만 통과하는 테스트가 되므로, .env를 끄고(_env_file=None)
환경 변수도 지운 상태에서 값을 직접 넣어 확인한다.
"""
import pytest
from pydantic import ValidationError

from charbot.config import DatabaseSettings, Settings

NAMES = ["ANTHROPIC_API_KEY", "MODEL_SMALL", "MODEL_LARGE", "MODEL_JUDGE", "DATABASE_URL"]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """셸에 같은 이름의 환경 변수가 있어도 테스트 결과가 달라지지 않게 지운다."""
    for name in NAMES:
        monkeypatch.delenv(name, raising=False)


def test_missing_values_are_all_named() -> None:
    """빠진 값이 여러 개면 하나씩 고치며 여러 번 돌리지 않도록 이름을 한 번에 모두 알려 줘야 한다."""
    with pytest.raises(ValidationError) as excinfo:
        Settings(_env_file=None)

    message = str(excinfo.value)
    for field in ["anthropic_api_key", "model_small", "model_large", "model_judge"]:
        assert field in message


def test_only_missing_name_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setenv("MODEL_SMALL", "small")
    monkeypatch.setenv("MODEL_LARGE", "large")

    with pytest.raises(ValidationError) as excinfo:
        Settings(_env_file=None)

    message = str(excinfo.value)
    assert "model_judge" in message
    assert "model_small" not in message


def test_api_key_is_masked_when_printed(monkeypatch: pytest.MonkeyPatch) -> None:
    """키가 로그에 찍히는 사고를 막으려고 SecretStr을 쓴 것이므로, 그 성질이 유지되는지 확인한다."""
    for name in NAMES:
        monkeypatch.setenv(name, "test-value")

    settings = Settings(_env_file=None)

    assert "test-value" not in repr(settings.anthropic_api_key)
    assert settings.anthropic_api_key.get_secret_value() == "test-value"


def test_one_env_file_serves_both_settings(tmp_path) -> None:
    """2026-12-12: .env에 DATABASE_URL을 더하면 Settings가 모르는 이름이라며 멈췄다. 이제 각자 제 값만 읽는다."""
    env = tmp_path / ".env"
    env.write_text("\n".join(f"{name}=test-{name.lower()}" for name in NAMES), encoding="utf-8")

    assert Settings(_env_file=env).model_small == "test-model_small"
    assert DatabaseSettings(_env_file=env).database_url.get_secret_value() == "test-database_url"


def test_database_settings_need_no_api_key(tmp_path) -> None:
    """마이그레이션은 API 키 없이 돌아야 한다."""
    env = tmp_path / ".env"
    env.write_text("DATABASE_URL=postgresql+psycopg://user:secret@localhost/db", encoding="utf-8")

    settings = DatabaseSettings(_env_file=env)

    assert "secret" not in repr(settings)  # 주소에 든 비밀번호가 로그에 찍히지 않는다
