"""가입, 로그인, 토큰 갱신, 로그아웃과 내 계정 조회, 탈퇴를 처리합니다.

비밀번호 해시 계산은 CPU를 쓰므로 경로 함수를 일반 함수(def)로 두어 작업 스레드에서 실행합니다.
"""

from typing import Annotated

from fastapi import APIRouter, Body, Depends, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from formcheck.api.auth.cookies import clear_refresh_cookie, is_app_client, read_refresh_cookie, set_refresh_cookie
from formcheck.api.auth.passwords import burn_password_check, hash_password, verify_password
from formcheck.api.auth.sessions import IssuedSession, issue_session, revoke_session, rotate_session, session_expired
from formcheck.api.deps import ConfigDep, DbDep, UserIdDep, auth_rate_limit
from formcheck.api.errors import HttpError, unauthorized
from formcheck.api.schemas.auth import DeleteAccountBody, LoginBody, RefreshBody, SignupBody
from formcheck.config import Config
from formcheck.db.models import AuthIdentity, User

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


@router.post("/auth/signup", status_code=201, dependencies=_limited)
def signup(body: SignupBody, request: Request, db: DbDep, config: ConfigDep):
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
    session = issue_session(db, user.id, config)
    db.commit()
    return _session_response(request, 201, session, body.username, config)


@router.post("/auth/login", dependencies=_limited)
def login(body: LoginBody, request: Request, db: DbDep, config: ConfigDep):
    identity = db.execute(
        select(AuthIdentity.user_id, AuthIdentity.password_hash)
        .where(AuthIdentity.provider == "password", AuthIdentity.subject == body.username)
    ).one_or_none()
    # 아이디가 없을 때와 비밀번호가 틀릴 때 같은 문구와 비슷한 응답 시간을 유지합니다.
    valid = verify_password(body.password, identity.password_hash) if identity else burn_password_check(body.password)
    if not valid:
        raise HttpError(401, "INVALID_CREDENTIALS", "아이디 또는 비밀번호가 올바르지 않습니다.")
    session = issue_session(db, identity.user_id, config)
    db.commit()
    return _session_response(request, 200, session, body.username, config)


@router.post("/auth/refresh")
def refresh(request: Request, db: DbDep, config: ConfigDep, body: Annotated[RefreshBody | None, Body()] = None):
    token = (body.refreshToken if body else None) or read_refresh_cookie(request)
    if not token:
        raise session_expired()
    session = rotate_session(db, token, config)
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
    """비밀번호를 다시 확인한 뒤 계정과 운동 기록, 토큰을 함께 삭제합니다(ON DELETE CASCADE)."""
    password_hash = db.scalar(
        select(AuthIdentity.password_hash).where(AuthIdentity.user_id == user_id, AuthIdentity.provider == "password")
    )
    # 소셜 로그인만 있는 계정의 재확인 방법은 소셜 로그인 도입 때 정합니다.
    if not password_hash or not verify_password(body.password, password_hash):
        raise HttpError(403, "PASSWORD_MISMATCH", "비밀번호가 올바르지 않습니다.")
    db.execute(delete(User).where(User.id == user_id))
    db.commit()
    response = Response(status_code=204)
    if not is_app_client(request):
        clear_refresh_cookie(response, config)
    return response
