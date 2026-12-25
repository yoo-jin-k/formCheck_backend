"""응답에 넣는 시각 형식입니다."""

from datetime import UTC, datetime


def iso_millis(value: datetime) -> str:
    """UTC ISO 문자열로 바꿉니다. 웹과 앱의 Date가 밀리초까지 다루므로 밀리초에서 자릅니다."""
    value = value.astimezone(UTC)
    return value.strftime("%Y-%m-%dT%H:%M:%S.") + f"{value.microsecond // 1000:03d}Z"
