"""종목과 기록의 기구 검색을 지원하고 랭킹 참여 정보, 제출 기록과 신고를 분리합니다."""

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

# 복구할 수 있는 삭제 기록도 채웁니다. 검색 별칭과 관계없이 이 시점의 세트 표기만 변환합니다.
BACKFILL_WORKOUTS = """
    UPDATE workouts AS w SET equipment = ARRAY(
        SELECT DISTINCT codes.code
        FROM jsonb_array_elements(w.sets) AS s(item)
        JOIN (VALUES ('맨몸','bodyweight'), ('덤벨','dumbbell'), ('바벨','barbell'),
                     ('케틀벨','kettlebell'), ('머신','machine'), ('기타','other'))
             AS codes(label, code) ON codes.label = s.item->>'equipment'
        ORDER BY codes.code
    )
"""


def upgrade() -> None:
    """기구 열을 채운 뒤 검색 인덱스와 참조 순서에 맞춰 랭킹 테이블을 만듭니다."""
    # 종목에는 사용할 수 있는 기구를, 기록에는 실제 사용한 기구만 보관합니다.
    op.execute("""
        ALTER TABLE exercises ADD COLUMN equipment text[] NOT NULL DEFAULT '{}',
            ADD CONSTRAINT exercises_equipment_check CHECK (
                equipment <@ ARRAY['bodyweight','dumbbell','barbell','kettlebell','machine','other']);
        UPDATE exercises AS e SET equipment = v.codes::text[]
        FROM (VALUES
            ('squat','{bodyweight,barbell,dumbbell,kettlebell}'),
            ('deadlift','{barbell,dumbbell,kettlebell}'),
            ('bench','{barbell,dumbbell,machine}'),
            ('pushup','{bodyweight}'),
            ('lunge','{bodyweight,dumbbell,barbell,kettlebell}'),
            ('bridge','{bodyweight,barbell,dumbbell}'),
            ('calf','{bodyweight,dumbbell,machine}'),
            ('press','{barbell,dumbbell,kettlebell,machine}'),
            ('plank','{bodyweight}')
        ) AS v(key, codes) WHERE e.key = v.key;
        ALTER TABLE workouts ADD COLUMN equipment text[] NOT NULL DEFAULT '{}',
            ADD CONSTRAINT workouts_equipment_check CHECK (
                equipment <@ ARRAY['bodyweight','dumbbell','barbell','kettlebell','machine','other']);
    """)
    op.execute(BACKFILL_WORKOUTS)
    op.execute("CREATE INDEX workouts_equipment_idx ON workouts USING gin (equipment)")

    # 참여 동의는 기본적으로 꺼 두고 닉네임은 공개 목록에서 구분할 수 있게 합니다.
    op.execute("""
        CREATE TABLE profiles (
            user_id uuid PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            nickname text NOT NULL UNIQUE,
            sex text,
            ranking_opt_in boolean NOT NULL DEFAULT false,
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT profiles_nickname_check CHECK (char_length(nickname) BETWEEN 2 AND 12),
            CONSTRAINT profiles_sex_check CHECK (sex IN ('male','female'))
        );
    """)
    # 설정 변경이나 원본 기록 삭제로 순위가 달라지지 않도록 제출 당시 체중, 체급과 점수를 고정합니다.
    op.execute("""
        CREATE TABLE lift_entries (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id uuid NOT NULL REFERENCES profiles(user_id) ON DELETE CASCADE,
            workout_id uuid REFERENCES workouts(id) ON DELETE SET NULL,
            exercise_key text NOT NULL REFERENCES exercises(key) ON DELETE RESTRICT,
            load_kg numeric(6,2) NOT NULL,
            reps integer NOT NULL,
            body_weight_kg numeric(5,2) NOT NULL,
            weight_class text NOT NULL,
            dots numeric(7,2) NOT NULL,
            status text NOT NULL DEFAULT 'pending',
            submitted_at timestamptz NOT NULL DEFAULT now(),
            reviewed_at timestamptz,
            CONSTRAINT lift_entries_load_kg_check CHECK (load_kg > 0 AND load_kg <= 1000),
            CONSTRAINT lift_entries_reps_check CHECK (reps BETWEEN 1 AND 100),
            CONSTRAINT lift_entries_body_weight_kg_check CHECK (body_weight_kg BETWEEN 20 AND 300),
            CONSTRAINT lift_entries_weight_class_check CHECK (char_length(weight_class) BETWEEN 1 AND 20),
            CONSTRAINT lift_entries_dots_check CHECK (dots >= 0),
            CONSTRAINT lift_entries_status_check CHECK (status IN ('pending','accepted','review','rejected'))
        );
        CREATE INDEX lift_entries_user_submitted_idx ON lift_entries (user_id, submitted_at);
        CREATE INDEX lift_entries_ranking_idx ON lift_entries (exercise_key, weight_class, dots DESC)
            WHERE status = 'accepted';
        CREATE INDEX lift_entries_workout_idx ON lift_entries (workout_id);
    """)
    # 신고자 탈퇴 후에도 검토 근거가 남도록 신고자 연결만 비웁니다.
    op.execute("""
        CREATE TABLE entry_reports (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            entry_id uuid NOT NULL REFERENCES lift_entries(id) ON DELETE CASCADE,
            reporter_id uuid REFERENCES users(id) ON DELETE SET NULL,
            reason text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (entry_id, reporter_id),
            CONSTRAINT entry_reports_reason_check CHECK (char_length(reason) BETWEEN 1 AND 500)
        );
        CREATE INDEX entry_reports_reporter_idx ON entry_reports (reporter_id);
    """)


def downgrade() -> None:
    """참조하는 테이블부터 제거합니다. 원본 세트는 변경하지 않습니다."""
    op.execute("""
        DROP TABLE entry_reports;
        DROP TABLE lift_entries;
        DROP TABLE profiles;
        DROP INDEX workouts_equipment_idx;
        ALTER TABLE workouts DROP COLUMN equipment;
        ALTER TABLE exercises DROP COLUMN equipment;
    """)
