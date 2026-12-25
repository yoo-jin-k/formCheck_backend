"""기능을 늘리기 쉽게 DB를 정리합니다.

1. 제약 이름 규칙: 규칙에서 벗어난 6개 이름을 바꿉니다(formcheck/db/models.py의 NAMING_CONVENTION).
2. auth_providers: 로그인 수단 목록. 두 테이블의 검사 조건에 따로 적혀 있던 목록을 대신합니다.
3. agreement_documents: 약관 종류와 판. 동의 기록이 (종류, 판)으로 가리킵니다.
4. exercises.active, exercises.judges_form: 종목 숨기기, 자세까지 판단하는 종목 표시.
5. users.role: 일반 회원과 관리자 구분.
6. workouts.sets_version, workouts.deleted_at, (user_id, updated_at) 인덱스:
   세트 형식 번호, 지운 기록 되살림 방지, 바뀐 기록만 받아 오기.
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

# (테이블, 지금 이름, 새 이름)
_RENAMES = [
    ("auth_identities", "auth_identities_check", "auth_identities_password_hash_check"),
    ("auth_identities", "auth_identities_user_provider_key", "auth_identities_user_id_provider_key"),
    ("refresh_tokens", "refresh_tokens_expiry_check", "refresh_tokens_expires_at_check"),
    ("workouts", "workouts_exercise_length", "workouts_exercise_check"),
    ("routine_items", "routine_items_exercise_length", "routine_items_exercise_check"),
    ("routines", "routines_name_length", "routines_name_check"),
]

# 앱이 지금 보내는 약관 판입니다(apps/mobile/src/auth/agreements.ts).
_CURRENT_AGREEMENT = "2026-12-13"


def upgrade() -> None:
    for table, old, new in _RENAMES:
        op.execute(f"ALTER TABLE {table} RENAME CONSTRAINT {old} TO {new}")

    # 로그인 수단 목록. 간편 로그인은 구현 전이라 꺼 둡니다.
    op.execute("""
        CREATE TABLE auth_providers (
          key text CONSTRAINT auth_providers_pkey PRIMARY KEY
            CONSTRAINT auth_providers_key_check CHECK (key ~ '^[a-z_]{2,20}$'),
          name text NOT NULL CONSTRAINT auth_providers_name_key UNIQUE,
          enabled boolean NOT NULL DEFAULT true,
          position integer NOT NULL CONSTRAINT auth_providers_position_check CHECK (position >= 0)
        );
        INSERT INTO auth_providers (key, name, enabled, position) VALUES
          ('password', '아이디', true, 0), ('kakao', '카카오', false, 1), ('naver', '네이버', false, 2),
          ('google', '구글', false, 3), ('apple', 'Apple', false, 4);
        ALTER TABLE auth_identities
          DROP CONSTRAINT auth_identities_provider_check,
          ADD CONSTRAINT auth_identities_provider_fkey
            FOREIGN KEY (provider) REFERENCES auth_providers (key) ON DELETE RESTRICT;
        ALTER TABLE security_events
          DROP CONSTRAINT security_events_provider_check,
          ADD CONSTRAINT security_events_provider_fkey
            FOREIGN KEY (provider) REFERENCES auth_providers (key) ON DELETE RESTRICT;
    """)

    # 약관 문서. 이미 저장된 동의가 가리키는 판도 넣어 기존 동의를 잃지 않습니다.
    op.execute(f"""
        CREATE TABLE agreement_documents (
          kind text NOT NULL CONSTRAINT agreement_documents_kind_check CHECK (kind ~ '^[a-z_]{{2,30}}$'),
          version date NOT NULL,
          required boolean NOT NULL,
          effective_at date NOT NULL,
          CONSTRAINT agreement_documents_pkey PRIMARY KEY (kind, version)
        );
        INSERT INTO agreement_documents (kind, version, required, effective_at)
          SELECT kind, version, true, version FROM (
            SELECT kind, version FROM user_agreements
            UNION SELECT 'terms', DATE '{_CURRENT_AGREEMENT}'
            UNION SELECT 'privacy', DATE '{_CURRENT_AGREEMENT}'
          ) AS used;
        ALTER TABLE user_agreements
          DROP CONSTRAINT user_agreements_kind_check,
          ADD CONSTRAINT user_agreements_kind_version_fkey
            FOREIGN KEY (kind, version) REFERENCES agreement_documents (kind, version) ON DELETE RESTRICT;
    """)

    op.execute("""
        ALTER TABLE exercises
          ADD COLUMN active boolean NOT NULL DEFAULT true,
          ADD COLUMN judges_form boolean NOT NULL DEFAULT false;
        UPDATE exercises SET judges_form = true WHERE key = 'squat';

        ALTER TABLE users
          ADD COLUMN role text NOT NULL DEFAULT 'user'
            CONSTRAINT users_role_check CHECK (role IN ('user', 'admin'));

        ALTER TABLE workouts
          ADD COLUMN sets_version integer NOT NULL DEFAULT 1
            CONSTRAINT workouts_sets_version_check CHECK (sets_version >= 1),
          ADD COLUMN deleted_at timestamptz;
        CREATE INDEX workouts_user_updated_idx ON workouts (user_id, updated_at);
    """)


def downgrade() -> None:
    # 지운 표시만 남은 기록은 0004에서 표현할 수 없으므로 실제로 지웁니다.
    op.execute("""
        DELETE FROM workouts WHERE deleted_at IS NOT NULL;
        DROP INDEX workouts_user_updated_idx;
        ALTER TABLE workouts DROP COLUMN deleted_at, DROP COLUMN sets_version;
        ALTER TABLE users DROP COLUMN role;
        ALTER TABLE exercises DROP COLUMN judges_form, DROP COLUMN active;

        ALTER TABLE user_agreements
          DROP CONSTRAINT user_agreements_kind_version_fkey,
          ADD CONSTRAINT user_agreements_kind_check CHECK (kind IN ('terms', 'privacy'));
        DROP TABLE agreement_documents;

        ALTER TABLE security_events
          DROP CONSTRAINT security_events_provider_fkey,
          ADD CONSTRAINT security_events_provider_check
            CHECK (provider IN ('password', 'google', 'kakao', 'naver', 'apple'));
        ALTER TABLE auth_identities
          DROP CONSTRAINT auth_identities_provider_fkey,
          ADD CONSTRAINT auth_identities_provider_check
            CHECK (provider IN ('password', 'google', 'kakao', 'naver', 'apple'));
        DROP TABLE auth_providers;
    """)
    for table, old, new in reversed(_RENAMES):
        op.execute(f"ALTER TABLE {table} RENAME CONSTRAINT {new} TO {old}")
