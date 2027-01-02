"""Run a test application in a process of its own.

Importing pyclifer takes about half a second, most of what a test starting a new interpreter
costs. Where the platform can fork, each run is forked from a process that has imported it.
Set PYCLIFER_TEST_REAL_PROCESSES=1 to start a new interpreter each time instead, as a test about
what happens at import time needs to.
"""

import atexit
import base64
import json
import os
import signal
import subprocess
import sys
from pathlib import Path

_SERVER = Path(__file__).with_name("fork_server.py")
_server: subprocess.Popen | None = None


def _stop_server() -> None:
    """Close the fork server, which ends when its input does."""
    if _server is not None and _server.poll() is None:
        _server.stdin.close()
        _server.wait(timeout=10)


def _running_server() -> subprocess.Popen:
    """Return the fork server of this test process, started on first use."""
    global _server
    if _server is None or _server.poll() is not None:
        _server = subprocess.Popen(  # noqa: S603 - fixed interpreter and script
            [sys.executable, "-I", str(_SERVER)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
    return _server


atexit.register(_stop_server)


def run_python(
    code: str,
    args: list[str],
    env: dict[str, str],
    cwd: Path | None = None,
    timeout: int = 60,
) -> tuple[int, bytes, bytes]:
    """Run code as `python -I -c code *args` would.

    Args:
        code: Source run as the __main__ module.
        args: Arguments of the program.
        env: Whole environment of the run.
        cwd: Directory of the run, the current one by default.
        timeout: Seconds after which the run is stopped.

    Returns:
        The exit status, stdout and stderr.

    Raises:
        subprocess.TimeoutExpired: When the run does not end in time.
        RuntimeError: When the fork server stopped.
    """
    if not hasattr(os, "fork") or os.environ.get("PYCLIFER_TEST_REAL_PROCESSES"):
        result = subprocess.run(  # noqa: S603 - fixed interpreter, code written in the tests
            [sys.executable, "-I", "-c", code, *args],
            capture_output=True,
            env=env,
            cwd=cwd,
            check=False,
            timeout=timeout,
        )
        return result.returncode, result.stdout, result.stderr
    request = {
        "code": code,
        "args": [str(arg) for arg in args],
        "env": env,
        "cwd": str(cwd or os.getcwd()),
        "timeout": timeout,
    }
    server = _running_server()
    server.stdin.write(json.dumps(request) + "\n")
    server.stdin.flush()
    line = server.stdout.readline()
    if not line:
        raise RuntimeError(f"The fork server stopped with status {server.wait()}.")
    reply = json.loads(line)
    if reply["status"] == -signal.SIGALRM:
        raise subprocess.TimeoutExpired(args, timeout)
    return reply["status"], base64.b64decode(reply["out"]), base64.b64decode(reply["err"])
