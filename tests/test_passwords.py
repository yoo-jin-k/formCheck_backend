"""비밀번호 해시 형식과 검증을 확인합니다. DB 없이 실행됩니다."""

from formcheck.api.auth.passwords import hash_password, verify_password

# 미리 만들어 둔 해시입니다(비밀번호 stored-pass-1). 저장 형식이 바뀌어 기존 계정이 로그인하지 못하는 일을 막습니다.
STORED_HASH = (
    "scrypt$32768$8$1$bP3gOo3vlrooqcK6IR7NjA$"
    "mfFws72ZlFSqVFGciLeaUPH2_VRSwjGmDiw3nkn9yftUKmczbfGvndPLtz_aAzUngD2hegE48Alk7-1jOxiYvA"
)


def test_hash_verifies_only_the_original_password_and_never_contains_it():
    stored = hash_password("password123")
    assert stored.startswith("scrypt$")
    assert "password123" not in stored
    assert verify_password("password123", stored)
    assert not verify_password("password124", stored)


def test_same_password_produces_different_hashes_because_of_the_salt():
    assert hash_password("same-password") != hash_password("same-password")


def test_malformed_stored_hashes_are_rejected_instead_of_raising():
    assert not verify_password("anything", "not-a-hash")
    assert not verify_password("anything", "")
    assert not verify_password("anything", "scrypt$abc$8$1$salt$hash")


def test_hashes_saved_earlier_still_verify():
    assert verify_password("stored-pass-1", STORED_HASH)
    assert not verify_password("stored-pass-2", STORED_HASH)
