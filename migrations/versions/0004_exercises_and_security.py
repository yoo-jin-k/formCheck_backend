"""종목 목록, DB 값 검사, 보안 테이블을 추가합니다.

1. exercises: 종목 목록. 기록과 루틴 종목은 exercise_key로 종목을 가리킵니다.
2. 지금까지 API만 하던 값 검사를 DB에도 겁니다.
3. users.session_version: 비밀번호 변경, 다른 기기 로그아웃 때 이전 접근 토큰을 바로 막습니다.
4. security_events, login_attempts: 보안 기록과 로그인 잠금을 서버 메모리 대신 DB에 둡니다.
5. auth_identities: 간편 로그인을 넣을 때를 대비해 제공자마다 계정 하나, 마지막 사용 시각을 둡니다.
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

# 기록에 저장된 이름을 종목 코드로 바꾸는 규칙입니다. formcheck/exercises.py의 _NAMES와 같습니다.
_KEY_FROM_NAME = """
  CASE btrim({column})
    WHEN '스쿼트' THEN 'squat' WHEN '백스쿼트' THEN 'squat' WHEN '맨몸 스쿼트' THEN 'squat'
    WHEN '데드리프트' THEN 'deadlift'
    WHEN '벤치프레스' THEN 'bench'
    WHEN '푸시업' THEN 'pushup'
    WHEN '런지' THEN 'lunge' WHEN '포워드 런지' THEN 'lunge'
    WHEN '힙 브리지' THEN 'bridge' WHEN '글루트 브리지' THEN 'bridge'
    WHEN '카프 레이즈' THEN 'calf'
  END
"""


def upgrade() -> None:
    op.execute(f"""
        CREATE TABLE exercises (
          key text PRIMARY KEY CHECK (key ~ '^[a-z_]{{2,30}}$'),
          name text NOT NULL UNIQUE,
          position integer NOT NULL CHECK (position >= 0)
        );
        INSERT INTO exercises (key, name, position) VALUES
          ('squat', '스쿼트', 0), ('deadlift', '데드리프트', 1), ('bench', '벤치프레스', 2),
          ('pushup', '푸시업', 3), ('lunge', '런지', 4), ('bridge', '힙 브리지', 5), ('calf', '카프 레이즈', 6);

        -- 기존 행의 이름으로 종목 코드를 채웁니다. 모르는 이름이 있으면 마이그레이션을 멈춰 데이터를 먼저 확인하게 합니다.
        ALTER TABLE workouts ADD COLUMN exercise_key text;
        UPDATE workouts SET exercise_key = {_KEY_FROM_NAME.format(column="exercise")};
        ALTER TABLE routine_items ADD COLUMN exercise_key text;
        UPDATE routine_items SET exercise_key = {_KEY_FROM_NAME.format(column="exercise")};
        DO $$
        BEGIN
          IF EXISTS (SELECT 1 FROM workouts WHERE exercise_key IS NULL)
             OR EXISTS (SELECT 1 FROM routine_items WHERE exercise_key IS NULL) THEN
            RAISE EXCEPTION '종목 코드로 바꿀 수 없는 이름이 있습니다. workouts와 routine_items의 exercise를 확인해주세요.';
          END IF;
        END $$;
        ALTER TABLE workouts ALTER COLUMN exercise_key SET NOT NULL,
          ADD CONSTRAINT workouts_exercise_key_fkey FOREIGN KEY (exercise_key) REFERENCES exercises(key) ON DELETE RESTRICT;
        ALTER TABLE routine_items ALTER COLUMN exercise_key SET NOT NULL,
          ADD CONSTRAINT routine_items_exercise_key_fkey FOREIGN KEY (exercise_key) REFERENCES exercises(key) ON DELETE RESTRICT;
        CREATE INDEX workouts_user_exercise_idx ON workouts (user_id, exercise_key);

        -- API가 하던 검사를 DB에도 겁니다. API를 거치지 않고 넣는 값도 막기 위해서입니다.
        ALTER TABLE workouts
          ADD CONSTRAINT workouts_exercise_length CHECK (char_length(exercise) BETWEEN 1 AND 40),
          ADD CONSTRAINT workouts_source_check CHECK (source IN ('영상 분석', '실시간 코칭')),
          ADD CONSTRAINT workouts_target_sets_check CHECK (target_sets BETWEEN 1 AND 20),
          ADD CONSTRAINT workouts_target_reps_check CHECK (target_reps BETWEEN 1 AND 100),
          ADD CONSTRAINT workouts_sets_check
            CHECK (jsonb_typeof(sets) = 'array' AND jsonb_array_length(sets) BETWEEN 1 AND 20);
        ALTER TABLE routines
          ADD CONSTRAINT routines_name_length CHECK (char_length(name) BETWEEN 1 AND 40),
          ADD CONSTRAINT routines_position_check CHECK (position >= 0);
        ALTER TABLE routine_items
          ADD CONSTRAINT routine_items_position_check CHECK (position >= 0),
          ADD CONSTRAINT routine_items_exercise_length CHECK (char_length(exercise) BETWEEN 1 AND 40);
        ALTER TABLE refresh_tokens
          ADD CONSTRAINT refresh_tokens_expiry_check CHECK (expires_at > created_at);

        -- 아이디 로그인은 가입 규칙(영문 소문자, 숫자, _로 4~20자)과 같은 아이디만 받습니다.
        -- 간편 로그인의 subject는 제공자가 주는 사용자 번호입니다.
        ALTER TABLE auth_identities
          ADD CONSTRAINT auth_identities_subject_check CHECK (
            (provider = 'password' AND subject ~ '^[a-z0-9_]{{4,20}}$')
            OR (provider <> 'password' AND char_length(subject) BETWEEN 1 AND 255)),
          -- 한 회원은 제공자마다 계정 하나만 연결합니다. 카카오 계정 두 개를 한 회원에 붙이지 못하게 합니다.
          ADD CONSTRAINT auth_identities_user_provider_key UNIQUE (user_id, provider),
          ADD COLUMN last_used_at timestamptz;

        -- 접근 토큰에 발급 당시 값을 넣고 요청마다 비교합니다. 값을 올리면 이전 접근 토큰이 바로 401이 됩니다.
        ALTER TABLE users ADD COLUMN session_version integer NOT NULL DEFAULT 0 CHECK (session_version >= 0);

        -- 보안 기록입니다. 비밀번호, 토큰, 아이디 원문은 넣지 않습니다. 탈퇴해도 기록은 남기고 회원 연결만 비웁니다.
        CREATE TABLE security_events (
          id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          occurred_at timestamptz NOT NULL DEFAULT now(),
          event text NOT NULL CHECK (event ~ '^[a-z_]{{2,40}}$'),
          severity text NOT NULL CHECK (severity IN ('info', 'warning')),
          user_id uuid REFERENCES users(id) ON DELETE SET NULL,
          username_tag text CHECK (username_tag ~ '^[0-9a-f]{{12}}$'),
          provider text CHECK (provider IN ('password', 'google', 'kakao', 'naver', 'apple')),
          ip inet
        );
        CREATE INDEX security_events_user_idx ON security_events (user_id, occurred_at);
        CREATE INDEX security_events_time_idx ON security_events (occurred_at);

        -- 로그인 실패 횟수입니다. 키는 서버 비밀 키로 만든 HMAC이라 DB만으로는 아이디를 알 수 없습니다.
        CREATE TABLE login_attempts (
          key_hash bytea PRIMARY KEY CHECK (octet_length(key_hash) = 32),
          failures integer NOT NULL CHECK (failures >= 0),
          last_attempt_at timestamptz NOT NULL
        );
    """)


def downgrade() -> None:
    op.execute("""
        DROP TABLE login_attempts;
        DROP TABLE security_events;
        ALTER TABLE users DROP COLUMN session_version;
        ALTER TABLE auth_identities
          DROP COLUMN last_used_at,
          DROP CONSTRAINT auth_identities_user_provider_key,
          DROP CONSTRAINT auth_identities_subject_check;
        ALTER TABLE refresh_tokens DROP CONSTRAINT refresh_tokens_expiry_check;
        ALTER TABLE routine_items
          DROP CONSTRAINT routine_items_exercise_length,
          DROP CONSTRAINT routine_items_position_check;
        ALTER TABLE routines
          DROP CONSTRAINT routines_position_check,
          DROP CONSTRAINT routines_name_length;
        ALTER TABLE workouts
          DROP CONSTRAINT workouts_sets_check,
          DROP CONSTRAINT workouts_target_reps_check,
          DROP CONSTRAINT workouts_target_sets_check,
          DROP CONSTRAINT workouts_source_check,
          DROP CONSTRAINT workouts_exercise_length;
        DROP INDEX workouts_user_exercise_idx;
        ALTER TABLE routine_items DROP COLUMN exercise_key;
        ALTER TABLE workouts DROP COLUMN exercise_key;
        DROP TABLE exercises;
    """)
