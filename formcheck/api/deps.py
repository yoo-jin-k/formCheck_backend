"""요청마다 필요한 공통 재료(설정, DB 세션, 로그인 사용자, 요청 제한)를 라우터에 주입합니다."""

import hashlib
import hmac
import threading
import time
import uuid
from collections.abc import Iterator
from typing import Annotated

import jwt
from fastapi import Depends, Request
from sqlalchemy import delete, select, text
from sqlalchemy.orm import Session, sessionmaker

from formcheck.api.auth.tokens import verify_access_token
from formcheck.api.errors import HttpError, unauthorized
from formcheck.config import Config, LoginLock, RateLimit
from formcheck.db.models import LoginAttempt, User


def get_config(request: Request) -> Config:
    return request.app.state.config


def get_db(request: Request) -> Iterator[Session]:
    """요청 하나에 DB 세션 하나를 씁니다. 라우터가 commit하지 않고 끝나면 변경은 되돌려집니다."""
    with request.app.state.session_factory() as session:
        yield session


ConfigDep = Annotated[Config, Depends(get_config)]
DbDep = Annotated[Session, Depends(get_db)]


def current_user_id(request: Request, config: ConfigDep, db: DbDep) -> uuid.UUID:
    """Authorization: Bearer 헤더의 액세스 토큰을 확인하고 사용자 ID를 돌려줍니다.

    서명과 만료에 더해 토큰의 세션 번호가 DB의 users.session_version과 같은지 확인합니다.
    비밀번호를 바꿨거나 다른 기기를 로그아웃시켰거나 탈퇴한 계정의 토큰은 만료 전이라도 401입니다.
    만료와 위조를 구분하지 않고 같은 401을 돌려줍니다. 클라이언트는 401이면 토큰 갱신을 한 번 시도합니다.
    """
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme != "Bearer" or not token:
        raise unauthorized()
    try:
        user_id, version = verify_access_token(token, config)
    except (jwt.PyJWTError, ValueError):
        raise unauthorized() from None
    if db.scalar(select(User.session_version).where(User.id == user_id)) != version:
        raise unauthorized()
    return user_id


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


class LoginGuard:
    """아이디별로 이어진 로그인 실패를 세고, 정한 횟수를 채우면 잠시 막습니다.

    가입하지 않은 아이디도 똑같이 세어, 잠기는지 여부로 가입된 아이디를 알아낼 수 없게 합니다.
    횟수는 login_attempts 테이블에 둡니다. 서버를 다시 켜도 잠금이 유지되고, 서버를 여러 대 띄워도 같은 횟수를 셉니다.
    요청과 다른 트랜잭션으로 바로 저장해, 로그인이 실패해 요청 트랜잭션이 되돌려져도 센 횟수는 남습니다.
    """

    # 이어진 실패 수를 한 문장으로 올립니다. 동시에 여러 요청이 와도 행 잠금으로 하나씩 처리되어 정한 횟수를 넘지 않습니다.
    # 마지막 시도에서 정한 시간(잠겼으면 lock, 아니면 forget)이 지났으면 1부터 다시 셉니다.
    # 잠긴 동안의 시도는 횟수와 시각을 바꾸지 않습니다. 그래서 last_attempt_at이 지금 시각이면 허용, 아니면 잠김입니다.
    _BEGIN = text("""
        INSERT INTO login_attempts AS a (key_hash, failures, last_attempt_at) VALUES (:key, 1, now())
        ON CONFLICT (key_hash) DO UPDATE SET
          failures = CASE
            WHEN now() - a.last_attempt_at >= make_interval(
                   secs => CASE WHEN a.failures >= :limit THEN :lock ELSE :forget END) THEN 1
            WHEN a.failures >= :limit THEN a.failures
            ELSE a.failures + 1 END,
          last_attempt_at = CASE
            WHEN a.failures >= :limit AND now() - a.last_attempt_at < make_interval(secs => :lock)
              THEN a.last_attempt_at
            ELSE now() END
        RETURNING last_attempt_at = now() AS allowed
    """)

    def __init__(self, rule: LoginLock, session_factory: sessionmaker, secret: str):
        self._rule = rule
        self._session_factory = session_factory
        self._secret = secret.encode()

    def _key(self, key: str) -> bytes:
        # 서버 비밀 키로 만든 HMAC이라 DB만 봐서는 어떤 아이디인지 알 수 없습니다.
        return hmac.new(self._secret, key.encode(), hashlib.sha256).digest()

    def begin(self, key: str) -> bool:
        """비밀번호를 확인하기 전에 부릅니다. 잠겨 있으면 False입니다.

        먼저 실패로 세어 두고 성공하면 지웁니다. 동시에 여러 요청을 보내도 정한 횟수보다 많이 시도할 수 없습니다.
        """
        params = {"key": self._key(key), "limit": self._rule.limit,
                  "lock": self._rule.lock_seconds, "forget": self._rule.forget_seconds}
        with self._session_factory() as session:
            allowed = session.scalar(self._BEGIN, params)
            session.commit()
        return bool(allowed)

    def succeed(self, key: str) -> None:
        with self._session_factory() as session:
            session.execute(delete(LoginAttempt).where(LoginAttempt.key_hash == self._key(key)))
            session.commit()


def auth_rate_limit(request: Request) -> None:
    """가입, 로그인, 탈퇴처럼 비밀번호를 확인하는 요청에 붙입니다."""
    client = request.client.host if request.client else "unknown"
    if not request.app.state.auth_limiter.hit(client):
        raise HttpError(429, "RATE_LIMITED", "요청이 많습니다. 잠시 후 다시 시도해주세요.")
