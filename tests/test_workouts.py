"""운동 기록 저장, 조회, 수정, 삭제와 사용자 간 격리를 실제 DB로 확인합니다."""

import uuid

from conftest import live_workout


def test_workouts_require_login(api):
    assert api.request("GET", "/api/v1/workouts").status_code == 401
    assert api.request("POST", "/api/v1/workouts", body=live_workout()).status_code == 401


def test_a_saved_workout_keeps_the_frontend_record_shape(api):
    token = api.signup()["accessToken"]
    created = api.request("POST", "/api/v1/workouts", token=token, body=live_workout())
    assert created.status_code == 201
    body = created.json()
    assert body["day"] == "2026-12-10"
    assert body["sets"][0]["loadKg"] == 12.5
    assert body["sets"][1]["count"] is None
    assert body["sets"][0]["events"][1]["kind"] == "깊이 경고"
    # 보내지 않은 선택 항목(peak, angle)을 null로 채우지 않습니다.
    assert body["sets"][0]["events"][0] == {"kind": "완료 반복", "start": 1.2, "end": 3.4, "message": ""}

    fetched = api.request("GET", f"/api/v1/workouts/{body['id']}", token=token)
    assert fetched.json() == body


def test_video_analysis_records_without_targets_are_accepted(api):
    token = api.signup()["accessToken"]
    response = api.request("POST", "/api/v1/workouts", token=token, body={
        "day": "2026-12-09", "exercise": "푸시업", "source": "영상 분석",
        "sets": [{"count": 3, "events": [{"kind": "완료 반복", "start": 0.5, "peak": 1.1, "angle": 92.5, "message": None}]}],
    })
    assert response.status_code == 201
    assert response.json()["targetSets"] is None
    assert response.json()["sets"][0]["events"][0]["angle"] == 92.5


def test_repetition_form_metrics_are_stored_as_sent(api):
    token = api.signup()["accessToken"]
    event = {"kind": "완료 반복", "start": 0.5, "end": 2, "peak": 1.25, "angle": 87.3,
             "depth": 0.17, "torsoLean": 31.3, "assessment": "within"}
    response = api.request("POST", "/api/v1/workouts", token=token, body=live_workout(
        sets=[{"count": 1, "equipment": "바벨", "loadKg": 60, "events": [event]}]))
    assert response.status_code == 201
    assert response.json()["sets"][0]["events"][0] == event


def test_invalid_workouts_are_rejected_with_the_failing_fields(api):
    token = api.signup()["accessToken"]
    for body in [
        live_workout(day="2026-02-30"),
        live_workout(source="기타 입력"),
        live_workout(sets=[]),
        live_workout(sets=[{"count": 1, "loadKg": 2000, "events": []}]),
        live_workout(sets=[{"count": 1, "events": [{"kind": "알 수 없음", "start": 0}]}]),
        live_workout(sets=[{"count": "10", "events": []}]),
        live_workout(sets=[{"count": 1, "equipment": None, "events": []}]),
        live_workout(sets=[{"count": 1, "events": [{"kind": "완료 반복", "start": 0, "depth": -0.1}]}]),
        live_workout(sets=[{"count": 1, "events": [{"kind": "완료 반복", "start": 0, "torsoLean": 200}]}]),
        live_workout(sets=[{"count": 1, "events": [{"kind": "완료 반복", "start": 0, "assessment": "good"}]}]),
        live_workout(sets=[{"count": 1, "events": [{"kind": "완료 반복", "start": 0, "depth": None}]}]),
    ]:
        response = api.request("POST", "/api/v1/workouts", token=token, body=body)
        assert response.status_code == 400, str(body)[:80]
        assert response.json()["error"]["fields"]


def test_posting_the_same_id_twice_does_not_duplicate_the_record(api):
    token = api.signup()["accessToken"]
    body = live_workout(id=str(uuid.uuid4()), createdAt="2026-12-01T09:00:00.000Z")
    assert api.request("POST", "/api/v1/workouts", token=token, body=body).status_code == 201
    again = api.request("POST", "/api/v1/workouts", token=token, body=body)
    assert again.status_code == 200
    assert again.json()["createdAt"] == "2026-12-01T09:00:00.000Z"
    assert len(api.request("GET", "/api/v1/workouts", token=token).json()["items"]) == 1


def test_users_cannot_see_change_or_delete_another_users_workouts(api):
    owner = api.signup("owner_user")["accessToken"]
    other = api.signup("other_user")["accessToken"]
    record = api.request("POST", "/api/v1/workouts", token=owner, body=live_workout()).json()

    assert api.request("GET", f"/api/v1/workouts/{record['id']}", token=other).status_code == 404
    assert api.request("PATCH", f"/api/v1/workouts/{record['id']}", token=other, body={"day": "2026-12-01"}).status_code == 404
    assert api.request("DELETE", f"/api/v1/workouts/{record['id']}", token=other).status_code == 404
    assert api.request("GET", "/api/v1/workouts", token=other).json()["items"] == []
    # 다른 사용자의 ID로 새 기록을 만들어 덮어쓸 수도 없습니다.
    steal = api.request("POST", "/api/v1/workouts", token=other, body=live_workout(id=record["id"]))
    assert steal.status_code == 409
    assert api.request("GET", f"/api/v1/workouts/{record['id']}", token=owner).json()["day"] == "2026-12-10"


def test_list_is_ordered_by_day_and_saved_time_filters_by_date_and_pages_with_a_cursor(api):
    token = api.signup()["accessToken"]
    for day in ["2026-12-03", "2026-11-28", "2026-12-03", "2026-12-01"]:
        api.request("POST", "/api/v1/workouts", token=token, body=live_workout(day=day))
    everything = api.request("GET", "/api/v1/workouts", token=token).json()
    assert [item["day"] for item in everything["items"]] == ["2026-11-28", "2026-12-01", "2026-12-03", "2026-12-03"]
    assert everything["nextCursor"] is None

    december = api.request("GET", "/api/v1/workouts?from=2026-12-01&to=2026-12-31", token=token).json()
    assert len(december["items"]) == 3

    seen, cursor = [], ""
    while True:
        page = api.request("GET", f"/api/v1/workouts?limit=1{f'&cursor={cursor}' if cursor else ''}", token=token)
        assert page.status_code == 200
        seen += [item["id"] for item in page.json()["items"]]
        cursor = page.json()["nextCursor"]
        if not cursor:
            break
    assert seen == [item["id"] for item in everything["items"]]

    assert api.request("GET", "/api/v1/workouts?cursor=broken", token=token).status_code == 400
    bad_date = api.request("GET", "/api/v1/workouts?from=2026-13-01", token=token)
    assert bad_date.status_code == 400
    assert bad_date.json()["error"]["fields"] == ["from"]


def test_patch_changes_only_the_day_and_per_set_equipment_and_load(api):
    token = api.signup()["accessToken"]
    record = api.request("POST", "/api/v1/workouts", token=token, body=live_workout()).json()
    updated = api.request("PATCH", f"/api/v1/workouts/{record['id']}", token=token, body={
        "day": "2026-12-08", "sets": [{"equipment": "바벨", "loadKg": 40}, {}], "count": 99,
    })
    assert updated.status_code == 200
    body = updated.json()
    assert body["day"] == "2026-12-08"
    assert body["sets"][0]["equipment"] == "바벨"
    assert body["sets"][0]["loadKg"] == 40
    assert body["sets"][0]["count"] == 10
    assert body["sets"][0]["events"] == record["sets"][0]["events"]
    assert body["sets"][1]["equipment"] == "맨몸"
    assert body["updatedAt"] > record["updatedAt"]

    # 맨몸으로 바꾸면 중량을 지웁니다.
    bodyweight = api.request("PATCH", f"/api/v1/workouts/{record['id']}", token=token,
                             body={"sets": [{"equipment": "맨몸", "loadKg": 40}, {}]})
    assert bodyweight.json()["sets"][0]["loadKg"] is None

    mismatch = api.request("PATCH", f"/api/v1/workouts/{record['id']}", token=token, body={"sets": [{}]})
    assert mismatch.status_code == 400
    assert mismatch.json()["error"]["code"] == "SET_COUNT_MISMATCH"
    assert api.request("PATCH", f"/api/v1/workouts/{record['id']}", token=token, body={}).status_code == 400


def test_only_unmeasured_sets_can_have_their_count_corrected(api):
    token = api.signup()["accessToken"]
    record = api.request("POST", "/api/v1/workouts", token=token, body=live_workout()).json()
    path = f"/api/v1/workouts/{record['id']}"

    def change(first, second):
        return api.request("PATCH", path, token=token, body={"sets": [first, second]})

    # 측정한 세트의 반복 수를 바꾸려 하면 함께 보낸 수정도 반영하지 않습니다.
    rejected = change({"count": 11}, {"count": 8})
    assert rejected.status_code == 400
    assert rejected.json()["error"]["code"] == "COUNT_NOT_EDITABLE"
    assert api.request("GET", path, token=token).json()["sets"] == record["sets"]

    # 값이 같으면 화면이 전체를 다시 보낸 것으로 보고 통과시킵니다.
    sets = change({"count": 10}, {"count": 8}).json()["sets"]
    assert "manual" not in sets[0]
    assert (sets[1]["count"], sets[1]["manual"]) == (8, True)
    assert sets[1]["events"] == record["sets"][1]["events"]
    # 직접 입력한 값은 다시 고치거나 집계 불가로 되돌릴 수 있습니다.
    assert change({}, {"count": 7}).json()["sets"][1]["count"] == 7
    assert change({}, {"count": None}).json()["sets"][1] == record["sets"][1]
    assert change({}, {"count": -1}).status_code == 400


def test_manually_entered_sets_keep_their_mark(api):
    token = api.signup()["accessToken"]
    sets = [{"count": 8, "manual": True, "equipment": "맨몸", "events": []}]
    saved = api.request("POST", "/api/v1/workouts", token=token, body=live_workout(sets=sets))
    assert saved.status_code == 201
    assert saved.json()["sets"] == sets
    sets[0]["manual"] = "yes"
    assert api.request("POST", "/api/v1/workouts", token=token, body=live_workout(sets=sets)).status_code == 400


def test_delete_removes_the_record_once(api):
    token = api.signup()["accessToken"]
    record = api.request("POST", "/api/v1/workouts", token=token, body=live_workout()).json()
    assert api.request("DELETE", f"/api/v1/workouts/{record['id']}", token=token).status_code == 204
    assert api.request("DELETE", f"/api/v1/workouts/{record['id']}", token=token).status_code == 404


def test_a_deleted_record_is_hidden_and_not_revived_by_a_resend(api):
    token = api.signup()["accessToken"]
    body = live_workout(id=str(uuid.uuid4()))
    record = api.request("POST", "/api/v1/workouts", token=token, body=body).json()
    assert record["setsVersion"] == 1
    assert api.request("DELETE", f"/api/v1/workouts/{record['id']}", token=token).status_code == 204
    assert api.request("GET", f"/api/v1/workouts/{record['id']}", token=token).status_code == 404
    assert api.request("PATCH", f"/api/v1/workouts/{record['id']}", token=token, body={"day": "2026-12-01"}).status_code == 404
    assert api.request("GET", "/api/v1/workouts", token=token).json()["items"] == []
    # 보내지 못했던 다른 휴대폰이 같은 기록을 다시 보내도 되살리지 않습니다.
    again = api.request("POST", "/api/v1/workouts", token=token, body=body)
    assert again.status_code == 410
    assert again.json()["error"]["code"] == "WORKOUT_DELETED"
    assert api.sql("SELECT deleted_at IS NOT NULL FROM workouts").scalar() is True
    assert api.request("GET", "/api/v1/workouts/not-a-uuid", token=token).status_code == 404


def test_record_mode_compatibility(api):
    token = api.signup()["accessToken"]
    body = live_workout()
    del body["source"]
    for fields, mode, source in [
        ({"recordMode": "album"}, "album", "영상 분석"),
        ({"source": "실시간 코칭"}, "live", "실시간 코칭"),
        ({"source": "영상 분석", "recordMode": "album"}, "album", "영상 분석"),
    ]:
        response = api.request("POST", "/api/v1/workouts", token=token, body=body | fields)
        assert response.status_code == 201
        saved = response.json()
        assert saved["recordMode"] == mode
        assert saved["source"] == source
        assert saved["videoRef"] is None

    for fields in [{}, {"recordMode": "manual"}, {"source": "영상 분석", "recordMode": "live"}]:
        response = api.request("POST", "/api/v1/workouts", token=token, body=body | fields)
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "VALIDATION_FAILED"


def test_video_ref_round_trip(api):
    token = api.signup()["accessToken"]
    ref = {"set": None, "platform": "ios", "deviceId": "install-a", "assetId": "asset-a",
           "cloudId": "cloud-a", "recordedAt": "2026-12-10T15:20:00+09:00", "durationSeconds": 3.5,
           "sizeBytes": 100_000_000_000}
    for refs in [[ref], [], None]:
        body = live_workout(source="영상 분석", videoRef=refs)
        response = api.request("POST", "/api/v1/workouts", token=token, body=body)
        assert response.status_code == 201
        saved = response.json()
        assert saved["videoRef"] == (refs or None)
        fetched = api.request("GET", f"/api/v1/workouts/{saved['id']}", token=token)
        assert fetched.json() == saved


def test_invalid_video_refs_are_rejected(api):
    token = api.signup()["accessToken"]
    base = {"set": 1, "platform": "android", "deviceId": "install-b"}
    ref = base | {"assetId": "asset-b"}
    for refs in [
        [base], [ref] * 21, [ref | {"platform": "web"}], [ref | {"unknown": 1}],
        [ref | {"set": "1"}], [ref | {"set": 21}], [ref | {"sizeBytes": "10"}],
        [ref | {"durationSeconds": "1.2"}], [ref | {"recordedAt": "2026-12-10T15:20:00"}],
    ]:
        response = api.request("POST", "/api/v1/workouts", token=token, body=live_workout(videoRef=refs))
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "VALIDATION_FAILED"


def test_only_owner_can_replace_or_clear_video_refs(api):
    token = api.signup()["accessToken"]
    other = api.signup("tester02")["accessToken"]
    saved = api.request("POST", "/api/v1/workouts", token=token, body=live_workout()).json()
    path = f"/api/v1/workouts/{saved['id']}"
    refs = [{"set": 1, "platform": "android", "deviceId": "install-b", "assetId": "asset-b"}]
    assert api.request("PATCH", path, token=token, body={"videoRef": refs}).json()["videoRef"] == refs
    clear = {"videoRef": None}
    assert api.request("PATCH", path, token=other, body=clear).status_code == 404
    assert api.request("PATCH", path, token=token, body={"day": "2026-12-11"}).json()["videoRef"] == refs
    assert api.request("PATCH", path, token=token, body=clear).json()["videoRef"] is None
    assert api.request("GET", path, token=token).json()["videoRef"] is None
