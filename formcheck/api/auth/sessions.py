"""로그인 세션(액세스 토큰과 리프레시 토큰)을 발급하고 교체, 폐기합니다.

모든 함수는 호출자가 연 트랜잭션(Session)을 받습니다. 커밋은 호출자가 합니다.
"""

import uuid
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import delete, func, select, update
from fastapi import Request
from sqlalchemy.orm import Session

from formcheck.api.auth.tokens import create_refresh_token, hash_refresh_token, sign_access_token
from formcheck.api.errors import HttpError
from formcheck.api.security_log import security_event
from formcheck.config import Config
from formcheck.db.models import RefreshToken, User


@dataclass(frozen=True)
class IssuedSession:
    user_id: uuid.UUID
    access_token: str
    expires_in: int
    refresh_token: str


def issue_session(db: Session, user_id: uuid.UUID, config: Config, family_id: uuid.UUID | None = None) -> IssuedSession:
    """새 리프레시 토큰을 저장하고 두 토큰을 돌려줍니다. family_id는 같은 로그인에서 이어진 토큰을 묶습니다."""
    if family_id is None:
        # 새로 로그인할 때 이 사용자의 만료된 토큰을 지웁니다. 만료 전 폐기된 토큰은 재사용 감지에 쓰므로 남깁니다.
        db.execute(delete(RefreshToken).where(RefreshToken.user_id == user_id, RefreshToken.expires_at < func.now()))
    refresh_token = create_refresh_token()
    db.add(RefreshToken(
        user_id=user_id,
        family_id=family_id or uuid.uuid4(),
        token_hash=hash_refresh_token(refresh_token),
        # 만료 시각은 DB 시계 기준으로 계산해 서버와 DB의 시계 차이 영향을 받지 않게 합니다.
        expires_at=func.now() + timedelta(seconds=config.refresh_token_seconds),
    ))
    db.flush()
    # 같은 트랜잭션에서 올린 세션 번호(비밀번호 변경)도 읽도록 발급 직전에 조회합니다.
    version = db.scalar(select(User.session_version).where(User.id == user_id))
    return IssuedSession(
        user_id=user_id,
        access_token=sign_access_token(user_id, version, config),
        expires_in=config.access_token_seconds,
        refresh_token=refresh_token,
    )


def bump_session_version(db: Session, user_id: uuid.UUID) -> None:
    """이 사용자에게 이미 발급한 접근 토큰을 모두 쓰지 못하게 합니다. 리프레시 토큰은 건드리지 않습니다.

    남겨 둔 로그인(지금 기기)은 다음 요청에서 401을 받고 리프레시 토큰으로 새 접근 토큰을 받습니다.
    """
    db.execute(update(User).where(User.id == user_id).values(session_version=User.session_version + 1))


def rotate_session(db: Session, refresh_token: str, config: Config, request: Request | None = None) -> IssuedSession | None:
    """리프레시 토큰을 한 번만 쓸 수 있게 교체합니다. 실패하면 None을 돌려줍니다.

    이미 교체된 토큰이 다시 오면 탈취로 보고 같은 묶음의 토큰을 모두 폐기합니다.
    이 폐기는 실패 응답과 함께 반드시 저장되어야 하므로 예외를 던지지 않고 None으로 알립니다.
    """
    token = db.execute(
        select(RefreshToken.id, RefreshToken.user_id, RefreshToken.family_id, RefreshToken.revoked_at,
               (RefreshToken.expires_at <= func.now()).label("expired"))
        .where(RefreshToken.token_hash == hash_refresh_token(refresh_token))
        # 같은 토큰으로 동시에 온 갱신 요청이 둘 다 통과하지 않도록 행을 잠급니다.
        .with_for_update()
    ).one_or_none()
    if token is None or token.expired:
        return None
    if token.revoked_at is not None:
        # 이미 쓴 토큰이 다시 왔다는 것은 토큰이 복사되었다는 뜻입니다. 공격 신호로 남깁니다.
        security_event("refresh_token_reused", request, user_id=token.user_id, warning=True)
        db.execute(
            update(RefreshToken)
            .where(RefreshToken.family_id == token.family_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=func.now())
        )
        # 복사한 사람이 이미 받아 둔 접근 토큰도 바로 막습니다. 다른 기기는 다음 요청에서 토큰을 갱신합니다.
        bump_session_version(db, token.user_id)
        return None
    db.execute(update(RefreshToken).where(RefreshToken.id == token.id).values(revoked_at=func.now()))
    return issue_session(db, token.user_id, config, token.family_id)


def revoke_session(db: Session, refresh_token: str) -> None:
    """로그아웃한 기기의 토큰 묶음만 폐기합니다. 다른 기기의 로그인은 유지됩니다."""
    family = select(RefreshToken.family_id).where(RefreshToken.token_hash == hash_refresh_token(refresh_token))
    db.execute(
        update(RefreshToken)
        .where(RefreshToken.family_id == family.scalar_subquery(), RefreshToken.revoked_at.is_(None))
        .values(revoked_at=func.now())
    )


def revoke_all_sessions(db: Session, user_id: uuid.UUID, keep_token: str | None = None) -> None:
    """이 사용자의 로그인을 모두 끊습니다. keep_token을 주면 그 토큰이 속한 로그인(지금 쓰는 기기)만 남깁니다.

    이미 발급된 접근 토큰까지 막으려면 bump_session_version을 함께 부릅니다.
    """
    condition = [RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None)]
    if keep_token:
        keep = select(RefreshToken.family_id).where(
            RefreshToken.token_hash == hash_refresh_token(keep_token), RefreshToken.user_id == user_id)
        condition.append(RefreshToken.family_id.is_distinct_from(keep.scalar_subquery()))
    db.execute(update(RefreshToken).where(*condition).values(revoked_at=func.now()))


def session_expired() -> HttpError:
    return HttpError(401, "SESSION_EXPIRED", "로그인이 만료되었습니다. 다시 로그인해주세요.")
