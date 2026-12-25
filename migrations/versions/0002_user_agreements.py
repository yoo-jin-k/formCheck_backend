"""가입할 때 동의한 약관의 버전과 시각을 저장합니다."""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        -- version은 동의 화면에 보여 준 약관의 시행일입니다. 약관이 바뀌어 다시 동의하면 행을 추가해 이전 동의도 남깁니다.
        CREATE TABLE user_agreements (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          kind text NOT NULL CHECK (kind IN ('terms', 'privacy')),
          version date NOT NULL,
          agreed_at timestamptz NOT NULL DEFAULT now(),
          UNIQUE (user_id, kind, version)
        );
    """)


def downgrade() -> None:
    op.execute("DROP TABLE user_agreements;")
