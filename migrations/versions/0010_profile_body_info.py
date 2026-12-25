"""앱 설정과 별도로 관리할 신체 정보를 회원 프로필로 옮깁니다."""

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 랭킹에 참여하지 않는 회원은 닉네임 없이 신체 정보만 저장할 수 있습니다.
    op.execute("""
        ALTER TABLE profiles
          ALTER COLUMN nickname DROP NOT NULL,
          ADD COLUMN height_cm numeric(4,1),
          ADD COLUMN body_weight_kg numeric(5,2),
          ADD COLUMN body_weight_at timestamptz,
          ADD COLUMN birth_year integer,
          ADD CONSTRAINT profiles_height_cm_check CHECK (height_cm BETWEEN 100 AND 250),
          ADD CONSTRAINT profiles_body_weight_kg_check CHECK (body_weight_kg BETWEEN 20 AND 300),
          ADD CONSTRAINT profiles_body_weight_at_check
            CHECK ((body_weight_kg IS NULL) = (body_weight_at IS NULL)),
          ADD CONSTRAINT profiles_birth_year_check CHECK (birth_year BETWEEN 1900 AND 2100),
          ADD CONSTRAINT profiles_nickname_required_check CHECK (NOT ranking_opt_in OR nickname IS NOT NULL);
    """)
    # 기존 회원의 랭킹 정보와 프로필 수정 시각은 그대로 둡니다.
    op.execute("""
        INSERT INTO profiles (user_id, nickname, ranking_opt_in, updated_at,
                              height_cm, body_weight_kg, body_weight_at, birth_year)
        SELECT user_id, NULL, false, updated_at, height_cm, body_weight_kg, body_weight_at, birth_year
        FROM user_settings
        WHERE height_cm IS NOT NULL OR body_weight_kg IS NOT NULL
           OR body_weight_at IS NOT NULL OR birth_year IS NOT NULL
        ON CONFLICT (user_id) DO UPDATE SET
          height_cm = excluded.height_cm, body_weight_kg = excluded.body_weight_kg,
          body_weight_at = excluded.body_weight_at, birth_year = excluded.birth_year;
    """)
    # 같은 테이블의 검사 제약은 참조하는 열과 함께 제거됩니다.
    op.execute("""
        ALTER TABLE user_settings DROP COLUMN height_cm, DROP COLUMN body_weight_kg,
          DROP COLUMN body_weight_at, DROP COLUMN birth_year;
    """)


def downgrade() -> None:
    # 이전 설정 API가 사용하던 열과 검사 제약을 복원합니다.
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
    # 설정이 없던 회원만 기본 단위와 프로필 수정 시각을 사용합니다.
    op.execute("""
        INSERT INTO user_settings (user_id, weight_unit, updated_at,
                                   height_cm, body_weight_kg, body_weight_at, birth_year)
        SELECT user_id, 'kg', updated_at, height_cm, body_weight_kg, body_weight_at, birth_year
        FROM profiles
        ON CONFLICT (user_id) DO UPDATE SET
          height_cm = excluded.height_cm, body_weight_kg = excluded.body_weight_kg,
          body_weight_at = excluded.body_weight_at, birth_year = excluded.birth_year;
    """)
    # 신체 정보는 설정에 복원했으므로 이전 스키마에서 허용하지 않는 무닉네임 행을 삭제합니다.
    # 해당 회원의 성별과 연쇄 삭제되는 랭킹 기록은 이전 스키마에 보존되지 않습니다.
    op.execute("DELETE FROM profiles WHERE nickname IS NULL")
    op.execute("""
        ALTER TABLE profiles DROP CONSTRAINT profiles_nickname_required_check,
          DROP COLUMN height_cm, DROP COLUMN body_weight_kg, DROP COLUMN body_weight_at,
          DROP COLUMN birth_year, ALTER COLUMN nickname SET NOT NULL;
    """)
