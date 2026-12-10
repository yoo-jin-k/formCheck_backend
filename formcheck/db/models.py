"""DB 테이블을 코드로 표현한 모델입니다.

API 서버와 이후 추가할 영상 분석 작업, 학습 데이터 추출 작업이 이 모델을 함께 씁니다.
테이블 구조를 바꿀 때는 migrations/versions에 새 마이그레이션을 추가하고 이 파일도 같이 고칩니다.
"""

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import CheckConstraint, Date, ForeignKey, Index, LargeBinary, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB, TIMESTAMP, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


def _id() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))


def _now() -> Mapped[datetime]:
    return mapped_column(TIMESTAMP(timezone=True), nullable=False, server_default=text("now()"))


def _user_id() -> Mapped[uuid.UUID]:
    # 계정을 지우면 로그인 수단, 토큰, 운동 기록이 함께 지워집니다.
    return mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)


class User(Base):
    """사람 한 명입니다. 로그인 수단은 auth_identities에 따로 둡니다."""

    __tablename__ = "users"

    id: Mapped[uuid.UUID] = _id()
    created_at: Mapped[datetime] = _now()


class AuthIdentity(Base):
    """로그인 수단입니다.

    provider가 password면 subject에 소문자 아이디를, 소셜 로그인이면 제공자의 사용자 식별자를 저장합니다.
    같은 사람에게 여러 수단을 연결할 수 있게 사람(users)과 나눴습니다.
    """

    __tablename__ = "auth_identities"
    __table_args__ = (
        UniqueConstraint("provider", "subject"),
        CheckConstraint("provider IN ('password', 'google', 'kakao', 'naver')"),
        # 아이디 로그인 수단에는 비밀번호 해시가 반드시 있어야 합니다.
        CheckConstraint("provider <> 'password' OR password_hash IS NOT NULL"),
        Index("auth_identities_user_idx", "user_id"),
    )

    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID] = _user_id()
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    subject: Mapped[str] = mapped_column(Text, nullable=False)
    password_hash: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _now()


class RefreshToken(Base):
    """리프레시 토큰입니다. 원문 대신 SHA-256 해시만 저장합니다.

    family_id는 한 번의 로그인에서 교체되며 이어진 토큰 묶음입니다. 탈취가 의심되면 묶음 전체를 폐기합니다.
    """

    __tablename__ = "refresh_tokens"
    __table_args__ = (
        Index("refresh_tokens_family_idx", "family_id"),
        Index("refresh_tokens_user_idx", "user_id"),
    )

    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID] = _user_id()
    family_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    token_hash: Mapped[bytes] = mapped_column(LargeBinary, nullable=False, unique=True)
    expires_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    created_at: Mapped[datetime] = _now()


class Workout(Base):
    """캘린더 운동 기록 한 건입니다.

    세트와 관찰 이벤트는 프론트의 기록 형식을 그대로 jsonb로 보관합니다. 이벤트의 시간은 분석 시작 기준 초, 각도는 도입니다.
    day는 사용자의 현지 운동 날짜라 시간대 변환을 하지 않습니다.
    """

    __tablename__ = "workouts"
    # 목록 조회와 페이지 커서가 같은 정렬 순서를 쓰도록 맞춘 인덱스입니다.
    __table_args__ = (Index("workouts_user_order_idx", "user_id", "day", "created_at", "id"),)

    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID] = _user_id()
    day: Mapped[date] = mapped_column(Date, nullable=False)
    exercise: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    target_sets: Mapped[int | None]
    target_reps: Mapped[int | None]
    sets: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()
