"""로컬 개발 DB에 테스트 계정을 만듭니다.

가입 규칙(비밀번호 8자 이상)을 거치지 않으므로 운영 환경(APP_ENV=production)에서는 실행하지 않습니다.
아이디와 비밀번호는 Git에 올라가지 않는 .env의 DEV_SEED_USERNAME, DEV_SEED_PASSWORD에서 읽습니다.
"""

import os

from dotenv import load_dotenv
from sqlalchemy import select

from formcheck.api.auth.passwords import hash_password
from formcheck.db import create_db_engine, create_session_factory
from formcheck.db.models import AuthIdentity, User


def main() -> None:
    load_dotenv()
    if os.environ.get("APP_ENV") == "production":
        raise SystemExit("운영 환경에서는 테스트 계정을 만들 수 없습니다.")
    username = os.environ.get("DEV_SEED_USERNAME", "").strip().lower()
    password = os.environ.get("DEV_SEED_PASSWORD", "")
    database_url = os.environ.get("DATABASE_URL")
    if not database_url or not username or not password:
        raise SystemExit("DATABASE_URL, DEV_SEED_USERNAME, DEV_SEED_PASSWORD를 .env에 설정해주세요.")

    engine = create_db_engine(database_url)
    try:
        with create_session_factory(engine)() as db:
            password_hash = hash_password(password)
            # 같은 아이디가 이미 있으면 비밀번호만 다시 설정합니다. 여러 번 실행해도 계정이 늘어나지 않습니다.
            identity = db.scalar(
                select(AuthIdentity).where(AuthIdentity.provider == "password", AuthIdentity.subject == username)
            )
            # 로컬 개발 계정은 관리자 기능을 시험할 수 있게 admin으로 둡니다. 운영 DB에는 이 명령을 쓰지 않습니다.
            if identity:
                identity.password_hash = password_hash
                db.get(User, identity.user_id).role = "admin"
                message = f"테스트 계정 {username}의 비밀번호를 다시 설정했습니다."
            else:
                user = User(role="admin")
                db.add(user)
                db.flush()
                db.add(AuthIdentity(user_id=user.id, provider="password", subject=username, password_hash=password_hash))
                message = f"테스트 계정 {username}을 만들었습니다."
            db.commit()
        print(message)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
