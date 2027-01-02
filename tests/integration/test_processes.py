"""run_python() gives what a new interpreter would give, without paying the import each time."""

import os
import subprocess
from pathlib import Path

import pytest

from tests.integration.processes import run_python

forking = pytest.mark.skipif(not hasattr(os, "fork"), reason="the platform has no fork")

PARENT = "import os; print(os.getppid())"


def run(code: str, *args: str, **kwargs) -> tuple[int, str, str]:
    status, out, err = run_python(code, list(args), env=dict(os.environ), **kwargs)
    return status, out.decode(), err.decode()


@pytest.fixture(params=["fork", "real"])
def mode(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> str:
    if request.param == "real":
        monkeypatch.setenv("PYCLIFER_TEST_REAL_PROCESSES", "1")
    elif not hasattr(os, "fork"):
        pytest.skip("the platform has no fork")
    else:
        monkeypatch.delenv("PYCLIFER_TEST_REAL_PROCESSES", raising=False)
    return request.param


class TestRunPython:
    """The same behaviour is expected from a forked process and from a new interpreter."""

    def test_returns_the_status_and_both_streams(self, mode: str) -> None:
        code = "import sys; print(sys.argv[1:]); print('oops', file=sys.stderr); sys.exit(3)"

        assert run(code, "a", "b") == (3, "['a', 'b']\n", "oops\n")

    def test_a_message_given_to_exit_goes_to_stderr(self, mode: str) -> None:
        assert run("raise SystemExit('no way')") == (1, "", "no way\n")

    def test_an_uncaught_exception_shows_the_application_only(self, mode: str) -> None:
        status, _, err = run("raise RuntimeError('broken')")

        assert status == 1
        assert err.endswith("RuntimeError: broken\n")
        assert "fork_server" not in err

    def test_applies_the_environment_and_the_directory(self, mode: str, tmp_path: Path) -> None:
        code = "import os; print(os.environ['PROBE']); print(os.getcwd())"
        env = dict(os.environ, PROBE="yes")

        status, out, _ = run_python(code, [], env=env, cwd=tmp_path)

        assert (status, out.decode().split()) == (0, ["yes", str(tmp_path)])

    def test_a_run_leaves_nothing_to_the_next_one(self, mode: str) -> None:
        code = "import pyclifer; print(hasattr(pyclifer, 'seen')); pyclifer.seen = True"

        assert [run(code)[1], run(code)[1]] == ["False\n", "False\n"]

    def test_a_run_that_does_not_end_is_stopped(self, mode: str) -> None:
        with pytest.raises(subprocess.TimeoutExpired, match="timed out after 1 second"):
            run("import time; time.sleep(30)", timeout=1)


@forking
class TestForkServer:
    def test_runs_are_forked_from_one_process(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("PYCLIFER_TEST_REAL_PROCESSES", raising=False)

        first, second = run(PARENT)[1], run(PARENT)[1]

        assert first == second != f"{os.getpid()}\n"

    def test_real_processes_can_be_asked_for(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("PYCLIFER_TEST_REAL_PROCESSES", "1")

        assert run(PARENT)[1] == f"{os.getpid()}\n"
