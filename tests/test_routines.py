"""루틴과 내 정보 설정의 저장, 순서, 사용자 간 격리를 실제 DB로 확인합니다."""

import uuid
from datetime import date

from conftest import live_workout


def routine(name="하체 날", **overrides):
    return {
        "name": name,
        "items": [
            {"exercise": "스쿼트", "targetSets": 5, "targetReps": 5, "restSeconds": 180, "loadKg": 60},
            {"exercise": "데드리프트", "targetSets": 3, "targetReps": 5},
        ],
        **overrides,
    }


def test_routines_require_login(api):
    assert api.request("GET", "/api/v1/routines").status_code == 401
    assert api.request("POST", "/api/v1/routines", body=routine()).status_code == 401
    assert api.request("GET", "/api/v1/me/settings").status_code == 401


def test_a_routine_keeps_its_exercises_in_order_and_empty_values_stay_empty(api):
    token = api.signup()["accessToken"]
    created = api.request("POST", "/api/v1/routines", token=token, body=routine())
    assert created.status_code == 201
    body = created.json()
    assert [item["exercise"] for item in body["items"]] == ["스쿼트", "데드리프트"]
    assert body["items"][0]["loadKg"] == 60
    # 보내지 않은 휴식과 무게는 0으로 채우지 않습니다.
    assert body["items"][1]["restSeconds"] is None
    assert body["items"][1]["loadKg"] is None
    assert api.request("GET", "/api/v1/routines", token=token).json()["items"] == [body]


def test_bodyweight_routine_keeps_exercise_keys_and_targets(api):
    """반복 목표와 버티기 목표를 함께 저장해도 조회 시 순서와 값이 유지되는지 확인합니다."""
    token = api.signup()["accessToken"]
    body = routine(name="맨몸 운동", items=[
        {"exercise": "점핑잭", "targetSets": 3, "targetReps": 30},
        {"exercise": "윗몸일으키기", "targetSets": 3, "targetReps": 15},
        {"exercise": "사이드 플랭크", "targetSets": 2, "targetReps": 60},
    ])
    created = api.request("POST", "/api/v1/routines", token=token, body=body)
    assert created.status_code == 201, created.text
    saved = api.request("GET", "/api/v1/routines", token=token).json()["items"][0]
    assert [(item["exerciseKey"], item["targetReps"]) for item in saved["items"]] == [
        ("jumpingjack", 30), ("situp", 15), ("sideplank", 60),
    ]


def test_sending_the_same_routine_id_again_does_not_make_a_copy(api):
    token = api.signup()["accessToken"]
    routine_id = str(uuid.uuid4())
    first = api.request("POST", "/api/v1/routines", token=token, body=routine(id=routine_id))
    again = api.request("POST", "/api/v1/routines", token=token, body=routine(id=routine_id))
    assert (first.status_code, again.status_code) == (201, 200)
    assert len(api.request("GET", "/api/v1/routines", token=token).json()["items"]) == 1
    # 다른 사람이 같은 ID를 보내면 남의 루틴을 돌려주지 않습니다.
    other = api.signup("other01")["accessToken"]
    assert api.request("POST", "/api/v1/routines", token=other, body=routine(id=routine_id)).status_code == 409


def test_routine_names_are_unique_per_user_only(api):
    token = api.signup()["accessToken"]
    assert api.request("POST", "/api/v1/routines", token=token, body=routine()).status_code == 201
    taken = api.request("POST", "/api/v1/routines", token=token, body=routine(name=" 하체 날 "))
    assert taken.status_code == 409
    assert taken.json()["error"]["code"] == "ROUTINE_NAME_TAKEN"
    other = api.signup("other01")["accessToken"]
    assert api.request("POST", "/api/v1/routines", token=other, body=routine()).status_code == 201


def test_invalid_routines_are_rejected(api):
    token = api.signup()["accessToken"]
    for bad in [
        routine(items=[]),
        routine(name=""),
        routine(name="가" * 41),
        routine(items=[{"exercise": "스쿼트", "targetSets": 0, "targetReps": 5}]),
        routine(items=[{"exercise": "스쿼트", "targetSets": 3, "targetReps": 5, "restSeconds": 601}]),
        routine(items=[{"exercise": "스쿼트", "targetSets": 3, "targetReps": 5, "loadKg": -1}]),
        routine(items=[{"exercise": "스쿼트", "targetSets": "3", "targetReps": 5}]),
    ]:
        assert api.request("POST", "/api/v1/routines", token=token, body=bad).status_code == 400, bad


def test_replacing_a_routine_changes_its_name_and_exercises(api):
    token = api.signup()["accessToken"]
    created = api.request("POST", "/api/v1/routines", token=token, body=routine()).json()
    changed = api.request("PUT", f"/api/v1/routines/{created['id']}", token=token, body=routine(
        name="상체 날", items=[{"exercise": "벤치프레스", "targetSets": 5, "targetReps": 8, "loadKg": 42.5}]))
    assert changed.status_code == 200
    assert changed.json()["name"] == "상체 날"
    assert changed.json()["items"] == [
        {"exercise": "벤치프레스", "exerciseKey": "bench", "targetSets": 5, "targetReps": 8, "restSeconds": None,
         "loadKg": 42.5}]
    assert changed.json()["createdAt"] == created["createdAt"]


def test_unknown_exercises_are_rejected_and_leave_the_routine_unchanged(api):
    token = api.signup()["accessToken"]
    created = api.request("POST", "/api/v1/routines", token=token, body=routine()).json()
    unknown = [{"exercise": "스쿼트", "targetSets": 3, "targetReps": 5}, {"exercise": "버피", "targetSets": 3, "targetReps": 5}]
    rejected = api.request("POST", "/api/v1/routines", token=token, body=routine(name="새 루틴", items=unknown))
    assert rejected.status_code == 400
    assert rejected.json()["error"]["code"] == "UNKNOWN_EXERCISE"
    replaced = api.request("PUT", f"/api/v1/routines/{created['id']}", token=token, body=routine(items=unknown))
    assert replaced.json()["error"]["code"] == "UNKNOWN_EXERCISE"
    listed = api.request("GET", "/api/v1/routines", token=token).json()["items"]
    assert [item["name"] for item in listed] == [created["name"]]
    assert listed[0]["items"] == created["items"]


def test_routines_can_be_reordered_only_with_the_whole_list(api):
    token = api.signup()["accessToken"]
    ids = [api.request("POST", "/api/v1/routines", token=token, body=routine(name=name)).json()["id"]
           for name in ["가", "나", "다"]]
    reordered = api.request("PUT", "/api/v1/routines/order", token=token, body={"ids": [ids[2], ids[0], ids[1]]})
    assert [item["name"] for item in reordered.json()["items"]] == ["다", "가", "나"]
    # 새로 만든 루틴은 맨 아래로 갑니다.
    api.request("POST", "/api/v1/routines", token=token, body=routine(name="라"))
    assert [item["name"] for item in api.request("GET", "/api/v1/routines", token=token).json()["items"]] == \
        ["다", "가", "나", "라"]
    missing = api.request("PUT", "/api/v1/routines/order", token=token, body={"ids": ids})
    assert missing.json()["error"]["code"] == "ROUTINE_ORDER_MISMATCH"


def test_other_users_cannot_see_change_or_delete_a_routine(api):
    token = api.signup()["accessToken"]
    created = api.request("POST", "/api/v1/routines", token=token, body=routine()).json()
    other = api.signup("other01")["accessToken"]
    assert api.request("GET", "/api/v1/routines", token=other).json()["items"] == []
    assert api.request("PUT", f"/api/v1/routines/{created['id']}", token=other, body=routine()).status_code == 404
    assert api.request("DELETE", f"/api/v1/routines/{created['id']}", token=other).status_code == 404
    assert api.request("DELETE", "/api/v1/routines/not-a-uuid", token=token).status_code == 404


def test_a_workout_remembers_its_routine_and_keeps_the_record_when_the_routine_is_deleted(api):
    token = api.signup()["accessToken"]
    routine_id = api.request("POST", "/api/v1/routines", token=token, body=routine()).json()["id"]
    workout = api.request("POST", "/api/v1/workouts", token=token, body=live_workout(routineId=routine_id)).json()
    assert workout["routineId"] == routine_id

    assert api.request("DELETE", f"/api/v1/routines/{routine_id}", token=token).status_code == 204
    kept = api.request("GET", f"/api/v1/workouts/{workout['id']}", token=token)
    assert kept.status_code == 200
    assert kept.json()["routineId"] is None
    assert api.sql("SELECT count(*) FROM routine_items").scalar() == 0


def test_a_workout_sent_late_after_its_routine_is_gone_is_still_saved(api):
    token = api.signup()["accessToken"]
    other = api.signup("other01")["accessToken"]
    others_routine = api.request("POST", "/api/v1/routines", token=other, body=routine()).json()["id"]
    for routine_id in [str(uuid.uuid4()), others_routine]:
        saved = api.request("POST", "/api/v1/workouts", token=token, body=live_workout(routineId=routine_id))
        assert saved.status_code == 201
        assert saved.json()["routineId"] is None


def test_too_many_routines_are_refused(api):
    token = api.signup()["accessToken"]
    api.sql(
        "INSERT INTO routines (user_id, name, position) SELECT u.user_id, 'r' || n, n "
        "FROM auth_identities u, generate_series(1, 50) n WHERE u.subject = 'tester01'"
    )
    refused = api.request("POST", "/api/v1/routines", token=token, body=routine())
    assert refused.json()["error"]["code"] == "ROUTINE_LIMIT"


def test_settings_start_empty_and_the_later_change_wins(api):
    token = api.signup()["accessToken"]
    assert api.request("GET", "/api/v1/me/settings", token=token).json() == {
        "restSeconds": None, "voiceMode": None, "weightUnit": "kg", "updatedAt": None,
        "heightCm": None, "bodyWeightKg": None, "bodyWeightAt": None, "birthYear": None,
    }

    newer = {"restSeconds": 90, "voiceMode": "count", "changedAt": "2026-12-15T10:00:00Z"}
    assert api.request("PUT", "/api/v1/me/settings", token=token, body=newer).json() == {
        "restSeconds": 90, "voiceMode": "count", "weightUnit": "kg", "updatedAt": "2026-12-15T10:00:00.000Z",
        "heightCm": None, "bodyWeightKg": None, "bodyWeightAt": None, "birthYear": None,
    }

    # 다른 휴대폰이 더 먼저 바꾼 값을 늦게 보내도 덮어쓰지 않습니다.
    older = {"restSeconds": 30, "voiceMode": "off", "changedAt": "2026-12-15T09:00:00Z"}
    assert api.request("PUT", "/api/v1/me/settings", token=token, body=older).json()["restSeconds"] == 90

    cleared = {"restSeconds": None, "voiceMode": None, "changedAt": "2026-12-15T11:00:00+09:00"}
    assert api.request("PUT", "/api/v1/me/settings", token=token, body=cleared).json()["restSeconds"] == 90
    cleared["changedAt"] = "2026-12-15T11:00:00Z"
    assert api.request("PUT", "/api/v1/me/settings", token=token, body=cleared).json()["restSeconds"] is None


def test_body_weight_time_tracks_only_accepted_weight_changes(api):
    token = api.signup()["accessToken"]
    path = "/api/v1/me/settings"

    def save(hour, **fields):
        body = {"changedAt": f"2026-12-15T{hour}:00:00.123Z", **fields}
        response = api.request("PUT", path, token=token, body=body)
        assert response.status_code == 200
        return response.json()

    info = {"heightCm": 170.5, "bodyWeightKg": 70.25, "birthYear": 1990}
    first = save(10, **info)
    assert first == {
        **info, "restSeconds": None, "voiceMode": None, "weightUnit": "kg",
        "bodyWeightAt": "2026-12-15T10:00:00.123Z", "updatedAt": "2026-12-15T10:00:00.123Z",
    }
    assert api.request("GET", path, token=token).json() == first

    other = save(11, **info, restSeconds=60)
    assert other == {**first, "restSeconds": 60, "updatedAt": "2026-12-15T11:00:00.123Z"}
    changed = save(12, bodyWeightKg=71)
    assert changed["bodyWeightKg"] == 71
    assert changed["bodyWeightAt"] == "2026-12-15T12:00:00.123Z"
    assert save(11, **info) == changed
    assert save(12, bodyWeightKg=None) == changed

    cleared = save(13, bodyWeightKg=None)
    assert cleared["bodyWeightKg"] is None
    assert cleared["bodyWeightAt"] is None
    assert save(14, **info)["bodyWeightAt"] == "2026-12-15T14:00:00.123Z"
    omitted = save(15, restSeconds=30)
    for field in ("heightCm", "bodyWeightKg", "bodyWeightAt", "birthYear"):
        assert omitted[field] is None
    assert api.request("GET", path, token=token).json() == omitted


def test_invalid_body_info_is_rejected(api):
    token = api.signup()["accessToken"]
    for field, values in {
        "heightCm": [99, 251, 170.55, "170"],
        "bodyWeightKg": [19.9, 300.01, 70.123, "70"],
        "birthYear": [1899, date.today().year + 1, "1990", 1990.5],
    }.items():
        for value in values:
            body = {field: value, "changedAt": "2026-12-15T10:00:00Z"}
            response = api.request("PUT", "/api/v1/me/settings", token=token, body=body)
            assert response.status_code == 400, body
            assert response.json()["error"]["code"] == "VALIDATION_FAILED", body


def test_invalid_settings_are_rejected(api):
    token = api.signup()["accessToken"]
    for bad in [
        {"restSeconds": 601, "changedAt": "2026-12-15T10:00:00Z"},
        {"voiceMode": "loud", "changedAt": "2026-12-15T10:00:00Z"},
        {"weightUnit": "g", "changedAt": "2026-12-15T10:00:00Z"},
        {"restSeconds": 60},
        {"restSeconds": 60, "changedAt": "2026-12-15T10:00:00"},
    ]:
        assert api.request("PUT", "/api/v1/me/settings", token=token, body=bad).status_code == 400, bad


def test_deleting_the_account_removes_routines_and_settings(api):
    token = api.signup()["accessToken"]
    api.request("POST", "/api/v1/routines", token=token, body=routine())
    api.request("PUT", "/api/v1/me/settings", token=token, body={"restSeconds": 60, "changedAt": "2026-12-15T10:00:00Z"})
    deleted = api.request("DELETE", "/api/v1/me", token=token, body={"password": "lift-steady-42"})
    assert deleted.status_code == 204
    for table in ["routines", "routine_items", "user_settings"]:
        assert api.sql(f"SELECT count(*) FROM {table}").scalar() == 0


def test_apple_is_an_allowed_login_provider(api):
    api.signup()
    api.sql("INSERT INTO auth_identities (user_id, provider, subject) "
            "SELECT user_id, 'apple', 'apple-subject' FROM auth_identities WHERE subject = 'tester01'")
    assert api.sql("SELECT count(*) FROM auth_identities WHERE provider = 'apple'").scalar() == 1
