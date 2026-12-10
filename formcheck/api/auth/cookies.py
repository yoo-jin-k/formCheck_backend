"""웹 브라우저용 리프레시 토큰 쿠키를 다룹니다.

httpOnly라 페이지 스크립트가 읽을 수 없고, SameSite=Strict라 다른 사이트에서 시작한 요청에는 실리지 않습니다.
경로를 /api/v1/auth로 좁혀 기록 API 요청에는 쿠키가 전송되지 않게 합니다.
"""

from fastapi import Request, Response

from formcheck.config import Config

REFRESH_COOKIE = "fc_refresh"
_COOKIE_PATH = "/api/v1/auth"


def set_refresh_cookie(response: Response, token: str, config: Config) -> None:
    response.set_cookie(
        REFRESH_COOKIE,
        token,
        max_age=config.refresh_token_seconds,
        path=_COOKIE_PATH,
        secure=config.cookie_secure,
        httponly=True,
        samesite="strict",
    )


def clear_refresh_cookie(response: Response, config: Config) -> None:
    response.delete_cookie(REFRESH_COOKIE, path=_COOKIE_PATH, secure=config.cookie_secure, httponly=True, samesite="strict")


def read_refresh_cookie(request: Request) -> str | None:
    return request.cookies.get(REFRESH_COOKIE)


def is_app_client(request: Request) -> bool:
    """앱은 쿠키 대신 본문으로 토큰을 주고받습니다. X-Client-Type: app 헤더로 구분합니다."""
    return request.headers.get("x-client-type") == "app"
