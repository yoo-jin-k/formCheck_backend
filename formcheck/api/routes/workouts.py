"""로그인한 사용자의 캘린더 운동 기록을 만들고, 조회하고, 수정하고, 삭제합니다.

모든 쿼리에 user_id 조건을 넣어 다른 사용자의 기록에 접근할 수 없게 합니다.
지운 기록은 deleted_at만 채워 두고(0005) 목록, 조회, 수정에서 뺍니다. 같은 ID가 다시 와도 되살리지 않습니다.
"""

import base64
import json
import uuid
from datetime import UTC, date, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Query, Response
from sqlalchemy import func, select, tuple_, update
from sqlalchemy.dialects.postgresql import insert

from formcheck.api.deps import DbDep, UserIdDep
from formcheck.api.errors import HttpError
from formcheck.api.schemas.workouts import (
    SOURCE_BY_MODE, CreateWorkoutBody, Day, EquipmentFilter, SetChange, UpdateWorkoutBody,
    sets_to_json, video_refs_to_json,
)
from formcheck.api.time import iso_millis
from formcheck.db.models import Routine, Workout
from formcheck.equipment import summarize_equipment
from formcheck.exercises import exercise_key

router = APIRouter()


def require_exercise_key(name: str) -> str:
    """기록과 루틴 종목의 이름을 종목 코드로 바꿉니다. 목록에 없는 이름은 저장하지 않습니다."""
    key = exercise_key(name)
    if key is None:
        raise HttpError(400, "UNKNOWN_EXERCISE", "지원하지 않는 종목입니다. 앱을 최신 버전으로 업데이트해주세요.")
    return key


def _to_json(row: Workout) -> dict[str, Any]:
    """DB 행을 프론트의 기록 형식(camelCase)으로 바꿉니다."""
    return {
        "id": str(row.id),
        "day": row.day.isoformat(),
        "exercise": row.exercise,
        "exerciseKey": row.exercise_key,
        "recordMode": row.record_mode,
        "source": SOURCE_BY_MODE[row.record_mode],
        "videoRef": row.video_ref,
        "routineId": str(row.routine_id) if row.routine_id else None,
        "targetSets": row.target_sets,
        "targetReps": row.target_reps,
        "sets": row.sets,
        "setsVersion": row.sets_version,
        "createdAt": iso_millis(row.created_at),
        "updatedAt": iso_millis(row.updated_at),
    }


# 페이지 커서는 마지막 행의 정렬 키(날짜, 저장 시각 마이크로초, ID)입니다.
# 밀리초로 줄이면 같은 밀리초에 저장된 행을 건너뛸 수 있어 마이크로초까지 유지합니다.
def _encode_cursor(row: Workout) -> str:
    key = [row.day.isoformat(), row.created_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ"), str(row.id)]
    return base64.urlsafe_b64encode(json.dumps(key).encode()).rstrip(b"=").decode()


def _decode_cursor(cursor: str) -> tuple[date, datetime, uuid.UUID]:
    try:
        day, created_at, row_id = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
        return date.fromisoformat(day), datetime.fromisoformat(created_at), uuid.UUID(row_id)
    except (ValueError, TypeError):
        raise HttpError(400, "INVALID_CURSOR", "목록 위치 정보가 올바르지 않습니다.") from None


def _not_found() -> HttpError:
    return HttpError(404, "WORKOUT_NOT_FOUND", "운동 기록을 찾을 수 없습니다.")


def _workout_id(value: str) -> uuid.UUID:
    # 형식이 틀린 ID는 없는 기록과 같게 404로 응답합니다.
    try:
        return uuid.UUID(value)
    except ValueError:
        raise _not_found() from None


def _owned(user_id: uuid.UUID, workout_id: uuid.UUID, *, include_deleted: bool = False):
    query = select(Workout).where(Workout.id == workout_id, Workout.user_id == user_id)
    return query if include_deleted else query.where(Workout.deleted_at.is_(None))


@router.get("/workouts")
def list_workouts(
    user_id: UserIdDep,
    db: DbDep,
    equipment: EquipmentFilter,
    from_: Annotated[Day | None, Query(alias="from")] = None,
    to: Annotated[Day | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 500,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
):
    """날짜, 저장 시각 순으로 돌려줍니다.

    이전 세트 비교에 전체 기록이 필요하므로 클라이언트는 nextCursor가 null이 될 때까지 이어서 받습니다.
    """
    query = select(Workout).where(Workout.user_id == user_id, Workout.deleted_at.is_(None))
    if equipment:
        query = query.where(Workout.equipment.overlap(equipment))
    if from_:
        query = query.where(Workout.day >= date.fromisoformat(from_))
    if to:
        query = query.where(Workout.day <= date.fromisoformat(to))
    if cursor:
        query = query.where(tuple_(Workout.day, Workout.created_at, Workout.id) > tuple_(*_decode_cursor(cursor)))
    # 한 건을 더 읽어 다음 페이지가 있는지 확인합니다.
    rows = db.scalars(query.order_by(Workout.day, Workout.created_at, Workout.id).limit(limit + 1)).all()
    page = rows[:limit]
    return {
        "items": [_to_json(row) for row in page],
        "nextCursor": _encode_cursor(page[-1]) if len(rows) > limit else None,
    }


@router.get("/workouts/{workout_id}")
def get_workout(workout_id: str, user_id: UserIdDep, db: DbDep):
    row = db.scalar(_owned(user_id, _workout_id(workout_id)))
    if row is None:
        raise _not_found()
    return _to_json(row)


@router.post("/workouts", status_code=201)
def create_workout(body: CreateWorkoutBody, response: Response, user_id: UserIdDep, db: DbDep):
    """같은 ID를 다시 보내면(네트워크 재시도, 브라우저 기록 가져오기) 새로 만들지 않고 기존 기록을 200으로 돌려줍니다."""
    # 원본과 검색 요약을 같은 요청에서 만들어 재시도 시에도 한 행으로 저장합니다.
    sets = sets_to_json(body.sets)
    values: dict[str, Any] = {
        "user_id": user_id,
        "day": date.fromisoformat(body.day),
        "exercise": body.exercise,
        "exercise_key": require_exercise_key(body.exercise),
        "record_mode": body.recordMode,
        "video_ref": video_refs_to_json(body.videoRef),
        "target_sets": body.targetSets,
        "target_reps": body.targetReps,
        "sets": sets,
        "equipment": summarize_equipment(sets),
    }
    if body.id is not None:
        values["id"] = body.id
    # 휴대폰에 보관했다가 늦게 보내는 사이 루틴이 지워졌을 수 있습니다. 내 루틴이 아니면 연결 없이 저장해 기록을 잃지 않습니다.
    if body.routineId is not None:
        owned = db.scalar(select(Routine.id).where(Routine.id == body.routineId, Routine.user_id == user_id))
        values["routine_id"] = owned
    if body.createdAt is not None:
        values["created_at"] = body.createdAt
    created = db.scalar(
        insert(Workout).values(**values).on_conflict_do_nothing(index_elements=[Workout.id]).returning(Workout)
    )
    db.commit()
    if created is not None:
        return _to_json(created)
    existing = db.scalar(_owned(user_id, body.id, include_deleted=True))
    # 다른 사용자가 이미 쓰는 ID라면 그 기록의 존재 외에는 알려주지 않습니다.
    if existing is None:
        raise HttpError(409, "WORKOUT_ID_CONFLICT", "이미 사용 중인 기록 ID입니다.")
    # 다른 기기에서 지운 기록을 보내지 못했던 휴대폰이 다시 보낸 경우입니다. 되살리지 않고, 앱은 이 응답을 받으면 휴대폰에서도 지웁니다.
    if existing.deleted_at is not None:
        raise HttpError(410, "WORKOUT_DELETED", "이미 삭제한 운동 기록입니다.")
    response.status_code = 200
    return _to_json(existing)


def _merge_set(stored: dict[str, Any], change: SetChange) -> dict[str, Any]:
    """저장된 세트에 보낸 항목만 덮어씁니다."""
    values = change.model_dump(exclude_unset=True)
    merged = {**stored, **values}
    if "count" in values and values["count"] != stored["count"]:
        # 측정한 반복 수는 분석 결과라 고치지 않습니다. 측정하지 못했거나 직접 입력한 세트만 고칩니다.
        if stored["count"] is not None and not stored.get("manual"):
            raise HttpError(400, "COUNT_NOT_EDITABLE", "측정한 반복 수는 수정할 수 없습니다.")
        merged.pop("manual", None)
        if values["count"] is not None:
            merged["manual"] = True
    # 맨몸 세트에는 중량을 남기지 않습니다. 화면에서도 맨몸이면 중량 입력을 막습니다.
    if merged.get("equipment") == "맨몸":
        merged["loadKg"] = None
    return merged


@router.patch("/workouts/{workout_id}")
def update_workout(workout_id: str, body: UpdateWorkoutBody, user_id: UserIdDep, db: DbDep):
    """날짜와 세트별 장비, 중량, 측정하지 못한 세트의 반복 수를 바꿉니다. 동시에 수정되어도 한 요청씩 반영되도록 행을 잠급니다."""
    row_id = _workout_id(workout_id)
    current = db.scalar(_owned(user_id, row_id).with_for_update())
    if current is None:
        raise _not_found()
    changes: dict[str, Any] = {"updated_at": func.now()}
    if body.sets is not None:
        if len(body.sets) != len(current.sets):
            raise HttpError(400, "SET_COUNT_MISMATCH", "세트 수가 저장된 기록과 다릅니다.")
        sets = [_merge_set(stored, change) for stored, change in zip(current.sets, body.sets, strict=True)]
        # 일부 세트만 변경해도 나머지 기구가 빠지지 않도록 병합 후 계산합니다.
        changes.update(sets=sets, equipment=summarize_equipment(sets))
    # 생략하면 기존 참조를 유지하고 명시한 null이나 빈 목록만 비웁니다.
    if "videoRef" in body.model_fields_set:
        changes["video_ref"] = video_refs_to_json(body.videoRef)
    if body.day is not None:
        changes["day"] = date.fromisoformat(body.day)
    # 잠가 둔 행 객체를 RETURNING 결과로 덮어써 수정 시각까지 DB 값으로 돌려줍니다.
    updated = db.scalar(
        update(Workout).where(Workout.id == row_id, Workout.user_id == user_id).values(**changes)
        .returning(Workout).execution_options(populate_existing=True)
    )
    db.commit()
    return _to_json(updated)


@router.delete("/workouts/{workout_id}", status_code=204)
def delete_workout(workout_id: str, user_id: UserIdDep, db: DbDep):
    """지운 시각만 남깁니다. 실제 삭제는 30일 뒤 정리 명령(formcheck-cleanup)이 합니다."""
    result = db.execute(
        update(Workout)
        .where(Workout.id == _workout_id(workout_id), Workout.user_id == user_id, Workout.deleted_at.is_(None))
        .values(deleted_at=func.now(), updated_at=func.now())
    )
    if result.rowcount == 0:
        raise _not_found()
    db.commit()
    return Response(status_code=204)
