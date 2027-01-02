"""Import pyclifer once, then run each piece of code in a fork of this process.

Started by tests/integration/processes.py, one JSON request per line on stdin and one JSON
reply per line on stdout. Each fork behaves as `python -I -c code *args`, except that what
pyclifer and its dependencies do at import time happened here, once.
"""

import atexit
import base64
import json
import os
import signal
import sys
import tempfile
import types

import pyclifer  # noqa: F401 - imported for its cost to be paid once


def _execute(request: dict) -> int:
    """Run the code of a request as the __main__ module and return its exit status."""
    main = types.ModuleType("__main__")
    sys.modules["__main__"] = main
    sys.argv = ["-c", *request["args"]]
    try:
        exec(compile(request["code"], "<string>", "exec"), main.__dict__)  # noqa: S102
    except SystemExit as exc:
        if exc.code is None or isinstance(exc.code, int):
            return exc.code or 0
        print(exc.code, file=sys.stderr)
        return 1
    except BaseException:
        kind, error, trace = sys.exc_info()
        # Without this frame, the traceback shows the application only.
        sys.excepthook(kind, error.with_traceback(trace.tb_next), trace.tb_next)
        return 1
    return 0


def _child(request: dict, out: int, err: int, protocol: list[int]) -> None:
    """Take the streams, environment and directory of a request, run it and exit."""
    for descriptor in protocol:
        os.close(descriptor)
    os.dup2(out, 1)
    os.dup2(err, 2)
    os.environ.clear()
    os.environ.update(request["env"])
    os.chdir(request["cwd"])
    # Not handled: the signal ends a run that lasts too long.
    signal.alarm(request["timeout"])
    status = 1
    try:
        status = _execute(request)
        # What an interpreter runs when it ends, logging.shutdown() among it.
        atexit._run_exitfuncs()
    finally:
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(status)


def main() -> None:
    """Answer the requests until stdin is closed."""
    requests = os.fdopen(os.dup(0))
    replies = os.fdopen(os.dup(1), "w")
    null = os.open(os.devnull, os.O_RDWR)
    os.dup2(null, 0)
    os.dup2(null, 1)
    for line in requests:
        request = json.loads(line)
        with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
            pid = os.fork()
            if pid == 0:
                protocol = [requests.fileno(), replies.fileno()]
                _child(request, out.fileno(), err.fileno(), protocol)
            status = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
            out.seek(0)
            err.seek(0)
            reply = {
                "status": status,
                "out": base64.b64encode(out.read()).decode(),
                "err": base64.b64encode(err.read()).decode(),
            }
        replies.write(json.dumps(reply) + "\n")
        replies.flush()


if __name__ == "__main__":
    main()
