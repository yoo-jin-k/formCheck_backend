"""오버헤드 프레스와 플랭크를 종목 목록에 추가합니다.

앱이 두 종목을 열면서 기록과 루틴이 이 코드를 가리킵니다. 이름과 코드의 대응은 formcheck/exercises.py에도 함께 추가합니다.
플랭크는 반복 대신 버틴 시간(초)을 세트의 count와 기록의 target_reps에 담습니다. 목표는 앱에서 10~100초라 기존 검사 범위(1~100)를 그대로 씁니다.
두 종목 모두 자세는 판단하지 않으므로 judges_form은 기본값(false)입니다.
"""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        INSERT INTO exercises (key, name, position) VALUES
          ('press', '오버헤드 프레스', 7), ('plank', '플랭크', 8);
    """)


def downgrade() -> None:
    # 이 종목을 가리키는 기록이 있으면 외래 키(ON DELETE RESTRICT)가 삭제를 막습니다. 기록을 먼저 확인해야 합니다.
    op.execute("DELETE FROM exercises WHERE key IN ('press', 'plank');")
