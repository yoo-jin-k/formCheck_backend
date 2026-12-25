"""액세스 토큰(JWT)과 리프레시 토큰을 만들고 확인합니다."""

import base64
import hashlib
import secrets
import time
import uuid

import jwt

from formcheck.config import Config

_ISSUER = "formcheck-backend"
_AUDIENCE = "formcheck-clients"


def sign_access_token(user_id: uuid.UUID, session_version: int, config: Config) -> str:
    """사용자 ID(sub)와 발급 당시의 users.session_version(sv)을 담은 짧은 서명 토큰입니다.

    요청마다 sv를 DB 값과 비교해, 비밀번호 변경이나 다른 기기 로그아웃 뒤에는 만료 전이라도 쓰지 못하게 합니다.
    """
    now = int(time.time())
    claims = {
        "sub": str(user_id),
        "sv": session_version,
        "iss": _ISSUER,
        "aud": _AUDIENCE,
        "iat": now,
        "exp": now + config.access_token_seconds,
    }
    return jwt.encode(claims, config.jwt_secret, algorithm="HS256")


def verify_access_token(token: str, config: Config) -> tuple[uuid.UUID, int]:
    """서명, 발급자, 대상, 만료가 모두 맞을 때만 사용자 ID와 세션 번호(sv)를 돌려줍니다.

    허용 알고리즘을 HS256으로 고정해, 헤더의 알고리즘을 바꿔 서명 검사를 피하는 공격을 막습니다.
    실패하면 jwt.PyJWTError 또는 ValueError를 던집니다.
    """
    claims = jwt.decode(
        token,
        config.jwt_secret,
        algorithms=["HS256"],
        issuer=_ISSUER,
        audience=_AUDIENCE,
        options={"require": ["sub", "sv", "exp", "iss", "aud"]},
    )
    version = claims["sv"]
    # bool도 int의 하위 타입이라 따로 거부합니다.
    if not isinstance(version, int) or isinstance(version, bool):
        raise ValueError("sv")
    return uuid.UUID(claims["sub"]), version


def create_refresh_token() -> str:
    """추측할 수 없는 256비트 난수 문자열입니다."""
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode()


def hash_refresh_token(token: str) -> bytes:
    """DB에는 토큰 원문 대신 SHA-256 해시만 저장합니다. DB가 유출되어도 토큰을 쓸 수 없게 하기 위해서입니다."""
    return hashlib.sha256(token.encode()).digest()
