"""DB 연결을 만듭니다. API 서버와 스크립트, 이후 분석 작업이 같은 방법으로 연결합니다."""

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import sessionmaker

from formcheck.config import sqlalchemy_url


def create_db_engine(database_url: str) -> Engine:
    # 연결 10개를 재사용합니다. pre_ping은 DB 재시작 뒤 끊긴 연결을 요청 전에 걸러냅니다.
    return create_engine(sqlalchemy_url(database_url), pool_size=10, max_overflow=0, pool_pre_ping=True)


def create_session_factory(engine: Engine) -> sessionmaker:
    # 커밋 뒤에도 읽은 값을 그대로 쓸 수 있게 만료시키지 않습니다. 응답을 만들 때 DB를 다시 조회하지 않기 위해서입니다.
    return sessionmaker(engine, expire_on_commit=False)
