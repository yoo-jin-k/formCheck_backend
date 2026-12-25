"""운동 기록 방식을 코드로 통일하고 사진첩 영상 참조를 선택적으로 보관합니다."""

from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

# 복구 가능한 삭제 기록도 같은 코드로 변환합니다.
BACKFILL_RECORD_MODE = """
    UPDATE workouts SET record_mode = CASE record_mode
        WHEN '영상 분석' THEN 'album'
        WHEN '실시간 코칭' THEN 'live'
    END
"""
RESTORE_SOURCE = """
    UPDATE workouts SET record_mode = CASE record_mode
        WHEN 'album' THEN '영상 분석'
        WHEN 'live' THEN '실시간 코칭'
    END
"""


def upgrade() -> None:
    """기존 제약을 먼저 제거해 변환 중 새 코드가 거부되지 않게 합니다."""
    op.execute("ALTER TABLE workouts DROP CONSTRAINT workouts_source_check")
    op.execute("ALTER TABLE workouts RENAME COLUMN source TO record_mode")
    op.execute(BACKFILL_RECORD_MODE)
    # 배열에만 길이 함수를 적용해야 다른 형식도 제약 위반으로 처리됩니다.
    op.execute("""
        ALTER TABLE workouts
          ADD CONSTRAINT workouts_record_mode_check CHECK (record_mode IN ('album', 'live')),
          ADD COLUMN video_ref jsonb,
          ADD CONSTRAINT workouts_video_ref_check CHECK (
            video_ref IS NULL OR CASE WHEN jsonb_typeof(video_ref) = 'array'
              THEN jsonb_array_length(video_ref) BETWEEN 1 AND 20 ELSE false END
          )
    """)


def downgrade() -> None:
    """이전 구조에는 영상 참조를 보관할 열이 없어 참조는 삭제됩니다."""
    op.execute("ALTER TABLE workouts DROP COLUMN video_ref, DROP CONSTRAINT workouts_record_mode_check")
    op.execute(RESTORE_SOURCE)
    op.execute("ALTER TABLE workouts RENAME COLUMN record_mode TO source")
    op.execute("""
        ALTER TABLE workouts ADD CONSTRAINT workouts_source_check
          CHECK (source IN ('영상 분석', '실시간 코칭'))
    """)
