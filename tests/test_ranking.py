"""랭킹 API 없이 DB 제약과 탈퇴 시 보존 범위를 확인합니다."""

import pytest
from sqlalchemy.exc import IntegrityError


@pytest.fixture
def ranking(api):
    """경계값도 허용하는지 확인하도록 제출과 신고에 유효한 최솟값을 사용합니다."""
    owner = api.sql("INSERT INTO users DEFAULT VALUES RETURNING id").scalar_one()
    reporter = api.sql("INSERT INTO users DEFAULT VALUES RETURNING id").scalar_one()
    assert api.sql("INSERT INTO profiles (user_id, nickname) VALUES (:u, '회원') RETURNING ranking_opt_in",
                   u=owner).scalar_one() is False
    workout = api.sql("""
        INSERT INTO workouts (user_id, exercise_key, day, exercise, record_mode, sets)
        VALUES (:u, 'squat', CURRENT_DATE, '스쿼트', 'album', '[{"count": 1}]') RETURNING id
    """, u=owner).scalar_one()
    entry = api.sql("""
        INSERT INTO lift_entries (user_id, workout_id, exercise_key, load_kg, reps, body_weight_kg, weight_class, dots)
        VALUES (:u, :w, 'squat', 0.01, 1, 20, 'A', 0) RETURNING id, status
    """, u=owner, w=workout).one()
    assert entry.status == "pending"
    api.sql("INSERT INTO entry_reports (entry_id, reporter_id, reason) VALUES (:e, :r, '오류')",
            e=entry.id, r=reporter)
    return owner, reporter, entry.id


@pytest.mark.parametrize("table,column,bad", [
    ("profiles", "nickname", ["가", "가" * 13]),
    ("profiles", "sex", ["unknown"]),
    ("lift_entries", "load_kg", [0, 1001]),
    ("lift_entries", "reps", [0, 101]),
    ("lift_entries", "body_weight_kg", [19, 301]),
    ("lift_entries", "weight_class", ["", "A" * 21]),
    ("lift_entries", "dots", [-1]),
    ("lift_entries", "status", ["approved"]),
    ("entry_reports", "reason", ["", "가" * 501]),
    ("workouts", "equipment", [["invalid"]]),
    ("exercises", "equipment", [["invalid"]]),
])
def test_submission_limits(api, ranking, table, column, bad):
    """고정된 테스트 열만 변경하고 실패한 제약 이름까지 확인합니다."""
    owner, _, entry = ranking
    where, key = {
        "exercises": ("key", "squat"),
        "entry_reports": ("entry_id", entry),
    }.get(table, ("user_id", owner))
    for value in bad:
        with pytest.raises(IntegrityError) as error:
            api.sql(f"UPDATE {table} SET {column} = :value WHERE {where} = :key", value=value, key=key)
        assert error.value.orig.diag.constraint_name == f"{table}_{column}_check"


def test_nickname_and_report_uniqueness(api, ranking):
    """닉네임 재사용과 동일 회원의 반복 신고를 거부합니다."""
    _, reporter, entry = ranking
    with pytest.raises(IntegrityError) as error:
        api.sql("INSERT INTO profiles (user_id, nickname) VALUES (:r, '회원')", r=reporter)
    assert error.value.orig.diag.constraint_name == "profiles_nickname_key"
    with pytest.raises(IntegrityError) as error:
        api.sql("INSERT INTO entry_reports (entry_id, reporter_id, reason) VALUES (:e, :r, '재신고')",
                e=entry, r=reporter)
    assert error.value.orig.diag.constraint_name == "entry_reports_entry_id_reporter_id_key"


def test_ranking_deletion_rules(api, ranking):
    """원본과 신고자를 지워도 제출과 신고는 남고 제출자가 탈퇴하면 함께 지워집니다."""
    owner, reporter, entry = ranking
    api.sql("DELETE FROM users WHERE id = :r", r=reporter)
    assert api.sql("SELECT reporter_id FROM entry_reports WHERE entry_id = :e", e=entry).scalar_one() is None
    api.sql("DELETE FROM workouts WHERE user_id = :u", u=owner)
    assert api.sql("SELECT workout_id FROM lift_entries WHERE user_id = :u", u=owner).scalar_one() is None
    # 원본 기록이 없는 상태에서 제출 자체가 종목 삭제를 막는지 확인합니다.
    with pytest.raises(IntegrityError) as error:
        api.sql("DELETE FROM exercises WHERE key = 'squat'")
    assert error.value.orig.diag.constraint_name == "lift_entries_exercise_key_fkey"
    api.sql("DELETE FROM users WHERE id = :u", u=owner)
    assert not api.sql("SELECT 1 FROM profiles WHERE user_id = :u", u=owner).first()
    assert not api.sql("SELECT 1 FROM lift_entries WHERE user_id = :u", u=owner).first()
    assert not api.sql("SELECT 1 FROM entry_reports WHERE entry_id = :e", e=entry).first()
