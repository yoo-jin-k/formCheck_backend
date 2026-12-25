"""가입, 로그인, 토큰 갱신, 로그아웃, 비밀번호 변경과 내 계정 조회, 탈퇴를 처리합니다.

비밀번호 해시 계산은 CPU를 쓰므로 경로 함수를 일반 함수(def)로 두어 작업 스레드에서 실행합니다.
"""

from typing import Annotated

from fastapi import APIRouter, Body, Depends, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError

from formcheck.api.auth.cookies import clear_refresh_cookie, is_app_client, read_refresh_cookie, set_refresh_cookie
from formcheck.api.auth.password_policy import REASONS, password_problem
from formcheck.api.auth.passwords import burn_password_check, hash_password, verify_password
from formcheck.api.auth.sessions import (
    IssuedSession, bump_session_version, issue_session, revoke_all_sessions, revoke_session, rotate_session,
    session_expired,
)
from formcheck.api.deps import ConfigDep, DbDep, UserIdDep, auth_rate_limit
from formcheck.api.errors import HttpError, unauthorized
from formcheck.api.schemas.auth import ChangePasswordBody, DeleteAccountBody, LoginBody, RefreshBody, SignupBody
from formcheck.api.security_log import security_event
from formcheck.config import Config
from formcheck.db.models import AgreementDocument, AuthIdentity, User, UserAgreement

router = APIRouter()
_limited = [Depends(auth_rate_limit)]


def _session_response(request: Request, status: int, session: IssuedSession, username: str | None, config: Config):
    """웹에는 리프레시 토큰을 쿠키로만 주고, 앱에는 본문으로 줍니다."""
    body = {
        "user": {"id": str(session.user_id), "username": username},
        "accessToken": session.access_token,
        "expiresIn": session.expires_in,
    }
    if is_app_client(request):
        body["refreshToken"] = session.refresh_token
        return JSONResponse(body, status_code=status)
    response = JSONResponse(body, status_code=status)
    set_refresh_cookie(response, session.refresh_token, config)
    return response


def _check_new_password(password: str, username: str | None) -> None:
    reason = password_problem(password, username)
    if reason:
        raise HttpError(400, "WEAK_PASSWORD", REASONS[reason], reason=reason)


def _reauthenticate(request: Request, db, user_id, password: str, action: str):
    """비밀번호 변경과 탈퇴 전에 지금 비밀번호를 다시 확인하고, 계정의 아이디와 해시를 돌려줍니다.

    액세스 토큰을 훔친 사람이 비밀번호를 맞혀 보는 것을 로그인처럼 계정별 5번에서 1분 동안 막습니다.
    """
    identity = db.execute(
        select(AuthIdentity.subject, AuthIdentity.password_hash)
        .where(AuthIdentity.user_id == user_id, AuthIdentity.provider == "password")
    ).one_or_none()
    # 소셜 로그인만 있는 계정의 재확인 방법은 소셜 로그인 도입 때 정합니다.
    if identity is None or not identity.password_hash:
        raise HttpError(403, "PASSWORD_MISMATCH", "비밀번호가 올바르지 않습니다.")
    guard = request.app.state.login_guard
    key = f"reauth:{user_id}"
    if not guard.begin(key):
        raise HttpError(429, "LOGIN_LOCKED", "비밀번호를 여러 번 틀렸습니다. 1분 뒤에 다시 시도해주세요.")
    if not verify_password(password, identity.password_hash):
        security_event(f"{action}_failed", request, user_id=user_id, provider="password", warning=True)
        raise HttpError(403, "PASSWORD_MISMATCH", "비밀번호가 올바르지 않습니다.")
    guard.succeed(key)
    return identity


_AGREEMENT_KINDS = ("terms", "privacy")


def _check_agreements(db, agreements) -> None:
    """보낸 약관 판이 약관 문서 목록에 있는지, 시행 중인 필수 판인지 확인합니다.

    필수 약관의 지금 판은 오늘까지 시행된 판 중 가장 최근 판입니다. 아직 시행 전인 판만 있으면 목록에 있는 판이면 받습니다.
    """
    for kind in _AGREEMENT_KINDS:
        version = getattr(agreements, kind)
        if db.get(AgreementDocument, (kind, version)) is None:
            raise HttpError(400, "UNKNOWN_AGREEMENT", "알 수 없는 약관입니다. 앱을 최신 버전으로 업데이트해주세요.")
        current = db.scalar(
            select(func.max(AgreementDocument.version)).where(
                AgreementDocument.kind == kind,
                AgreementDocument.required.is_(True),
                AgreementDocument.effective_at <= func.current_date(),
            )
        )
        if current is not None and version < current:
            raise HttpError(400, "AGREEMENT_OUTDATED", "약관이 바뀌었습니다. 앱을 최신 버전으로 업데이트해주세요.")


@router.post("/auth/signup", status_code=201, dependencies=_limited)
def signup(body: SignupBody, request: Request, db: DbDep, config: ConfigDep):
    if body.agreements is None and is_app_client(request):
        raise HttpError(400, "AGREEMENT_REQUIRED", "약관 동의와 만 14세 이상 확인이 필요합니다.")
    _check_new_password(body.password, body.username)
    if body.agreements:
        _check_agreements(db, body.agreements)
    password_hash = hash_password(body.password)
    user = User()
    db.add(user)
    db.flush()
    db.add(AuthIdentity(user_id=user.id, provider="password", subject=body.username, password_hash=password_hash))
    try:
        db.flush()
    except IntegrityError:
        # 같은 아이디가 동시에 가입되어도 유니크 제약이 하나만 통과시킵니다.
        raise HttpError(409, "USERNAME_TAKEN", "이미 사용 중인 아이디입니다.") from None
    # 나중에 동의 여부를 확인할 수 있도록 계정과 같은 트랜잭션에 저장합니다. 시각은 서버 시각을 씁니다.
    if body.agreements:
        for kind in _AGREEMENT_KINDS:
            db.add(UserAgreement(user_id=user.id, kind=kind, version=getattr(body.agreements, kind)))
    session = issue_session(db, user.id, config)
    db.commit()
    security_event("signup", request, user_id=user.id, provider="password")
    return _session_response(request, 201, session, body.username, config)


@router.post("/auth/login", dependencies=_limited)
def login(body: LoginBody, request: Request, db: DbDep, config: ConfigDep):
    guard = request.app.state.login_guard
    if not guard.begin(body.username):
        security_event("login_locked", request, username=body.username, provider="password", warning=True)
        raise HttpError(429, "LOGIN_LOCKED", "로그인에 여러 번 실패했습니다. 1분 뒤에 다시 시도해주세요.")
    identity = db.execute(
        select(AuthIdentity.id, AuthIdentity.user_id, AuthIdentity.password_hash)
        .where(AuthIdentity.provider == "password", AuthIdentity.subject == body.username)
    ).one_or_none()
    # 아이디가 없을 때와 비밀번호가 틀릴 때 같은 문구와 비슷한 응답 시간을 유지합니다.
    valid = verify_password(body.password, identity.password_hash) if identity else burn_password_check(body.password)
    if not valid:
        security_event("login_failed", request, username=body.username, provider="password", warning=True)
        raise HttpError(401, "INVALID_CREDENTIALS", "아이디 또는 비밀번호가 올바르지 않습니다.")
    guard.succeed(body.username)
    db.execute(update(AuthIdentity).where(AuthIdentity.id == identity.id).values(last_used_at=func.now()))
    session = issue_session(db, identity.user_id, config)
    db.commit()
    security_event("login", request, user_id=identity.user_id, provider="password")
    return _session_response(request, 200, session, body.username, config)


@router.post("/auth/refresh")
def refresh(request: Request, db: DbDep, config: ConfigDep, body: Annotated[RefreshBody | None, Body()] = None):
    token = (body.refreshToken if body else None) or read_refresh_cookie(request)
    if not token:
        raise session_expired()
    session = rotate_session(db, token, config, request)
    # 재사용 감지로 토큰 묶음을 폐기한 경우에도 그 폐기를 저장해야 하므로 실패 여부와 상관없이 커밋합니다.
    db.commit()
    if session is None:
        if is_app_client(request):
            raise session_expired()
        error = session_expired()
        response = JSONResponse({"error": {"code": error.code, "message": error.message}}, status_code=error.status)
        clear_refresh_cookie(response, config)
        return response
    username = db.scalar(
        select(AuthIdentity.subject).where(AuthIdentity.user_id == session.user_id, AuthIdentity.provider == "password")
    )
    return _session_response(request, 200, session, username, config)


@router.post("/auth/logout", status_code=204)
def logout(request: Request, db: DbDep, config: ConfigDep, body: Annotated[RefreshBody | None, Body()] = None):
    """토큰이 없거나 이미 만료되어도 204를 돌려줍니다. 클라이언트는 결과와 무관하게 로그인 정보를 지우면 됩니다."""
    token = (body.refreshToken if body else None) or read_refresh_cookie(request)
    if token:
        revoke_session(db, token)
        db.commit()
    response = Response(status_code=204)
    if not is_app_client(request):
        clear_refresh_cookie(response, config)
    return response


@router.post("/auth/password", dependencies=_limited)
def change_password(body: ChangePasswordBody, request: Request, user_id: UserIdDep, db: DbDep, config: ConfigDep):
    """지금 비밀번호를 확인하고 바꿉니다. 다른 기기의 로그인은 모두 끊고, 이 기기에는 새 토큰을 줍니다.

    비밀번호가 새어 나가 바꾸는 경우가 많으므로, 예전 비밀번호로 로그인해 둔 기기가 계속 쓰지 못하게 합니다.
    """
    identity = _reauthenticate(request, db, user_id, body.currentPassword, "password_change")
    if body.newPassword == body.currentPassword:
        raise HttpError(400, "SAME_PASSWORD", "지금과 다른 비밀번호를 입력해주세요.")
    _check_new_password(body.newPassword, identity.subject)
    db.execute(
        update(AuthIdentity)
        .where(AuthIdentity.user_id == user_id, AuthIdentity.provider == "password")
        .values(password_hash=hash_password(body.newPassword))
    )
    revoke_all_sessions(db, user_id)
    # 이미 발급한 접근 토큰도 막습니다. 이 기기에는 아래에서 새 번호로 만든 토큰을 줍니다.
    bump_session_version(db, user_id)
    session = issue_session(db, user_id, config)
    db.commit()
    security_event("password_changed", request, user_id=user_id, provider="password")
    return _session_response(request, 200, session, identity.subject, config)


@router.post("/auth/logout-others", status_code=204)
def logout_others(request: Request, user_id: UserIdDep, db: DbDep, body: Annotated[RefreshBody | None, Body()] = None):
    """지금 쓰는 기기만 남기고 이 계정의 다른 로그인을 모두 끊습니다. 휴대폰을 잃어버렸을 때 씁니다.

    지금 기기의 리프레시 토큰(앱은 본문, 웹은 쿠키)으로 남길 로그인을 찾습니다. 토큰이 없으면 모두 끊습니다.
    다른 기기가 이미 받아 둔 접근 토큰도 바로 막습니다. 지금 기기는 다음 요청에서 401을 받고 토큰을 갱신합니다.
    """
    keep = (body.refreshToken if body else None) or read_refresh_cookie(request)
    revoke_all_sessions(db, user_id, keep_token=keep)
    bump_session_version(db, user_id)
    db.commit()
    security_event("logout_others", request, user_id=user_id)
    return Response(status_code=204)


@router.get("/me")
def me(user_id: UserIdDep, db: DbDep):
    rows = db.execute(
        select(AuthIdentity.provider, AuthIdentity.subject)
        .where(AuthIdentity.user_id == user_id)
        .order_by(AuthIdentity.created_at)
    ).all()
    # 토큰이 유효해도 이미 탈퇴한 계정이면 로그인이 필요하다고 응답합니다.
    if not rows:
        raise unauthorized()
    return {
        "user": {
            "id": str(user_id),
            "username": next((row.subject for row in rows if row.provider == "password"), None),
            "providers": [row.provider for row in rows],
        }
    }


@router.delete("/me", status_code=204, dependencies=_limited)
def delete_account(body: DeleteAccountBody, request: Request, user_id: UserIdDep, db: DbDep, config: ConfigDep):
    """비밀번호를 다시 확인한 뒤 계정과 운동 기록, 토큰을 함께 삭제합니다(ON DELETE CASCADE).

    회원 행이 없어지므로 이미 발급한 접근 토큰도 바로 401이 됩니다. 보안 기록은 남고 회원 연결만 비웁니다.
    """
    identity = _reauthenticate(request, db, user_id, body.password, "account_delete")
    db.execute(delete(User).where(User.id == user_id))
    db.commit()
    # 회원 행이 지워졌으므로 user_id 대신 아이디의 앞 12자리 해시로 남깁니다.
    security_event("account_deleted", request, username=identity.subject, provider="password")
    response = Response(status_code=204)
    if not is_app_client(request):
        clear_refresh_cookie(response, config)
    return response
