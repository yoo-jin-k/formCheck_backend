"""운동 기록 요청의 입력 검증 규칙입니다.

프론트(src/workout-records.js)가 저장하는 기록 형식과 같은 구조를 검증합니다.
시간 값은 분석을 시작한 지점 기준 초이고, 각도 단위는 도입니다.

선택 항목 중 null을 허용하지 않는 것은 기본값만 None으로 두고 타입에는 None을 넣지 않았습니다.
보내지 않으면 통과하고, null을 직접 보내면 거부됩니다.
"""

import re
import uuid
from datetime import date
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, AwareDatetime, BaseModel, Field, StringConstraints, model_validator

_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")


def _check_day(value: str) -> str:
    # 달력에 없는 날짜(예: 2026-02-30)를 거부합니다. 시간대 변환이 없는 현지 운동 날짜입니다.
    if not _DAY.fullmatch(value):
        raise ValueError("날짜 형식은 YYYY-MM-DD입니다.")
    date.fromisoformat(value)
    return value


Day = Annotated[str, AfterValidator(_check_day)]


def _number(low: float, high: float):
    # 문자열 숫자("5")는 받지 않고, NaN과 무한대도 거부합니다.
    return Annotated[float, Field(strict=True, allow_inf_nan=False, ge=low, le=high)]


Seconds = _number(0, 24 * 60 * 60)
Angle = _number(0, 360)
# 중량은 화면 입력과 같은 0~1000kg 범위입니다. 입력하지 않은 경우 null입니다.
LoadKg = _number(0, 1000)
# 정규화 깊이는 기준 자세에서 내려간 거리를 어깨에서 발목까지 길이로 나눈 비율입니다. 실제 동작은 1을 넘지 않지만 측정 흔들림을 고려해 5까지 받습니다.
Depth = _number(0, 5)
# 상체 기울기는 어깨와 엉덩이를 이은 선이 수직선에서 기운 각도라 0~180도 범위입니다.
TorsoLean = _number(0, 180)
Assessment = Literal["within", "outside", "hold"]
EventKind = Literal["완료 반복", "판단 보류", "깊이 경고"]
Equipment = Literal["맨몸", "덤벨", "바벨", "케틀벨", "머신", "기타"]
Source = Literal["영상 분석", "실시간 코칭"]


def _int(low: int, high: int):
    return Annotated[int, Field(strict=True, ge=low, le=high)]


class Event(BaseModel):
    kind: EventKind
    start: Seconds
    end: Seconds | None = None
    peak: Seconds | None = None
    angle: Angle | None = None
    # 완료 반복의 자세 지표입니다. 측정하지 못한 값은 프론트가 보내지 않습니다.
    depth: Depth = None  # type: ignore[assignment]
    torsoLean: TorsoLean = None  # type: ignore[assignment]
    assessment: Assessment = None  # type: ignore[assignment]
    # 영상 분석의 완료 반복은 안내 문구가 없을 수 있습니다.
    message: Annotated[str, Field(max_length=500)] | None = None


class WorkoutSet(BaseModel):
    # 준비 상태에서 끝난 세트는 집계 불가(null)로 저장됩니다. 0회와 구분합니다.
    count: _int(0, 1000) | None
    events: Annotated[list[Event], Field(max_length=2000)] = []
    equipment: Equipment = None  # type: ignore[assignment]
    loadKg: LoadKg | None = None


def sets_to_json(sets: list[WorkoutSet]) -> list[dict[str, Any]]:
    """보낸 항목만 jsonb에 저장합니다. 보내지 않은 선택 항목을 null로 채우지 않아 프론트 형식을 그대로 유지합니다."""
    return [
        {**item.model_dump(exclude_unset=True), "events": [event.model_dump(exclude_unset=True) for event in item.events]}
        for item in sets
    ]


class CreateWorkoutBody(BaseModel):
    # 기존 브라우저 기록을 가져올 때 원래 ID와 저장 시각을 유지합니다. 같은 ID를 다시 보내면 중복 저장하지 않습니다.
    id: uuid.UUID = None  # type: ignore[assignment]
    createdAt: AwareDatetime = None  # type: ignore[assignment]
    day: Day
    exercise: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
    source: Source
    targetSets: _int(1, 20) | None = None
    targetReps: _int(1, 100) | None = None
    sets: Annotated[list[WorkoutSet], Field(min_length=1, max_length=20)]


class SetChange(BaseModel):
    equipment: Equipment = None  # type: ignore[assignment]
    loadKg: LoadKg | None = None


class UpdateWorkoutBody(BaseModel):
    """수정은 운동 날짜와 세트별 장비, 중량만 허용합니다. 반복 수와 관찰 이벤트는 분석 결과이므로 바꾸지 않습니다."""

    day: Day = None  # type: ignore[assignment]
    sets: Annotated[list[SetChange], Field(max_length=20)] = None  # type: ignore[assignment]

    @model_validator(mode="after")
    def _has_change(self):
        if self.day is None and self.sets is None:
            raise ValueError("수정할 항목이 없습니다.")
        return self
