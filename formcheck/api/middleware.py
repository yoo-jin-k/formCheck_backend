"""모든 응답에 공통으로 적용하는 요청 크기 제한과 보안 헤더입니다.

요청 본문을 끝까지 읽기 전에 판단해야 해서 ASGI 단계에서 처리합니다.
"""

import json

from starlette.types import ASGIApp, Message, Receive, Scope, Send


class _TooLarge(Exception):
    pass


async def _send_json(send: Send, status: int, body: dict) -> None:
    payload = json.dumps(body, ensure_ascii=False).encode()
    await send({
        "type": "http.response.start",
        "status": status,
        "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(payload)).encode())],
    })
    await send({"type": "http.response.body", "body": payload})


class BodySizeLimit:
    """본문이 max_bytes를 넘으면 413으로 거부합니다.

    Content-Length가 있으면 읽기 전에 거부하고, 없는(분할 전송) 요청은 읽은 양을 세다가 넘는 순간 멈춥니다.
    """

    def __init__(self, app: ASGIApp, max_bytes: int):
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        too_large = {"error": {"code": "PAYLOAD_TOO_LARGE", "message": "요청 데이터가 너무 큽니다."}}
        length = dict(scope["headers"]).get(b"content-length", b"")
        if length.isdigit() and int(length) > self.max_bytes:
            await _send_json(send, 413, too_large)
            return

        received = 0
        started = False

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    raise _TooLarge
            return message

        async def tracking_send(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracking_send)
        except _TooLarge:
            if not started:
                await _send_json(send, 413, too_large)


# API는 JSON만 돌려주므로 페이지 삽입, 스크립트 실행, 다른 사이트의 읽기를 모두 막습니다.
_API_HEADERS = [
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"no-referrer"),
    (b"cross-origin-opener-policy", b"same-origin"),
    (b"cross-origin-resource-policy", b"same-origin"),
]
_API_CSP = (b"content-security-policy", b"default-src 'none'; frame-ancestors 'none'")
# HTTPS로 배포했을 때만 브라우저가 이후 접속도 HTTPS로 하도록 기억시킵니다.
_HSTS = (b"strict-transport-security", b"max-age=31536000; includeSubDomains")
# 개발용 API 문서 화면은 외부 스크립트와 스타일을 불러오므로 CSP를 적용하지 않습니다.
_DOC_PATHS = ("/docs", "/redoc")


class SecurityHeaders:
    def __init__(self, app: ASGIApp, https: bool):
        self.app = app
        self.https = https

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        extra = list(_API_HEADERS)
        if not scope["path"].startswith(_DOC_PATHS):
            extra.append(_API_CSP)
        if self.https:
            extra.append(_HSTS)

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                message = {**message, "headers": [*message.get("headers", []), *extra]}
            await send(message)

        await self.app(scope, receive, send_with_headers)
