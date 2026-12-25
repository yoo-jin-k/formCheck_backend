"""모든 오류를 {"error":{"code","message"}} 형식으로 응답합니다.

code는 웹과 앱이 분기에 쓰고, message는 사용자에게 보여줄 한국어 문장입니다.
내부 오류의 상세와 요청 본문은 응답이나 로그에 남기지 않습니다.
"""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger("formcheck.api")


class HttpError(Exception):
    """클라이언트에 보여줄 수 있는 오류입니다."""

    def __init__(self, status: int, code: str, message: str, **extra):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        # 클라이언트가 같은 code 안에서 더 나눠 볼 값입니다. 예: WEAK_PASSWORD의 reason
        self.extra = extra


def error_response(status: int, code: str, message: str, **extra) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message, **extra}}, status_code=status)


def unauthorized() -> HttpError:
    return HttpError(401, "UNAUTHORIZED", "로그인이 필요합니다.")


def _field_path(location: tuple) -> str:
    # 위치의 첫 칸은 body, query 같은 요청 부분이라 뺍니다. 예: ("body", "sets", 0, "count") → "sets.0.count"
    return ".".join(str(part) for part in location[1:])


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(HttpError)
    async def handle_http_error(request: Request, error: HttpError):
        return error_response(error.status, error.code, error.message, **error.extra)

    @app.exception_handler(RequestValidationError)
    async def handle_validation(request: Request, error: RequestValidationError):
        issues = error.errors()
        # 본문이 JSON으로 해석되지 않는 경우입니다.
        if any(issue.get("type") == "json_invalid" for issue in issues):
            return error_response(400, "INVALID_JSON", "요청 형식을 확인해주세요.")
        fields = list(dict.fromkeys(path for issue in issues if (path := _field_path(tuple(issue.get("loc", ()))))))
        return error_response(400, "VALIDATION_FAILED", "입력값을 확인해주세요.", fields=fields)

    @app.exception_handler(StarletteHTTPException)
    async def handle_routing(request: Request, error: StarletteHTTPException):
        if error.status_code == 404:
            return error_response(404, "NOT_FOUND", "요청한 주소를 찾을 수 없습니다.")
        if error.status_code == 405:
            return error_response(405, "METHOD_NOT_ALLOWED", "지원하지 않는 요청 방식입니다.")
        return error_response(error.status_code, "HTTP_ERROR", "요청을 처리할 수 없습니다.")

    @app.exception_handler(Exception)
    async def handle_unexpected(request: Request, error: Exception):
        # 요청 경로와 오류 종류만 남깁니다. 본문에는 비밀번호나 토큰이 있을 수 있습니다.
        logger.error("요청 처리 실패 method=%s path=%s error=%s", request.method, request.url.path, type(error).__name__)
        return error_response(500, "INTERNAL", "잠시 후 다시 시도해주세요.")
