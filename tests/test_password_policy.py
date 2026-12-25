"""새 비밀번호의 추측 쉬운 값 거부 규칙과 운영 설정 검사를 DB 없이 확인합니다."""

import pytest

from formcheck.api.auth.password_policy import password_problem
from formcheck.config import load_config


@pytest.mark.parametrize("password", [
    "password123", "Password2026!", "12345678", "87654321", "abcdefgh", "aaaaaaaa", "abababab",
    "qwer1234", "1q2w3e4r", "QWERTY99", "iloveyou", "formcheck1",
])
def test_common_repeated_and_sequential_passwords_are_rejected(password):
    assert password_problem(password, "someone") is not None


def test_a_password_that_contains_the_username_is_rejected():
    assert password_problem("my-strong_lifter-77", "strong_lifter") == "username"
    # 3자 이하로 겹치는 것은 우연일 수 있어 막지 않습니다(아이디는 4자 이상이라 실제로는 생기지 않습니다).
    assert password_problem("abc-tree-river", "abc") is None


@pytest.mark.parametrize("password", ["lift-steady-42", "blue river 7 kettle", "스쿼트는하체운동", "Tq9!vz3k"])
def test_ordinary_passwords_pass(password):
    assert password_problem(password, "someone") is None


def _production(**overrides):
    env = {
        "APP_ENV": "production",
        "DATABASE_URL": "postgres://formcheck:real-secret-value@db.internal:5432/formcheck",
        "JWT_SECRET": "x" * 40,
        "CORS_ORIGINS": "https://formcheck.example",
        **overrides,
    }
    return load_config(env)


def test_production_refuses_example_values_and_plain_http_origins():
    assert _production().production
    with pytest.raises(ValueError):
        _production(JWT_SECRET="replace-with-at-least-32-random-characters")
    with pytest.raises(ValueError):
        _production(DATABASE_URL="postgres://formcheck:change-me@localhost:5433/formcheck")
    for origins in ("http://formcheck.example", "*"):
        with pytest.raises(ValueError):
            _production(CORS_ORIGINS=origins)
