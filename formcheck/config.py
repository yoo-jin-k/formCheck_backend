"""환경 변수를 한 곳에서 읽고 검증합니다.

잘못된 설정은 서버가 요청을 받기 전에 시작 단계에서 실패시킵니다.
API 서버와 이후 추가할 분석 작업이 같은 설정 규칙을 쓰도록 패키지 최상위에 둡니다.
"""

import os
from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class RateLimit:
    """요청 제한 값입니다. window_seconds 동안 limit회까지 받습니다."""

    window_seconds: int
    limit: int


@dataclass(frozen=True)
class LoginLock:
    """로그인 잠금 값입니다. 같은 아이디로 limit번 연속 실패하면 lock_seconds 동안 막습니다."""

    limit: int
    lock_seconds: int
    # 마지막 시도 뒤 이만큼 지나면 실패 횟수를 잊습니다.
    forget_seconds: int


@dataclass(frozen=True)
class Config:
    production: bool
    port: int
    database_url: str
    jwt_secret: str
    access_token_seconds: int
    refresh_token_seconds: int
    cors_origins: list[str]
    cookie_secure: bool
    auth_rate_limit: RateLimit
    login_lock: LoginLock
    trust_proxy: bool


def sqlalchemy_url(database_url: str) -> str:
    """postgres:// 주소를 SQLAlchemy가 psycopg 드라이버로 여는 주소로 바꿉니다.

    .env에는 다른 도구(psql, docker)와 같은 표준 주소를 두고, 드라이버 지정은 코드에서만 합니다.
    """
    for prefix in ("postgres://", "postgresql://"):
        if database_url.startswith(prefix):
            return "postgresql+psycopg://" + database_url[len(prefix):]
    return database_url


# .env.example에 적어 둔 자리 표시 값입니다. 운영에서 그대로 쓰면 누구나 토큰을 위조하거나 DB에 접속할 수 있습니다.
_PLACEHOLDERS = ("replace-with", "change-me")


def _check_production(jwt_secret: str, database_url: str, cors_origins: list[str]) -> None:
    """운영 설정에서 실수로 남긴 예시 값과 암호화되지 않은 웹 주소를 시작 단계에서 거부합니다."""
    if any(mark in jwt_secret for mark in _PLACEHOLDERS) or any(mark in database_url for mark in _PLACEHOLDERS):
        raise ValueError("운영에서는 .env.example의 예시 값(JWT_SECRET, DB 비밀번호)을 쓸 수 없습니다.")
    # 쿠키(리프레시 토큰)를 주고받는 웹 주소는 HTTPS여야 합니다. *는 모든 사이트를 허용하므로 막습니다.
    if any(origin == "*" or not origin.startswith("https://") for origin in cors_origins):
        raise ValueError("운영의 CORS_ORIGINS에는 https:// 주소만 적어주세요.")


def load_config(env: Mapping[str, str] | None = None) -> Config:
    env = os.environ if env is None else env
    production = env.get("APP_ENV") == "production"
    jwt_secret = env.get("JWT_SECRET", "")
    # HS256 서명 키가 짧으면 추측 공격에 약해지므로 32자 미만은 거부합니다.
    if len(jwt_secret) < 32:
        raise ValueError("JWT_SECRET은 32자 이상이어야 합니다.")
    database_url = env.get("DATABASE_URL")
    if not database_url:
        raise ValueError("DATABASE_URL을 설정해주세요.")
    cors_origins = [origin.strip() for origin in env.get("CORS_ORIGINS", "").split(",") if origin.strip()]
    if production:
        _check_production(jwt_secret, database_url, cors_origins)

    return Config(
        production=production,
        port=int(env.get("PORT", "4000")),
        database_url=database_url,
        jwt_secret=jwt_secret,
        # 액세스 토큰은 유출 피해를 줄이도록 짧게(15분), 리프레시 토큰은 로그인 유지 기간(30일)만큼 둡니다. 단위는 초입니다.
        access_token_seconds=15 * 60,
        refresh_token_seconds=30 * 24 * 60 * 60,
        cors_origins=cors_origins,
        # 운영(HTTPS)에서만 Secure 쿠키를 씁니다. 로컬 http에서는 Secure 쿠키가 저장되지 않기 때문입니다.
        cookie_secure=production,
        # 로그인과 가입 요청은 IP당 15분에 30회까지 받습니다. 비밀번호 무차별 대입을 늦추기 위한 값입니다.
        auth_rate_limit=RateLimit(window_seconds=15 * 60, limit=int(env.get("AUTH_RATE_LIMIT", "30"))),
        # IP를 바꿔 가며 한 계정만 노리는 시도를 늦춥니다. 주인도 함께 막히므로 잠금은 1분으로 짧게 둡니다.
        login_lock=LoginLock(limit=5, lock_seconds=60, forget_seconds=15 * 60),
        # 프록시 뒤에서 실행할 때 실제 클라이언트 IP로 요청 제한을 적용하기 위한 설정입니다.
        trust_proxy=env.get("TRUST_PROXY") == "1",
    )
