"""기구 요약과 검색 조건을 실제 기록 및 종목 목록에 적용해 확인합니다."""

import json
from pathlib import Path
from runpy import run_path
from urllib.parse import urlencode

import pytest

from conftest import live_workout
from formcheck.exercises import EXERCISES

WORKOUTS = "/api/v1/workouts"
EXERCISES_URL = "/api/v1/exercises"


def _create(api, token, *labels, day="2026-12-10"):
    """클라이언트가 임의로 보낸 요약이 세트에서 계산한 값을 덮지 못하는지 확인합니다."""
    sets = [{"count": 1, "events": [], "equipment": label} for label in labels]
    body = live_workout(day=day, sets=sets, targetSets=len(sets), equipment=["other"])
    response = api.request("POST", WORKOUTS, token=token, body=body)
    assert response.status_code == 201, response.text
    assert "equipment" not in response.json()
    return response.json()["id"]


def test_equipment_follows_merged_sets(api):
    """중복 기구를 제거하고 수정하지 않은 세트의 기구는 유지합니다."""
    account = api.signup()
    token = account["accessToken"]
    row = _create(api, token, "덤벨", "바벨", "덤벨")
    query = "SELECT equipment FROM workouts WHERE user_id = :u AND id = :w"
    assert api.sql(query, u=account["user"]["id"], w=row).scalar_one() == ["barbell", "dumbbell"]
    response = api.request("PATCH", f"{WORKOUTS}/{row}", token=token, body={
        "sets": [{}, {"equipment": "맨몸"}, {}], "equipment": ["other"],
    })
    assert response.status_code == 200
    assert "equipment" not in response.json()
    assert [item["equipment"] for item in response.json()["sets"]] == ["덤벨", "맨몸", "덤벨"]
    assert api.sql(query, u=account["user"]["id"], w=row).scalar_one() == ["bodyweight", "dumbbell"]


def test_equipment_with_cursor_and_visibility(api):
    """날짜와 소유자, 삭제 조건을 먼저 적용한 결과에서 다음 페이지를 찾습니다."""
    token = api.signup()["accessToken"]
    first = _create(api, token, "덤벨")
    second = _create(api, token, "바벨", day="2026-12-11")
    _create(api, token, "머신")
    _create(api, token, "덤벨", day="2026-12-09")
    _create(api, token, "바벨", day="2026-12-12")
    deleted = _create(api, token, "덤벨")
    assert api.request("DELETE", f"{WORKOUTS}/{deleted}", token=token).status_code == 204
    _create(api, api.signup("other123")["accessToken"], "바벨")
    path = WORKOUTS + "?from=2026-12-10&to=2026-12-11&limit=1&" + urlencode(
        {"equipment": [" 아령 ", " BaRbElL "]}, doseq=True
    )
    page = api.request("GET", path, token=token).json()
    assert [item["id"] for item in page["items"]] == [first]
    assert page["nextCursor"]
    last = api.request("GET", path + "&cursor=" + page["nextCursor"], token=token).json()
    assert [item["id"] for item in last["items"]] == [second]
    assert last["nextCursor"] is None


@pytest.mark.parametrize("path", [WORKOUTS, EXERCISES_URL])
def test_unknown_equipment(api, path):
    """유효한 코드와 함께 보내도 모르는 기구를 무시하지 않습니다."""
    response = api.request("GET", path + "?equipment=machine&equipment=unknown", token=api.signup()["accessToken"])
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "UNKNOWN_EQUIPMENT"


def test_active_exercises_by_equipment(api):
    """로그인, 표시 순서와 여러 기구의 합집합을 확인하고 공유 종목을 복원합니다."""
    assert api.request("GET", EXERCISES_URL).status_code == 401
    token = api.signup()["accessToken"]
    items = api.request("GET", EXERCISES_URL, token=token).json()["items"]
    assert [item["key"] for item in items] == list(EXERCISES)
    assert set(items[0]) == {"key", "name", "judgesForm", "equipment"}
    assert items[0]["equipment"] == ["bodyweight", "barbell", "dumbbell", "kettlebell"]
    assert items[-3:] == [
        {"key": "jumpingjack", "name": "점핑잭", "judgesForm": False, "equipment": ["bodyweight"]},
        {"key": "situp", "name": "윗몸일으키기", "judgesForm": False, "equipment": ["bodyweight"]},
        {"key": "sideplank", "name": "사이드 플랭크", "judgesForm": False, "equipment": ["bodyweight"]},
    ]
    api.sql("UPDATE exercises SET active = false WHERE key = 'squat'")
    try:
        path = EXERCISES_URL + "?" + urlencode({"equipment": ["맨손", "machine"]}, doseq=True)
        rows = api.request("GET", path, token=token).json()["items"]
        assert [row["key"] for row in rows] == [
            "bench", "pushup", "lunge", "bridge", "calf", "press", "plank", "jumpingjack", "situp", "sideplank",
        ]
    finally:
        api.sql("UPDATE exercises SET active = true WHERE key = 'squat'")


def test_backfill_includes_deleted_workouts(api):
    """마이그레이션의 실제 변환 SQL이 삭제 기록에서도 누락값과 검색 전용 별칭을 건너뜁니다."""
    owner = api.sql("INSERT INTO users DEFAULT VALUES RETURNING id").scalar_one()
    sets = [{"equipment": label} for label in ["머신", "바벨", "머신", "아령", "미등록"]] + [{}]
    api.sql("""
        INSERT INTO workouts (user_id, exercise_key, day, exercise, record_mode, sets, deleted_at)
        VALUES (:u, 'squat', CURRENT_DATE, '스쿼트', 'album', CAST(:sets AS jsonb), now())
    """, u=owner, sets=json.dumps(sets))
    # 설치 패키지에 포함되지 않는 마이그레이션에서 SQL만 읽고 upgrade는 호출하지 않습니다.
    migration = Path(__file__).resolve().parents[1] / "migrations/versions/0008_ranking_and_equipment.py"
    api.sql(run_path(str(migration))["BACKFILL_WORKOUTS"])
    row = api.sql("SELECT sets, equipment FROM workouts WHERE user_id = :u", u=owner).one()
    assert row.sets == sets
    assert row.equipment == ["barbell", "machine"]
