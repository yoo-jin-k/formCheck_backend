"""요청마다 필요한 공통 재료(설정, DB 세션, 로그인 사용자, 요청 제한)를 라우터에 주입합니다."""

import threading
import time
import uuid
from collections.abc import Iterator
from typing import Annotated

import jwt
from fastapi import Depends, Request
from sqlalchemy.orm import Session

from formcheck.api.auth.tokens import verify_access_token
from formcheck.api.errors import HttpError, unauthorized
from formcheck.config import Config, RateLimit


def get_config(request: Request) -> Config:
    return request.app.state.config


def get_db(request: Request) -> Iterator[Session]:
    """요청 하나에 DB 세션 하나를 씁니다. 라우터가 commit하지 않고 끝나면 변경은 되돌려집니다."""
    with request.app.state.session_factory() as session:
        yield session


ConfigDep = Annotated[Config, Depends(get_config)]
DbDep = Annotated[Session, Depends(get_db)]


def current_user_id(request: Request, config: ConfigDep) -> uuid.UUID:
    """Authorization: Bearer 헤더의 액세스 토큰을 확인하고 사용자 ID를 돌려줍니다.

    만료와 위조를 구분하지 않고 같은 401을 돌려줍니다. 클라이언트는 401이면 토큰 갱신을 한 번 시도합니다.
    """
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme != "Bearer" or not token:
        raise unauthorized()
    try:
        return verify_access_token(token, config)
    except (jwt.PyJWTError, ValueError):
        raise unauthorized() from None


UserIdDep = Annotated[uuid.UUID, Depends(current_user_id)]


class RateLimiter:
    """IP별로 고정 시간 창 안의 요청 수를 셉니다.

    서버 프로세스 메모리에 보관하므로 서버를 여러 대 띄우면 각자 따로 셉니다. 그때는 Redis 같은 공용 저장소로 옮깁니다.
    """

    def __init__(self, rule: RateLimit):
        self._rule = rule
        self._lock = threading.Lock()
        self._windows: dict[str, tuple[float, int]] = {}

    def hit(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            # 끝난 창을 정리해 메모리가 IP 수만큼 계속 늘지 않게 합니다.
            if len(self._windows) > 10_000:
                self._windows = {k: v for k, v in self._windows.items() if now - v[0] < self._rule.window_seconds}
            started, count = self._windows.get(key, (now, 0))
            if now - started >= self._rule.window_seconds:
                started, count = now, 0
            self._windows[key] = (started, count + 1)
            return count < self._rule.limit


def auth_rate_limit(request: Request) -> None:
    """가입, 로그인, 탈퇴처럼 비밀번호를 확인하는 요청에 붙입니다."""
    client = request.client.host if request.client else "unknown"
    if not request.app.state.auth_limiter.hit(client):
        raise HttpError(429, "RATE_LIMITED", "요청이 많습니다. 잠시 후 다시 시도해주세요.")
