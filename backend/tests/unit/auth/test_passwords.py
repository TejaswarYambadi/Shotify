import inspect

import anyio.to_thread
import pytest

from app.modules.auth import passwords


async def test_hash_and_verify_roundtrip():
    hashed = await passwords.hash_password("correct horse battery")
    assert hashed.startswith("$argon2id$")
    assert "correct horse battery" not in hashed
    assert await passwords.verify_password("correct horse battery", hashed) is True
    assert await passwords.verify_password("wrong password!", hashed) is False


async def test_hash_is_salted():
    a = await passwords.hash_password("same-pass-1")
    b = await passwords.hash_password("same-pass-1")
    assert a != b


async def test_verify_malformed_hash_returns_false():
    assert await passwords.verify_password("whatever-123", "not-a-hash") is False


async def test_dummy_hash_is_precomputed_argon2id_and_rejects_guesses():
    assert isinstance(passwords.DUMMY_HASH, str)
    assert passwords.DUMMY_HASH.startswith("$argon2id$")
    assert await passwords.verify_password("password", passwords.DUMMY_HASH) is False


async def test_hash_and_verify_run_off_the_event_loop(monkeypatch):
    calls = []
    real = anyio.to_thread.run_sync

    async def spy(fn, *args, **kwargs):
        calls.append(fn)
        return await real(fn, *args, **kwargs)

    monkeypatch.setattr(anyio.to_thread, "run_sync", spy)
    hashed = await passwords.hash_password("off-loop-pass")
    await passwords.verify_password("off-loop-pass", hashed)
    assert len(calls) == 2


@pytest.mark.parametrize("fn", [passwords.hash_password, passwords.verify_password])
def test_public_functions_are_async(fn):
    assert inspect.iscoroutinefunction(fn)
