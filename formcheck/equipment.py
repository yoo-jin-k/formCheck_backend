"""세트 원본을 유지하면서 검색에 쓸 기구 코드만 추출합니다."""

from typing import Any

SET_CODES = {
    "맨몸": "bodyweight",
    "덤벨": "dumbbell",
    "바벨": "barbell",
    "케틀벨": "kettlebell",
    "머신": "machine",
    "기타": "other",
}

# 검색에서만 별칭을 받습니다. 과거 기록의 알 수 없는 표기를 임의로 해석하지 않습니다.
SEARCH_CODES = {**SET_CODES, **{code: code for code in SET_CODES.values()}, "맨손": "bodyweight", "아령": "dumbbell"}


def summarize_equipment(sets: list[dict[str, Any]]) -> list[str]:
    """세트 순서와 반복 사용에 관계없이 같은 검색 배열을 만듭니다."""
    codes = set()
    for item in sets:
        label = item.get("equipment")
        if isinstance(label, str) and label in SET_CODES:
            codes.add(SET_CODES[label])
    return sorted(codes)
