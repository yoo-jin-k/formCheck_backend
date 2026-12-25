"""루틴과 내 정보 설정 요청의 입력 검증 규칙입니다.

범위는 앱과 웹의 세트 설정 화면과 같습니다. 시간은 초, 무게는 kg입니다.
"""

import uuid
from datetime import date
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, Field, StringConstraints, ValidationInfo, field_validator

# 한 사용자가 둘 수 있는 루틴과 한 루틴에 넣을 수 있는 종목의 상한입니다. 화면에서 고르기 쉬운 정도로 잡았습니다.
MAX_ROUTINES = 50
MAX_ITEMS = 20


def _int(low: int, high: int):
    return Annotated[int, Field(strict=True, ge=low, le=high)]


RestSeconds = _int(0, 600)
LoadKg = Annotated[float, Field(strict=True, allow_inf_nan=False, ge=0, le=1000)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]


class RoutineItemBody(BaseModel):
    exercise: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
    targetSets: _int(1, 20)
    targetReps: _int(1, 100)
    # 비우면 내 정보 설정의 휴식 시간을 씁니다.
    restSeconds: RestSeconds | None = None
    # 비우면 지난 기록의 무게를 씁니다.
    loadKg: LoadKg | None = None


class RoutineBody(BaseModel):
    """루틴을 만들거나 통째로 바꿉니다. 종목의 순서는 목록 순서입니다."""

    # 휴대폰에서 정한 ID를 받아, 네트워크 재시도로 같은 루틴이 두 번 만들어지지 않게 합니다.
    id: uuid.UUID = None  # type: ignore[assignment]
    name: Name
    items: Annotated[list[RoutineItemBody], Field(min_length=1, max_length=MAX_ITEMS)]


class RoutineOrderBody(BaseModel):
    """루틴 목록의 새 순서입니다. 내 루틴 ID를 모두 한 번씩 보내야 합니다."""

    ids: Annotated[list[uuid.UUID], Field(max_length=MAX_ROUTINES)]


class BodyInfo(BaseModel):
    """설정과 프로필에서 신체 정보의 범위와 정밀도를 동일하게 검사합니다."""

    heightCm: Annotated[float, Field(strict=True, allow_inf_nan=False, ge=100, le=250)] | None = None
    bodyWeightKg: Annotated[float, Field(strict=True, allow_inf_nan=False, ge=20, le=300)] | None = None
    birthYear: _int(1900, 2100) | None = None

    @field_validator("heightCm", "bodyWeightKg")
    @classmethod
    def check_precision(cls, value: float | None, info: ValidationInfo) -> float | None:
        # DB가 초과 자릿수를 반올림해 원래 입력과 다른 값을 저장하지 않도록 합니다.
        places = 1 if info.field_name == "heightCm" else 2
        if value is not None and value != round(value, places):
            raise ValueError("허용된 소수 자릿수를 초과했습니다.")
        return value

    @field_validator("birthYear")
    @classmethod
    def check_birth_year(cls, value: int | None) -> int | None:
        # 연도가 바뀌어도 서버 재시작 없이 새 상한을 적용합니다.
        if value is not None and value > date.today().year:
            raise ValueError("출생 연도는 올해 이하여야 합니다.")
        return value


class SettingsBody(BodyInfo):
    """PUT은 내 정보 설정 전체를 교체합니다.

    키, 몸무게, 출생 연도를 생략하면 restSeconds처럼 null로 저장합니다.
    """

    restSeconds: RestSeconds | None = None
    voiceMode: Literal["off", "count", "full"] | None = None
    weightUnit: Literal["kg", "lb"] = "kg"
    # 휴대폰에서 설정을 바꾼 시각입니다. 서버에 이보다 나중 값이 있으면 그 값을 남깁니다.
    changedAt: AwareDatetime


class ProfilePatch(BodyInfo, extra="forbid"):
    """시각은 서버에서 정하고 요청에 포함된 항목만 변경합니다."""

    nickname: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=12)] | None = None
    sex: Literal["male", "female"] | None = None
    rankingOptIn: Annotated[bool, Field(strict=True)] = False
