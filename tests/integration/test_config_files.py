"""Configuration files, as read by an application on every supported click-extra line.

These tests pin behaviour measured to be the same with click-extra 9 and 10, so that widening the
dependency range cannot change it unnoticed.
"""

import subprocess
import sys
from pathlib import Path

import pytest

from pyclifer import ExitCode, Response, app_group, option
from pyclifer.testing import invoke


def _app():
    """Build an application named cli whose command answers with the values it received."""

    @app_group()
    def cli():
        """Test application."""

    @cli.command()
    @option("--tag", multiple=True)
    @option("--name", default="none")
    def show(tag, name):
        """Show the values."""
        return Response(success=True, message="ok", data={"tag": list(tag), "name": name})

    return cli


APP = """
from pyclifer import app_group

@app_group()
def cli():
    '''Test application.'''

@cli.command()
def show():
    '''Do nothing.'''

cli(prog_name="cli")
"""


def _write(directory: Path, files: dict[str, str]) -> None:
    """Write each named file in the directory."""
    directory.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        (directory / name).write_text(content)


def _xml(body: str) -> str:
    """Wrap the body in the XML section of the show command."""
    return f"<cli><show>{body}</show></cli>"


def _show(*args: str) -> dict:
    """Run the show command in JSON and return the values it received."""
    result = invoke(_app(), [*args, "-o", "json", "show"])
    assert result.exit_code == 0, result.output
    return result.json["data"]


@pytest.fixture
def config_dir(tmp_path) -> Path:
    """The user configuration directory of the application, inside the isolated home."""
    return tmp_path / "home" / ".config" / "cli"


JSONC = """{
    // a comment
    "cli": {"show": {"tag": ["x", "y"], "name": "https://host/path",},},
}
"""


class TestDiscoveredFiles:
    """Files found in the configuration directory without --config."""

    @pytest.mark.parametrize(
        "name, content",
        [
            ("a.toml", '[cli.show]\ntag = ["x", "y"]\nname = "n"\n'),
            ("a.yaml", "cli:\n  show:\n    tag: [x, y]\n    name: n\n"),
            ("a.json", '{"cli": {"show": {"tag": ["x", "y"], "name": "n"}}}'),
            ("a.xml", _xml("<tag>x</tag><tag>y</tag><name>n</name>")),
        ],
    )
    def test_each_format_supplies_lists_and_scalars(self, config_dir, name, content):
        _write(config_dir, {name: content})

        assert _show() == {"tag": ["x", "y"], "name": "n"}

    def test_a_jsonc_file_is_read_with_comments_and_trailing_commas(self, config_dir):
        _write(config_dir, {"a.jsonc": JSONC})

        assert _show() == {"tag": ["x", "y"], "name": "https://host/path"}

    def test_an_ini_file_supplies_a_scalar(self, config_dir):
        _write(config_dir, {"a.ini": "[cli.show]\nname = n\n"})

        assert _show() == {"tag": [], "name": "n"}

    def test_lists_are_concatenated_and_the_last_scalar_wins(self, config_dir):
        _write(
            config_dir,
            {
                "a.toml": '[cli.show]\ntag = ["x"]\nname = "a"\n',
                "b.toml": '[cli.show]\ntag = ["y"]\nname = "b"\n',
            },
        )

        assert _show() == {"tag": ["x", "y"], "name": "b"}

    def test_lists_are_concatenated_across_formats(self, config_dir):
        _write(
            config_dir,
            {"a.toml": '[cli.show]\ntag = ["x"]\n', "b.yaml": "cli:\n  show:\n    tag: [y]\n"},
        )

        assert _show() == {"tag": ["x", "y"], "name": "none"}

    def test_an_empty_xml_element_resets_the_value_of_an_earlier_file(self, config_dir):
        _write(config_dir, {"a.toml": '[cli.show]\nname = "n"\n', "b.xml": _xml("<name/>")})

        assert _show() == {"tag": [], "name": "none"}

    def test_an_xml_attribute_is_not_read_as_a_value(self, config_dir):
        _write(config_dir, {"a.xml": '<cli><show name="n"/></cli>'})

        assert _show() == {"tag": [], "name": "none"}


class TestExplicitFile:
    """A file given with --config."""

    def test_it_replaces_the_discovered_files(self, config_dir, tmp_path):
        _write(config_dir, {"a.toml": '[cli.show]\ntag = ["discovered"]\nname = "discovered"\n'})
        _write(tmp_path, {"given.toml": '[cli.show]\nname = "given"\n'})

        assert _show("--config", str(tmp_path / "given.toml")) == {"tag": [], "name": "given"}

    def test_a_jsonc_file_is_accepted(self, tmp_path):
        _write(tmp_path, {"given.jsonc": JSONC})

        data = _show("--config", str(tmp_path / "given.jsonc"))

        assert data == {"tag": ["x", "y"], "name": "https://host/path"}

    @pytest.mark.parametrize(
        "files, target, code, message",
        [
            ({}, "nope.toml", ExitCode.NOT_FOUND, "No configuration file found"),
            ({}, "", ExitCode.NOT_FOUND, "No configuration file found"),
            ({"bad.toml": "[cli.show\n"}, "bad.toml", 5, "valid TOML"),
        ],
        ids=["missing file", "empty directory", "invalid file"],
    )
    def test_an_unusable_path_stops_with_a_message(self, tmp_path, files, target, code, message):
        directory = tmp_path / "given"
        _write(directory, files)

        # A real process: the message is logged, which invoke() does not capture.
        result = subprocess.run(
            [sys.executable, "-I", "-c", APP, "--config", str(directory / target), "show"],
            capture_output=True,
            text=True,
            check=False,
        )

        assert result.returncode == code
        assert message in result.stderr
