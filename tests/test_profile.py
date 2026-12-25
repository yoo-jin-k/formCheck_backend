"""본인 프로필 수정과 기존 설정 API의 양방향 호환성을 확인합니다."""

from datetime import date

PROFILE = "/api/v1/me/profile"
SETTINGS = "/api/v1/me/settings"
EMPTY = {
    "nickname": None, "sex": None, "heightCm": None, "bodyWeightKg": None,
    "bodyWeightAt": None, "birthYear": None, "rankingOptIn": False, "updatedAt": None,
}


def test_profile_defaults_and_lazy_creation(api):
    assert api.request("GET", PROFILE).status_code == 401
    assert api.request("PATCH", PROFILE, body={}).status_code == 401
    account = api.signup()
    token = account["accessToken"]
    assert api.request("GET", PROFILE, token=token).json() == EMPTY
    assert api.request("PATCH", PROFILE, token=token, body={"sex": None}).json() == EMPTY
    body = {"restSeconds": 60, "changedAt": "2025-01-01T00:00:00Z"}
    assert api.request("PUT", SETTINGS, token=token, body=body).status_code == 200
    assert api.sql("SELECT count(*) FROM profiles WHERE user_id = :u", u=account["user"]["id"]).scalar_one() == 0


def test_profile_partial_update_and_settings_sync(api):
    token = api.signup()["accessToken"]
    body = {"restSeconds": 60, "bodyWeightKg": 70.12, "changedAt": "2025-01-01T00:00:00Z"}
    first = api.request("PUT", SETTINGS, token=token, body=body).json()
    assert api.request("GET", PROFILE, token=token).json() == {
        **EMPTY, "bodyWeightKg": 70.12, "bodyWeightAt": first["bodyWeightAt"], "updatedAt": first["updatedAt"],
    }
    fields = {"nickname": "운동회원", "sex": "female", "heightCm": 160.5, "birthYear": 1990}
    saved = api.request("PATCH", PROFILE, token=token, body={**fields, "bodyWeightKg": 70.12}).json()
    assert saved == {**fields, "bodyWeightKg": 70.12, "bodyWeightAt": first["bodyWeightAt"],
                     "rankingOptIn": False, "updatedAt": saved["updatedAt"]}
    changed = api.request("PATCH", PROFILE, token=token, body={"bodyWeightKg": 71}).json()
    assert changed["bodyWeightAt"] == changed["updatedAt"] != first["bodyWeightAt"]
    settings = api.request("GET", SETTINGS, token=token).json()
    assert settings["restSeconds"] == 60 and settings["bodyWeightKg"] == 71
    assert settings["heightCm"] == 160.5 and settings["birthYear"] == 1990
    # 기존 설정 시각보다 늦어도 프로필 수정 이전의 요청이면 거절합니다.
    body["changedAt"] = "2025-01-02T00:00:00Z"
    assert api.request("PUT", SETTINGS, token=token, body=body).json() == settings
    cleared = api.request("PATCH", PROFILE, token=token, body={"bodyWeightKg": None}).json()
    assert cleared["bodyWeightAt"] is None and cleared["bodyWeightKg"] is None
    assert cleared["nickname"] == fields["nickname"]


def test_profile_ranking_and_owner_isolation(api):
    owner = api.signup()["accessToken"]
    other = api.signup("tester02")["accessToken"]
    join = {"rankingOptIn": True}
    assert api.request("PATCH", PROFILE, token=owner, body=join).status_code == 422
    nickname = {"nickname": "운동회원"}
    assert api.request("PATCH", PROFILE, token=owner, body=nickname).status_code == 200
    saved = api.request("PATCH", PROFILE, token=owner, body=join).json()
    assert saved["rankingOptIn"] is True
    assert api.request("PATCH", PROFILE, token=owner, body={"nickname": None}).status_code == 422
    assert api.request("PATCH", PROFILE, token=other, body={**nickname, "heightCm": 180}).status_code == 409
    assert api.request("GET", PROFILE, token=other).json() == EMPTY
    assert api.request("GET", SETTINGS, token=other).json()["updatedAt"] is None
    assert api.request("PATCH", PROFILE, token=other, body={"heightCm": 170}).status_code == 200
    assert api.request("GET", PROFILE, token=owner).json() == saved
    leave = {"rankingOptIn": False, "nickname": None}
    assert api.request("PATCH", PROFILE, token=owner, body=leave).status_code == 200


def test_profile_invalid_fields(api):
    token = api.signup()["accessToken"]
    for bad in ({"nickname": "가"}, {"nickname": "가" * 13}, {"birthYear": date.today().year + 1},
                {"bodyWeightAt": None}, {"rankingOptIn": None}, {"heightCm": 170.55}, {"userId": "other"}):
        assert api.request("PATCH", PROFILE, token=token, body=bad).status_code == 400
