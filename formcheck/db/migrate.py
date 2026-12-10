"""migrations/versions의 변경을 순서대로 적용합니다. "down"을 인자로 주면 마지막 한 단계를 되돌립니다.

공유 또는 운영 DB에 이미 적용한 마이그레이션 파일은 수정하지 않고 새 파일을 추가합니다.
"""

import logging
import os
import sys
from pathlib import Path

from alembic import command
from alembic.config import Config as AlembicConfig
from dotenv import load_dotenv

_ALEMBIC_INI = Path(__file__).resolve().parents[2] / "alembic.ini"


def _alembic_config(database_url: str) -> AlembicConfig:
    config = AlembicConfig(str(_ALEMBIC_INI))
    config.attributes["database_url"] = database_url
    return config


def migrate(database_url: str, direction: str = "up") -> None:
    config = _alembic_config(database_url)
    if direction == "down":
        command.downgrade(config, "-1")
        return
    command.upgrade(config, "head")


def main() -> None:
    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        raise SystemExit("DATABASE_URL을 설정해주세요.")
    migrate(database_url, "down" if sys.argv[1:] == ["down"] else "up")


if __name__ == "__main__":
    main()
