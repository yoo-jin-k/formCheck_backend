"""기존 설정을 유지하면서 선택 입력인 신체 정보를 추가합니다."""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 현재 연도는 해마다 바뀌므로 API에서 확인하고 DB에는 고정 범위만 둡니다.
    op.execute("""
        ALTER TABLE user_settings
          ADD COLUMN height_cm numeric(4,1),
          ADD COLUMN body_weight_kg numeric(5,2),
          ADD COLUMN body_weight_at timestamptz,
          ADD COLUMN birth_year integer,
          ADD CONSTRAINT user_settings_height_cm_check CHECK (height_cm BETWEEN 100 AND 250),
          ADD CONSTRAINT user_settings_body_weight_kg_check CHECK (body_weight_kg BETWEEN 20 AND 300),
          ADD CONSTRAINT user_settings_body_weight_at_check
            CHECK ((body_weight_kg IS NULL) = (body_weight_at IS NULL)),
          ADD CONSTRAINT user_settings_birth_year_check CHECK (birth_year BETWEEN 1900 AND 2100);
    """)


def downgrade() -> None:
    # 열에 의존하는 같은 테이블의 검사 제약은 열과 함께 삭제됩니다.
    op.execute("""
        ALTER TABLE user_settings
          DROP COLUMN birth_year,
          DROP COLUMN body_weight_at,
          DROP COLUMN body_weight_kg,
          DROP COLUMN height_cm;
    """)
