"""계정, 로그인 수단, 리프레시 토큰, 운동 기록 테이블을 만듭니다.

사람(users)과 로그인 수단(auth_identities)을 나눠 이후 소셜 로그인을 같은 사람에게 연결할 수 있게 합니다.
"""

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE users (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          created_at timestamptz NOT NULL DEFAULT now()
        );

        -- provider는 로그인 수단입니다. password는 subject에 소문자 아이디를, 소셜 로그인은 제공자의 사용자 식별자를 저장합니다.
        CREATE TABLE auth_identities (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          provider text NOT NULL CHECK (provider IN ('password', 'google', 'kakao', 'naver')),
          subject text NOT NULL,
          password_hash text,
          created_at timestamptz NOT NULL DEFAULT now(),
          UNIQUE (provider, subject),
          CHECK (provider <> 'password' OR password_hash IS NOT NULL)
        );
        CREATE INDEX auth_identities_user_idx ON auth_identities (user_id);

        -- 리프레시 토큰은 원문 대신 SHA-256 해시만 저장합니다. family_id는 한 번의 로그인에서 이어진 토큰 묶음입니다.
        CREATE TABLE refresh_tokens (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          family_id uuid NOT NULL,
          token_hash bytea NOT NULL UNIQUE,
          expires_at timestamptz NOT NULL,
          revoked_at timestamptz,
          created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX refresh_tokens_family_idx ON refresh_tokens (family_id);
        CREATE INDEX refresh_tokens_user_idx ON refresh_tokens (user_id);

        -- 세트와 관찰 이벤트는 프론트의 기록 형식을 그대로 jsonb로 보관합니다. day는 사용자의 현지 운동 날짜입니다.
        CREATE TABLE workouts (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          day date NOT NULL,
          exercise text NOT NULL,
          source text NOT NULL,
          target_sets integer,
          target_reps integer,
          sets jsonb NOT NULL,
          created_at timestamptz NOT NULL DEFAULT now(),
          updated_at timestamptz NOT NULL DEFAULT now()
        );
        -- 목록 조회와 페이지 커서가 같은 정렬 순서를 쓰도록 맞춘 인덱스입니다.
        CREATE INDEX workouts_user_order_idx ON workouts (user_id, day, created_at, id);
    """)


def downgrade() -> None:
    op.execute("DROP TABLE workouts; DROP TABLE refresh_tokens; DROP TABLE auth_identities; DROP TABLE users;")
