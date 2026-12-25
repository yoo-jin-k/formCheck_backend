"""DB 테이블을 코드로 표현한 모델입니다.

API 서버와 이후 추가할 영상 분석 작업, 학습 데이터 추출 작업이 이 모델을 함께 씁니다.
테이블 구조를 바꿀 때는 migrations/versions에 새 마이그레이션을 추가하고 이 파일도 같이 고칩니다.
"""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    LargeBinary,
    MetaData,
    Numeric,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, INET, JSONB, TIMESTAMP, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


# 제약 이름 규칙입니다(0005). PostgreSQL 기본 이름과 같은 형식이라, 이름을 자동으로 정하게 두지 않아도 DB와 모델의 이름이 같습니다.
# 검사 조건은 name에 짧은 이름(열 이름 등)을 주면 '<테이블>_<이름>_check'가 됩니다. 인덱스는 용도를 담아 직접 이름을 줍니다.
NAMING_CONVENTION = {
    "pk": "%(table_name)s_pkey",
    "fk": "%(table_name)s_%(column_0_N_name)s_fkey",
    "uq": "%(table_name)s_%(column_0_N_name)s_key",
    "ck": "%(table_name)s_%(constraint_name)s_check",
    "ix": "%(table_name)s_%(column_0_N_name)s_idx",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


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
    __table_args__ = (
        CheckConstraint("session_version >= 0", name="session_version"),
        CheckConstraint("role IN ('user', 'admin')", name="role"),
    )

    id: Mapped[uuid.UUID] = _id()
    # 관리자 기능(랭킹 검토, 신고 처리)을 쓸 수 있는지입니다. 가입으로는 admin이 될 수 없습니다.
    role: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'user'"))
    # 접근 토큰에 발급 당시 값을 넣고 요청마다 비교합니다. 비밀번호 변경, 다른 기기 로그아웃 때 올려 이전 토큰을 바로 막습니다.
    session_version: Mapped[int] = mapped_column(nullable=False, server_default=text("0"))
    created_at: Mapped[datetime] = _now()


# 두 배열 모두 같은 검색 코드만 허용합니다. 세트의 한국어 원본은 별도로 유지합니다.
_EQUIPMENT_CHECK = "equipment <@ ARRAY['bodyweight','dumbbell','barbell','kettlebell','machine','other']"


class Exercise(Base):
    """종목 목록입니다. 기록과 루틴 종목이 key로 가리킵니다. 기록에 쓰는 여러 이름과의 대응은 formcheck/exercises.py에 있습니다."""

    __tablename__ = "exercises"
    __table_args__ = (
        CheckConstraint(_EQUIPMENT_CHECK, name="equipment"),
        CheckConstraint("key ~ '^[a-z_]{2,30}$'", name="key"),
        CheckConstraint("position >= 0", name="position"),
    )

    equipment: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=text("'{}'"))

    key: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    position: Mapped[int]
    # 거짓이면 새 운동 목록에서 숨깁니다. 기록이 가리키므로 종목은 지우지 않습니다.
    active: Mapped[bool] = mapped_column(nullable=False, server_default=text("true"))
    # 자세까지 판단하는 종목인지입니다. 나머지는 횟수만 셉니다.
    judges_form: Mapped[bool] = mapped_column(nullable=False, server_default=text("false"))


class AuthProvider(Base):
    """로그인 수단 목록입니다(0005). 새 제공자는 행만 추가하고, enabled로 새 로그인과 연결을 잠시 막을 수 있습니다."""

    __tablename__ = "auth_providers"
    __table_args__ = (
        CheckConstraint("key ~ '^[a-z_]{2,20}$'", name="key"),
        CheckConstraint("position >= 0", name="position"),
    )

    key: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    enabled: Mapped[bool] = mapped_column(nullable=False, server_default=text("true"))
    position: Mapped[int]


def _provider(nullable: bool) -> Mapped[Any]:
    # 로그인 수단이나 보안 기록이 가리키는 제공자는 지울 수 없습니다.
    return mapped_column(Text, ForeignKey("auth_providers.key", ondelete="RESTRICT"), nullable=nullable)


class AgreementDocument(Base):
    """동의받는 약관의 종류와 판입니다(0005). 원문은 앱과 웹에 있고 여기에는 판과 성격만 둡니다."""

    __tablename__ = "agreement_documents"
    __table_args__ = (CheckConstraint("kind ~ '^[a-z_]{2,30}$'", name="kind"),)

    kind: Mapped[str] = mapped_column(Text, primary_key=True)
    version: Mapped[date] = mapped_column(Date, primary_key=True)
    required: Mapped[bool] = mapped_column(nullable=False)
    effective_at: Mapped[date] = mapped_column(Date, nullable=False)


def _exercise_key() -> Mapped[str]:
    # 기록이나 루틴이 가리키는 종목은 지울 수 없습니다.
    return mapped_column(Text, ForeignKey("exercises.key", ondelete="RESTRICT"), nullable=False)


class AuthIdentity(Base):
    """로그인 수단입니다.

    provider가 password면 subject에 소문자 아이디를, 소셜 로그인이면 제공자의 사용자 식별자를 저장합니다.
    같은 사람에게 여러 수단을 연결할 수 있게 사람(users)과 나눴습니다.
    """

    __tablename__ = "auth_identities"
    __table_args__ = (
        UniqueConstraint("provider", "subject"),
        # 한 회원은 제공자마다 계정 하나만 연결합니다.
        UniqueConstraint("user_id", "provider"),
        # 아이디 로그인 수단에는 비밀번호 해시가 반드시 있어야 합니다.
        CheckConstraint("provider <> 'password' OR password_hash IS NOT NULL", name="password_hash"),
        # 아이디는 가입 규칙과 같고, 간편 로그인의 subject는 제공자가 주는 사용자 번호입니다.
        CheckConstraint(
            "(provider = 'password' AND subject ~ '^[a-z0-9_]{4,20}$')"
            " OR (provider <> 'password' AND char_length(subject) BETWEEN 1 AND 255)",
            name="subject",
        ),
        Index("auth_identities_user_idx", "user_id"),
    )

    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID] = _user_id()
    provider: Mapped[str] = _provider(nullable=False)
    subject: Mapped[str] = mapped_column(Text, nullable=False)
    password_hash: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _now()
    # 이 수단으로 마지막 로그인한 시각입니다.
    last_used_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))


class UserAgreement(Base):
    """사용자가 동의한 약관입니다. version은 동의 화면에 보여 준 약관의 시행일입니다."""

    __tablename__ = "user_agreements"
    __table_args__ = (
        UniqueConstraint("user_id", "kind", "version"),
        # 동의는 약관 문서 목록에 있는 판만 가리킵니다. 동의가 남아 있는 판은 지울 수 없습니다.
        ForeignKeyConstraint(
            ["kind", "version"], ["agreement_documents.kind", "agreement_documents.version"], ondelete="RESTRICT"
        ),
    )

    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID] = _user_id()
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[date] = mapped_column(Date, nullable=False)
    agreed_at: Mapped[datetime] = _now()


class RefreshToken(Base):
    """리프레시 토큰입니다. 원문 대신 SHA-256 해시만 저장합니다.

    family_id는 한 번의 로그인에서 교체되며 이어진 토큰 묶음입니다. 탈취가 의심되면 묶음 전체를 폐기합니다.
    """

    __tablename__ = "refresh_tokens"
    __table_args__ = (
        Index("refresh_tokens_family_idx", "family_id"),
        Index("refresh_tokens_user_idx", "user_id"),
        CheckConstraint("expires_at > created_at", name="expires_at"),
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
    __table_args__ = (
        CheckConstraint(_EQUIPMENT_CHECK, name="equipment"),
        Index("workouts_equipment_idx", "equipment", postgresql_using="gin"),
        Index("workouts_user_order_idx", "user_id", "day", "created_at", "id"),
        Index("workouts_routine_idx", "routine_id"),
        Index("workouts_user_exercise_idx", "user_id", "exercise_key"),
        # 바뀐 기록만 받아 오는 조회에 씁니다.
        Index("workouts_user_updated_idx", "user_id", "updated_at"),
        CheckConstraint("char_length(exercise) BETWEEN 1 AND 40", name="exercise"),
        CheckConstraint("record_mode IN ('album', 'live')", name="record_mode"),
        CheckConstraint(
            "video_ref IS NULL OR CASE WHEN jsonb_typeof(video_ref) = 'array' "
            "THEN jsonb_array_length(video_ref) BETWEEN 1 AND 20 ELSE false END",
            name="video_ref",
        ),
        CheckConstraint("target_sets BETWEEN 1 AND 20", name="target_sets"),
        CheckConstraint("target_reps BETWEEN 1 AND 100", name="target_reps"),
        CheckConstraint("jsonb_typeof(sets) = 'array' AND jsonb_array_length(sets) BETWEEN 1 AND 20", name="sets"),
        CheckConstraint("sets_version >= 1", name="sets_version"),
    )

    equipment: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=text("'{}'"))

    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID] = _user_id()
    # 어떤 루틴으로 운동했는지입니다. 루틴을 지우면 기록은 남기고 이 값만 비웁니다.
    routine_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("routines.id", ondelete="SET NULL")
    )
    # 같은 종목을 찾을 때 쓰는 코드입니다. exercise는 화면에 보일 이름(맨몸 스쿼트, 백스쿼트)입니다.
    exercise_key: Mapped[str] = _exercise_key()
    day: Mapped[date] = mapped_column(Date, nullable=False)
    exercise: Mapped[str] = mapped_column(Text, nullable=False)
    record_mode: Mapped[str] = mapped_column(Text, nullable=False)
    # 참조가 없으면 JSON 값 null 대신 SQL NULL을 저장해야 배열 제약을 만족합니다.
    video_ref: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB(none_as_null=True))
    target_sets: Mapped[int | None]
    target_reps: Mapped[int | None]
    sets: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    # sets 형식 번호입니다. 형식을 바꿀 때 올려 예전 기록과 구분합니다.
    sets_version: Mapped[int] = mapped_column(nullable=False, server_default=text("1"))
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()
    # 지운 시각입니다. 다른 휴대폰이 같은 ID로 다시 보내도 되살리지 않도록 행을 바로 지우지 않고, 30일 뒤 정리 명령이 지웁니다.
    deleted_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))


class UserSettings(Base):
    """내 정보 설정입니다. 사용자당 한 행이고, 비어 있는 값은 앱 기본값을 씁니다.

    updated_at은 휴대폰에서 설정을 바꾼 시각입니다. 여러 휴대폰이 보내면 더 나중에 바꾼 값을 남깁니다.
    """

    __tablename__ = "user_settings"
    __table_args__ = (
        CheckConstraint("rest_seconds BETWEEN 0 AND 600", name="rest_seconds"),
        CheckConstraint("voice_mode IN ('off', 'count', 'full')", name="voice_mode"),
        CheckConstraint("weight_unit IN ('kg', 'lb')", name="weight_unit"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    # 세트 사이 기본 휴식 시간(초)입니다.
    rest_seconds: Mapped[int | None]
    voice_mode: Mapped[str | None] = mapped_column(Text)
    weight_unit: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'kg'"))
    updated_at: Mapped[datetime] = _now()


class Routine(Base):
    """루틴 하나입니다. 이름과 목록 순서만 갖고, 할 종목은 routine_items에 한 행씩 둡니다."""

    __tablename__ = "routines"
    __table_args__ = (
        UniqueConstraint("user_id", "name"),
        Index("routines_user_order_idx", "user_id", "position"),
        CheckConstraint("char_length(name) BETWEEN 1 AND 40", name="name"),
        CheckConstraint("position >= 0", name="position"),
    )

    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID] = _user_id()
    name: Mapped[str] = mapped_column(Text, nullable=False)
    # 목록에서 보여 줄 순서입니다. 작은 값이 위입니다.
    position: Mapped[int]
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()


class RoutineItem(Base):
    """루틴에 든 종목 하나와 그 종목의 목표입니다. 루틴을 지우면 함께 지워집니다.

    휴식 시간이 비면 내 정보 설정의 휴식 시간을, 무게가 비면 지난 기록의 무게를 씁니다.
    """

    __tablename__ = "routine_items"
    __table_args__ = (
        UniqueConstraint("routine_id", "position"),
        CheckConstraint("position >= 0", name="position"),
        CheckConstraint("char_length(exercise) BETWEEN 1 AND 40", name="exercise"),
        CheckConstraint("target_sets BETWEEN 1 AND 20", name="target_sets"),
        CheckConstraint("target_reps BETWEEN 1 AND 100", name="target_reps"),
        CheckConstraint("rest_seconds BETWEEN 0 AND 600", name="rest_seconds"),
        CheckConstraint("load_kg BETWEEN 0 AND 1000", name="load_kg"),
    )

    id: Mapped[uuid.UUID] = _id()
    routine_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("routines.id", ondelete="CASCADE"), nullable=False
    )
    # 루틴 안에서 하는 순서입니다. 0부터 셉니다.
    position: Mapped[int]
    exercise_key: Mapped[str] = _exercise_key()
    exercise: Mapped[str] = mapped_column(Text, nullable=False)
    target_sets: Mapped[int]
    target_reps: Mapped[int]
    rest_seconds: Mapped[int | None]
    # kg 단위이며 소수 둘째 자리까지 저장합니다.
    load_kg: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))


class SecurityEvent(Base):
    """보안 기록입니다. 비밀번호, 토큰, 아이디 원문은 넣지 않고 아이디는 SHA-256 앞 12자리만 남깁니다.

    탈퇴해도 기록은 남기고 회원 연결만 비웁니다. 1년이 지난 행은 정리 명령(formcheck-cleanup)이 지웁니다.
    """

    __tablename__ = "security_events"
    __table_args__ = (
        CheckConstraint("event ~ '^[a-z_]{2,40}$'", name="event"),
        CheckConstraint("severity IN ('info', 'warning')", name="severity"),
        CheckConstraint("username_tag ~ '^[0-9a-f]{12}$'", name="username_tag"),
        Index("security_events_user_idx", "user_id", "occurred_at"),
        Index("security_events_time_idx", "occurred_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    occurred_at: Mapped[datetime] = _now()
    event: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[str] = mapped_column(Text, nullable=False)
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    username_tag: Mapped[str | None] = mapped_column(Text)
    provider: Mapped[str | None] = _provider(nullable=True)
    ip: Mapped[str | None] = mapped_column(INET)


class LoginAttempt(Base):
    """이어진 로그인 실패 수입니다. 서버를 다시 켜거나 여러 대 띄워도 같은 잠금을 쓰도록 DB에 둡니다.

    key_hash는 'login:아이디' 또는 'reauth:사용자 ID'를 서버 비밀 키로 HMAC-SHA256한 32바이트입니다.
    """

    __tablename__ = "login_attempts"
    __table_args__ = (
        CheckConstraint("octet_length(key_hash) = 32", name="key_hash"),
        CheckConstraint("failures >= 0", name="failures"),
    )

    key_hash: Mapped[bytes] = mapped_column(LargeBinary, primary_key=True)
    failures: Mapped[int]
    # 마지막으로 센 시도 시각입니다. 잠긴 동안의 시도는 바꾸지 않아 잠금이 늘어나지 않습니다.
    last_attempt_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=True), nullable=False)


class Profile(Base):
    """회원별 신체 정보와 랭킹 참여 여부를 관리합니다."""

    __tablename__ = "profiles"
    __table_args__ = (
        CheckConstraint("char_length(nickname) BETWEEN 2 AND 12", name="nickname"),
        CheckConstraint("sex IN ('male','female')", name="sex"),
        CheckConstraint("height_cm BETWEEN 100 AND 250", name="height_cm"),
        CheckConstraint("body_weight_kg BETWEEN 20 AND 300", name="body_weight_kg"),
        CheckConstraint(
            "(body_weight_kg IS NULL) = (body_weight_at IS NULL)", name="body_weight_at"
        ),
        CheckConstraint("birth_year BETWEEN 1900 AND 2100", name="birth_year"),
        CheckConstraint("NOT ranking_opt_in OR nickname IS NOT NULL", name="nickname_required"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"),
                                             primary_key=True)
    nickname: Mapped[str | None] = mapped_column(Text, unique=True)
    sex: Mapped[str | None] = mapped_column(Text)
    height_cm: Mapped[Decimal | None] = mapped_column(Numeric(4, 1))
    # 표시 단위와 관계없이 몸무게는 kg으로 저장합니다.
    body_weight_kg: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    body_weight_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    birth_year: Mapped[int | None]
    ranking_opt_in: Mapped[bool] = mapped_column(server_default=text("false"))
    updated_at: Mapped[datetime] = _now()


class LiftEntry(Base):
    """제출 뒤 설정이 바뀌어도 체급과 점수를 재현하도록 제출 시점의 값을 보관합니다."""

    __tablename__ = "lift_entries"
    __table_args__ = (
        CheckConstraint("load_kg > 0 AND load_kg <= 1000", name="load_kg"),
        CheckConstraint("reps BETWEEN 1 AND 100", name="reps"),
        CheckConstraint("body_weight_kg BETWEEN 20 AND 300", name="body_weight_kg"),
        # 체급 구간이 정해지기 전에는 표기 길이만 제한합니다.
        CheckConstraint("char_length(weight_class) BETWEEN 1 AND 20", name="weight_class"),
        CheckConstraint("dots >= 0", name="dots"),
        CheckConstraint("status IN ('pending','accepted','review','rejected')", name="status"),
        Index("lift_entries_user_submitted_idx", "user_id", "submitted_at"),
        Index("lift_entries_ranking_idx", "exercise_key", "weight_class", text("dots DESC"),
              postgresql_where=text("status = 'accepted'")),
        Index("lift_entries_workout_idx", "workout_id"),
    )

    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("profiles.user_id", ondelete="CASCADE"))
    workout_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("workouts.id", ondelete="SET NULL"))
    exercise_key: Mapped[str] = _exercise_key()
    load_kg: Mapped[Decimal] = mapped_column(Numeric(6, 2))
    reps: Mapped[int]
    body_weight_kg: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    weight_class: Mapped[str] = mapped_column(Text)
    dots: Mapped[Decimal] = mapped_column(Numeric(7, 2))
    status: Mapped[str] = mapped_column(Text, server_default=text("'pending'"))
    submitted_at: Mapped[datetime] = _now()
    reviewed_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))


class EntryReport(Base):
    """신고자 탈퇴 시 신고 사유는 검토용으로 남기고 회원 연결만 해제합니다."""

    __tablename__ = "entry_reports"
    __table_args__ = (
        UniqueConstraint("entry_id", "reporter_id"),
        CheckConstraint("char_length(reason) BETWEEN 1 AND 500", name="reason"),
        Index("entry_reports_reporter_idx", "reporter_id"),
    )

    id: Mapped[uuid.UUID] = _id()
    entry_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("lift_entries.id", ondelete="CASCADE"))
    reporter_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    reason: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = _now()
