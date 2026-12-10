"""비밀번호를 scrypt로 해시하고 검증합니다.

저장 형식: scrypt$N$r$p$salt(base64url)$hash(base64url)
비용 값과 솔트를 해시 문자열에 함께 저장하므로, 비용 값을 올려도 기존 계정은 그대로 로그인할 수 있습니다.
"""

import base64
import hashlib
import hmac
import os
from functools import cache

# scrypt 비용 값입니다. N=2^15, r=8은 약 32MB 메모리를 써서 GPU 대입 공격 비용을 높입니다.
# 값을 바꿔도 해시 문자열에 저장된 값으로 기존 비밀번호를 검증할 수 있습니다.
_N, _R, _P = 2**15, 8, 1
_KEY_LENGTH = 64
# 계산에 필요한 메모리(128 * N * r = 32MB)보다 여유 있게 잡은 상한입니다. 저장된 값이 비정상적으로 크면 계산을 거부합니다.
_MAXMEM = 64 * 1024 * 1024


def _b64encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _b64decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int, length: int) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, maxmem=_MAXMEM, dklen=length)


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = _scrypt(password, salt, _N, _R, _P, _KEY_LENGTH)
    return "$".join(["scrypt", str(_N), str(_R), str(_P), _b64encode(salt), _b64encode(digest)])


def verify_password(password: str, stored: str) -> bool:
    """저장된 해시와 비교합니다. 형식이 깨진 값은 예외 대신 False로 처리합니다."""
    try:
        scheme, n, r, p, salt, digest = stored.split("$")
        if scheme != "scrypt" or not salt or not digest:
            return False
        expected = _b64decode(digest)
        actual = _scrypt(password, _b64decode(salt), int(n), int(r), int(p), len(expected))
    except ValueError:
        return False
    # 비교 시간이 일치한 글자 수에 따라 달라지지 않도록 상수 시간 비교를 씁니다.
    return hmac.compare_digest(actual, expected)


@cache
def _dummy_hash() -> str:
    return hash_password("dummy-password-for-timing")


def burn_password_check(password: str) -> bool:
    """없는 아이디로 로그인할 때도 같은 시간만큼 계산해, 응답 시간으로 아이디 존재 여부를 알 수 없게 합니다."""
    verify_password(password, _dummy_hash())
    return False
