"""오래된 보안 데이터와 지운 운동 기록을 정리합니다. 배포한 서버에서 하루 한 번 실행하도록 예약합니다.

- refresh_tokens: 만료된 지 30일이 지난 토큰. 만료 직후에는 재사용 감지에 쓰일 수 있어 잠시 남깁니다.
- login_attempts: 마지막 시도 후 잠금 시간과 실패를 잊는 시간이 모두 지난 행. 남겨 둬도 다음 시도에서 1부터 다시 셉니다.
- security_events: 1년이 지난 기록. 보관 기간은 출시 전에 법정 기간을 확인해 바꿉니다(docs/questions.md).
- workouts: 지운 지 30일이 지난 기록. 그동안 다른 휴대폰이 같은 기록을 다시 보내도 되살리지 않습니다.
"""

import logging
import os
from datetime import timedelta

from dotenv import load_dotenv
from sqlalchemy import delete, func
from sqlalchemy.orm import Session

from formcheck.config import load_config
from formcheck.db import create_db_engine, create_session_factory
from formcheck.db.models import LoginAttempt, RefreshToken, SecurityEvent, Workout

TOKEN_GRACE = timedelta(days=30)
SECURITY_EVENT_RETENTION = timedelta(days=365)
# 보내지 못한 기록을 가진 휴대폰이 30일 안에는 다시 연결된다고 보고 그동안 지운 표시를 남깁니다.
DELETED_WORKOUT_RETENTION = timedelta(days=30)


def cleanup(db: Session, login_forget: timedelta) -> dict[str, int]:
    """지운 행 수를 테이블별로 돌려줍니다. 커밋은 호출자가 합니다."""
    removed = {
        "refresh_tokens": db.execute(
            delete(RefreshToken).where(RefreshToken.expires_at < func.now() - TOKEN_GRACE)).rowcount,
        "login_attempts": db.execute(
            delete(LoginAttempt).where(LoginAttempt.last_attempt_at < func.now() - login_forget)).rowcount,
        "security_events": db.execute(
            delete(SecurityEvent).where(SecurityEvent.occurred_at < func.now() - SECURITY_EVENT_RETENTION)).rowcount,
        "workouts": db.execute(
            delete(Workout).where(Workout.deleted_at < func.now() - DELETED_WORKOUT_RETENTION)).rowcount,
    }
    return removed


def main() -> None:
    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    config = load_config(os.environ)
    rule = config.login_lock
    engine = create_db_engine(config.database_url)
    try:
        with create_session_factory(engine)() as db:
            removed = cleanup(db, timedelta(seconds=max(rule.lock_seconds, rule.forget_seconds)))
            db.commit()
    finally:
        engine.dispose()
    logging.info("정리한 행: %s", ", ".join(f"{table} {count}" for table, count in removed.items()))
