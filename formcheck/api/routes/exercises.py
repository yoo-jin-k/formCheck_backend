"""로그인한 회원에게 운동 선택에 사용할 종목 목록을 제공합니다."""

from fastapi import APIRouter
from sqlalchemy import select

from formcheck.api.deps import DbDep, UserIdDep
from formcheck.api.schemas.workouts import EquipmentFilter
from formcheck.db.models import Exercise

router = APIRouter()


@router.get("/exercises")
def list_exercises(user_id: UserIdDep, db: DbDep, equipment: EquipmentFilter):
    """사용 가능한 기구가 하나라도 겹치는 활성 종목을 앱 표시 순서로 돌려줍니다."""
    query = select(Exercise).where(Exercise.active.is_(True))
    if equipment:
        query = query.where(Exercise.equipment.overlap(equipment))
    return {
        "items": [
            {"key": row.key, "name": row.name, "judgesForm": row.judges_form, "equipment": row.equipment}
            for row in db.scalars(query.order_by(Exercise.position, Exercise.key))
        ]
    }
