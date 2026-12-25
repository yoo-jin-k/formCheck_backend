"""로그인한 사용자의 루틴과 내 정보 설정을 저장하고 돌려줍니다.

모든 쿼리에 user_id 조건을 넣어 다른 사용자의 루틴과 설정에 접근할 수 없게 합니다.
"""

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Response
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from formcheck.api.deps import DbDep, UserIdDep
from formcheck.api.errors import HttpError, unauthorized
from formcheck.api.routes.workouts import require_exercise_key
from formcheck.api.schemas.routines import MAX_ROUTINES, ProfilePatch, RoutineBody, RoutineOrderBody, SettingsBody
from formcheck.api.time import iso_millis
from formcheck.db.models import Profile, Routine, RoutineItem, User, UserSettings

router = APIRouter()


def _not_found() -> HttpError:
    return HttpError(404, "ROUTINE_NOT_FOUND", "루틴을 찾을 수 없습니다.")


def _name_taken() -> HttpError:
    return HttpError(409, "ROUTINE_NAME_TAKEN", "같은 이름의 루틴이 이미 있습니다.")


def _routine_id(value: str) -> uuid.UUID:
    # 형식이 틀린 ID는 없는 루틴과 같게 404로 응답합니다.
    try:
        return uuid.UUID(value)
    except ValueError:
        raise _not_found() from None


def _items(db: Session, routine_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[RoutineItem]]:
    rows = db.scalars(
        select(RoutineItem).where(RoutineItem.routine_id.in_(routine_ids)).order_by(RoutineItem.position)
    ).all()
    grouped: dict[uuid.UUID, list[RoutineItem]] = {routine_id: [] for routine_id in routine_ids}
    for row in rows:
        grouped[row.routine_id].append(row)
    return grouped


def _to_json(routine: Routine, items: list[RoutineItem]) -> dict[str, Any]:
    """DB 행을 앱의 루틴 형식(camelCase)으로 바꿉니다. 비어 있는 휴식과 무게는 null로 돌려줍니다."""
    return {
        "id": str(routine.id),
        "name": routine.name,
        "items": [
            {
                "exercise": item.exercise,
                "exerciseKey": item.exercise_key,
                "targetSets": item.target_sets,
                "targetReps": item.target_reps,
                "restSeconds": item.rest_seconds,
                "loadKg": float(item.load_kg) if item.load_kg is not None else None,
            }
            for item in items
        ],
        "createdAt": iso_millis(routine.created_at),
        "updatedAt": iso_millis(routine.updated_at),
    }


def _replace_items(db: Session, routine_id: uuid.UUID, body: RoutineBody) -> None:
    """종목을 모두 지우고 보낸 순서대로 다시 넣습니다. 종목은 수가 적어 부분 수정보다 통째로 바꾸는 편이 단순합니다."""
    # 모르는 종목이 하나라도 있으면 아무것도 바꾸지 않습니다.
    keys = [require_exercise_key(item.exercise) for item in body.items]
    db.execute(delete(RoutineItem).where(RoutineItem.routine_id == routine_id))
    for position, (item, key) in enumerate(zip(body.items, keys, strict=True)):
        db.add(RoutineItem(
            routine_id=routine_id, position=position, exercise=item.exercise, exercise_key=key,
            target_sets=item.targetSets, target_reps=item.targetReps,
            rest_seconds=item.restSeconds, load_kg=item.loadKg,
        ))


def _owned(user_id: uuid.UUID, routine_id: uuid.UUID):
    return select(Routine).where(Routine.id == routine_id, Routine.user_id == user_id)


def _commit_or_name_taken(db: Session) -> None:
    # 같은 이름은 (user_id, name) 유니크 제약이 막습니다. 동시에 두 요청이 와도 하나만 통과합니다.
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise _name_taken() from None


@router.get("/routines")
def list_routines(user_id: UserIdDep, db: DbDep):
    routines = db.scalars(
        select(Routine).where(Routine.user_id == user_id).order_by(Routine.position, Routine.created_at)
    ).all()
    items = _items(db, [routine.id for routine in routines])
    return {"items": [_to_json(routine, items[routine.id]) for routine in routines]}


@router.post("/routines", status_code=201)
def create_routine(body: RoutineBody, response: Response, user_id: UserIdDep, db: DbDep):
    """새 루틴은 목록 맨 아래에 둡니다. 같은 ID를 다시 보내면 새로 만들지 않고 기존 루틴을 200으로 돌려줍니다."""
    if body.id is not None:
        existing = db.scalar(_owned(user_id, body.id))
        if existing is not None:
            response.status_code = 200
            return _to_json(existing, _items(db, [existing.id])[existing.id])
    # 사용자별로 순서대로 처리해 개수 상한과 순서 번호가 동시 요청에도 어긋나지 않게 합니다.
    db.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(str(user_id), 0))))
    count = db.scalar(select(func.count()).select_from(Routine).where(Routine.user_id == user_id))
    if count >= MAX_ROUTINES:
        raise HttpError(400, "ROUTINE_LIMIT", f"루틴은 {MAX_ROUTINES}개까지 저장할 수 있습니다.")
    position = db.scalar(select(func.coalesce(func.max(Routine.position) + 1, 0)).where(Routine.user_id == user_id))
    values: dict[str, Any] = {"user_id": user_id, "name": body.name, "position": position}
    if body.id is not None:
        values["id"] = body.id
    try:
        routine = db.scalar(
            insert(Routine).values(**values).on_conflict_do_nothing(index_elements=[Routine.id]).returning(Routine)
        )
    except IntegrityError:
        db.rollback()
        raise _name_taken() from None
    if routine is None:
        # 다른 사용자가 이미 쓰는 ID입니다. 그 루틴의 존재 외에는 알려주지 않습니다.
        raise HttpError(409, "ROUTINE_ID_CONFLICT", "이미 사용 중인 루틴 ID입니다.")
    _replace_items(db, routine.id, body)
    _commit_or_name_taken(db)
    return _to_json(routine, _items(db, [routine.id])[routine.id])


@router.put("/routines/order")
def reorder_routines(body: RoutineOrderBody, user_id: UserIdDep, db: DbDep):
    """보낸 순서대로 목록 순서를 다시 매깁니다. 빠지거나 남의 ID가 섞이면 바꾸지 않습니다."""
    owned = set(db.scalars(select(Routine.id).where(Routine.user_id == user_id)).all())
    if len(body.ids) != len(set(body.ids)) or set(body.ids) != owned:
        raise HttpError(400, "ROUTINE_ORDER_MISMATCH", "루틴 목록이 바뀌었습니다. 새로 고친 뒤 다시 시도해주세요.")
    for position, routine_id in enumerate(body.ids):
        db.execute(update(Routine).where(Routine.id == routine_id, Routine.user_id == user_id).values(position=position))
    db.commit()
    return list_routines(user_id, db)


@router.put("/routines/{routine_id}")
def replace_routine(routine_id: str, body: RoutineBody, user_id: UserIdDep, db: DbDep):
    """이름과 종목을 통째로 바꿉니다. 목록 순서와 이 루틴으로 한 운동 기록의 연결은 그대로 둡니다."""
    row_id = _routine_id(routine_id)
    routine = db.scalar(_owned(user_id, row_id).with_for_update())
    if routine is None:
        raise _not_found()
    routine.name = body.name
    routine.updated_at = func.now()
    _replace_items(db, row_id, body)
    _commit_or_name_taken(db)
    db.refresh(routine)
    return _to_json(routine, _items(db, [row_id])[row_id])


@router.delete("/routines/{routine_id}", status_code=204)
def delete_routine(routine_id: str, user_id: UserIdDep, db: DbDep):
    """루틴과 종목을 지웁니다. 이 루틴으로 한 운동 기록은 남고 루틴 연결만 비워집니다."""
    result = db.execute(delete(Routine).where(Routine.id == _routine_id(routine_id), Routine.user_id == user_id))
    if result.rowcount == 0:
        raise _not_found()
    db.commit()
    return Response(status_code=204)


def _body_json(row: Profile | None) -> dict[str, Any]:
    """기존 설정 응답에서도 프로필과 같은 단위와 시각 형식을 사용합니다."""
    return {
        "heightCm": float(row.height_cm) if row and row.height_cm is not None else None,
        "bodyWeightKg": float(row.body_weight_kg) if row and row.body_weight_kg is not None else None,
        "bodyWeightAt": iso_millis(row.body_weight_at) if row and row.body_weight_at else None,
        "birthYear": row.birth_year if row else None,
    }


def _lock_owner(db: Session, user_id: uuid.UUID) -> None:
    # 두 API가 아직 없는 프로필을 동시에 생성할 수도 있어 항상 존재하는 회원 행부터 잠급니다.
    if db.scalar(select(User.id).where(User.id == user_id).with_for_update()) is None:
        raise unauthorized()


_BODY_FIELDS = {"heightCm": "height_cm", "bodyWeightKg": "body_weight_kg", "birthYear": "birth_year"}


def _save_body(db: Session, user_id: uuid.UUID, profile: Profile | None,
               values: dict[str, Any], changed_at: datetime) -> bool:
    """실제 신체 정보가 달라진 경우에만 프로필을 생성하거나 갱신합니다."""
    changes = {}
    for field, column in _BODY_FIELDS.items():
        if field not in values:
            continue
        value = values[field]
        # DB의 십진수와 비교할 때 부동소수점 오차로 입력 시각이 바뀌지 않도록 합니다.
        if value is not None and field != "birthYear":
            value = Decimal(str(value))
        if value != getattr(profile, column, None):
            changes[column] = value
    if not changes:
        return False
    if profile is None:
        profile = Profile(user_id=user_id)
        db.add(profile)
    for column, value in changes.items():
        setattr(profile, column, value)
    if "body_weight_kg" in changes:
        profile.body_weight_at = changed_at if profile.body_weight_kg is not None else None
    profile.updated_at = changed_at
    return True


@router.get("/me/settings")
def get_settings(user_id: UserIdDep, db: DbDep):
    """한 번의 조회로 같은 시점의 앱 설정과 신체 정보를 반환합니다."""
    row, profile = db.execute(
        select(UserSettings, Profile).select_from(User)
        .outerjoin(UserSettings, UserSettings.user_id == User.id)
        .outerjoin(Profile, Profile.user_id == User.id)
        .where(User.id == user_id)
    ).one()
    return {
        "restSeconds": row.rest_seconds if row else None,
        "voiceMode": row.voice_mode if row else None,
        "weightUnit": row.weight_unit if row else "kg",
        **_body_json(profile),
        "updatedAt": iso_millis(row.updated_at) if row else None,
    }


@router.put("/me/settings")
def put_settings(body: SettingsBody, user_id: UserIdDep, db: DbDep):
    """기존 앱의 전체 교체 요청은 설정과 신체 정보에 같은 시각 기준을 적용합니다."""
    _lock_owner(db, user_id)
    statement = insert(UserSettings).values(
        user_id=user_id, rest_seconds=body.restSeconds, voice_mode=body.voiceMode,
        weight_unit=body.weightUnit, updated_at=body.changedAt,
    )
    accepted = db.scalar(statement.on_conflict_do_update(
        index_elements=[UserSettings.user_id],
        set_={key: statement.excluded[key] for key in ("rest_seconds", "voice_mode", "weight_unit", "updated_at")},
        where=UserSettings.updated_at < statement.excluded.updated_at,
    ).returning(UserSettings.user_id))
    # 생략한 신체 정보도 비우는 기존 PUT 동작을 유지합니다.
    if accepted is not None:
        _save_body(db, user_id, db.get(Profile, user_id), body.model_dump(), body.changedAt)
    db.flush()
    result = get_settings(user_id, db)
    db.commit()
    return result


@router.get("/me/profile")
def get_profile(user_id: UserIdDep, db: DbDep):
    """미등록 회원도 빈 프로필을 조회할 수 있으며 조회만으로 행을 만들지 않습니다."""
    row = db.get(Profile, user_id)
    return {
        "nickname": row.nickname if row else None,
        "sex": row.sex if row else None,
        **_body_json(row),
        "rankingOptIn": row.ranking_opt_in if row else False,
        "updatedAt": iso_millis(row.updated_at) if row else None,
    }


@router.patch("/me/profile")
def patch_profile(body: ProfilePatch, user_id: UserIdDep, db: DbDep):
    """생략한 항목은 유지하고 기존 값과 합친 결과로 랭킹 참여 조건을 검사합니다."""
    _lock_owner(db, user_id)
    row = db.get(Profile, user_id)
    fields = body.model_fields_set
    nickname = body.nickname if "nickname" in fields else (row.nickname if row else None)
    ranking = body.rankingOptIn if "rankingOptIn" in fields else (row.ranking_opt_in if row else False)
    if ranking and nickname is None:
        raise HttpError(422, "NICKNAME_REQUIRED", "랭킹에 참여하려면 닉네임이 필요합니다.")

    now = datetime.now(UTC)
    sex = body.sex if "sex" in fields else (row.sex if row else None)
    current = (row.nickname, row.sex, row.ranking_opt_in) if row else (None, None, False)
    if (nickname, sex, ranking) != current:
        if row is None:
            row = Profile(user_id=user_id)
            db.add(row)
        row.nickname, row.sex, row.ranking_opt_in = nickname, sex, ranking
        row.updated_at = now

    try:
        if _save_body(db, user_id, row, body.model_dump(exclude_unset=True), now):
            # 이전 앱이 늦게 전송한 설정으로 새 신체 정보를 덮어쓰지 않도록 동기화 시각을 맞춥니다.
            statement = insert(UserSettings).values(user_id=user_id, updated_at=now)
            db.execute(statement.on_conflict_do_update(
                index_elements=[UserSettings.user_id], set_={"updated_at": now},
                where=UserSettings.updated_at < now,
            ))
        db.flush()
        result = get_profile(user_id, db)
        db.commit()
    except IntegrityError as error:
        # 다른 회원의 정보를 조회하지 않고 고유 제약으로 동시 등록까지 처리합니다.
        db.rollback()
        if error.orig.diag.constraint_name == "profiles_nickname_key":
            raise HttpError(409, "NICKNAME_TAKEN", "이미 사용 중인 닉네임입니다.") from None
        raise
    return result
