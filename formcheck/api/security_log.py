"""로그인, 가입, 비밀번호 변경처럼 계정 보안과 관련된 일을 security_events 테이블과 서버 로그에 남깁니다.

공격을 알아채고(같은 IP의 연속 실패, 토큰 재사용) 사고가 났을 때 경위를 확인하기 위한 기록입니다.
비밀번호, 토큰, 아이디 원문은 남기지 않습니다. 아이디는 같은 계정을 노린 시도를 묶어 볼 수 있도록
SHA-256 앞 12자리만 남깁니다. 기록 저장소가 유출되어도 아이디 목록을 그대로 얻을 수 없게 하기 위해서입니다.
"""

import hashlib
import ipaddress
import logging
import uuid

from fastapi import Request

from formcheck.db.models import SecurityEvent

logger = logging.getLogger("formcheck.security")


def username_tag(username: str) -> str:
    return hashlib.sha256(username.encode()).hexdigest()[:12]


def _client_ip(request: Request | None) -> str | None:
    # 테스트 클라이언트처럼 IP가 아닌 값이면 비웁니다.
    host = request.client.host if request is not None and request.client is not None else None
    if host is None:
        return None
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        return None


def security_event(event: str, request: Request | None = None, *, user_id: uuid.UUID | None = None,
                   username: str | None = None, provider: str | None = None, warning: bool = False) -> None:
    """event는 login_failed처럼 정해 둔 영문 이름입니다. 공격 신호는 warning=True로 남깁니다.

    요청 트랜잭션과 따로 바로 저장합니다. 로그인 실패처럼 요청이 오류로 끝나 되돌려져도 기록은 남아야 하기 때문입니다.
    user_id는 이미 커밋된 회원만 넘깁니다. 저장에 실패해도 요청은 그대로 진행하고 서버 로그에 오류만 남깁니다.
    """
    tag = username_tag(username) if username is not None else None
    ip = _client_ip(request)
    parts = [f"event={event}"]
    if user_id is not None:
        parts.append(f"user={user_id}")
    if tag is not None:
        parts.append(f"username_tag={tag}")
    if provider is not None:
        parts.append(f"provider={provider}")
    if ip is not None:
        parts.append(f"ip={ip}")
    logger.log(logging.WARNING if warning else logging.INFO, " ".join(parts))
    if request is None:
        return
    try:
        with request.app.state.session_factory() as session:
            session.add(SecurityEvent(event=event, severity="warning" if warning else "info", user_id=user_id,
                                      username_tag=tag, provider=provider, ip=ip))
            session.commit()
    except Exception:
        logger.exception("보안 기록을 DB에 저장하지 못했습니다: event=%s", event)
