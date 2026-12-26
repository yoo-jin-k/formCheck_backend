"""API를 거치지 않고 넣는 값도 DB가 막는지, 정리 명령이 오래된 보안 데이터만 지우는지 확인합니다."""

import json
from datetime import timedelta
from pathlib import Path
from runpy import run_path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from conftest import live_workout
from formcheck.db.cleanup import cleanup
from formcheck.exercises import EXERCISES, exercise_key


def _user(api, username="dbrules01"):
    return api.signup(username)["user"]["id"]


def _insert_workout(api, user_id, **overrides):
    values = {"user_id": user_id, "exercise_key": "squat", "day": "2026-12-10", "exercise": "맨몸 스쿼트",
              "record_mode": "live", "video_ref": None, "target_sets": 3, "target_reps": 10, "sets": '[{"count": 3, "events": []}]',
              **overrides}
    api.sql("INSERT INTO workouts (user_id, exercise_key, day, exercise, record_mode, video_ref, target_sets, target_reps, sets) "
            "VALUES (:user_id, :exercise_key, :day, :exercise, :record_mode, CAST(:video_ref AS jsonb), :target_sets, :target_reps, "
            "CAST(:sets AS jsonb))", **values)


def test_the_exercise_table_matches_the_server_name_list(api):
    rows = api.sql("SELECT key, name FROM exercises ORDER BY position").all()
    assert [(row.key, row.name) for row in rows] == list(EXERCISES.items())
    # 예전 이름과 화면 이름도 같은 종목으로 봅니다.
    assert exercise_key("글루트 브리지") == exercise_key("힙 브리지") == "bridge"
    assert exercise_key(" 백스쿼트 ") == exercise_key("맨몸 스쿼트") == "squat"
    assert exercise_key("오버헤드 프레스") == "press"
    assert exercise_key("플랭크") == "plank"
    assert exercise_key("버피") is None


@pytest.mark.parametrize("bad", [
    {"exercise_key": "burpee"},
    {"record_mode": "수동 입력"},
    {"record_mode": "영상 분석"},
    {"video_ref": "{}"},
    {"video_ref": "[]"},
    {"video_ref": json.dumps([{}] * 21)},
    {"target_sets": 0},
    {"target_reps": 101},
    {"exercise": ""},
    {"sets": "[]"},
    {"sets": '{"count": 3}'},
])
def test_the_database_rejects_values_the_api_would_reject(api, bad):
    user_id = _user(api)
    with pytest.raises(IntegrityError):
        _insert_workout(api, user_id, **bad)


def test_the_database_checks_usernames_and_one_account_per_provider(api):
    user_id = _user(api)
    with pytest.raises(IntegrityError):
        api.sql("INSERT INTO auth_identities (user_id, provider, subject, password_hash) "
                "VALUES (:u, 'password', 'Upper_Case', 'x')", u=user_id)
    api.sql("INSERT INTO auth_identities (user_id, provider, subject) VALUES (:u, 'kakao', '1234567890')", u=user_id)
    # 한 회원에 카카오 계정을 두 개 붙일 수 없습니다.
    with pytest.raises(IntegrityError):
        api.sql("INSERT INTO auth_identities (user_id, provider, subject) VALUES (:u, 'kakao', '999')", u=user_id)


def test_exercises_in_use_cannot_be_deleted(api):
    _insert_workout(api, _user(api))
    with pytest.raises(IntegrityError):
        api.sql("DELETE FROM exercises WHERE key = 'squat'")


def test_workouts_return_the_exercise_code_and_unknown_names_are_rejected(api):
    token = api.signup()["accessToken"]
    created = api.request("POST", "/api/v1/workouts", token=token, body=live_workout(exercise="글루트 브리지"))
    assert created.json()["exerciseKey"] == "bridge"
    assert created.json()["exercise"] == "글루트 브리지"
    unknown = api.request("POST", "/api/v1/workouts", token=token, body=live_workout(exercise="버피"))
    assert unknown.status_code == 400
    assert unknown.json()["error"]["code"] == "UNKNOWN_EXERCISE"


@pytest.mark.parametrize(("name", "key", "target", "count"), [
    ("점핑잭", "jumpingjack", 30, 32),
    ("윗몸일으키기", "situp", 15, 12),
    # 실제 버틴 시간은 목표 시간의 상한인 100초를 넘을 수 있습니다.
    ("사이드 플랭크", "sideplank", 100, 104),
])
def test_bodyweight_workout_keeps_target_and_count(api, name, key, target, count):
    token = api.signup()["accessToken"]
    body = live_workout(exercise=name, targetSets=1, targetReps=target,
                        sets=[{"count": count, "equipment": "맨몸", "loadKg": 0, "events": []}])
    created = api.request("POST", "/api/v1/workouts", token=token, body=body)
    assert created.status_code == 201, created.text
    saved = created.json()
    assert saved["exerciseKey"] == key
    assert saved["targetReps"] == target
    assert saved["sets"][0]["count"] == count


def test_a_plank_record_keeps_held_seconds_as_count(api):
    # 플랭크는 count에 버틴 초, targetReps에 목표 초를 담습니다. 목표 범위(1~100)를 넘는 버틴 시간도 저장합니다.
    token = api.signup()["accessToken"]
    plank_set = {"count": 104, "equipment": "맨몸", "loadKg": 0,
                 "events": [{"kind": "판단 보류", "start": 20, "end": 22.5, "message": "hips_sagging"}]}
    body = live_workout(exercise="플랭크", targetSets=1, targetReps=100, sets=[plank_set])
    created = api.request("POST", "/api/v1/workouts", token=token, body=body)
    assert created.status_code == 201, created.text
    assert created.json()["exerciseKey"] == "plank"
    assert created.json()["sets"][0]["count"] == 104
    press = api.request("POST", "/api/v1/workouts", token=token, body=live_workout(exercise="오버헤드 프레스"))
    assert press.json()["exerciseKey"] == "press"


def test_cleanup_removes_only_old_security_rows(api, engine):
    from formcheck.db import create_session_factory
    api.signup("cleanup01")
    api.request("POST", "/api/v1/auth/login", body={"username": "cleanup01", "password": "wrong-password"})
    api.sql("UPDATE security_events SET occurred_at = now() - interval '366 days' WHERE event = 'signup'")
    api.sql("INSERT INTO login_attempts VALUES (decode(repeat('ab', 32), 'hex'), 2, now() - interval '16 minutes')")
    api.sql("UPDATE refresh_tokens SET created_at = now() - interval '70 days', expires_at = now() - interval '31 days'")
    with create_session_factory(engine)() as db:
        removed = cleanup(db, timedelta(minutes=15))
        db.commit()
    # 방금 실패한 로그인의 횟수와 기록은 남깁니다.
    assert removed == {"refresh_tokens": 1, "login_attempts": 1, "security_events": 1, "workouts": 0}
    assert api.sql("SELECT count(*) FROM login_attempts").scalar() == 1
    assert [row.event for row in api.sql("SELECT event FROM security_events")] == ["login_failed"]


def test_cleanup_purges_workouts_deleted_more_than_30_days_ago(api, engine):
    from formcheck.db import create_session_factory
    user_id = _user(api, "cleanup02")
    for days in (31, 29):
        _insert_workout(api, user_id, exercise=f"스쿼트 {days}")
        api.sql("UPDATE workouts SET deleted_at = now() - make_interval(days => :days) WHERE exercise = :name",
                days=days, name=f"스쿼트 {days}")
    _insert_workout(api, user_id, exercise="스쿼트")
    with create_session_factory(engine)() as db:
        assert cleanup(db, timedelta(minutes=15))["workouts"] == 1
        db.commit()
    assert sorted(row.exercise for row in api.sql("SELECT exercise FROM workouts")) == ["스쿼트", "스쿼트 29"]


def test_providers_and_agreements_come_from_their_tables(api):
    user_id = _user(api, "tables01")
    rows = api.sql("SELECT key, enabled FROM auth_providers ORDER BY position").all()
    assert [tuple(row) for row in rows] == [
        ("password", True), ("kakao", False), ("naver", False), ("google", False), ("apple", False)]
    # 목록에 없는 제공자와 약관 판은 DB가 막습니다.
    with pytest.raises(IntegrityError):
        api.sql("INSERT INTO auth_identities (user_id, provider, subject) VALUES (:id, 'line', 'x1')", id=user_id)
    with pytest.raises(IntegrityError):
        api.sql("INSERT INTO user_agreements (user_id, kind, version) VALUES (:id, 'terms', '2020-01-01')", id=user_id)
    # 동의가 남아 있는 약관 판과 쓰이는 제공자는 지울 수 없습니다.
    with pytest.raises(IntegrityError):
        api.sql("DELETE FROM agreement_documents WHERE kind = 'terms'")
    with pytest.raises(IntegrityError):
        api.sql("DELETE FROM auth_providers WHERE key = 'password'")


def test_new_columns_have_safe_defaults(api):
    user_id = _user(api, "defaults01")
    assert api.sql("SELECT role FROM users WHERE id = :id", id=user_id).scalar() == "user"
    with pytest.raises(IntegrityError):
        api.sql("UPDATE users SET role = 'owner' WHERE id = :id", id=user_id)
    rows = api.sql("SELECT key FROM exercises WHERE judges_form AND active").all()
    assert [row.key for row in rows] == ["squat"]
    _insert_workout(api, user_id)
    assert api.sql("SELECT sets_version FROM workouts").scalar() == 1
    with pytest.raises(IntegrityError):
        api.sql("UPDATE workouts SET sets_version = 0")


def test_video_ref_allows_sql_null(api):
    owner = _user(api)
    _insert_workout(api, owner, video_ref=None)
    assert api.sql("SELECT video_ref IS NULL FROM workouts WHERE user_id = :u", u=owner).scalar_one()


def test_record_mode_backfill_and_restore(engine):
    """최신 제약을 건드리지 않고 열 이름을 변경한 직후의 상태를 임시 테이블로 재현합니다."""
    migration = Path(__file__).resolve().parents[1] / "migrations/versions/0009_record_mode_and_video_ref.py"
    sql = run_path(str(migration))
    with engine.begin() as connection:
        connection.execute(text("CREATE TEMP TABLE workouts (id int, record_mode text NOT NULL) ON COMMIT DROP"))
        connection.execute(text("INSERT INTO workouts VALUES (1, '영상 분석'), (2, '실시간 코칭')"))
        modes = text("SELECT record_mode FROM workouts ORDER BY id")
        connection.execute(text(sql["BACKFILL_RECORD_MODE"]))
        assert connection.scalars(modes).all() == ["album", "live"]
        connection.execute(text(sql["RESTORE_SOURCE"]))
        assert connection.scalars(modes).all() == ["영상 분석", "실시간 코칭"]


@pytest.mark.parametrize(("column", "value", "rule"), [
    ("height_cm", 99, "height_cm"),
    ("body_weight_kg", 301, "body_weight_kg"),
    ("body_weight_at", None, "body_weight_at"),
    ("birth_year", 1899, "birth_year"),
    ("ranking_opt_in", True, "nickname_required"),
])
def test_profile_constraints(api, column, value, rule):
    """다른 제약은 만족하는 행에서 한 가지 조건만 위반합니다."""
    owner = _user(api)
    api.sql("INSERT INTO profiles (user_id, body_weight_kg, body_weight_at) VALUES (:u, 70, now())", u=owner)
    with pytest.raises(IntegrityError) as error:
        api.sql(f"UPDATE profiles SET {column} = :v WHERE user_id = :u", u=owner, v=value)
    assert error.value.orig.diag.constraint_name == f"profiles_{rule}_check"


def test_profile_body_info_round_trip(engine):
    """임시 테이블에만 실제 이전과 복원 SQL을 적용합니다."""
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    migration = Path(__file__).resolve().parents[1] / "migrations/versions/0010_profile_body_info.py"
    steps = run_path(str(migration))
    with engine.begin() as connection, Operations.context(MigrationContext.configure(connection)):
        connection.execute(text("""
            CREATE TEMP TABLE user_settings (
                user_id int PRIMARY KEY, weight_unit text DEFAULT 'kg', updated_at timestamptz NOT NULL,
                height_cm numeric(4,1), body_weight_kg numeric(5,2), body_weight_at timestamptz, birth_year integer
            ) ON COMMIT DROP;
            CREATE TEMP TABLE profiles (
                user_id int PRIMARY KEY, nickname text NOT NULL UNIQUE, sex text,
                ranking_opt_in boolean NOT NULL DEFAULT false, updated_at timestamptz NOT NULL
            ) ON COMMIT DROP;
            INSERT INTO user_settings VALUES
                (1, 'lb', '2025-01-01', 170.5, 70.25, '2024-12-01', 1990),
                (2, 'kg', '2025-01-02', NULL, NULL, NULL, 1991),
                (3, 'kg', '2025-01-03', NULL, NULL, NULL, NULL);
            INSERT INTO profiles VALUES (2, '기존회원', 'male', true, '2024-01-01');
        """))
        steps["upgrade"]()
        assert connection.execute(text("""
            SELECT user_id, nickname, sex, ranking_opt_in, updated_at::date::text,
                   height_cm, body_weight_kg, body_weight_at::date::text, birth_year
            FROM profiles ORDER BY user_id
        """)).all() == [
            (1, None, None, False, "2025-01-01", 170.5, 70.25, "2024-12-01", 1990),
            (2, "기존회원", "male", True, "2024-01-01", None, None, None, 1991),
        ]
        connection.execute(text("""
            INSERT INTO profiles (user_id, height_cm, updated_at) VALUES (4, 180, '2025-02-01')
        """))
        steps["downgrade"]()
        assert connection.scalars(text("SELECT user_id FROM profiles")).all() == [2]
        assert connection.execute(text("""
            SELECT user_id, weight_unit, updated_at::date::text, height_cm, body_weight_kg,
                   body_weight_at::date::text, birth_year FROM user_settings ORDER BY user_id
        """)).all() == [
            (1, "lb", "2025-01-01", 170.5, 70.25, "2024-12-01", 1990),
            (2, "kg", "2025-01-02", None, None, None, 1991),
            (3, "kg", "2025-01-03", None, None, None, None),
            (4, "kg", "2025-02-01", 180, None, None, None),
        ]
        steps["upgrade"]()
        assert connection.scalars(text("SELECT user_id FROM profiles ORDER BY user_id")).all() == [1, 2, 4]
