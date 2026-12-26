"""종목 코드와 기록에 쓰는 종목 이름의 대응표입니다.

DB의 exercises 테이블에는 코드와 대표 이름만 있고, 기록에 쓰는 여러 이름(맨몸 스쿼트, 백스쿼트, 예전 이름)은 여기서 코드로 바꿉니다.
종목을 추가할 때는 새 마이그레이션으로 exercises에 행을 넣고 이 표에도 이름을 추가합니다.
"""

# 코드별 대표 이름입니다. 순서는 exercises.position과 같습니다.
EXERCISES: dict[str, str] = {
    "squat": "스쿼트",
    "deadlift": "데드리프트",
    "bench": "벤치프레스",
    "pushup": "푸시업",
    "lunge": "런지",
    "bridge": "힙 브리지",
    "calf": "카프 레이즈",
    "press": "오버헤드 프레스",
    # 플랭크와 사이드 플랭크는 버티기 종목이므로 count와 target_reps에 시간을 초 단위로 담습니다.
    "plank": "플랭크",
    "jumpingjack": "점핑잭",
    "situp": "윗몸일으키기",
    "sideplank": "사이드 플랭크",
}

# 앱과 웹이 기록에 저장하는 이름입니다. 이름을 통일하기 전에 저장한 예전 이름도 받습니다.
_NAMES: dict[str, str] = {
    "스쿼트": "squat",
    "백스쿼트": "squat",
    "맨몸 스쿼트": "squat",
    "데드리프트": "deadlift",
    "벤치프레스": "bench",
    "푸시업": "pushup",
    "런지": "lunge",
    "포워드 런지": "lunge",
    "힙 브리지": "bridge",
    "글루트 브리지": "bridge",
    "카프 레이즈": "calf",
    "오버헤드 프레스": "press",
    "플랭크": "plank",
    "점핑잭": "jumpingjack",
    "윗몸일으키기": "situp",
    "사이드 플랭크": "sideplank",
}


def exercise_key(name: str) -> str | None:
    """기록의 종목 이름에 맞는 코드를 돌려줍니다. 목록에 없는 이름이면 None입니다."""
    return _NAMES.get(name.strip())
