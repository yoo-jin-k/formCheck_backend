"""가입, 로그인, 토큰 갱신과 교체, 로그아웃, 내 계정, 탈퇴를 실제 DB로 확인합니다."""

from fastapi.testclient import TestClient

from conftest import APP, make_config
from formcheck.api.app import create_app


def test_signup_normalizes_the_username_and_returns_tokens_for_the_app(api):
    response = api.request("POST", "/api/v1/auth/signup", body={"username": "  Tester_01 ", "password": "password123"}, headers=APP)
    assert response.status_code == 201
    body = response.json()
    assert body["user"]["username"] == "tester_01"
    assert body["accessToken"]
    assert body["refreshToken"]
    assert body["expiresIn"] == 900


def test_signup_rejects_invalid_usernames_short_passwords_and_duplicates(api):
    for body in [
        {"username": "abc", "password": "password123"},
        {"username": "bad-name", "password": "password123"},
        {"username": "한글아이디", "password": "password123"},
        {"username": "valid_name", "password": "short"},
        {"username": 12345, "password": "password123"},
    ]:
        response = api.request("POST", "/api/v1/auth/signup", body=body)
        assert response.status_code == 400, body
        assert response.json()["error"]["code"] == "VALIDATION_FAILED"
    api.signup("taken_name")
    duplicate = api.request("POST", "/api/v1/auth/signup", body={"username": "TAKEN_NAME", "password": "password123"})
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "USERNAME_TAKEN"


def test_login_gives_the_same_error_for_an_unknown_username_and_a_wrong_password(api):
    api.signup("login_user", "password123")
    wrong = api.request("POST", "/api/v1/auth/login", body={"username": "login_user", "password": "nope-nope"})
    unknown = api.request("POST", "/api/v1/auth/login", body={"username": "nobody_here", "password": "nope-nope"})
    assert wrong.status_code == 401
    assert wrong.json() == unknown.json()
    ok = api.request("POST", "/api/v1/auth/login", body={"username": "LOGIN_USER", "password": "password123"}, headers=APP)
    assert ok.status_code == 200
    assert ok.json()["user"]["username"] == "login_user"


def test_web_login_puts_the_refresh_token_only_in_an_httponly_cookie(api):
    api.signup("web_user", "password123")
    response = api.request("POST", "/api/v1/auth/login", body={"username": "web_user", "password": "password123"})
    assert response.status_code == 200
    assert "refreshToken" not in response.json()
    cookie = response.headers["set-cookie"]
    assert cookie.startswith("fc_refresh=")
    lowered = cookie.lower()
    assert "httponly" in lowered
    assert "samesite=strict" in lowered
    assert "path=/api/v1/auth" in lowered

    # 본문 없이 쿠키만으로 토큰을 갱신할 수 있습니다. 프론트가 보내는 방식과 같습니다.
    refreshed = api.request("POST", "/api/v1/auth/refresh")
    assert refreshed.status_code == 200
    assert refreshed.json()["user"]["username"] == "web_user"
    assert refreshed.json()["accessToken"]


def test_refresh_tokens_rotate_and_reusing_an_old_one_revokes_the_whole_login(api):
    first = api.signup("rotate_user")
    second = api.request("POST", "/api/v1/auth/refresh", body={"refreshToken": first["refreshToken"]}, headers=APP)
    assert second.status_code == 200
    assert second.json()["refreshToken"] != first["refreshToken"]

    # 이미 교체된 토큰을 다시 쓰면 거부하고, 그 뒤로는 새 토큰도 쓸 수 없습니다.
    reused = api.request("POST", "/api/v1/auth/refresh", body={"refreshToken": first["refreshToken"]}, headers=APP)
    assert reused.status_code == 401
    assert reused.json()["error"]["code"] == "SESSION_EXPIRED"
    after_reuse = api.request("POST", "/api/v1/auth/refresh", body={"refreshToken": second.json()["refreshToken"]}, headers=APP)
    assert after_reuse.status_code == 401


def test_logout_revokes_only_that_login(api):
    phone = api.signup("two_devices", "password123")
    laptop = api.request("POST", "/api/v1/auth/login", body={"username": "two_devices", "password": "password123"}, headers=APP).json()
    assert api.request("POST", "/api/v1/auth/logout", body={"refreshToken": phone["refreshToken"]}, headers=APP).status_code == 204
    assert api.request("POST", "/api/v1/auth/refresh", body={"refreshToken": phone["refreshToken"]}, headers=APP).status_code == 401
    assert api.request("POST", "/api/v1/auth/refresh", body={"refreshToken": laptop["refreshToken"]}, headers=APP).status_code == 200
    # 토큰 없이 로그아웃해도 오류 없이 끝납니다.
    assert api.request("POST", "/api/v1/auth/logout").status_code == 204


def test_web_logout_clears_the_cookie_so_refresh_fails(api):
    api.signup("web_logout", "password123")
    api.request("POST", "/api/v1/auth/login", body={"username": "web_logout", "password": "password123"})
    token = api.client.cookies.get("fc_refresh")
    logout = api.request("POST", "/api/v1/auth/logout")
    assert logout.status_code == 204
    assert 'fc_refresh=""' in logout.headers["set-cookie"] or "max-age=0" in logout.headers["set-cookie"].lower()
    # 쿠키를 지우지 않은 클라이언트가 같은 토큰을 다시 보내도 이미 폐기되어 거부됩니다.
    assert api.request("POST", "/api/v1/auth/refresh", body={"refreshToken": token}, headers=APP).status_code == 401


def test_expired_refresh_tokens_are_rejected(api):
    session = api.signup("expired_user")
    api.sql("UPDATE refresh_tokens SET expires_at = now() - interval '1 second'")
    response = api.request("POST", "/api/v1/auth/refresh", body={"refreshToken": session["refreshToken"]}, headers=APP)
    assert response.status_code == 401


def test_me_requires_a_valid_access_token(api):
    session = api.signup("me_user")
    me = api.request("GET", "/api/v1/me", token=session["accessToken"])
    assert me.status_code == 200
    assert me.json()["user"] == {"id": session["user"]["id"], "username": "me_user", "providers": ["password"]}
    assert api.request("GET", "/api/v1/me").status_code == 401
    assert api.request("GET", "/api/v1/me", token=session["accessToken"] + "x").status_code == 401
    # 다른 서명 방식(none)으로 만든 위조 토큰도 거부합니다.
    header, payload, _ = session["accessToken"].split(".")
    assert api.request("GET", "/api/v1/me", token=f"eyJhbGciOiJub25lIn0.{payload}.").status_code == 401


def test_account_deletion_needs_the_password_and_removes_the_account_and_its_records(api):
    session = api.signup("leaving_user", "password123")
    denied = api.request("DELETE", "/api/v1/me", token=session["accessToken"], body={"password": "wrong-pass"})
    assert denied.status_code == 403
    deleted = api.request("DELETE", "/api/v1/me", token=session["accessToken"], body={"password": "password123"})
    assert deleted.status_code == 204
    assert api.sql("SELECT count(*) FROM users").scalar() == 0
    login = api.request("POST", "/api/v1/auth/login", body={"username": "leaving_user", "password": "password123"})
    assert login.status_code == 401
    # 탈퇴 뒤에는 남은 액세스 토큰으로 내 계정을 조회할 수 없습니다.
    assert api.request("GET", "/api/v1/me", token=session["accessToken"]).status_code == 401


def test_malformed_json_gets_a_clear_error_instead_of_a_server_error(api):
    response = api.client.post("/api/v1/auth/login", content=b"{bad", headers={"content-type": "application/json"})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_JSON"


def test_oversized_bodies_and_unknown_paths_use_the_error_format(api):
    big = api.client.post("/api/v1/auth/login", content=b"x" * (1024 * 1024 + 1), headers={"content-type": "application/json"})
    assert big.status_code == 413
    assert big.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"
    missing = api.request("GET", "/api/v1/nothing-here")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "NOT_FOUND"


def test_responses_carry_security_headers_and_allow_only_registered_origins(api):
    response = api.request("GET", "/health")
    assert response.json() == {"status": "ok"}
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "default-src 'none'" in response.headers["content-security-policy"]
    allowed = api.client.options("/api/v1/auth/login", headers={
        "origin": "http://localhost:5175", "access-control-request-method": "POST"})
    assert allowed.headers.get("access-control-allow-origin") == "http://localhost:5175"
    blocked = api.client.options("/api/v1/auth/login", headers={
        "origin": "http://evil.example", "access-control-request-method": "POST"})
    assert "access-control-allow-origin" not in blocked.headers


def test_login_attempts_are_rate_limited_per_client(engine):
    with TestClient(create_app(make_config(AUTH_RATE_LIMIT="2"), engine)) as client:
        body = {"username": "nobody_here", "password": "whatever"}
        assert [client.post("/api/v1/auth/login", json=body).status_code for _ in range(3)] == [401, 401, 429]
        assert client.post("/api/v1/auth/login", json=body).json()["error"]["code"] == "RATE_LIMITED"
