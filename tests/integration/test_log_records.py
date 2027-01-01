"""Each record an application logs reaches the screen once.

Each case runs in a real process: logging is global to the process, and the handler click-extra
lends to the root logger for a run only shows there.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

APP = """
import json, os
from pyclifer import Response, app_group, get_logger

logger = get_logger("myapp")

@app_group(**json.loads(os.environ["APP_OPTIONS"]))
def cli():
    '''Test application.'''

@cli.on("config.loaded")
def check_config(ctx):
    logger.warning("from the handler")

@cli.command()
def show():
    '''Show something.'''
    logger.warning("from the command")
    return Response(success=True, message="done")

cli(prog_name="cli")
"""


@pytest.fixture
def config_file(tmp_path) -> Path:
    """A configuration file the application can read."""
    path = tmp_path / "given.toml"
    path.write_text("[cli]\n")
    return path


def _stderr(home: Path, args: list[str], **options: object) -> str:
    """Run the application and return what it wrote to stderr."""
    env = {key: value for key, value in os.environ.items() if key != "XDG_CONFIG_HOME"}
    env |= {"HOME": str(home), "APP_OPTIONS": json.dumps(options), "COLUMNS": "1000"}
    result = subprocess.run(  # noqa: S603 - fixed interpreter, code written in this file
        [sys.executable, "-I", "-c", APP, *args],
        capture_output=True,
        env=env,
        check=False,
        timeout=60,
    )
    stderr = result.stderr.decode()
    assert result.returncode == 0, stderr
    return stderr


class TestRecordPrintedOnce:
    """No record is printed a second time by the handler click-extra lends for a run."""

    @pytest.mark.parametrize(
        "before, after",
        [([], []), ([], ["-v", "INFO"]), (["-v", "WARNING"], [])],
        ids=["no-verbosity", "verbosity-after", "verbosity-before"],
    )
    def test_a_warning_while_a_given_file_is_read(self, tmp_path, config_file, before, after):
        args = [*before, "--config", str(config_file), *after, "show"]

        stderr = _stderr(tmp_path, args)

        assert stderr.count("from the handler") == 1, stderr
        assert stderr.count("from the command") == 1, stderr

    def test_a_warning_of_the_framework_on_a_broken_file(self, tmp_path):
        broken = tmp_path / "broken.toml"
        broken.write_text("[cli\n")

        stderr = _stderr(tmp_path, ["--config", str(broken), "--help"])

        assert stderr.count("Cannot read the configuration file") == 1, stderr

    @pytest.mark.parametrize("given", [True, False], ids=["given-file", "no-file"])
    def test_an_application_without_verbosity_option(self, tmp_path, config_file, given):
        args = ["--config", str(config_file), "show"] if given else ["show"]

        stderr = _stderr(tmp_path, args, add_verbosity_option=False)

        assert stderr.count("from the handler") == 1, stderr
        assert stderr.count("from the command") == 1, stderr

    def test_an_application_with_neither_verbosity_nor_config_option(self, tmp_path):
        stderr = _stderr(tmp_path, ["show"], add_verbosity_option=False, add_config_option=False)

        assert stderr.count("from the command") == 1, stderr
