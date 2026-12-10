"""코드의 DB 모델과 마이그레이션으로 만든 실제 테이블이 같은지 확인합니다.

API 서버와 분석 작업이 같은 모델을 쓰므로, 둘 중 하나만 고치면 이 테스트가 실패합니다.
"""

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext

from formcheck.db.models import Base


def test_models_match_the_migrated_schema(engine):
    with engine.connect() as connection:
        differences = compare_metadata(MigrationContext.configure(connection), Base.metadata)
    assert differences == []
