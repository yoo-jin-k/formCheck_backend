"""마이그레이션 실행 환경입니다. formcheck/db/migrate.py가 넘긴 접속 주소로 DB에 연결합니다."""

from alembic import context
from sqlalchemy import create_engine

from formcheck.config import sqlalchemy_url
from formcheck.db.models import Base

target_metadata = Base.metadata
database_url = context.config.attributes.get("database_url") or context.config.get_main_option("database_url")
if not database_url:
    raise RuntimeError("DATABASE_URL을 설정해주세요.")

engine = create_engine(sqlalchemy_url(database_url))
with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()
engine.dispose()
