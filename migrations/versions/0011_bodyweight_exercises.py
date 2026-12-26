"""점핑잭, 윗몸일으키기와 사이드 플랭크를 맨몸 종목에 추가합니다."""

from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 푸시업과 플랭크처럼 반복 횟수나 버틴 시간만 세고 자세를 판정하지 않으므로 judges_form을 false로 둡니다.
    op.execute("""
        INSERT INTO exercises (key, name, position, equipment, judges_form) VALUES
          ('jumpingjack', '점핑잭', 9, '{bodyweight}', false),
          ('situp', '윗몸일으키기', 10, '{bodyweight}', false),
          ('sideplank', '사이드 플랭크', 11, '{bodyweight}', false);
    """)


def downgrade() -> None:
    # 기록이나 루틴이 참조하는 종목은 외래 키가 삭제를 막아 기존 데이터를 보호합니다.
    op.execute("DELETE FROM exercises WHERE key IN ('jumpingjack', 'situp', 'sideplank');")
