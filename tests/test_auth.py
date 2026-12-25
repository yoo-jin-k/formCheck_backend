"""가입, 로그인, 토큰 갱신과 교체, 로그아웃, 내 계정, 탈퇴를 실제 DB로 확인합니다."""

from fastapi.testclient import TestClient

from conftest import AGREEMENTS, APP, make_config
from formcheck.api.app import create_app


def test_signup_normalizes_the_username_and_returns_tokens_for_the_app(api):
    response = api.request("POST", "/api/v1/auth/signup", headers=APP,
                           body={"username": "  Tester_01 ", "password": "lift-steady-42", "agreements": AGREEMENTS})
    assert response.status_code == 201
    body = response.json()
    assert body["user"]["username"] == "tester_01"
    assert body["accessToken"]
    assert body["refreshToken"]
    assert body["expiresIn"] == 900


def test_signup_rejects_invalid_usernames_short_passwords_and_duplicates(api):
    for body in [
        {"username": "abc", "password": "lift-steady-42"},
        {"username": "bad-name", "password": "lift-steady-42"},
        {"username": "한글아이디", "password": "lift-steady-42"},
        {"username": "valid_name", "password": "short"},
        {"username": 12345, "password": "lift-steady-42"},
    ]:
        response = api.request("POST", "/api/v1/auth/signup", body=body)
        assert response.status_code == 400, body
        assert response.json()["error"]["code"] == "VALIDATION_FAILED"
    api.signup("taken_name")
    duplicate = api.request("POST", "/api/v1/auth/signup", body={"username": "TAKEN_NAME", "password": "lift-steady-42"})
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "USERNAME_TAKEN"


def test_login_gives_the_same_error_for_an_unknown_username_and_a_wrong_password(api):
    api.signup("login_user", "lift-steady-42")
    wrong = api.request("POST", "/api/v1/auth/login", body={"username": "login_user", "password": "nope-nope"})
    unknown = api.request("POST", "/api/v1/auth/login", body={"username": "nobody_here", "password": "nope-nope"})
    assert wrong.status_code == 401
    assert wrong.json() == unknown.json()
    ok = api.request("POST", "/api/v1/auth/login", body={"username": "LOGIN_USER", "password": "lift-steady-42"}, headers=APP)
    assert ok.status_code == 200
    assert ok.json()["user"]["username"] == "login_user"


def test_web_login_puts_the_refresh_token_only_in_an_httponly_cookie(api):
    api.signup("web_user", "lift-steady-42")
    response = api.request("POST", "/api/v1/auth/login", body={"username": "web_user", "password": "lift-steady-42"})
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
    phone = api.signup("two_devices", "lift-steady-42")
    laptop = api.request("POST", "/api/v1/auth/login", body={"username": "two_devices", "password": "lift-steady-42"}, headers=APP).json()
    assert api.request("POST", "/api/v1/auth/logout", body={"refreshToken": phone["refreshToken"]}, headers=APP).status_code == 204
    assert api.request("POST", "/api/v1/auth/refresh", body={"refreshToken": phone["refreshToken"]}, headers=APP).status_code == 401
    assert api.request("POST", "/api/v1/auth/refresh", body={"refreshToken": laptop["refreshToken"]}, headers=APP).status_code == 200
    # 토큰 없이 로그아웃해도 오류 없이 끝납니다.
    assert api.request("POST", "/api/v1/auth/logout").status_code == 204


def test_web_logout_clears_the_cookie_so_refresh_fails(api):
    api.signup("web_logout", "lift-steady-42")
    api.request("POST", "/api/v1/auth/login", body={"username": "web_logout", "password": "lift-steady-42"})
    token = api.client.cookies.get("fc_refresh")
    logout = api.request("POST", "/api/v1/auth/logout")
    assert logout.status_code == 204
    assert 'fc_refresh=""' in logout.headers["set-cookie"] or "max-age=0" in logout.headers["set-cookie"].lower()
    # 쿠키를 지우지 않은 클라이언트가 같은 토큰을 다시 보내도 이미 폐기되어 거부됩니다.
    assert api.request("POST", "/api/v1/auth/refresh", body={"refreshToken": token}, headers=APP).status_code == 401


def test_expired_refresh_tokens_are_rejected(api):
    session = api.signup("expired_user")
    api.sql("UPDATE refresh_tokens SET created_at = now() - interval '31 days', expires_at = now() - interval '1 second'")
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
    session = api.signup("leaving_user", "lift-steady-42")
    denied = api.request("DELETE", "/api/v1/me", token=session["accessToken"], body={"password": "wrong-pass"})
    assert denied.status_code == 403
    deleted = api.request("DELETE", "/api/v1/me", token=session["accessToken"], body={"password": "lift-steady-42"})
    assert deleted.status_code == 204
    assert api.sql("SELECT count(*) FROM users").scalar() == 0
    login = api.request("POST", "/api/v1/auth/login", body={"username": "leaving_user", "password": "lift-steady-42"})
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


def _login(api, username, password):
    return api.request("POST", "/api/v1/auth/login", body={"username": username, "password": password}, headers=APP)


def _age_login_attempts(api, seconds):
    """잠금 시간이 흐른 것처럼 마지막 시도 시각을 앞당깁니다. 잠금은 DB 시계로 판단합니다."""
    api.sql("UPDATE login_attempts SET last_attempt_at = last_attempt_at - make_interval(secs => :s)", s=seconds)


def test_five_failed_logins_in_a_row_lock_that_username_for_a_minute(api):
    api.signup("locked01")
    api.signup("other01")
    assert [_login(api, "locked01", "wrong-password").status_code for _ in range(5)] == [401] * 5
    # 잠긴 동안에는 맞는 비밀번호도 막고, 대소문자만 바꾼 아이디도 같은 계정으로 봅니다.
    locked = _login(api, "LOCKED01", "lift-steady-42")
    assert locked.status_code == 429
    assert locked.json()["error"]["code"] == "LOGIN_LOCKED"
    assert _login(api, "other01", "lift-steady-42").status_code == 200
    # 잠긴 동안 다시 시도해도 잠금이 늘어나지 않습니다.
    _age_login_attempts(api, 59)
    assert _login(api, "locked01", "lift-steady-42").status_code == 429
    _age_login_attempts(api, 1)
    assert _login(api, "locked01", "lift-steady-42").status_code == 200


def test_login_lock_survives_a_server_restart(api, engine):
    api.signup("restart01")
    assert [_login(api, "restart01", "wrong-password").status_code for _ in range(5)] == [401] * 5
    # 서버를 다시 켠 것처럼 새 앱을 만들어도, 서버를 여러 대 띄운 것처럼 다른 앱으로 보내도 잠금이 유지됩니다.
    with TestClient(create_app(make_config(), engine)) as other:
        again = other.post("/api/v1/auth/login", json={"username": "restart01", "password": "lift-steady-42"},
                           headers=APP)
    assert again.status_code == 429
    # 아이디 원문은 DB에 남기지 않습니다.
    keys = [bytes(row.key_hash) for row in api.sql("SELECT key_hash FROM login_attempts")]
    assert keys and all(b"restart01" not in key for key in keys)


def test_a_successful_login_clears_earlier_failures(api):
    api.signup("careful01")
    for _ in range(2):
        assert [_login(api, "careful01", "wrong-password").status_code for _ in range(4)] == [401] * 4
        assert _login(api, "careful01", "lift-steady-42").status_code == 200


def test_unknown_usernames_lock_the_same_way(api):
    assert [_login(api, "nobody01", "wrong-password").status_code for _ in range(6)] == [401] * 5 + [429]


def test_signup_stores_the_agreed_versions_and_removes_them_with_the_account(api):
    session = api.signup("agreed01")
    rows = api.sql("SELECT kind, version::text, agreed_at <= now() FROM user_agreements ORDER BY kind").all()
    assert [tuple(row) for row in rows] == [("privacy", "2026-12-13", True), ("terms", "2026-12-13", True)]
    deleted = api.request("DELETE", "/api/v1/me", token=session["accessToken"], body={"password": "lift-steady-42"})
    assert deleted.status_code == 204
    assert api.sql("SELECT count(*) FROM user_agreements").scalar() == 0


def test_app_signup_needs_every_agreement(api):
    account = {"username": "agreed02", "password": "lift-steady-42"}
    missing = api.request("POST", "/api/v1/auth/signup", body=account, headers=APP)
    assert missing.status_code == 400
    assert missing.json()["error"]["code"] == "AGREEMENT_REQUIRED"
    for change in ({"over14": False}, {"terms": None}, {"privacy": "최신"}):
        body = {**account, "agreements": {**AGREEMENTS, **change}}
        assert api.request("POST", "/api/v1/auth/signup", body=body, headers=APP).status_code == 400, change
    assert api.sql("SELECT count(*) FROM users").scalar() == 0
    # 웹 가입 화면에는 아직 동의 항목이 없어 지금은 동의 없이도 가입됩니다.
    assert api.request("POST", "/api/v1/auth/signup", body=account).status_code == 201


def test_app_signup_needs_a_known_and_current_agreement_version(api):
    account = {"username": "agreed03", "password": "lift-steady-42"}
    unknown = api.request("POST", "/api/v1/auth/signup", headers=APP,
                          body={**account, "agreements": {**AGREEMENTS, "terms": "2026-12-14"}})
    assert unknown.status_code == 400
    assert unknown.json()["error"]["code"] == "UNKNOWN_AGREEMENT"
    # 새 필수 판이 시행되면 예전 판으로는 가입할 수 없습니다.
    api.sql("INSERT INTO agreement_documents VALUES ('terms', '2026-12-15', true, current_date - 1)")
    outdated = api.request("POST", "/api/v1/auth/signup", body={**account, "agreements": AGREEMENTS}, headers=APP)
    assert outdated.status_code == 400
    assert outdated.json()["error"]["code"] == "AGREEMENT_OUTDATED"
    current = {**AGREEMENTS, "terms": "2026-12-15"}
    assert api.request("POST", "/api/v1/auth/signup", body={**account, "agreements": current}, headers=APP).status_code == 201


def test_signup_rejects_easily_guessed_passwords(api):
    for password, reason in (("password123", "common"), ("12345678", "pattern"), ("weak_user_pw", "username"),
                             ("qwer1234", "common")):
        body = {"username": "weak_user", "password": password, "agreements": AGREEMENTS}
        response = api.request("POST", "/api/v1/auth/signup", body=body, headers=APP)
        assert response.status_code == 400, password
        assert response.json()["error"]["code"] == "WEAK_PASSWORD"
        assert response.json()["error"]["reason"] == reason
    assert api.sql("SELECT count(*) FROM users").scalar() == 0


def test_password_change_needs_the_current_password_and_ends_other_logins(api):
    phone = api.signup("changer01", "lift-steady-42")
    laptop = api.request("POST", "/api/v1/auth/login", body={"username": "changer01", "password": "lift-steady-42"},
                         headers=APP).json()
    path = "/api/v1/auth/password"
    wrong = api.request("POST", path, token=phone["accessToken"], headers=APP,
                        body={"currentPassword": "not-my-password", "newPassword": "new-steady-43"})
    assert wrong.status_code == 403
    assert wrong.json()["error"]["code"] == "PASSWORD_MISMATCH"
    same = api.request("POST", path, token=phone["accessToken"], headers=APP,
                       body={"currentPassword": "lift-steady-42", "newPassword": "lift-steady-42"})
    assert same.json()["error"]["code"] == "SAME_PASSWORD"
    weak = api.request("POST", path, token=phone["accessToken"], headers=APP,
                       body={"currentPassword": "lift-steady-42", "newPassword": "changer01-pw"})
    assert weak.json()["error"]["code"] == "WEAK_PASSWORD"
    assert api.request("POST", path, body={"currentPassword": "lift-steady-42", "newPassword": "new-steady-43"}).status_code == 401

    changed = api.request("POST", path, token=phone["accessToken"], headers=APP,
                          body={"currentPassword": "lift-steady-42", "newPassword": "new-steady-43"})
    assert changed.status_code == 200
    assert changed.json()["user"]["username"] == "changer01"
    # 이 기기는 새 토큰으로 이어서 쓰고, 예전 토큰과 다른 기기의 로그인은 끊깁니다.
    assert api.request("POST", "/api/v1/auth/refresh", body={"refreshToken": changed.json()["refreshToken"]},
                       headers=APP).status_code == 200
    for old in (phone["refreshToken"], laptop["refreshToken"]):
        assert api.request("POST", "/api/v1/auth/refresh", body={"refreshToken": old}, headers=APP).status_code == 401
    login = lambda password: api.request("POST", "/api/v1/auth/login", body={"username": "changer01", "password": password})
    assert login("lift-steady-42").status_code == 401
    assert login("new-steady-43").status_code == 200


def test_password_checks_before_change_or_deletion_lock_after_five_misses(api):
    session = api.signup("guessed01", "lift-steady-42")
    for _ in range(5):
        miss = api.request("DELETE", "/api/v1/me", token=session["accessToken"], body={"password": "guess-guess"})
        assert miss.status_code == 403
    # 맞는 비밀번호여도 잠긴 동안에는 받지 않습니다. 비밀번호 변경도 같은 횟수를 셉니다.
    locked = api.request("POST", "/api/v1/auth/password", token=session["accessToken"],
                         body={"currentPassword": "lift-steady-42", "newPassword": "new-steady-43"})
    assert locked.status_code == 429
    assert api.sql("SELECT count(*) FROM users").scalar() == 1


def test_logout_others_keeps_only_this_device(api):
    phone = api.signup("lost_phone", "lift-steady-42")
    other = api.request("POST", "/api/v1/auth/login", body={"username": "lost_phone", "password": "lift-steady-42"},
                        headers=APP).json()
    assert api.request("POST", "/api/v1/auth/logout-others", body={"refreshToken": phone["refreshToken"]}).status_code == 401
    done = api.request("POST", "/api/v1/auth/logout-others", token=phone["accessToken"], headers=APP,
                       body={"refreshToken": phone["refreshToken"]})
    assert done.status_code == 204
    assert api.request("POST", "/api/v1/auth/refresh", body={"refreshToken": other["refreshToken"]}, headers=APP).status_code == 401
    assert api.request("POST", "/api/v1/auth/refresh", body={"refreshToken": phone["refreshToken"]}, headers=APP).status_code == 200


def test_logout_others_cannot_keep_another_users_login(api):
    mine = api.signup("owner_one", "lift-steady-42")
    theirs = api.signup("owner_two", "lift-steady-42")
    # 다른 사람의 토큰을 남길 토큰으로 보내도 내 로그인만 모두 끊기고 그 사람의 로그인은 그대로입니다.
    api.request("POST", "/api/v1/auth/logout-others", token=mine["accessToken"], headers=APP,
                body={"refreshToken": theirs["refreshToken"]})
    assert api.request("POST", "/api/v1/auth/refresh", body={"refreshToken": mine["refreshToken"]}, headers=APP).status_code == 401
    assert api.request("POST", "/api/v1/auth/refresh", body={"refreshToken": theirs["refreshToken"]}, headers=APP).status_code == 200


def test_a_new_login_removes_expired_tokens(api):
    api.signup("tidy_user", "lift-steady-42")
    api.sql("UPDATE refresh_tokens SET created_at = now() - interval '31 days', expires_at = now() - interval '1 day'")
    api.request("POST", "/api/v1/auth/login", body={"username": "tidy_user", "password": "lift-steady-42"}, headers=APP)
    assert api.sql("SELECT count(*) FROM refresh_tokens").scalar() == 1


def test_security_events_never_log_passwords_or_usernames(api, caplog):
    caplog.set_level("INFO", logger="formcheck.security")
    api.signup("logged_user", "lift-steady-42")
    api.request("POST", "/api/v1/auth/login", body={"username": "logged_user", "password": "wrong-secret-9"})
    text = caplog.text
    assert "event=signup" in text and "event=login_failed" in text
    for secret in ("lift-steady-42", "wrong-secret-9", "logged_user"):
        assert secret not in text


def _me(api, token):
    return api.request("GET", "/api/v1/me", token=token).status_code


def test_password_change_stops_access_tokens_issued_before_it_at_once(api):
    phone = api.signup("instant01", "lift-steady-42")
    laptop = api.request("POST", "/api/v1/auth/login", body={"username": "instant01", "password": "lift-steady-42"},
                         headers=APP).json()
    changed = api.request("POST", "/api/v1/auth/password", token=phone["accessToken"], headers=APP,
                          body={"currentPassword": "lift-steady-42", "newPassword": "new-steady-43"}).json()
    # 만료(15분)를 기다리지 않고 바로 막힙니다. 이 기기는 응답으로 받은 새 토큰으로 이어서 씁니다.
    assert _me(api, phone["accessToken"]) == 401
    assert _me(api, laptop["accessToken"]) == 401
    assert _me(api, changed["accessToken"]) == 200


def test_logout_others_stops_their_access_tokens_and_this_device_refreshes(api):
    phone = api.signup("instant02", "lift-steady-42")
    stolen = api.request("POST", "/api/v1/auth/login", body={"username": "instant02", "password": "lift-steady-42"},
                         headers=APP).json()
    api.request("POST", "/api/v1/auth/logout-others", token=phone["accessToken"], headers=APP,
                body={"refreshToken": phone["refreshToken"]})
    assert _me(api, stolen["accessToken"]) == 401
    # 남긴 기기도 접근 토큰은 새로 받아야 하지만 리프레시 토큰으로 바로 받을 수 있습니다.
    assert _me(api, phone["accessToken"]) == 401
    renewed = api.request("POST", "/api/v1/auth/refresh", body={"refreshToken": phone["refreshToken"]}, headers=APP)
    assert _me(api, renewed.json()["accessToken"]) == 200


def test_access_tokens_of_a_deleted_account_stop_working_at_once(api):
    from conftest import live_workout
    session = api.signup("leaving01", "lift-steady-42")
    api.request("DELETE", "/api/v1/me", token=session["accessToken"], body={"password": "lift-steady-42"})
    # 탈퇴 직후 남은 접근 토큰으로 기록을 저장하려 해도 서버 오류 없이 401입니다.
    assert api.request("POST", "/api/v1/workouts", token=session["accessToken"], body=live_workout()).status_code == 401
    assert api.request("GET", "/api/v1/workouts", token=session["accessToken"]).status_code == 401


def test_reusing_a_refresh_token_also_stops_issued_access_tokens(api):
    first = api.signup("copied01", "lift-steady-42")
    second = api.request("POST", "/api/v1/auth/refresh", body={"refreshToken": first["refreshToken"]}, headers=APP).json()
    # 이미 쓴 토큰이 다시 오면 복사된 것으로 보고, 그사이 받은 접근 토큰도 막습니다.
    api.request("POST", "/api/v1/auth/refresh", body={"refreshToken": first["refreshToken"]}, headers=APP)
    assert _me(api, second["accessToken"]) == 401


def test_access_tokens_without_a_session_number_are_rejected(api):
    import time

    import jwt
    session = api.signup("oldtoken1", "lift-steady-42")
    user_id = session["user"]["id"]
    now = int(time.time())
    claims = {"sub": user_id, "iss": "formcheck-backend", "aud": "formcheck-clients", "iat": now, "exp": now + 60}
    secret = make_config().jwt_secret
    # 이 변경 전에 발급한 토큰(sv 없음)과 숫자가 아닌 sv는 401입니다. 클라이언트는 토큰을 갱신하면 됩니다.
    assert _me(api, jwt.encode(claims, secret, algorithm="HS256")) == 401
    assert _me(api, jwt.encode({**claims, "sv": True}, secret, algorithm="HS256")) == 401
    assert _me(api, jwt.encode({**claims, "sv": 0}, secret, algorithm="HS256")) == 200


def test_security_events_are_stored_without_passwords_or_usernames(api):
    session = api.signup("audited01", "lift-steady-42")
    api.request("POST", "/api/v1/auth/login", body={"username": "audited01", "password": "wrong-secret-9"})
    api.request("POST", "/api/v1/auth/login", body={"username": "audited01", "password": "lift-steady-42"})
    rows = api.sql("SELECT event, severity, user_id, username_tag, provider FROM security_events ORDER BY id").all()
    assert [(row.event, row.severity, row.provider) for row in rows] == [
        ("signup", "info", "password"), ("login_failed", "warning", "password"), ("login", "info", "password")]
    # 실패한 로그인은 아이디의 해시 앞자리만 남기고, 성공은 회원 ID를 남깁니다.
    assert rows[1].user_id is None and len(rows[1].username_tag) == 12
    assert str(rows[2].user_id) == session["user"]["id"]
    stored = " ".join(str(value) for row in api.sql("SELECT * FROM security_events").all() for value in row)
    for secret in ("audited01", "lift-steady-42", "wrong-secret-9"):
        assert secret not in stored


def test_security_events_outlive_the_account_without_pointing_to_it(api):
    session = api.signup("audited02", "lift-steady-42")
    api.request("DELETE", "/api/v1/me", token=session["accessToken"], body={"password": "lift-steady-42"})
    rows = api.sql("SELECT event, user_id, username_tag FROM security_events ORDER BY id").all()
    assert [row.event for row in rows] == ["signup", "account_deleted"]
    assert all(row.user_id is None for row in rows)
    assert rows[1].username_tag is not None


def test_login_records_when_the_password_was_last_used(api):
    api.signup("lastused1", "lift-steady-42")
    assert api.sql("SELECT last_used_at FROM auth_identities").scalar() is None
    api.request("POST", "/api/v1/auth/login", body={"username": "lastused1", "password": "lift-steady-42"})
    assert api.sql("SELECT last_used_at FROM auth_identities").scalar() is not None
