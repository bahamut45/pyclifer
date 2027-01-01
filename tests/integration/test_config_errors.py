"""Configuration files an application cannot use.

Each case runs in a real process and is judged on what reaches the screen: the file must be named,
and no traceback shown.
"""

import json
import os
import plistlib
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from importlib.metadata import version
from pathlib import Path

import pytest
import yaml

from pyclifer import ExitCode

APP = """
import json, os
from pyclifer import Response, app_group, option

@app_group(**json.loads(os.environ["APP_OPTIONS"]))
def cli():
    '''Test application.'''

@cli.command()
@option("--name", default="none")
def show(name):
    '''Show the value.'''
    return Response(success=True, message="ok", data={"name": name})

cli(prog_name="cli")
"""

# The same application without pyclifer, to tell what click-extra does on its own.
CLICK_EXTRA_APP = """
import click_extra

@click_extra.group()
def cli():
    '''Test application.'''

@cli.command()
@click_extra.option("--name", default="none")
def show(name):
    '''Show the value.'''
    click_extra.echo(name)

cli(prog_name="cli")
"""

GOOD = b'[cli.show]\nname = "good"\n'
LATIN1 = '[cli.show]\nname = "é"\n'.encode("latin-1")

policies = pytest.mark.parametrize("policy", ["error", "warn"])


@pytest.fixture
def home(tmp_path) -> Path:
    """An isolated home directory for the application."""
    return tmp_path / "home"


@pytest.fixture
def config_dir(home) -> Path:
    """The user configuration directory of the application, holding one good file."""
    directory = home / ".config" / "cli"
    directory.mkdir(parents=True)
    (directory / "a.toml").write_bytes(GOOD)
    return directory


def _latin1(path: Path) -> str:
    """Write a file that is not UTF-8 and return the cause the message must give."""
    path.write_bytes(LATIN1)
    return "not valid UTF-8"


def _forbidden(path: Path) -> str:
    """Write a file nobody may read and return the cause the message must give."""
    path.write_bytes(GOOD)
    path.chmod(0)
    if os.access(path, os.R_OK):
        pytest.skip("this user can read a file without the permission to")
    return "Permission denied"


unreadable = pytest.mark.parametrize("damage", [_latin1, _forbidden], ids=["latin-1", "no access"])


# A script tells a file to fix from a permission to fix by the exit code.
EXIT_CODES = {_latin1: ExitCode.INVALID_INPUT, _forbidden: ExitCode.PERMISSION_DENIED}


def _run(
    home: Path,
    args: list[str],
    policy: str | None = None,
    app: str = APP,
    cwd: Path | None = None,
    extra_env: dict[str, str] | None = None,
) -> tuple[int, str, str]:
    """Run the application and return its exit code, stdout and stderr."""
    options: dict[str, str] = {} if policy is None else {"config_errors": policy}
    env = {key: value for key, value in os.environ.items() if key != "XDG_CONFIG_HOME"}
    env |= {"HOME": str(home), "APP_OPTIONS": json.dumps(options), "COLUMNS": "1000"}
    env |= extra_env or {}
    result = subprocess.run(  # noqa: S603 - fixed interpreter, code written in this file
        [sys.executable, "-I", "-c", app, *args],
        capture_output=True,
        env=env,
        cwd=cwd,
        check=False,
        timeout=60,
    )
    return result.returncode, result.stdout.decode(), result.stderr.decode()


class TestReadableFile:
    """Checking the files first does not lose any of them."""

    @pytest.mark.parametrize(
        "name", ["my-file.toml", "b[1].toml", "b{1,2}.toml", "b (1)!.toml", "b*?.toml"]
    )
    def test_a_file_is_applied_whatever_its_name_holds(self, home, config_dir, name):
        (config_dir / "a.toml").rename(config_dir / name)

        code, stdout, stderr = _run(home, ["-o", "json", "show"])

        assert code == 0
        assert json.loads(stdout)["data"]["name"] == "good"
        assert stderr == ""


def _says(screen: str, text: str) -> bool:
    """Tell whether the screen shows a text, however an error panel wrapped it."""

    def bare(value: str) -> str:
        return "".join(char for char in value if char not in " \n│╭╮╰╯─")

    return bare(text) in bare(screen)


@unreadable
class TestUnreadableDiscoveredFile:
    """A file of the configuration folder that cannot be read."""

    @pytest.mark.parametrize("policy", [None, "error"], ids=["by default", "error"])
    def test_the_command_stops_and_names_the_file(self, home, config_dir, damage, policy):
        cause = damage(config_dir / "b.toml")

        code, stdout, stderr = _run(home, ["show"], policy)

        assert code == EXIT_CODES[damage]
        assert _says(stderr, str(config_dir / "b.toml"))
        assert _says(stderr, cause)
        assert "Traceback" not in stderr
        assert stdout == ""

    def test_warn_leaves_the_file_out_and_applies_the_others(self, home, config_dir, damage):
        cause = damage(config_dir / "b.toml")

        code, stdout, stderr = _run(home, ["-o", "json", "show"], "warn")

        assert code == 0
        assert json.loads(stdout)["data"]["name"] == "good"
        assert _says(stderr, str(config_dir / "b.toml"))
        assert _says(stderr, cause)
        assert stderr.count(str(config_dir / "b.toml")) == 1

    def test_warn_once_when_no_file_is_left(self, home, config_dir, damage):
        (config_dir / "a.toml").unlink()
        damage(config_dir / "b.toml")

        code, stdout, stderr = _run(home, ["-o", "json", "show"], "warn")

        assert code == 0
        assert json.loads(stdout)["data"]["name"] == "none"
        assert stderr.count(str(config_dir / "b.toml")) == 1

    def test_structured_output_carries_the_message(self, home, config_dir, damage):
        cause = damage(config_dir / "b.toml")

        code, stdout, stderr = _run(home, ["-o", "json", "show"])

        assert code == EXIT_CODES[damage]
        assert json.loads(stdout)["error_code"] == code
        message = json.loads(stdout)["message"]
        assert str(config_dir / "b.toml") in message
        assert cause in message
        assert "Traceback" not in stderr

    def test_a_bare_call_names_the_file_under_the_help(self, home, config_dir, damage):
        cause = damage(config_dir / "b.toml")

        code, stdout, stderr = _run(home, [])

        # On a bare call the help screen sets the exit code.
        assert code == 2
        assert "Usage:" in stdout
        assert _says(stderr, str(config_dir / "b.toml"))
        assert _says(stderr, cause)
        assert "Traceback" not in stderr


@unreadable
@policies
class TestUnreadableExplicitFile:
    """A file the user names with --config stops the command whatever the setting."""

    def test_the_command_stops_and_names_the_file(self, home, tmp_path, damage, policy):
        cause = damage(tmp_path / "given.toml")

        code, stdout, stderr = _run(
            home, ["--config", str(tmp_path / "given.toml"), "show"], policy
        )

        assert code == EXIT_CODES[damage]
        assert _says(stderr, str(tmp_path / "given.toml"))
        assert _says(stderr, cause)
        assert "Traceback" not in stderr
        assert stdout == ""

    def test_structured_output_carries_the_message(self, home, tmp_path, damage, policy):
        cause = damage(tmp_path / "given.toml")
        args = ["-o", "json", "--config", str(tmp_path / "given.toml"), "show"]

        code, stdout, stderr = _run(home, args, policy)

        assert code == EXIT_CODES[damage]
        assert cause in json.loads(stdout)["message"]
        assert "Traceback" not in stderr


class TestNamedByTheEnvironmentVariable:
    """A file named through CLI_CONFIG is named directly too, even with a tilde."""

    def test_the_command_stops(self, home):
        home.mkdir(exist_ok=True)
        cause = _latin1(home / "given.toml")

        code, _, stderr = _run(home, ["show"], "warn", extra_env={"CLI_CONFIG": "~/given.toml"})

        assert code == ExitCode.INVALID_INPUT
        assert _says(stderr, str(home / "given.toml"))
        assert _says(stderr, cause)


folders = pytest.mark.skipif(
    int(version("click-extra").split(".")[0]) < 10,
    reason="click-extra 9 refuses a folder given to --config",
)


@unreadable
@policies
@pytest.mark.parametrize(
    "value", ["*.toml", pytest.param("", marks=folders)], ids=["pattern", "folder"]
)
class TestSeveralFilesNamedByOneValue:
    """A pattern or a folder asks for the first usable file, as click-extra 10 does."""

    def test_the_next_readable_file_is_applied(self, home, tmp_path, damage, policy, value):
        given = tmp_path / "given"
        given.mkdir()
        cause = damage(given / "a.toml")
        (given / "b.toml").write_bytes(GOOD)

        code, stdout, stderr = _run(
            home, ["-o", "json", "--config", str(given / value), "show"], policy
        )

        assert code == 0
        assert json.loads(stdout)["data"]["name"] == "good"
        # Not counted: click-extra prints a warning logged while --config loads a second time.
        assert _says(stderr, str(given / "a.toml"))
        assert _says(stderr, cause)

    def test_no_readable_file_stops_the_command(self, home, tmp_path, damage, policy, value):
        given = tmp_path / "given"
        given.mkdir()
        cause = damage(given / "a.toml")

        code, stdout, stderr = _run(home, ["--config", str(given / value), "show"], policy)

        assert code == EXIT_CODES[damage]
        assert _says(stderr, str(given / "a.toml"))
        assert _says(stderr, cause)
        assert "WARNING" not in stderr
        assert stdout == ""


class TestSameFileAsClickExtra:
    """pyclifer does not change which file --config applies."""

    @pytest.mark.parametrize(
        "parts",
        [("{d}/a.toml", "{d}/b.toml"), ("{d}/b.toml", "{d}/a.toml"), ("b.toml", "a.toml")],
        ids=["full paths a|b", "full paths b|a", "names only b|a"],
    )
    def test_a_value_with_a_pipe(self, home, tmp_path, parts):
        for name in ("a", "b"):
            (tmp_path / f"{name}.toml").write_text(f'[cli.show]\nname = "{name}"\n')
        args = ["--config", "|".join(part.format(d=tmp_path) for part in parts), "show"]

        _, expected, _ = _run(home, args, app=CLICK_EXTRA_APP, cwd=tmp_path)
        code, stdout, _ = _run(home, ["-o", "json", *args], cwd=tmp_path)

        assert code == 0
        assert json.loads(stdout)["data"]["name"] == expected.strip()


# What macOS leaves beside a file copied to a foreign volume.
APPLE_DOUBLE = b"\x00\x05\x16\x07\x00\x02\x00\x00Mac OS X \xff\xfe"


@policies
class TestHiddenFile:
    """click-extra reads no hidden file, so pyclifer has nothing to say about one."""

    def test_the_discovery_leaves_it_out_without_a_word(self, home, config_dir, policy):
        (config_dir / "._a.toml").write_bytes(APPLE_DOUBLE)
        _forbidden(config_dir / ".local.toml")

        code, stdout, stderr = _run(home, ["-o", "json", "show"], policy)

        assert code == 0
        assert json.loads(stdout)["data"]["name"] == "good"
        assert stderr == ""

    def test_debug_verbosity_says_it_is_ignored(self, home, config_dir, policy):
        (config_dir / "._a.toml").write_bytes(APPLE_DOUBLE)

        code, _, stderr = _run(home, ["-v", "DEBUG", "-o", "json", "show"], policy)

        assert code == 0
        assert _says(stderr, f"Ignoring configuration file {config_dir / '._a.toml'}")

    def test_a_folder_holding_hidden_files_only_is_left_alone(self, home, config_dir, policy):
        (config_dir / "a.toml").unlink()
        (config_dir / "._a.toml").write_bytes(APPLE_DOUBLE)

        code, stdout, stderr = _run(home, ["-o", "json", "show"], policy)

        assert code == 0
        assert json.loads(stdout)["data"]["name"] == "none"
        assert stderr == ""

    @pytest.mark.parametrize(
        "value", ["*.toml", pytest.param("", marks=folders)], ids=["pattern", "folder"]
    )
    def test_a_pattern_or_a_folder_says_nothing_about_it(self, home, config_dir, policy, value):
        (config_dir / "._a.toml").write_bytes(APPLE_DOUBLE)

        args = ["-o", "json", "--config", str(config_dir / value), "show"]
        code, stdout, stderr = _run(home, args, policy)

        assert code == 0
        assert json.loads(stdout)["data"]["name"] == "good"
        assert "WARNING" not in stderr
        assert "._a.toml" not in stderr


_GOOD_SECTION = {"cli": {"show": {"name": "good"}}}

VALID_FILES = {
    "a.toml": GOOD,
    "a.yaml": b"cli:\n  show:\n    name: good\n",
    "a.json": b'{"cli": {"show": {"name": "good"}}}',
    "a.jsonc": b'// comment\n{"cli": {"show": {"name": "good"}}}',
    "a.ini": b"[cli.show]\nname = good\n",
    "a.xml": b"<cli><show><name>good</name></show></cli>",
    "pyproject.toml": b'[tool.cli.show]\nname = "good"\n',
    "a.plist": plistlib.dumps(_GOOD_SECTION),
    "b.plist": plistlib.dumps(_GOOD_SECTION, fmt=plistlib.FMT_BINARY),
}

# Content and the format the message must name.
MALFORMED_FILES = {
    "b.toml": (b'[cli.show\nname = "x"\n', "TOML"),
    "b.yaml": (b"cli:\n  show: [unclosed\n", "YAML"),
    "b.json": (b'{"cli": ', "JSON"),
    "b.ini": (b"no section here\n", "INI"),
    "b.xml": (b"<cli><show></cli>", "XML"),
    # Readable, but the root is not a table.
    "list.json": (b"[1, 2]", "JSON"),
    "text.yaml": (b"just text\n", "YAML"),
}

malformed = pytest.mark.parametrize("name", list(MALFORMED_FILES))


def _write_malformed(directory: Path, name: str) -> str:
    """Write a malformed file and return the cause the message must give."""
    content, file_format = MALFORMED_FILES[name]
    (directory / name).write_bytes(content)
    return f"not a valid {file_format} configuration"


class TestValidFile:
    """Checking the content of the files does not reject a good one."""

    @pytest.mark.parametrize("name", list(VALID_FILES))
    @pytest.mark.parametrize("explicit", [False, True], ids=["discovered", "--config"])
    def test_it_is_applied_without_a_word(self, home, config_dir, name, explicit):
        (config_dir / "a.toml").unlink()
        (config_dir / name).write_bytes(VALID_FILES[name])
        args = ["--config", str(config_dir / name)] if explicit else []

        code, stdout, stderr = _run(home, ["-o", "json", *args, "show"])

        assert code == 0
        assert json.loads(stdout)["data"]["name"] == "good"
        assert "Cannot read" not in stderr

    @pytest.mark.parametrize(
        ("name", "content"),
        [("b.toml", b""), ("b.toml", b"# nothing\n"), ("b.json", b"{}"), ("b.yaml", b"")],
        ids=["blank", "comment only", "empty object", "blank yaml"],
    )
    def test_a_file_holding_nothing_is_left_alone(self, home, config_dir, name, content):
        (config_dir / name).write_bytes(content)

        code, stdout, stderr = _run(home, ["-o", "json", "show"])

        assert code == 0
        assert json.loads(stdout)["data"]["name"] == "good"
        assert stderr == ""


@malformed
class TestMalformedFile:
    """A file that no format of its name can read is named."""

    def test_the_discovery_stops_by_default(self, home, config_dir, name):
        cause = _write_malformed(config_dir, name)

        code, stdout, stderr = _run(home, ["show"])

        assert code == ExitCode.INVALID_INPUT
        assert _says(stderr, str(config_dir / name))
        assert _says(stderr, cause)
        assert "Traceback" not in stderr
        assert stdout == ""

    def test_warn_leaves_it_out(self, home, config_dir, name):
        cause = _write_malformed(config_dir, name)

        code, stdout, stderr = _run(home, ["-o", "json", "show"], "warn")

        assert code == 0
        assert json.loads(stdout)["data"]["name"] == "good"
        assert stderr.count(str(config_dir / name)) == 1
        assert _says(stderr, cause)

    def test_a_named_file_stops_with_a_structured_answer(self, home, config_dir, name):
        cause = _write_malformed(config_dir, name)
        args = ["-o", "json", "--config", str(config_dir / name), "show"]

        code, stdout, stderr = _run(home, args, "warn")

        assert code == ExitCode.INVALID_INPUT
        assert cause in json.loads(stdout)["message"]
        assert "Traceback" not in stderr

    def test_a_pattern_takes_the_next_file(self, home, tmp_path, name):
        given = tmp_path / "given"
        given.mkdir()
        cause = _write_malformed(given, name)
        extension = name.split(".")[1]
        (given / f"z.{extension}").write_bytes(VALID_FILES[f"a.{extension}"])
        args = ["-o", "json", "--config", str(given / f"*.{extension}"), "show"]

        code, stdout, stderr = _run(home, args)

        assert code == 0
        assert json.loads(stdout)["data"]["name"] == "good"
        assert _says(stderr, str(given / name))
        assert _says(stderr, cause)


class TestSettingValue:
    """config_errors accepts two values only."""

    def test_another_value_is_refused_with_the_expected_ones(self, home):
        code, _, stderr = _run(home, ["show"], "ignore")

        assert code != 0
        assert "config_errors must be 'error' or 'warn', got 'ignore'" in stderr


# A group inside the application, and an option that takes several values.
SHAPE_APP = """
import json, os
from pyclifer import Response, app_group, option

@app_group(**json.loads(os.environ["APP_OPTIONS"]))
def cli():
    '''Test application.'''

@cli.group()
def sub():
    '''Subgroup.'''

@sub.command()
@option("--size", default="small")
def deep(size):
    '''Show the size.'''
    return Response(success=True, message="ok", data={"size": size})

@cli.command()
@option("--name", default="none")
@option("--tag", multiple=True)
@option("--pair", nargs=2, type=str)
@option("--many", nargs=2, type=str, multiple=True)
def show(name, tag, pair, many):
    '''Show the values.'''
    data = {"name": name, "tag": list(tag)}
    data |= {"pair": list(pair)} if pair else {}
    data |= {"many": [list(item) for item in many]} if many else {}
    return Response(success=True, message="ok", data=data)

cli(prog_name="cli")
"""

SHOW = ["-o", "json", "show"]
DEEP = ["-o", "json", "sub", "deep"]

TAG_LIST = "cli.show.tag expects a list"
PAIR = "cli.show.pair expects a list of 2 values"
GROUPS = "cli.show.many expects a list of lists of 2 values"

# File name, content, command concerned, what the message says.
SHAPES = {
    "app section": ("b.toml", 'cli = "x"\n', SHOW, "cli expects a table"),
    "command section": ("b.toml", '[cli]\nshow = "x"\n', SHOW, "cli.show expects a table"),
    "group section": ("b.toml", '[cli]\nsub = "x"\n', DEEP, "cli.sub expects a table"),
    "nested section": ("b.toml", '[cli.sub]\ndeep = ["x"]\n', DEEP, "cli.sub.deep expects a table"),
    "toml scalar": ("b.toml", '[cli.show]\ntag = "solo"\n', SHOW, "cli.show.tag expects a list"),
    "toml table": ("b.toml", '[cli.show.tag]\nk = "v"\n', SHOW, "cli.show.tag expects a list"),
    "yaml scalar": (
        "b.yaml",
        "cli:\n  show:\n    tag: solo\n",
        SHOW,
        "cli.show.tag expects a list",
    ),
    "json scalar": (
        "b.json",
        '{"cli": {"show": {"tag": 5}}}',
        SHOW,
        "cli.show.tag expects a list",
    ),
    "ini scalar": ("b.ini", "[cli.show]\ntag = solo\n", SHOW, "cli.show.tag expects a list"),
    "dotted value": ("b.toml", '[cli]\n"show.tag" = "solo"\n', SHOW, TAG_LIST),
    "dotted from the top": ("b.toml", '"cli.show.tag" = "solo"\n', SHOW, TAG_LIST),
    "dotted section": ("b.toml", '[cli]\n"sub.deep" = "x"\n', DEEP, "cli.sub.deep expects a table"),
    "dotted group": ("b.yaml", "cli.sub: x\n", DEEP, "cli.sub expects a table"),
    "too few values": ("b.toml", '[cli.show]\npair = "ab"\n', SHOW, PAIR),
    "too many values": ("b.toml", '[cli.show]\npair = ["a", "b", "c"]\n', SHOW, PAIR),
    "not values": ("b.toml", "[cli.show]\npair = 5\n", SHOW, PAIR),
    "empty text": ("b.toml", '[cli.show]\npair = ""\n', SHOW, PAIR),
    "empty values": ("b.toml", "[cli.show]\npair = []\n", SHOW, PAIR),
    "table of values": ("b.toml", "[cli.show.pair]\nk = 1\nl = 2\n", SHOW, PAIR),
    "ini values": ("b.ini", "[cli.show]\npair = ab\n", SHOW, PAIR),
    "flat groups": ("b.toml", '[cli.show]\nmany = ["a", "b"]\n', SHOW, GROUPS),
    "short group": ("b.toml", '[cli.show]\nmany = [["a"]]\n', SHOW, GROUPS),
}
shapes = pytest.mark.parametrize("shape", SHAPES.values(), ids=SHAPES.keys())
strictness = pytest.mark.parametrize("strict", [False, True], ids=["by default", "strict"])


def _run_shape(
    home: Path, args: list[str], policy: str = "error", strict: bool = False
) -> tuple[int, str, str]:
    options = {"config_errors": policy, "config_strict": strict}
    return _run(home, args, app=SHAPE_APP, extra_env={"APP_OPTIONS": json.dumps(options)})


def _other(command: list[str]) -> list[str]:
    """Return a command that does not read the wrong section."""
    return SHOW if command == DEEP else DEEP


@shapes
class TestWrongShape:
    """A section or a value that does not have the shape the application expects."""

    @strictness
    def test_the_command_concerned_stops_and_names_the_key(self, home, config_dir, shape, strict):
        name, content, command, message = shape
        (config_dir / name).write_text(content)

        code, stdout, stderr = _run_shape(home, command, strict=strict)

        assert code == ExitCode.INVALID_INPUT
        assert "Traceback" not in stderr
        assert _says(stderr, f"{config_dir / name}: {message}.")
        assert json.loads(stdout)["success"] is False

    def test_another_command_runs_by_default(self, home, config_dir, shape):
        name, content, command, _ = shape
        (config_dir / name).write_text(content)
        # "cli expects a table" concerns every command of the application.
        if content.startswith("cli = "):
            pytest.skip("the whole application reads this section")

        code, stdout, stderr = _run_shape(home, _other(command))

        assert (code, stderr) == (0, "")
        assert json.loads(stdout)["success"] is True

    def test_strict_stops_every_command(self, home, config_dir, shape):
        name, content, command, message = shape
        (config_dir / name).write_text(content)

        code, _, stderr = _run_shape(home, _other(command), strict=True)

        assert code == ExitCode.INVALID_INPUT
        assert _says(stderr, message)

    @strictness
    def test_warn_keeps_the_good_values(self, home, config_dir, shape, strict):
        name, content, command, message = shape
        (config_dir / "a.toml").write_text(
            '[cli.show]\nname = "good"\n[cli.sub.deep]\nsize = "xl"\n'
        )
        (config_dir / name).write_text(content)

        code, stdout, stderr = _run_shape(home, command, policy="warn", strict=strict)

        assert code == 0
        assert _says(stderr, f"{config_dir / name}: {message}.")
        expected = {"size": "xl"} if command == DEEP else {"name": "good", "tag": []}
        assert json.loads(stdout)["data"] == expected


class TestWrongShapeNeighbours:
    """What a wrong shape must not prevent."""

    @pytest.mark.parametrize("args", [[], ["show", "--help"], ["sub", "--help"]])
    def test_help_stays_available(self, home, config_dir, args):
        (config_dir / "b.toml").write_text('[cli]\nsub = "x"\n[cli.show]\ntag = "solo"\n')

        code, stdout, stderr = _run_shape(home, args)

        assert code == (2 if not args else 0)
        assert "Usage:" in stdout + stderr
        assert "Traceback" not in stderr

    def test_a_value_given_on_the_command_line_is_used(self, home, config_dir):
        (config_dir / "b.toml").write_text('[cli.show]\ntag = "solo"\n')

        code, stdout, _ = _run_shape(home, [*SHOW, "--tag", "z"])

        assert code == 0
        assert json.loads(stdout)["data"]["tag"] == ["z"]

    @pytest.mark.parametrize(
        "content",
        ['[cli]\nshow = ""\n', "[cli.show]\ntag = []\n", '[other]\nshow = "x"\n'],
        ids=["blank section", "empty list", "another application"],
    )
    def test_nothing_is_reported(self, home, config_dir, content):
        (config_dir / "b.toml").write_text(content)

        code, stdout, stderr = _run_shape(home, SHOW, strict=True)

        assert (code, stderr) == (0, "")
        assert json.loads(stdout)["data"] == {"name": "good", "tag": []}

    @pytest.mark.parametrize(
        ("name", "content", "expected"),
        [
            ("b.toml", '[cli.show]\npair = "a b"\n', {"pair": ["a", "b"]}),
            ("b.toml", '[cli.show]\npair = ["a", "b"]\n', {"pair": ["a", "b"]}),
            ("b.ini", "[cli.show]\npair = a b\n", {"pair": ["a", "b"]}),
            ("b.toml", '[cli.show]\nmany = [["a", "b"]]\n', {"many": [["a", "b"]]}),
            ("b.toml", '[cli]\n"show.tag" = ["x"]\n', {"tag": ["x"]}),
            ("b.toml", '"cli.show.tag" = ["x"]\n', {"tag": ["x"]}),
        ],
        ids=["text", "list", "ini text", "groups", "dotted", "dotted from the top"],
    )
    def test_a_value_click_accepts_is_applied(self, home, config_dir, name, content, expected):
        (config_dir / name).write_text(content)

        code, stdout, stderr = _run_shape(home, SHOW, strict=True)

        assert (code, stderr) == (0, "")
        assert json.loads(stdout)["data"] == {"name": "good", "tag": []} | expected

    def test_an_ini_file_wrong_for_another_reason_keeps_its_message(self, home, config_dir):
        (config_dir / "b.ini").write_text("[cli.show]\nname\n")

        code, _, stderr = _run_shape(home, SHOW)

        assert code == ExitCode.INVALID_INPUT
        assert _says(stderr, "b.ini: not a valid INI configuration.")


@pytest.mark.parametrize(
    "content",
    ['cli = ""\n', "[cli]\nshow = []\n", '[cli]\nsub = ""\n'],
    ids=["application", "command", "group"],
)
class TestBlankSection:
    """A blank section holds no setting: it hides nothing and breaks nothing."""

    def test_the_other_files_still_apply(self, home, config_dir, content):
        (config_dir / "a.toml").write_text(
            '[cli.show]\nname = "good"\n[cli.sub.deep]\nsize = "xl"\n'
        )
        (config_dir / "b.toml").write_text(content)

        for args, expected in ((SHOW, {"name": "good", "tag": []}), (DEEP, {"size": "xl"})):
            code, stdout, stderr = _run_shape(home, args, strict=True)

            assert (code, stderr) == (0, "")
            assert json.loads(stdout)["data"] == expected

    def test_alone_it_is_not_an_empty_configuration(self, home, config_dir, content):
        (config_dir / "a.toml").write_text(content)

        code, _, stderr = _run_shape(home, DEEP)

        assert (code, stderr) == (0, "")


class _NotFound(BaseHTTPRequestHandler):
    """Answer every request with 404, or with a document no format can read."""

    def do_GET(self):  # noqa: N802 - the name http.server calls
        """Serve the request."""
        self.send_response(404 if "missing" in self.path else 200)
        self.end_headers()
        if "missing" not in self.path:
            self.wfile.write(b"[x\n")

    def log_message(self, *args):
        """Keep the test output clean."""


@pytest.fixture(scope="module")
def web():
    """Serve configuration locations on this machine and return their root URL."""
    server = HTTPServer(("127.0.0.1", 0), _NotFound)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


# What --config names, in the configuration folder, and what is written there first.
NOTHING_THERE = {
    "missing file": ("no.toml", None),
    "missing folder": ("no/c.toml", None),
    "pattern matching nothing": ("no*.toml", None),
    "empty folder": ("d/*.toml", None),
}
NOT_READABLE_AS_CONFIGURATION = {
    "no format": ("c.txt", GOOD, "c.txt: no format matches its name."),
    "hidden file": (".c.toml", GOOD, ".c.toml: no format matches its name."),
    "comments only": ("c.toml", b"# x\n", "c.toml parses as TOML but holds no configuration."),
}


def _answer(stdout: str, output_format: str) -> dict:
    """Parse the structured answer."""
    return json.loads(stdout) if output_format == "json" else yaml.safe_load(stdout)


structured = pytest.mark.parametrize("output_format", ["json", "yaml"])


class TestNamedSourceWithNothingToRead:
    """A --config value that leads to no configuration stops with an answer."""

    @structured
    @pytest.mark.parametrize("case", NOTHING_THERE)
    def test_nothing_there(self, home, config_dir, case, output_format):
        value = str(config_dir / NOTHING_THERE[case][0])

        code, stdout, stderr = _run(home, ["-o", output_format, "--config", value, "show"])

        assert code == ExitCode.NOT_FOUND
        answer = _answer(stdout, output_format)
        assert answer["success"] is False
        assert answer["error_code"] == ExitCode.NOT_FOUND
        assert answer["message"] == f"No configuration file found at {value}."
        assert _says(stderr, answer["message"])

    @structured
    @pytest.mark.parametrize("case", NOT_READABLE_AS_CONFIGURATION)
    def test_something_else_there(self, home, config_dir, case, output_format):
        name, content, message = NOT_READABLE_AS_CONFIGURATION[case]
        (config_dir / name).write_bytes(content)

        code, stdout, stderr = _run(
            home, ["-o", output_format, "--config", str(config_dir / name), "show"]
        )

        assert code == ExitCode.INVALID_INPUT
        assert _answer(stdout, output_format)["error_code"] == ExitCode.INVALID_INPUT
        assert _says(_answer(stdout, output_format)["message"], message)
        assert "Traceback" not in stderr

    @pytest.mark.parametrize(
        ("url", "exit_code", "message"),
        [
            ("{web}/missing.toml", ExitCode.NOT_FOUND, "No configuration file found at {url}."),
            ("{web}/c.toml", ExitCode.INVALID_INPUT, "No configuration can be read from {url}."),
            (
                "http://127.0.0.1:1/c.toml",
                ExitCode.ERROR,
                "Cannot read the configuration file {url}: Connection refused.",
            ),
        ],
        ids=["not found", "not a configuration", "unreachable"],
    )
    def test_a_url(self, home, web, url, exit_code, message):
        url = url.format(web=web)

        code, stdout, stderr = _run(home, ["-o", "json", "--config", url, "show"])

        assert code == exit_code
        assert json.loads(stdout)["message"] == message.format(url=url)
        assert "Traceback" not in stderr

    def test_without_a_command(self, home, config_dir):
        value = str(config_dir / "no.toml")

        code, stdout, _ = _run(home, ["-o", "json", "--config", value])

        assert code == ExitCode.NOT_FOUND
        assert json.loads(stdout)["message"] == f"No configuration file found at {value}."

    def test_a_bare_call_shows_the_help_and_the_message(self, home, config_dir):
        value = str(config_dir / "no.toml")

        code, stdout, stderr = _run(home, [], extra_env={"CLI_CONFIG": value})

        assert code == 2
        assert "Usage:" in stdout
        assert _says(stderr, f"No configuration file found at {value}.")

    def test_an_empty_file_still_runs_the_command(self, home, config_dir):
        (config_dir / "c.toml").write_bytes(b"")

        code, stdout, _ = _run(home, ["-o", "json", "--config", str(config_dir / "c.toml"), "show"])

        assert code == 0
        assert json.loads(stdout)["data"]["name"] == "none"


class TestFormatAskedAfterTheFile:
    """The error keeps the asked format, wherever --output-format is written."""

    @pytest.mark.parametrize(
        ("before", "after"),
        [
            (["-o", "json"], []),
            ([], ["-o", "json"]),
            ([], ["--output-format", "json"]),
            ([], ["--output-format=json"]),
            ([], ["-ojson"]),
        ],
        ids=["-o first", "-o last", "long", "long with =", "joined"],
    )
    @pytest.mark.parametrize("name", ["no.toml", "broken.toml"])
    def test_wherever_the_option_is(self, home, config_dir, before, after, name):
        (config_dir / "broken.toml").write_bytes(b"[x\n")
        args = [*before, "--config", str(config_dir / name), *after, "show"]

        _, stdout, _ = _run(home, args)

        assert json.loads(stdout)["success"] is False

    def test_after_the_command(self, home, config_dir):
        args = ["--config", str(config_dir / "no.toml"), "show", "-o", "json"]

        _, stdout, _ = _run(home, args)

        assert json.loads(stdout)["success"] is False

    def test_from_the_environment(self, home, config_dir):
        args = ["--config", str(config_dir / "no.toml"), "show"]

        _, stdout, _ = _run(home, args, extra_env={"CLI_OUTPUT_FORMAT": "json"})

        assert json.loads(stdout)["success"] is False

    def test_without_it_nothing_is_added_on_stdout(self, home, config_dir):
        code, stdout, stderr = _run(home, ["--config", str(config_dir / "no.toml"), "show"])

        assert (code, stdout) == (ExitCode.NOT_FOUND, "")
        assert _says(stderr, "No configuration file found at")


# An application answering --version, which a configuration file must not prevent.
VERSION_APP = APP.replace("@app_group(**", "@app_group(add_version_option=True, **")


class TestHelpAndVersionBeforeABrokenFile:
    """--help and --version answer even when the file named before them cannot be used."""

    @pytest.mark.parametrize("asked", ["--help", "-h", "--version"])
    @pytest.mark.parametrize("name", ["no.toml", "broken.toml"])
    def test_it_answers_and_warns(self, home, config_dir, asked, name):
        (config_dir / "broken.toml").write_bytes(b"[x\n")
        target = str(config_dir / name)

        code, stdout, stderr = _run(home, ["--config", target, asked], app=VERSION_APP)

        assert code == 0
        assert ("version" if asked == "--version" else "Usage:") in stdout
        assert _says(stderr, target)

    def test_the_command_still_stops_without_them(self, home, config_dir):
        target = str(config_dir / "no.toml")

        code, stdout, _ = _run(home, ["--config", target, "show"], app=VERSION_APP)

        assert (code, stdout) == (ExitCode.NOT_FOUND, "")

    def test_a_good_file_still_gives_its_values_to_the_help(self, home, config_dir):
        (config_dir / "c.toml").write_text('[cli]\nverbosity = "ERROR"\n')
        app = APP.replace("@app_group(**", '@app_group(context_settings={"show_default": True}, **')

        code, stdout, stderr = _run(
            home, ["--config", str(config_dir / "c.toml"), "--help"], app=app
        )

        assert code == 0
        assert "default: ERROR" in stdout
