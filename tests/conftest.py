"""테스트 전용 DB(TEST_DATABASE_URL)에 실제 앱을 띄웁니다.

개발 DB를 비우지 않도록 DATABASE_URL과 같은 주소는 거부합니다.
"""

import os
from dataclasses import dataclass

import pytest
from dotenv import load_dotenv
from fastapi.testclient import TestClient
from sqlalchemy import text

from formcheck.api.app import create_app
from formcheck.config import load_config
from formcheck.db import create_db_engine
from formcheck.db.migrate import migrate

load_dotenv()
TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
APP = {"x-client-type": "app"}
# 0005가 약관 문서 목록에 넣는 지금 판입니다.
AGREEMENTS = {"terms": "2026-12-13", "privacy": "2026-12-13", "over14": True}


def make_config(**overrides):
    env = {
        "DATABASE_URL": TEST_DATABASE_URL,
        "JWT_SECRET": "test-secret-that-is-long-enough-1234567890",
        "CORS_ORIGINS": "http://localhost:5175",
        "AUTH_RATE_LIMIT": "1000",
        **overrides,
    }
    return load_config(env)


@pytest.fixture(scope="session")
def engine():
    if not TEST_DATABASE_URL:
        pytest.fail("TEST_DATABASE_URL을 .env에 설정해주세요.")
    if TEST_DATABASE_URL == os.environ.get("DATABASE_URL"):
        pytest.fail("테스트 DB는 개발 DB와 달라야 합니다.")
    migrate(TEST_DATABASE_URL)
    engine = create_db_engine(TEST_DATABASE_URL)
    yield engine
    engine.dispose()


@dataclass
class Api:
    """JSON 요청을 보내는 테스트용 클라이언트입니다. 쿠키는 브라우저처럼 자동으로 저장하고 보냅니다."""

    client: TestClient
    engine: object

    def request(self, method, path, *, body=None, token=None, headers=None):
        headers = dict(headers or {})
        if token:
            headers["authorization"] = f"Bearer {token}"
        kwargs = {"json": body} if body is not None else {}
        return self.client.request(method, path, headers=headers, **kwargs)

    def signup(self, username="tester01", password="lift-steady-42"):
        """앱 방식으로 가입해 액세스 토큰과 리프레시 토큰을 받습니다."""
        response = self.request("POST", "/api/v1/auth/signup",
                                body={"username": username, "password": password, "agreements": AGREEMENTS}, headers=APP)
        assert response.status_code == 201, response.text
        return response.json()

    def sql(self, statement, **params):
        with self.engine.begin() as connection:
            return connection.execute(text(statement), params)


@pytest.fixture
def api(engine):
    # 테스트마다 빈 상태에서 시작합니다. users를 비우면 연결된 토큰과 기록도 함께 삭제됩니다.
    with engine.begin() as connection:
        connection.execute(text("TRUNCATE users, login_attempts CASCADE"))
        # 테스트가 더한 약관 판을 지웁니다. 0005가 넣은 지금 판만 남깁니다.
        connection.execute(text("DELETE FROM agreement_documents WHERE version <> DATE '2026-12-13'"))
    with TestClient(create_app(make_config(), engine)) as client:
        yield Api(client, engine)


def live_workout(**overrides):
    """프론트 실시간 코칭에서 저장하는 형식과 같은 기록 예시입니다."""
    return {
        "day": "2026-12-10",
        "exercise": "맨몸 스쿼트",
        "source": "실시간 코칭",
        "targetSets": 2,
        "targetReps": 10,
        "sets": [
            {
                "count": 10,
                "equipment": "덤벨",
                "loadKg": 12.5,
                "events": [
                    {"kind": "완료 반복", "start": 1.2, "end": 3.4, "message": ""},
                    {"kind": "깊이 경고", "start": 5, "end": 6.1, "message": "첫 반복보다 깊습니다."},
                ],
            },
            {"count": None, "equipment": "맨몸", "loadKg": None, "events": [{"kind": "판단 보류", "start": 0, "end": 2, "message": "관절 확인 필요"}]},
        ],
        **overrides,
    }
