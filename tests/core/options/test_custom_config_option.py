"""Tests for CustomConfigOption - focusing on custom logic only."""

import errno
import os
from importlib.metadata import version
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import URLError

import click_extra
import pytest
from click_extra.config import ConfigFormat, ConfigOption
from click_extra.context import CONF_SOURCE

from pyclifer.core.classes import CustomConfigOption
from pyclifer.core.decorators import app_group, option
from pyclifer.core.output.exit_codes import ExitCode
from pyclifer.testing import invoke


def patch_option_formats(option, formats_dict=None):
    """Patch file_format_patterns for the option."""
    option.file_format_patterns = formats_dict


class TestCustomConfigOption:
    """Test CustomConfigOption's specific functionality without retesting click-extra."""

    def test_extension_pattern_single_format(self):
        """Test _get_extension_pattern with a single format."""
        option = CustomConfigOption()
        patch_option_formats(option, {"toml": ["*.toml"]})

        pattern = option._get_extension_pattern()
        assert pattern == "toml"

    def test_extension_pattern_multiple_formats(self):
        """Test _get_extension_pattern with multiple formats."""
        option = CustomConfigOption()
        patch_option_formats(
            option,
            {"toml": ["*.toml"], "yaml": ["*.yaml", "*.yml"], "json": ["*.json"]},
        )

        pattern = option._get_extension_pattern()
        assert pattern == "{toml,yaml,yml,json}"

    def test_extension_pattern_empty(self):
        """Test _get_extension_pattern when no formats are provided."""
        option = CustomConfigOption()
        # noinspection PyArgumentEqualDefault
        patch_option_formats(option, None)

        pattern = option._get_extension_pattern()
        assert pattern == "*"

    @patch("pyclifer.core.classes.get_current_context")
    def test_get_all_config_patterns_no_context(self, mock_get_context):
        """Test _get_all_config_patterns when no click context is available."""
        mock_get_context.side_effect = RuntimeError("No context available")

        option = CustomConfigOption()
        patch_option_formats(option, {"toml": ["*.toml"]})

        patterns = option._get_all_config_patterns()
        assert patterns == []

    @patch("pyclifer.core.classes.get_current_context")
    def test_get_all_config_patterns_no_cli_name(self, mock_get_context):
        """Test _get_all_config_patterns when the CLI name is None."""
        mock_context = Mock()
        mock_context.find_root().info_name = None
        mock_get_context.return_value = mock_context

        option = CustomConfigOption()
        patch_option_formats(option, {"toml": ["*.toml"]})

        patterns = option._get_all_config_patterns()
        assert patterns == []

    @patch("pyclifer.core.classes.is_linux")
    @patch("pyclifer.core.classes.get_app_dir")
    @patch("pyclifer.core.classes.get_current_context")
    def test_get_all_config_patterns_linux(self, mock_get_context, mock_get_app_dir, mock_is_linux):
        """Test _get_all_config_patterns on a Linux platform."""
        mock_is_linux.return_value = True
        mock_context = Mock()
        mock_context.find_root().info_name = "test-cli"
        mock_get_context.return_value = mock_context
        mock_get_app_dir.return_value = "/home/user/.config/test-cli"

        option = CustomConfigOption()
        patch_option_formats(option, {"toml": ["*.toml"]})
        option.roaming = False
        option.force_posix = False

        patterns = option._get_all_config_patterns()

        assert len(patterns) == 2
        assert "/etc/test-cli" in patterns[0]
        assert "/home/user/.config/test-cli" in patterns[1]
        assert "*.toml" in patterns[0]
        assert "*.toml" in patterns[1]

    @patch("pyclifer.core.classes.is_linux")
    @patch("pyclifer.core.classes.get_app_dir")
    @patch("pyclifer.core.classes.get_current_context")
    def test_get_all_config_patterns_non_linux(
        self, mock_get_context, mock_get_app_dir, mock_is_linux
    ):
        """Test _get_all_config_patterns on a non-Linux platform."""
        mock_is_linux.return_value = False
        mock_context = Mock()
        mock_context.find_root().info_name = "test-cli"
        mock_get_context.return_value = mock_context
        mock_get_app_dir.return_value = "/Users/user/Library/Application Support/test-cli"

        option = CustomConfigOption()
        patch_option_formats(option, {"yaml": ["*.yaml"]})
        option.roaming = False
        option.force_posix = False

        patterns = option._get_all_config_patterns()

        assert len(patterns) == 1
        assert "/Users/user/Library/Application Support/test-cli" in patterns[0]
        assert "yaml" in patterns[0]

    @patch("pyclifer.core.classes.get_app_dir")
    @patch("pyclifer.core.classes.get_current_context")
    def test_get_all_config_patterns_app_dir_error(self, mock_get_context, mock_get_app_dir):
        """Test _get_all_config_patterns handles get_app_dir errors gracefully."""
        mock_context = Mock()
        mock_context.find_root().info_name = "test-cli"
        mock_get_context.return_value = mock_context
        mock_get_app_dir.side_effect = OSError("Permission denied")

        with patch("pyclifer.core.classes.is_linux", return_value=False):
            option = CustomConfigOption()
            patch_option_formats(option, {"json": ["*.json"]})

            patterns = option._get_all_config_patterns()

            assert patterns == []

    def test_fallback_pattern(self):
        """Test _get_fallback_pattern returns the current directory pattern."""
        option = CustomConfigOption()
        patch_option_formats(option, {"conf": ["*.conf"]})

        fallback = option._get_fallback_pattern()
        assert fallback == "*.conf"

    @patch("pyclifer.core.classes.get_current_context")
    def test_default_pattern_with_patterns(self, mock_get_context):
        """Test default_pattern when patterns are available."""
        mock_context = Mock()
        mock_context.find_root().info_name = "test-cli"
        mock_get_context.return_value = mock_context

        with (
            patch("pyclifer.core.classes.is_linux", return_value=True),
            patch(
                "pyclifer.core.classes.get_app_dir",
                return_value="/home/user/.config/test-cli",
            ),
        ):
            option = CustomConfigOption()
            patch_option_formats(option, {"toml": ["*.toml"]})
            option.roaming = False
            option.force_posix = False

            pattern = option.default_pattern()

            assert "/etc/test-cli" in pattern
            assert "/home/user/.config/test-cli" in pattern
            # Patterns must be pipe-separated so wcmatch SPLIT handles them correctly.
            assert "|" in pattern
            assert ", " not in pattern

    @patch("pyclifer.core.classes.get_current_context")
    def test_default_pattern_fallback(self, mock_get_context):
        """Test default_pattern falls back when no patterns available."""
        mock_get_context.side_effect = RuntimeError("No context")

        option = CustomConfigOption()
        patch_option_formats(option, {"ini": ["*.ini"]})

        pattern = option.default_pattern()
        assert pattern == "*.ini"

    def test_get_default_callable_raises_falls_through(self):
        """get_default with call=False, and a raising callable returns the callable."""
        from click_extra.config import ConfigOption

        option = CustomConfigOption()
        failing = Mock(side_effect=ValueError("boom"))

        with patch.object(ConfigOption, "get_default", return_value=failing):
            mock_ctx = Mock()
            result = option.get_default(mock_ctx, call=False)

        # Exception is swallowed; the original callable is returned unchanged.
        assert result is failing


class TestCustomConfigOptionIntegration:
    """Integration tests for CustomConfigOption with minimal mocking."""

    def test_can_be_instantiated(self):
        """Test that CustomConfigOption can be instantiated."""
        option = CustomConfigOption()
        assert isinstance(option, CustomConfigOption)
        assert hasattr(option, "roaming")

    def test_inherits_from_config_option(self):
        """Test that CustomConfigOption properly inherits from ConfigOption."""
        from click_extra.config import ConfigOption

        option = CustomConfigOption()
        assert isinstance(option, ConfigOption)

    def test_has_required_methods(self):
        """Test that all required methods are present."""
        option = CustomConfigOption()

        assert hasattr(option, "default_pattern")
        assert hasattr(option, "_get_extension_pattern")
        assert hasattr(option, "_get_all_config_patterns")
        assert hasattr(option, "_get_fallback_pattern")

        assert callable(option.default_pattern)


class TestCustomConfigOptionMultiPathSearch:
    """Guarantee that /etc/<app>/ and ~/.config/<app>/ are both searched.

    These tests use real temporary directories and real TOML config files so
    that they exercise the full click-extra glob pipeline — not just our
    default_pattern() output.
    """

    # noinspection PyMethodMayBeStatic
    def _make_option_with_patterns(self, *patterns: str) -> CustomConfigOption:
        """Return a CustomConfigOption whose _get_all_config_patterns is fixed."""
        option = CustomConfigOption()
        option._get_all_config_patterns = lambda: list(patterns)
        return option

    def test_default_pattern_uses_pipe_separator(self):
        """default_pattern joins multiple locations with | for wcmatch SPLIT."""
        option = self._make_option_with_patterns(
            "/etc/myapp/*.toml", "/home/u/.config/myapp/*.toml"
        )
        pattern = option.default_pattern()
        assert "|" in pattern
        assert "," not in pattern
        parts = pattern.split("|")
        assert len(parts) == 2

    def test_etc_config_file_is_found(self, tmp_path):
        """A TOML file in the /etc/<app>/ equivalent is discovered and parsed."""
        etc_dir = tmp_path / "etc" / "myapp"
        etc_dir.mkdir(parents=True)
        (etc_dir / "myapp.toml").write_text("[myapp]\nverbosity = 'DEBUG'\n")

        user_dir = tmp_path / "home" / ".config" / "myapp"
        user_dir.mkdir(parents=True)

        option = self._make_option_with_patterns(
            str(etc_dir / "*.toml"),
            str(user_dir / "*.toml"),
        )
        pattern = option.default_pattern()

        location, content = option.read_and_parse_conf(pattern)

        assert location is not None
        assert location.name == "myapp.toml"

    def test_user_config_file_is_found_when_no_etc(self, tmp_path):
        """A TOML file in the user config dir is found when /etc/ has no file."""
        etc_dir = tmp_path / "etc" / "myapp"
        etc_dir.mkdir(parents=True)  # empty — no config file

        user_dir = tmp_path / "home" / ".config" / "myapp"
        user_dir.mkdir(parents=True)
        (user_dir / "myapp.toml").write_text("[myapp]\nverbosity = 'INFO'\n")

        option = self._make_option_with_patterns(
            str(etc_dir / "*.toml"),
            str(user_dir / "*.toml"),
        )
        pattern = option.default_pattern()

        location, content = option.read_and_parse_conf(pattern)

        assert location is not None
        assert location.name == "myapp.toml"

    def _write_system_and_user(
        self, tmp_path, system_toml: str, user_toml: str
    ) -> tuple[CustomConfigOption, str]:
        """Write one system and one user config file; return the option and its pattern."""
        etc_dir = tmp_path / "etc" / "myapp"
        etc_dir.mkdir(parents=True)
        (etc_dir / "myapp.toml").write_text(system_toml)

        user_dir = tmp_path / "home" / ".config" / "myapp"
        user_dir.mkdir(parents=True)
        (user_dir / "myapp.toml").write_text(user_toml)

        option = self._make_option_with_patterns(
            str(etc_dir / "*.toml"),
            str(user_dir / "*.toml"),
        )
        return option, option.default_pattern()

    def test_user_overrides_system_on_conflict(self, tmp_path):
        """When both locations define a key, the user value wins."""
        option, pattern = self._write_system_and_user(
            tmp_path, "[myapp]\nsource = 'system'\n", "[myapp]\nsource = 'user'\n"
        )

        location, content = option.read_and_parse_conf(pattern)

        assert content["myapp"]["source"] == "user"

    def test_keys_from_both_files_are_merged(self, tmp_path):
        """A key defined in only one of the two files is kept."""
        option, pattern = self._write_system_and_user(
            tmp_path, "[myapp]\nonly_system = 1\n", "[myapp]\nonly_user = 2\n"
        )

        location, content = option.read_and_parse_conf(pattern)

        assert content["myapp"] == {"only_system": 1, "only_user": 2}

    def test_nested_tables_are_deep_merged(self, tmp_path):
        """Sub-command sections are merged key by key, not replaced as a whole."""
        option, pattern = self._write_system_and_user(
            tmp_path,
            "[myapp.hello]\na = 'system'\nb = 'system'\n",
            "[myapp.hello]\nb = 'user'\nc = 'user'\n",
        )

        location, content = option.read_and_parse_conf(pattern)

        assert content["myapp"]["hello"] == {"a": "system", "b": "user", "c": "user"}

    def test_returns_highest_priority_location(self, tmp_path):
        """The returned location is the user file, which has the highest priority."""
        option, pattern = self._write_system_and_user(
            tmp_path, "[myapp]\nx = 1\n", "[myapp]\ny = 2\n"
        )

        location, content = option.read_and_parse_conf(pattern)

        assert ".config" in location.parts

    def test_single_file_is_returned_unchanged(self, tmp_path):
        """With only one file present, its content is returned as is."""
        user_dir = tmp_path / "home" / ".config" / "myapp"
        user_dir.mkdir(parents=True)
        (user_dir / "myapp.toml").write_text("[myapp]\nx = 1\n")
        option = self._make_option_with_patterns(
            str(tmp_path / "etc" / "myapp" / "*.toml"), str(user_dir / "*.toml")
        )

        location, content = option.read_and_parse_conf(option.default_pattern())

        assert content == {"myapp": {"x": 1}}

    def test_later_file_in_a_directory_overrides_earlier_one(self, tmp_path):
        """Within a directory, files sorted later override files sorted earlier."""
        etc_dir = tmp_path / "etc" / "myapp"
        etc_dir.mkdir(parents=True)
        (etc_dir / "base.toml").write_text("[myapp]\nlevel = 'base'\nkept = 1\n")
        (etc_dir / "production.toml").write_text("[myapp]\nlevel = 'production'\n")
        option = self._make_option_with_patterns(str(etc_dir / "*.toml"))

        location, content = option.read_and_parse_conf(option.default_pattern())

        assert content["myapp"] == {"level": "production", "kept": 1}
        assert location.name == "production.toml"

    def test_no_file_raises_file_not_found(self, tmp_path):
        """FileNotFoundError is raised when no location holds a config file."""
        option = self._make_option_with_patterns(
            str(tmp_path / "etc" / "*.toml"), str(tmp_path / "home" / "*.toml")
        )

        with pytest.raises(FileNotFoundError, match="No file found"):
            option.read_and_parse_conf(option.default_pattern())

    def test_blank_files_are_ignored(self, tmp_path):
        """Blank files yield no layer; autodiscovery then reports no configuration."""
        option, pattern = self._write_system_and_user(tmp_path, "", "")

        location, content = option.read_and_parse_conf(pattern)

        assert location is None
        assert content is None

    def test_search_yields_triples_in_pattern_order(self, tmp_path):
        """Files come back as (location, content, media_type) in sub-pattern order."""
        first_dir = tmp_path / "zzz"
        first_dir.mkdir()
        (first_dir / "a.toml").write_text("[a]\nx = 1\n")
        second_dir = tmp_path / "aaa"
        second_dir.mkdir()
        (second_dir / "b.toml").write_text("[b]\nx = 2\n")

        option = self._make_option_with_patterns()
        results = list(
            option.search_and_read_file(f"{first_dir / '*.toml'}|{second_dir / '*.toml'}")
        )

        # Alphabetical order would put "aaa" first; the sub-pattern order must win.
        assert [location.name for location, _content, _media in results] == ["a.toml", "b.toml"]
        assert all(media_type is None for _location, _content, media_type in results)
        assert results[0][1] == "[a]\nx = 1\n"

    def test_search_skips_subpattern_without_match(self, tmp_path):
        """A sub-pattern matching nothing is ignored when another one matches."""
        empty_dir = tmp_path / "etc" / "myapp"
        empty_dir.mkdir(parents=True)
        user_dir = tmp_path / "home" / "myapp"
        user_dir.mkdir(parents=True)
        (user_dir / "myapp.toml").write_text("[myapp]\nsource = 'user'\n")

        option = self._make_option_with_patterns()
        results = list(option.search_and_read_file(f"{empty_dir / '*.toml'}|{user_dir / '*.toml'}"))

        assert [location.name for location, _content, _media in results] == ["myapp.toml"]

    def test_search_raises_when_no_subpattern_matches(self, tmp_path):
        """FileNotFoundError is raised when none of the sub-patterns match a file."""
        option = self._make_option_with_patterns()
        pattern = f"{tmp_path / 'one' / '*.toml'}|{tmp_path / 'two' / '*.toml'}"

        with pytest.raises(FileNotFoundError, match="No file found matching"):
            list(option.search_and_read_file(pattern))


@pytest.mark.tox
class TestCustomConfigOptionForTox:
    """Specific tests to validate tox compatibility across Python versions."""

    def test_import_compatibility(self):
        """Test that all imports work across different Python versions."""
        from click_extra import get_app_dir, get_current_context
        from click_extra.config import ConfigOption
        from extra_platforms import is_linux

        from pyclifer.core.classes import CustomConfigOption

        assert CustomConfigOption
        assert get_app_dir
        assert get_current_context
        assert ConfigOption
        assert is_linux

    def test_basic_functionality_across_versions(self):
        """Test basic functionality that should work across all Python versions."""
        option = CustomConfigOption()

        patch_option_formats(option, {"toml": ["*.toml"]})
        pattern = option._get_extension_pattern()
        assert isinstance(pattern, str)
        assert pattern == "toml"

    def test_pathlib_compatibility(self):
        """Test that Path operations work across Python versions."""
        test_path = Path("/etc/test-cli")
        assert isinstance(test_path, Path)
        assert str(test_path) == "/etc/test-cli"


class TestCustomConfigOptionConfigLoadedEvent:
    """CustomConfigOption emits config.loaded once the configuration is resolved."""

    @pytest.fixture
    def xdg_home(self, tmp_path, monkeypatch):
        """Point the user config directory to an empty temporary folder."""
        home = tmp_path / "xdg"
        home.mkdir()
        monkeypatch.setenv("XDG_CONFIG_HOME", str(home))
        return home

    @staticmethod
    def _write_user_config(xdg_home: Path, content: str) -> None:
        """Write the config file the app named cli discovers on its own."""
        app_dir = xdg_home / "cli"
        app_dir.mkdir()
        (app_dir / "config.toml").write_text(content)

    @staticmethod
    def _make_app(handler, **group_kwargs):
        """Build an app named cli with one command and a config.loaded handler."""

        @app_group(on={"config.loaded": [handler]}, **group_kwargs)
        def cli():
            """App"""

        @cli.command()
        def hello():
            """Hello"""
            click_extra.echo("hello")

        return cli

    def test_bare_call_with_default_subcommands_emits_once(self, xdg_home):
        """A bare call visits load_conf twice for the same option, the handler runs once."""
        self._write_user_config(xdg_home, '[cli]\n_default_subcommands = ["hello"]\n')
        seen = []

        result = invoke(self._make_app(lambda ctx: seen.append(ctx.command_path)), [])

        assert result.exit_code == 0
        assert "hello" in result.output
        assert seen == ["cli"]

    def test_explicit_config_file_emits_once_with_the_source_available(self, tmp_path):
        config = tmp_path / "explicit.toml"
        config.write_text("[cli]\n")
        sources = []

        result = invoke(
            self._make_app(lambda ctx: sources.append(ctx.meta.get(CONF_SOURCE))),
            ["--config", str(config), "hello"],
        )

        assert result.exit_code == 0
        assert sources == [config]

    def test_emits_even_when_no_config_file_exists(self, xdg_home):
        seen = []

        result = invoke(self._make_app(lambda ctx: seen.append(ctx.command_path)), ["hello"])

        assert result.exit_code == 0
        assert seen == ["cli"]

    def test_does_not_emit_while_rendering_a_subcommand_help(self, xdg_home):
        seen = []

        cli = self._make_app(lambda ctx: seen.append(ctx.command_path))

        result = invoke(cli, ["hello", "--help"])

        assert result.exit_code == 0
        assert seen == []

    def test_handler_click_exception_is_reported_on_a_normal_call(self, xdg_home):
        """A ClickException raised by a handler ends the call with the usual usage error."""

        def failing(ctx):
            raise click_extra.UsageError("handler refused the configuration")

        result = invoke(self._make_app(failing), ["hello"])

        assert result.exit_code == 2
        assert "handler refused the configuration" in result.stderr

    @staticmethod
    def _refusing(ctx):
        """Handler that rejects the configuration with a usage error."""
        raise click_extra.UsageError("handler refused the configuration")

    def test_handler_error_is_shown_with_the_help_on_a_bare_call(self, xdg_home):
        """click-extra swallows the error on a bare call, so it is reported before the help."""
        result = invoke(self._make_app(self._refusing), [])

        assert result.exit_code == 2
        assert "handler refused the configuration" in result.stderr
        assert "Usage: cli" in result.output

    def test_handler_error_is_shown_on_a_bare_call_with_default_subcommands(self, xdg_home):
        self._write_user_config(xdg_home, '[cli]\n_default_subcommands = ["hello"]\n')

        result = invoke(self._make_app(self._refusing), [])

        assert result.exit_code == 2
        assert "handler refused the configuration" in result.stderr

    def test_handler_error_is_answered_as_json_on_a_bare_call(self, xdg_home):
        cli = self._make_app(self._refusing, output_format_default="json")

        result = invoke(cli, [])

        assert result.exit_code == 2
        assert result.json["message"] == "handler refused the configuration"
        assert result.json["data"]["error_type"] == "usage_error"

    def test_handler_error_is_not_shown_twice_on_a_normal_call(self, xdg_home):
        result = invoke(self._make_app(self._refusing), ["hello"])

        assert result.stderr.count("handler refused the configuration") == 1

    def test_standalone_command_with_its_own_config_option_emits_nothing(self, tmp_path):
        """A click_extra command carries its own ConfigOption, which must not emit on its own."""
        config = tmp_path / "explicit.toml"
        config.write_text("[cli]\n")
        seen = []
        cli = self._make_app(lambda ctx: seen.append(ctx.command_path))

        @click_extra.command()
        def standalone():
            """Standalone"""
            click_extra.echo("standalone")

        cli.add_command(standalone)

        result = invoke(cli, ["--config", str(config), "standalone"])

        assert result.exit_code == 0
        assert seen == ["cli"]

    def test_non_emitting_command_is_left_alone(self):
        """A command that is not an EventsMixin is not asked to emit anything."""
        option = CustomConfigOption()
        ctx = click_extra.Context(click_extra.Command("plain"))

        with patch.object(ConfigOption, "load_conf") as parent_load_conf:
            option.load_conf(ctx, option, "ignored")

        parent_load_conf.assert_called_once_with(ctx, option, "ignored")


class TestCustomConfigOptionUnusableFile:
    """A file that cannot be read is named, never handed to click-extra."""

    @pytest.fixture
    def app_dir(self, tmp_path, monkeypatch):
        """Point the user config directory of the app named cli to an empty folder."""
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
        directory = tmp_path / "cli"
        directory.mkdir()
        return directory

    @staticmethod
    def _make_app(**group_kwargs):
        """Build an app named cli with one command printing its option."""

        @app_group(**group_kwargs)
        def cli():
            """App"""

        @cli.command()
        @option("--name", default="none")
        def show(name):
            """Show"""
            click_extra.echo(f"name={name}")

        return cli

    @staticmethod
    def _latin1(path: Path) -> None:
        path.write_bytes('[cli.show]\nname = "é"\n'.encode("latin-1"))

    def test_another_policy_is_refused(self):
        with pytest.raises(ValueError, match="config_errors must be 'error' or 'warn'"):
            CustomConfigOption(config_errors="ignore")

    def test_unreadable_file_stops_the_command(self, app_dir):
        self._latin1(app_dir / "config.toml")

        result = invoke(self._make_app(), ["show"])

        assert result.exit_code == ExitCode.INVALID_INPUT
        assert "not valid UTF-8" in result.stderr

    def test_warn_keeps_the_readable_files(self, app_dir, caplog):
        (app_dir / "a.toml").write_text('[cli.show]\nname = "good"\n')
        self._latin1(app_dir / "b.toml")

        result = invoke(self._make_app(config_errors="warn"), ["show"])

        assert result.exit_code == 0
        assert "name=good" in result.output
        assert [r.getMessage() for r in caplog.records if "b.toml" in r.getMessage()] == [
            f"Cannot read the configuration file {app_dir / 'b.toml'}: not valid UTF-8."
        ]

    def test_file_without_permission_is_named(self, app_dir):
        config = app_dir / "config.toml"
        config.write_text("[cli]\n")
        config.chmod(0)
        if os.access(config, os.R_OK):
            pytest.skip("this user can read a file without the permission to")

        result = invoke(self._make_app(), ["show"])

        assert result.exit_code == ExitCode.PERMISSION_DENIED
        assert "Permission denied" in result.stderr

    def test_binary_format_is_not_read_as_text(self, app_dir):
        (app_dir / "config.sqlite").write_bytes(b"\xff\xfe")

        result = invoke(self._make_app(), ["show"])

        assert "not valid UTF-8" not in result.stderr

    def test_warn_once_when_no_file_is_left(self, app_dir, caplog):
        self._latin1(app_dir / "config.toml")

        result = invoke(self._make_app(config_errors="warn"), ["show"])

        assert result.exit_code == 0
        assert "name=none" in result.output
        assert len([r for r in caplog.records if "config.toml" in r.getMessage()]) == 1

    def test_broken_link_is_left_alone(self, app_dir):
        (app_dir / "broken.toml").symlink_to(app_dir / "missing.toml")
        (app_dir / "config.toml").write_text('[cli.show]\nname = "good"\n')

        result = invoke(self._make_app(), ["show"])

        assert result.exit_code == 0
        assert "name=good" in result.output

    def test_pattern_given_to_the_option_takes_the_readable_file(self, tmp_path, caplog):
        self._latin1(tmp_path / "a.toml")
        (tmp_path / "b.toml").write_text('[cli.show]\nname = "good"\n')

        result = invoke(self._make_app(), ["--config", str(tmp_path / "*.toml"), "show"])

        assert result.exit_code == 0
        assert "name=good" in result.output
        assert any("a.toml" in record.getMessage() for record in caplog.records)

    def test_pattern_with_no_readable_file_stops_the_command(self, tmp_path):
        self._latin1(tmp_path / "a.toml")

        result = invoke(self._make_app(), ["--config", str(tmp_path / "*.toml"), "show"])

        assert result.exit_code == ExitCode.INVALID_INPUT
        # The error panel wraps where the length of the temporary path puts it.
        screen = "".join(result.stderr.replace("│", "").split())
        assert "notvalidUTF-8" in screen

    def test_hidden_file_is_left_alone(self, app_dir):
        self._latin1(app_dir / ".config.toml")

        result = invoke(self._make_app(), ["show"])

        assert result.exit_code == 0
        assert "name=none" in result.output
        assert "not valid UTF-8" not in result.stderr

    def test_hidden_file_a_developer_asks_for_is_still_checked(self, tmp_path):
        self._latin1(tmp_path / ".apprc")
        option_ = CustomConfigOption(
            ["--config"], file_format_patterns={ConfigFormat.TOML: ".apprc"}
        )

        with pytest.raises(click_extra.ClickException, match="not valid UTF-8"):
            list(option_.search_and_read_file(str(tmp_path / ".apprc")))

    def test_malformed_file_stops_the_command(self, app_dir):
        (app_dir / "config.toml").write_text("[cli\n")

        result = invoke(self._make_app(), ["show"])

        assert result.exit_code == ExitCode.INVALID_INPUT
        assert "not a valid TOML configuration" in result.stderr

    def test_file_without_settings_is_not_reported(self, app_dir):
        (app_dir / "config.toml").write_text("# nothing\n")

        result = invoke(self._make_app(), ["show"])

        assert result.exit_code == 0

    def test_content_is_not_judged_outside_a_command(self, tmp_path):
        (tmp_path / "config.ini").write_text("[cli]\nname = x\n")
        option_ = CustomConfigOption(["--config"])

        found = list(option_.search_and_read_file(str(tmp_path / "config.ini")))

        assert len(found) == 1

    def test_other_read_error_uses_the_general_code(self, app_dir, monkeypatch):
        (app_dir / "config.toml").write_text("[cli]\n")
        original = Path.read_text

        def failing(path, *args, **kwargs):
            if path.name == "config.toml":
                raise OSError(errno.EIO, "Input/output error")
            return original(path, *args, **kwargs)

        monkeypatch.setattr(Path, "read_text", failing)

        result = invoke(self._make_app(), ["show"])

        assert result.exit_code == ExitCode.ERROR
        assert "Input/output error" in result.stderr

    def test_outside_a_command_the_setting_applies(self, tmp_path):
        self._latin1(tmp_path / "config.toml")
        option_ = CustomConfigOption(["--config"])

        with pytest.raises(click_extra.ClickException, match="not valid UTF-8"):
            list(option_.search_and_read_file(str(tmp_path / "config.toml")))


class TestCustomConfigOptionWrongShape:
    """A section or a value of the wrong shape is reported by the commands that read it."""

    @pytest.fixture
    def app_dir(self, tmp_path, monkeypatch):
        """Point the user config directory of the app named cli to an empty folder."""
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
        directory = tmp_path / "cli"
        directory.mkdir()
        return directory

    @staticmethod
    def _make_app(**group_kwargs):
        """Build an app with a command, and a subgroup holding another."""

        @app_group(**group_kwargs)
        def cli():
            """App"""

        @cli.group()
        def sub():
            """Sub"""

        @sub.command()
        @option("--size", default="small")
        def deep(size):
            """Deep"""
            click_extra.echo(f"size={size}")

        @cli.command()
        @option("--name", default="none")
        @option("--tag", multiple=True)
        def show(name, tag):
            """Show"""
            click_extra.echo(f"name={name} tag={tag}")

        return cli

    @pytest.mark.parametrize(
        ("content", "args", "message"),
        [
            ('cli = "x"\n', ["show"], "cli expects a table"),
            ('[cli]\nshow = "x"\n', ["show"], "cli.show expects a table"),
            ('[cli]\nsub = "x"\n', ["sub", "deep"], "cli.sub expects a table"),
            ('[cli.sub]\ndeep = ["x"]\n', ["sub", "deep"], "cli.sub.deep expects a table"),
            ('[cli.show]\ntag = "solo"\n', ["show"], "cli.show.tag expects a list"),
        ],
    )
    @pytest.mark.parametrize("strict", [False, True])
    def test_the_command_stops_and_names_the_key(self, app_dir, content, args, message, strict):
        (app_dir / "config.toml").write_text(content)

        result = invoke(self._make_app(config_strict=strict), args)

        assert result.exit_code == ExitCode.INVALID_INPUT
        # The error panel wraps the message wherever the path makes it.
        screen = "".join(result.stderr.replace("│", "").split())
        assert message.replace(" ", "") in screen

    def test_another_command_runs(self, app_dir):
        (app_dir / "config.toml").write_text('[cli.show]\ntag = "solo"\n')

        result = invoke(self._make_app(), ["sub", "deep"])

        assert result.exit_code == 0
        assert "size=small" in result.output

    @pytest.mark.parametrize(
        ("content", "expected"),
        [
            ('[cli]\nshow = "x"\n', "name=good tag=()"),
            ('[cli.show]\ntag = "solo"\n', "name=good tag=()"),
        ],
    )
    def test_warn_keeps_what_the_other_files_set(self, app_dir, caplog, content, expected):
        (app_dir / "a.toml").write_text('[cli.show]\nname = "good"\n')
        (app_dir / "b.toml").write_text(content)

        result = invoke(self._make_app(config_errors="warn"), ["show"])

        assert result.exit_code == 0
        assert expected in result.output
        assert len([r for r in caplog.records if "b.toml" in r.getMessage()]) == 1

    def test_ini_single_value_names_the_key(self, app_dir):
        (app_dir / "config.ini").write_text("[cli.show]\nname = kept\ntag = solo\n")

        result = invoke(self._make_app(config_errors="warn"), ["show"])

        assert "name=kept tag=()" in result.output

    def test_ini_rejected_for_another_reason_is_not_valid(self, app_dir):
        (app_dir / "config.ini").write_text("[cli.show]\nname\n")

        result = invoke(self._make_app(), ["show"])

        assert result.exit_code == ExitCode.INVALID_INPUT
        assert "not a valid" in result.stderr

    def test_ini_broken_list_is_refused(self, app_dir):
        (app_dir / "config.ini").write_text("[cli.show]\ntag = [x\n")

        result = invoke(self._make_app(), ["show"])

        # click-extra 10 refuses the file, 9 reads the value as a string.
        cause = "expects a list" if version("click-extra").startswith("9") else "not a valid"
        assert result.exit_code == ExitCode.INVALID_INPUT
        assert cause.replace(" ", "") in "".join(result.stderr.replace("│", "").split())

    def test_parsing_outside_a_command_checks_nothing(self):
        option_ = CustomConfigOption()

        assert option_._shape_problems({"cli": "x"}) == ({"cli": "x"}, [])

    def test_blank_section_hides_nothing(self, app_dir):
        (app_dir / "a.toml").write_text('[cli.show]\nname = "good"\n')
        (app_dir / "b.toml").write_text('[cli]\nshow = ""\n')

        result = invoke(self._make_app(config_strict=True), ["show"])

        assert "name=good" in result.output
        assert result.stderr == ""

    def test_warn_computes_the_default_of_the_option(self, app_dir):
        (app_dir / "config.toml").write_text('[cli]\nshow = "x"\n')

        @app_group(config_errors="warn")
        def cli():
            """App"""

        @cli.command()
        @option("--name", default=lambda: "computed")
        def show(name):
            """Show"""
            click_extra.echo(f"name={name}")

        result = invoke(cli, ["show"])

        assert "name=computed" in result.output

    @pytest.mark.parametrize(
        ("content", "message"),
        [
            ('[cli.show]\npair = "ab"\n', "cli.show.pair expects a list of 2 values"),
            ('[cli.show]\nmany = ["a"]\n', "cli.show.many expects a list of lists of 2 values"),
            ('[cli]\n"show.pair" = 5\n', "cli.show.pair expects a list of 2 values"),
            ('"cli.show" = 5\n', "cli.show expects a table"),
            ('[cli]\nshow = 5\n"show.pair" = "a b"\n', "cli.show expects a table"),
            ('[cli]\n"show.pair" = "a b"\nshow = 5\n', "cli.show expects a table"),
        ],
    )
    def test_values_and_dotted_keys_are_checked(self, app_dir, content, message):
        (app_dir / "config.toml").write_text(content)

        @app_group(config_strict=True)
        def cli():
            """App"""

        @cli.command()
        @option("--pair", nargs=2, type=str)
        @option("--many", nargs=2, type=str, multiple=True)
        @click_extra.argument("rest", required=False)
        def show(pair, many, rest):
            """Show"""

        result = invoke(cli, ["show"])

        assert result.exit_code == ExitCode.INVALID_INPUT
        assert message.replace(" ", "") in "".join(result.stderr.replace("│", "").split())

    def test_accepted_values_are_applied(self, app_dir):
        (app_dir / "config.toml").write_text(
            '[cli]\n"show.pair" = ["a", "b"]\n[cli.show]\nmany = []\nrest = "z"\n'
        )

        @app_group(config_strict=True)
        def cli():
            """App"""

        @cli.command()
        @option("--pair", nargs=2, type=str)
        @option("--many", nargs=2, type=str, multiple=True)
        @click_extra.argument("rest", required=False)
        def show(pair, many, rest):
            """Show"""
            click_extra.echo(f"pair={pair}")

        result = invoke(cli, ["show"])

        assert result.exit_code == 0
        assert "pair=('a', 'b')" in result.output
        assert result.stderr == ""


class TestCustomConfigOptionNamedLocation:
    """A value given to the option that loads nothing is answered, not only logged."""

    @pytest.fixture
    def folder(self, tmp_path, monkeypatch):
        """An empty folder, with no configuration to discover."""
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "none"))
        return tmp_path

    @staticmethod
    def _make_app():
        """Build an app named cli with one command."""

        @app_group()
        def cli():
            """App"""

        @cli.command()
        def show():
            """Show"""
            click_extra.echo("ran")

        return cli

    @pytest.mark.parametrize(
        ("name", "content", "exit_code", "message"),
        [
            ("no.toml", None, ExitCode.NOT_FOUND, "No configuration file found at"),
            ("c.txt", "a = 1\n", ExitCode.INVALID_INPUT, "no format matches its name"),
            ("c.toml", "# x\n", ExitCode.INVALID_INPUT, "holds no configuration"),
        ],
    )
    def test_the_answer_is_structured(self, folder, name, content, exit_code, message):
        target = folder / name
        if content is not None:
            target.write_text(content)

        result = invoke(self._make_app(), ["--config", str(target), "-o", "json", "show"])

        assert result.exit_code == exit_code
        assert message in result.json["message"]

    @pytest.mark.parametrize(
        ("error", "exit_code", "message"),
        [
            (
                URLError(ConnectionRefusedError(111, "Connection refused")),
                ExitCode.ERROR,
                "refused",
            ),
            (URLError("no route"), ExitCode.ERROR, "no route"),
            (None, ExitCode.INVALID_INPUT, "No configuration can be read from"),
        ],
        ids=["system reason", "text reason", "nothing parsed"],
    )
    def test_a_url_that_gives_nothing(self, folder, error, exit_code, message):
        url = "http://127.0.0.1:1/c.toml"
        answer = {"side_effect": error} if error else {"return_value": (None, None)}

        with patch.object(ConfigOption, "_read_explicit_conf", **answer):
            result = invoke(self._make_app(), ["--config", url, "-o", "json", "show"])

        assert result.exit_code == exit_code
        assert message in result.json["message"]

    def test_a_url_not_found(self, folder):
        url = "http://127.0.0.1:1/c.toml"

        with patch.object(ConfigOption, "_read_explicit_conf", side_effect=FileNotFoundError):
            result = invoke(self._make_app(), ["--config", url, "-o", "json", "show"])

        assert result.exit_code == ExitCode.NOT_FOUND

    def test_unknown_option_is_reported_before_the_file(self, folder):
        args = ["--config", str(folder / "no.toml"), "--bogus", "-o", "json", "show"]

        result = invoke(self._make_app(), args)

        # Click stops on the unknown option, before the configuration is read.
        assert result.exit_code == ExitCode.USAGE_ERROR
        assert "No such option '--bogus'" in result.json["message"]

    @pytest.mark.parametrize("asked", ["--help", "--version"])
    def test_help_and_version_are_answered(self, folder, caplog, asked):
        @app_group(add_version_option=True)
        def cli():
            """App"""

        result = invoke(cli, ["--config", str(folder / "no.toml"), asked])

        assert result.exit_code == 0
        assert ("version" if asked == "--version" else "Usage:") in result.output
        assert "No configuration file found at" in caplog.text
