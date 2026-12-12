"""환경 변수(.env)에서 API 키, 모델 ID, DB 주소를 읽는다.

값이 빠져 있으면 추출을 한참 돌리다 터지는 대신, 설정을 처음 읽는 순간 어떤 이름이 빠졌는지 알려 주고 멈춘다.
"""
from functools import cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# 실행 위치(cwd)가 어디든 같은 .env를 찾도록 저장소 루트 기준 절대 경로로 잡는다.
# 이 파일은 src/charbot/config.py라서 parents[2]가 저장소 루트다.
ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


class Settings(BaseSettings):
    # extra="ignore": 설정 클래스 둘이 .env 하나를 같이 읽는다. 기본값(forbid)이면 DATABASE_URL을 적는 순간
    # 이 클래스가 모르는 이름이라며 멈춘다(2026-12-12에 재현). 대신 이름을 잘못 적어도 "모르는 이름"이라고는 알려 주지 않는다.
    # 꼭 필요한 값은 기본값이 없어서, 잘못 적으면 빠졌다는 오류로 드러난다.
    model_config = SettingsConfigDict(env_file=ENV_FILE, env_file_encoding="utf-8", extra="ignore")

    # SecretStr: print나 로그에 찍혀도 '**********'로 나온다. 실제 값은 get_secret_value()로만 꺼낸다.
    anthropic_api_key: SecretStr
    model_small: str  # 비교 대상 중 작은 모델. 개발 중 확인과 스모크 테스트에 쓴다.
    model_large: str  # 비교 대상 중 큰 모델
    model_judge: str  # 채점용. 비교 대상보다 상위 모델


class DatabaseSettings(BaseSettings):
    """DB 주소만 읽는다.

    Settings에 합치지 않은 이유: 합치면 테이블을 만드는 명령(마이그레이션)을 돌릴 때도 API 키가 있어야 하고,
    평가 스크립트를 돌릴 때도 DB 주소가 있어야 한다. 서로 필요 없는 값 때문에 멈추지 않게 나눈다.
    """

    model_config = SettingsConfigDict(env_file=ENV_FILE, env_file_encoding="utf-8", extra="ignore")

    database_url: SecretStr  # 주소 안에 비밀번호가 들어 있어서 API 키처럼 가린다.


@cache
def get_settings() -> Settings:
    """설정을 처음 필요할 때 한 번만 읽는다.

    모듈 import 시점에 읽지 않는 이유: .env가 없는 환경(키 없이 FakeProvider로 도는 테스트)에서도
    import만으로 실패하지 않게 하려고.
    """
    return Settings()
