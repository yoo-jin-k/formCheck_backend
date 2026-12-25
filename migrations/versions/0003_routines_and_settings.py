"""루틴, 내 정보 설정, 기록의 루틴 연결을 추가하고 로그인 수단에 Apple을 허용합니다."""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        -- 간편 로그인을 넣을 때 Apple로 로그인도 함께 제공합니다(앱스토어 심사 기준 4.8).
        ALTER TABLE auth_identities DROP CONSTRAINT auth_identities_provider_check;
        ALTER TABLE auth_identities ADD CONSTRAINT auth_identities_provider_check
          CHECK (provider IN ('password', 'google', 'kakao', 'naver', 'apple'));

        -- 사용자당 한 행입니다. 비어 있는 값은 앱 기본값을 씁니다. updated_at은 휴대폰에서 바꾼 시각이며 나중 값을 남깁니다.
        CREATE TABLE user_settings (
          user_id uuid PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
          rest_seconds integer CHECK (rest_seconds BETWEEN 0 AND 600),
          voice_mode text CHECK (voice_mode IN ('off', 'count', 'full')),
          weight_unit text NOT NULL DEFAULT 'kg' CHECK (weight_unit IN ('kg', 'lb')),
          updated_at timestamptz NOT NULL DEFAULT now()
        );

        -- 루틴은 이름과 순서만 갖고, 종목은 routine_items에 한 행씩 둡니다.
        CREATE TABLE routines (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          name text NOT NULL,
          position integer NOT NULL,
          created_at timestamptz NOT NULL DEFAULT now(),
          updated_at timestamptz NOT NULL DEFAULT now(),
          UNIQUE (user_id, name)
        );
        CREATE INDEX routines_user_order_idx ON routines (user_id, position);

        CREATE TABLE routine_items (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          routine_id uuid NOT NULL REFERENCES routines(id) ON DELETE CASCADE,
          position integer NOT NULL,
          exercise text NOT NULL,
          target_sets integer NOT NULL CHECK (target_sets BETWEEN 1 AND 20),
          target_reps integer NOT NULL CHECK (target_reps BETWEEN 1 AND 100),
          rest_seconds integer CHECK (rest_seconds BETWEEN 0 AND 600),
          load_kg numeric(6, 2) CHECK (load_kg BETWEEN 0 AND 1000),
          UNIQUE (routine_id, position)
        );

        -- 루틴을 지워도 운동 기록은 남기고 연결만 비웁니다.
        ALTER TABLE workouts ADD COLUMN routine_id uuid REFERENCES routines(id) ON DELETE SET NULL;
        CREATE INDEX workouts_routine_idx ON workouts (routine_id);
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE workouts DROP COLUMN routine_id;
        DROP TABLE routine_items;
        DROP TABLE routines;
        DROP TABLE user_settings;
        DELETE FROM auth_identities WHERE provider = 'apple';
        ALTER TABLE auth_identities DROP CONSTRAINT auth_identities_provider_check;
        ALTER TABLE auth_identities ADD CONSTRAINT auth_identities_provider_check
          CHECK (provider IN ('password', 'google', 'kakao', 'naver'));
    """)
