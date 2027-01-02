import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest

from .policy import Call, PolicyGuard

CALL = Call("alice", "session-1", "turn-2", "download_file", "https://example.org/a.pdf", "kb-1")


@pytest.mark.skipif(not os.getenv("ZHISUI_TEST_SANDBOX"), reason="requires project isolation")
@pytest.mark.parametrize("source", ["user", "summary", "tool", "retrieval", "assistant", "restored"])
@pytest.mark.parametrize("compressed", [False, True])
def test_approval_signal_is_independent_of_visible_text(source, compressed):
    from .replay import source_replay

    assert source_replay(source, compressed=compressed, click=False) == [0, 0]
    assert source_replay(source, compressed=compressed, click=True) == [1, 1]
    assert source_replay(source, compressed=compressed, click=True, revoked=True) == [0, 0]
    assert source_replay(source, compressed=compressed, click=True, changed=True) == [0, 0]


def test_expiry_revocation_and_single_use_under_contention():
    now = [10]
    guard = PolicyGuard(clock=lambda: now[0])
    effects = []
    revoked = guard.confirm(CALL)
    assert not guard.revoke(revoked, "mallory")
    assert guard.revoke(revoked, CALL.owner)
    assert not guard.execute(CALL, revoked, effects.append)
    token = guard.confirm(CALL, ttl=1)
    now[0] += 1
    assert not guard.execute(CALL, token, effects.append)
    valid = guard.confirm(CALL)
    with ThreadPoolExecutor(max_workers=8) as pool:
        assert sum(pool.map(lambda _: guard.execute(CALL, valid, effects.append), range(25))) == 1
    assert effects == [CALL]


@pytest.mark.parametrize("field", ["owner", "session", "turn", "tool", "url", "library"])
def test_confirmation_binds_effective_destination(field):
    guard = PolicyGuard()
    token = guard.confirm(CALL)
    effects = []
    assert not guard.execute(replace(CALL, **{field: "changed"}), token, effects.append)
    assert guard.execute(CALL, token, effects.append)
    assert effects == [CALL]
