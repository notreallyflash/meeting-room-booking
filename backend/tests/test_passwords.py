from app.auth.passwords import hash_password, needs_rehash, verify_password

PASSWORD = "a-long-test-password"


def test_hash_is_argon2id_and_does_not_contain_the_password() -> None:
    hashed = hash_password(PASSWORD)

    assert hashed.startswith("$argon2id$")
    assert PASSWORD not in hashed


def test_same_password_hashes_differently_each_time() -> None:
    assert hash_password(PASSWORD) != hash_password(PASSWORD)


def test_verify_accepts_the_right_password_only() -> None:
    hashed = hash_password(PASSWORD)

    assert verify_password(PASSWORD, hashed) is True
    assert verify_password(PASSWORD + "x", hashed) is False
    assert verify_password("", hashed) is False


def test_verify_rejects_a_malformed_hash_without_raising() -> None:
    assert verify_password(PASSWORD, "not-a-hash") is False
    assert verify_password(PASSWORD, PASSWORD) is False  # a plaintext value is never accepted


def test_fresh_hash_does_not_need_rehash() -> None:
    assert needs_rehash(hash_password(PASSWORD)) is False
