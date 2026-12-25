"""계정 요청의 입력 검증 규칙입니다."""

import re
from datetime import date
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, BeforeValidator, Field

_USERNAME = re.compile(r"[a-z0-9_]{4,20}")


def _normalize(value: object) -> object:
    # 아이디는 앞뒤 공백을 지우고 소문자로 다룹니다. 대소문자만 다른 아이디가 따로 가입되지 않게 하기 위해서입니다.
    return value.strip().lower() if isinstance(value, str) else value


def _check_username(value: str) -> str:
    if not _USERNAME.fullmatch(value):
        raise ValueError("아이디는 영문 소문자, 숫자, 밑줄로 4~20자입니다.")
    return value


NewUsername = Annotated[str, BeforeValidator(_normalize), AfterValidator(_check_username)]
# 비밀번호는 8자 이상입니다. 128자 상한은 지나치게 긴 입력으로 해시 계산을 오래 붙잡는 요청을 막습니다.
NewPassword = Annotated[str, Field(min_length=8, max_length=128)]


class Agreements(BaseModel):
    """가입 화면에서 동의한 약관의 시행일과 만 14세 이상 확인입니다."""

    terms: date
    privacy: date
    over14: Literal[True]


class SignupBody(BaseModel):
    username: NewUsername
    password: NewPassword
    # 앱에서는 필수이고 라우터가 검사합니다. 웹 가입 화면에는 아직 동의 항목이 없어 생략할 수 있습니다.
    agreements: Agreements | None = None


class LoginBody(BaseModel):
    """로그인에서는 길이 규칙을 다시 검사하지 않습니다.

    규칙 이전에 만든 계정(로컬 테스트 계정 포함)도 로그인할 수 있게 하기 위해서입니다.
    """

    username: Annotated[str, BeforeValidator(_normalize), Field(min_length=1, max_length=64)]
    password: Annotated[str, Field(min_length=1, max_length=128)]


class RefreshBody(BaseModel):
    """앱은 본문으로, 웹은 httpOnly 쿠키로 리프레시 토큰을 보냅니다. 웹은 본문 없이 요청합니다."""

    refreshToken: Annotated[str, Field(min_length=20, max_length=200)] | None = None


class ChangePasswordBody(BaseModel):
    """지금 비밀번호는 로그인처럼 길이 규칙을 다시 검사하지 않고, 새 비밀번호에만 가입 규칙을 적용합니다."""

    currentPassword: Annotated[str, Field(min_length=1, max_length=128)]
    newPassword: NewPassword


class DeleteAccountBody(BaseModel):
    password: Annotated[str, Field(min_length=1, max_length=128)]
