"""LocalSandbox must not return from run_command while anything it started can still write.

Regression for the slot-run audit race: an in-flight `spire db insert` (detached stdio, survived
the deadline SIGTERM by a few seconds) wrote a design into the DB *after* run_command returned
and the post-run audit had already scanned the slot.
"""
import time

import pytest

from rtlscout.agent_backend import RunLimits
from rtlscout.sandbox import LocalSandbox, SandboxSpec

# The straggler: detached stdio (does not hold our stdout/stderr pipes, like an opencode tool
# subprocess), shrugs off SIGTERM, and writes its marker only after run_command's deadline.
_STRAGGLER = '( trap "" TERM; sleep 2; echo late > marker.txt ) >/dev/null 2>&1 & '


def test_timeout_kill_reaps_the_whole_group(tmp_path):
    res = LocalSandbox().run_command(["bash", "-c", _STRAGGLER + "sleep 60"],
                                     SandboxSpec(workdir=tmp_path, limits=RunLimits(wall_clock_s=1)))
    assert res.timed_out and res.returncode == 124
    assert not (tmp_path / "marker.txt").exists()          # the audit's view at return time
    time.sleep(3)
    assert not (tmp_path / "marker.txt").exists()          # and nothing lands afterwards


def test_normal_exit_reaps_stragglers_too(tmp_path):
    res = LocalSandbox().run_command(["bash", "-c", _STRAGGLER + "true"],
                                     SandboxSpec(workdir=tmp_path, limits=RunLimits(wall_clock_s=30)))
    assert not res.timed_out and res.returncode == 0
    time.sleep(3)
    assert not (tmp_path / "marker.txt").exists()


def test_interrupt_still_kills_process_group(tmp_path, monkeypatch):
    """Cleanup is a finally invariant, not limited to normal/timeout returns."""
    import rtlscout.sandbox as sandbox_module
    killed = []

    class InterruptedProcess:
        pid = 1234

        def communicate(self, timeout=None):
            raise KeyboardInterrupt

        def wait(self, timeout=None):
            return 0

    monkeypatch.setattr(sandbox_module.subprocess, "Popen", lambda *a, **k: InterruptedProcess())
    monkeypatch.setattr(sandbox_module.os, "killpg", lambda pid, sig: killed.append((pid, sig)))
    with pytest.raises(KeyboardInterrupt):
        LocalSandbox().run_command(["ignored"], SandboxSpec(workdir=tmp_path))
    assert killed and killed[-1][0] == 1234
