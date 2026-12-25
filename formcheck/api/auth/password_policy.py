"""새 비밀번호(가입, 비밀번호 변경)가 쉽게 추측되는지 검사합니다.

길이 규칙(8~128자)은 요청 스키마가 먼저 확인합니다. 여기서는 길이를 채웠어도 대입 공격 목록의 앞부분에
들어 있을 만한 비밀번호를 막습니다. 특수문자 섞기 같은 조합 규칙은 사용자가 외우기 어렵게 만들 뿐 효과가 작아
두지 않습니다(NIST SP 800-63B의 권고와 같은 방향).
로그인에서는 이 규칙을 다시 적용하지 않습니다. 규칙 이전에 만든 계정도 로그인한 뒤 비밀번호를 바꿀 수 있어야 하기 때문입니다.
"""

import re

# 유출 비밀번호 목록에서 자주 나오는 값과 한국어 자판에서 흔한 배열입니다. 소문자로 비교합니다.
_COMMON = frozenset("""
password password1 password12 password123 password1234 passw0rd p@ssw0rd p@ssword
12345678 123456789 1234567890 0123456789 87654321 987654321 9876543210 11111111 00000000
12341234 11223344 12121212 147258369 123123123 112233445 99999999 88888888 66666666
qwertyui qwerty12 qwerty123 qwerty1234 qwer1234 1234qwer qwerasdf asdfqwer qwe123qwe qweasdzxc
1q2w3e4r 1q2w3e4r5t q1w2e3r4 q1w2e3r4t5 1qaz2wsx zaq12wsx !qaz2wsx 1qazxsw2 asdf1234 asdfghjk
asdfasdf zxcvbnm1 zxcvbnma abcd1234 abc12345 a1234567 aa123456 a12345678 abcdefgh abcd12345
iloveyou iloveyou1 loveyou1 sunshine princess football baseball welcome1 welcome123 letmein1
admin123 administrator superman starwars dragon12 monkey123 trustno1 whatever master12
saranghae sarang123 gkswlsdl tkfkdgo1 dkssud12 formcheck formcheck1 formcheck123 squat123
""".split())

# 끝에 숫자나 기호만 붙인 경우(password2026!, qwerty99)도 같은 값으로 봅니다.
_COMMON_STEMS = frozenset({"password", "passw0rd", "qwerty", "qwer", "asdf", "iloveyou", "admin", "welcome",
                           "letmein", "formcheck", "abcd", "sunshine", "princess", "football", "baseball", "squat"})
_TRAILING = re.compile(r"[\d\W_]+$")


def _is_sequence(value: str) -> bool:
    """12345678, abcdefgh, 87654321처럼 한 칸씩 오르거나 내리는 글자만으로 된 값입니다."""
    steps = {ord(b) - ord(a) for a, b in zip(value, value[1:])}
    return steps in ({1}, {-1})


# 이유 코드별 문장입니다. 앱은 코드를 보고 자기 말투의 문장을 고르고, 웹은 이 문장을 그대로 보여 줍니다.
REASONS = {
    "pattern": "같은 글자를 반복하거나 차례대로 늘어놓은 비밀번호는 쓸 수 없습니다.",
    "username": "아이디가 들어간 비밀번호는 쓸 수 없습니다.",
    "common": "너무 흔한 비밀번호입니다. 다른 사람이 짐작하기 어려운 비밀번호를 입력해주세요.",
}


def password_problem(password: str, username: str | None) -> str | None:
    """문제가 있으면 이유 코드(REASONS의 키)를, 없으면 None을 돌려줍니다."""
    lowered = password.lower()
    # 서로 다른 글자가 3개 미만이면(aaaaaaaa, abababab) 몇 번 만에 맞힐 수 있습니다.
    if len(set(lowered)) < 3 or _is_sequence(lowered):
        return "pattern"
    if username and len(username) >= 4 and username.lower() in lowered:
        return "username"
    if lowered in _COMMON or _TRAILING.sub("", lowered) in _COMMON_STEMS:
        return "common"
    return None
