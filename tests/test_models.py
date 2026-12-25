"""코드의 DB 모델과 마이그레이션으로 만든 실제 테이블이 같은지 확인합니다.

API 서버와 분석 작업이 같은 모델을 쓰므로, 둘 중 하나만 고치면 이 테스트가 실패합니다.
"""

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import text

from formcheck.db.models import Base


def test_models_match_the_migrated_schema(engine):
    with engine.connect() as connection:
        differences = compare_metadata(MigrationContext.configure(connection), Base.metadata)
    assert differences == []


def test_constraint_names_follow_the_naming_rule(engine):
    """compare_metadata는 검사 조건과 이름을 비교하지 않으므로, 제약 이름을 따로 맞춰 봅니다."""
    expected = set()
    for table in Base.metadata.sorted_tables:
        for constraint in table.constraints:
            expected.add((table.name, str(constraint.name)))
    with engine.connect() as connection:
        rows = connection.execute(text(
            "SELECT rel.relname, con.conname FROM pg_constraint con"
            " JOIN pg_class rel ON rel.oid = con.conrelid"
            " JOIN pg_namespace ns ON ns.oid = rel.relnamespace"
            " WHERE ns.nspname = 'public' AND rel.relname <> 'alembic_version' AND con.contype <> 'n'"
        )).all()
    assert {(row.relname, row.conname) for row in rows} == expected


def test_body_info_belongs_to_profiles_only():
    """신체 정보 열이 양쪽 모델에 중복으로 남지 않도록 합니다."""
    settings = Base.metadata.tables["user_settings"]
    profiles = Base.metadata.tables["profiles"]
    assert set(settings.c.keys()) == {"user_id", "rest_seconds", "voice_mode", "weight_unit", "updated_at"}
    assert {"height_cm", "body_weight_kg", "body_weight_at", "birth_year"} <= set(profiles.c.keys())
    assert profiles.c.nickname.nullable
    assert profiles.c.nickname.unique
