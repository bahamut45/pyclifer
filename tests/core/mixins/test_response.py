"""Tests for HandleResponseMixin and _apply_handle_response_to_group."""

from unittest.mock import MagicMock, patch

import click
import pytest

from pyclifer.core import app_group, command, option

# noinspection PyProtectedMember
from pyclifer.core.mixins.response import (
    _PYCLIFER_RESPONSE_DECIDED,
    HandleResponseMixin,
    _apply_handle_response_to_group,
)
from pyclifer.core.output import Response
from pyclifer.core.output.exit_codes import ExitCode
from pyclifer.testing import invoke


class _PlainGroup:
    """Minimal group that is NOT a HandleResponseMixin, used to test the isinstance branch."""

    def __init__(self):
        self.commands = {}


class _MixinGroup(HandleResponseMixin, click.Group):
    pass


class TestApplyHandleResponseToGroup:
    """Tests for _apply_handle_response_to_group."""

    def test_non_mixin_group_does_not_set_handle_response_by_default(self):
        """Groups that are not HandleResponseMixin are left untouched."""
        group = _PlainGroup()
        # Should not raise and must not add the attribute.
        _apply_handle_response_to_group(group)
        assert not hasattr(group, "handle_response_by_default")

    def test_nested_group_leaf_is_wrapped_via_recursion(self):
        """Recursion into a nested group wraps its leaf commands (lines 38-39)."""

        # noinspection PyMissingOrEmptyDocstring
        def leaf_callback():
            pass

        leaf_cmd = MagicMock()
        leaf_cmd.commands = None  # leaf
        leaf_cmd.callback = leaf_callback

        inner_group = MagicMock()
        inner_group.commands = {"leaf": leaf_cmd}  # non-None → treated as group

        outer = _PlainGroup()
        outer.commands = {"sub": inner_group}

        patch_target = "pyclifer.core.decorators.returns_response"
        with patch(patch_target, side_effect=lambda f: f) as mock_wrap:
            _apply_handle_response_to_group(outer)

        mock_wrap.assert_called_once_with(leaf_callback)

    def test_command_with_none_callback_is_skipped(self):
        """Commands whose callback is None are skipped without error."""
        cmd = MagicMock()
        cmd.commands = None  # leaf
        cmd.callback = None

        group = _PlainGroup()
        group.commands = {"noop": cmd}

        _apply_handle_response_to_group(group)
        # callback must remain None — not wrapped
        assert cmd.callback is None

    def test_already_decided_callback_is_not_rewrapped(self):
        """Commands marked _PYCLIFER_RESPONSE_DECIDED are skipped (lines 44-48)."""

        # noinspection PyMissingOrEmptyDocstring
        def my_callback():
            pass

        setattr(my_callback, _PYCLIFER_RESPONSE_DECIDED, True)

        cmd = MagicMock()
        cmd.commands = None
        cmd.callback = my_callback

        group = _PlainGroup()
        group.commands = {"decided": cmd}

        _apply_handle_response_to_group(group)
        # callback must be the original function, not a wrapped version
        assert cmd.callback is my_callback


def _raise_click_exception(ctx, param, value):
    """Option callback raising a plain ClickException (exit code 1) when a value is given."""
    if value:
        raise click.ClickException("boom")
    return value


def _make_usage_app(handle_response=True, output_format_default="json"):
    """Build an application with a required global option and a required command option."""

    @app_group(
        name="repro",
        output_format_default=output_format_default,
        handle_response=handle_response,
    )
    @option("--token", required=True, help="A required global option.")
    def app(**kwargs):
        """Demo application."""

    @command()
    @option("--name", required=True, help="A required command option.")
    @option("--check", callback=_raise_click_exception, help="Raises a plain ClickException.")
    def greet(name, **kwargs):
        """Say hello."""
        return Response(success=True, message=f"hello {name}")

    app.add_command(greet)
    return app


class TestUsageErrorsInStructuredFormat:
    """Click usage errors are answered with a Response when the format is structured."""

    @staticmethod
    def _assert_usage_response(result, message_part):
        assert result.exit_code == 2
        payload = result.json
        assert payload["success"] is False
        assert message_part in payload["message"]
        assert payload["error_code"] == ExitCode.USAGE_ERROR
        assert payload["data"]["error_type"] == "usage_error"
        assert payload["data"]["results"] == []

    def test_missing_command_option_answers_json(self):
        result = invoke(_make_usage_app(), ["--token", "t", "greet"])
        self._assert_usage_response(result, "Missing option '--name'")
        assert result.json["data"]["command"] == "repro greet"

    def test_unknown_option_answers_json(self):
        result = invoke(_make_usage_app(), ["--token", "t", "greet", "--nope"])
        self._assert_usage_response(result, "No such option '--nope'")

    def test_unknown_command_answers_json(self):
        result = invoke(_make_usage_app(), ["--token", "t", "nosuchcommand"])
        self._assert_usage_response(result, "No such command")

    def test_missing_global_option_answers_json_with_default_format(self):
        """The error occurs before --output-format is read: the app default applies."""
        result = invoke(_make_usage_app(), ["greet", "--name", "bob"])
        self._assert_usage_response(result, "Missing option '--token'")

    def test_invalid_value_answers_json(self):
        result = invoke(_make_usage_app(), ["--token", "t", "--verbosity", "NOPE", "greet"])
        self._assert_usage_response(result, "NOPE")

    def test_explicit_yaml_format_answers_yaml(self):
        result = invoke(_make_usage_app(), ["--token", "t", "-o", "yaml", "greet"])
        assert result.exit_code == 2
        payload = result.yaml
        assert payload["success"] is False
        assert payload["error_code"] == ExitCode.USAGE_ERROR

    def test_default_format_from_the_application_is_used(self):
        """A yaml default is honored even when the error hides --output-format."""
        result = invoke(_make_usage_app(output_format_default="yaml"), ["greet", "--name", "bob"])
        assert result.exit_code == 2
        assert result.yaml["success"] is False

    def test_stderr_message_is_kept(self):
        result = invoke(_make_usage_app(), ["--token", "t", "greet"])
        assert "Missing option '--name'" in result.stderr

    def test_plain_click_exception_uses_click_error_type(self):
        result = invoke(
            _make_usage_app(), ["--token", "t", "greet", "--name", "bob", "--check", "x"]
        )
        assert result.exit_code == 1
        payload = result.json
        assert payload["success"] is False
        assert payload["message"] == "boom"
        assert payload["error_code"] == ExitCode.ERROR
        assert payload["data"]["error_type"] == "click_error"

    @pytest.mark.parametrize(
        "args",
        [
            ["-o", "yaml", "--nope", "greet"],
            ["--nope", "-o", "yaml", "greet"],
            ["--nope", "value", "-o", "yaml", "greet"],
            ["--nope", "value", "--output-format=yaml", "greet"],
            ["--nope", "greet", "-o", "yaml"],
            ["--nope", "-oyaml", "greet"],
            ["--nope", "value", "-oYAML", "greet"],
            ["--token", "t", "greet", "-oyaml", "--nope"],
            ["--token", "t", "greet", "--nope", "-oyaml"],
            ["--nope", "-o", "json", "-o", "yaml", "greet"],
        ],
        ids=[
            "before it",
            "after it",
            "with a value",
            "long with =",
            "after the command",
            "joined",
            "joined after a value",
            "joined before it, on the command",
            "joined after it, on the command",
            "the last one wins",
        ],
    )
    def test_unknown_option_before_the_command_keeps_the_asked_format(self, args):
        """Click stops on the unknown option before it processes --output-format."""
        result = invoke(_make_usage_app(output_format_default="table"), args)

        assert result.exit_code == 2
        # A JSON document is valid YAML too: the first line tells them apart.
        assert result.output.startswith("success: false")
        assert "No such option '--nope'" in result.yaml["message"]

    def test_the_environment_gives_the_format_when_none_is_written(self, monkeypatch):
        monkeypatch.setenv("REPRO_OUTPUT_FORMAT", "yaml")

        result = invoke(_make_usage_app(output_format_default="table"), ["--nope", "greet"])

        assert result.output.startswith("success: false")

    def test_unknown_option_without_a_format_keeps_the_screen_only(self):
        app = _make_usage_app(output_format_default="table")

        result = invoke(app, ["--nope", "--", "-o", "yaml"])

        assert result.exit_code == 2
        assert result.output == ""
        assert "No such option '--nope'" in result.stderr

    def test_successful_call_is_unchanged(self):
        result = invoke(_make_usage_app(), ["--token", "t", "greet", "--name", "bob"])
        assert result.exit_code == 0
        assert result.json["success"] is True


class TestUsageErrorsKeepClickBehavior:
    """Cases where Click keeps handling usage errors itself."""

    def test_table_format_keeps_click_behavior(self):
        result = invoke(_make_usage_app(), ["--token", "t", "-o", "table", "greet"])
        assert result.exit_code == 2
        assert result.output == ""
        assert "Missing option '--name'" in result.stderr

    def test_global_error_with_table_default_keeps_click_behavior(self):
        result = invoke(_make_usage_app(output_format_default="table"), ["greet", "--name", "bob"])
        assert result.exit_code == 2
        assert result.output == ""
        assert "Missing option '--token'" in result.stderr

    def test_without_handle_response_keeps_click_behavior(self):
        result = invoke(_make_usage_app(handle_response=False), ["--token", "t", "greet"])
        assert result.exit_code == 2
        assert result.output == ""
        assert "Missing option '--name'" in result.stderr

    def test_help_is_unaffected(self):
        result = invoke(_make_usage_app(), ["--help"])
        assert result.exit_code == 0
        assert "Usage" in result.output

    def test_subcommand_help_is_unaffected(self):
        result = invoke(_make_usage_app(), ["--token", "t", "greet", "--help"])
        assert result.exit_code == 0
        assert "Say hello" in result.output


class TestAddCommandForwardsKeywordArguments:
    """add_command passes extra keyword arguments to Click, such as a cloup section.

    Sections exist on cloup groups only, hence use_rich_help=False: the rich-click group
    that app_group builds by default has no section support.
    """

    def test_section_keyword_files_the_command_in_that_section(self):
        from cloup import Section

        section = Section("Extras")

        @app_group(use_rich_help=False)
        def app():
            """App"""

        @click.command()
        def greet():
            """Greet"""

        app.add_command(greet, section=section)

        assert app.commands["greet"] is greet
        assert greet in section.commands.values()

    def test_command_decorator_works_on_a_group_without_rich_help(self):
        """cloup's Group.command() calls add_command with a section internally."""

        @app_group(use_rich_help=False)
        def app():
            """App"""

        @app.command()
        def hello():
            """Hello"""

        assert "hello" in app.commands

    def test_response_handling_still_applies_to_a_command_added_with_a_section(self):
        import cloup

        class _SectionGroup(HandleResponseMixin, cloup.Group):
            pass

        group = _SectionGroup(name="app")
        group.handle_response_by_default = True

        @click.command()
        def greet():
            """Greet"""
            return Response(success=True, message="hi")

        group.add_command(greet, section=cloup.Section("Extras"))
        result = invoke(group, ["greet"])

        assert result.exit_code == 0
        # A command left unwrapped would print nothing for the Response it returns.
        assert result.output.strip() != ""


class TestCommandDefinedBeforeItsGroupIsAttached:
    """A command only opts out of response handling when it asks to, never by default."""

    @staticmethod
    def _app(**config):
        @app_group(output_format_default="json", **config)
        def app():
            """App"""

        return app

    def test_a_command_with_no_explicit_choice_is_wrapped_once_its_group_is_attached(self):
        from pyclifer.core.decorators import group

        @group()
        def sub():
            """Sub"""

        @sub.command()
        def leaf():
            """Leaf"""
            return Response(success=True, message="leaf")

        app = self._app()
        app.add_command(sub)

        result = invoke(app, ["sub", "leaf"])

        assert result.json["message"] == "leaf"

    def test_an_explicit_opt_out_is_still_respected(self):
        from pyclifer.core.decorators import group

        @group()
        def sub():
            """Sub"""

        @sub.command(handle_response=False)
        def leaf():
            """Leaf"""
            return Response(success=True, message="leaf")

        app = self._app()
        app.add_command(sub)

        assert invoke(app, ["sub", "leaf"]).output.strip() == ""

    def test_nothing_is_wrapped_when_the_application_does_not_handle_responses(self):
        from pyclifer.core.decorators import group

        @group()
        def sub():
            """Sub"""

        @sub.command()
        def leaf():
            """Leaf"""
            return Response(success=True, message="leaf")

        app = self._app(handle_response=False)
        app.add_command(sub)

        assert invoke(app, ["sub", "leaf"]).output.strip() == ""


class TestGroupLevelHandleResponse:
    """handle_response on a group is tri-state: None inherits, True enables, False protects."""

    @staticmethod
    def _answer(handle_response, order, app_handles=True):
        """Output of a leaf command of a sub-group, for one value and one declaration order."""
        from pyclifer.core.decorators import group

        @app_group(output_format_default="json", handle_response=app_handles)
        def app():
            """App"""

        @group(handle_response=handle_response)
        def sub():
            """Sub"""

        def define_leaf():
            @sub.command()
            def leaf():
                """Leaf"""
                return Response(success=True, message="leaf")

        if order == "define_first":
            define_leaf()
            app.add_command(sub)
        else:
            app.add_command(sub)
            define_leaf()
        return invoke(app, ["sub", "leaf"]).output.strip()

    def test_the_default_of_a_group_is_none(self):
        from pyclifer.core.classes import GroupConfig

        assert GroupConfig().handle_response is None

    @pytest.mark.parametrize("order", ["define_first", "attach_first"])
    def test_none_inherits_the_application_setting(self, order):
        assert '"message": "leaf"' in self._answer(None, order)

    @pytest.mark.parametrize("order", ["define_first", "attach_first"])
    def test_false_protects_the_commands_of_the_group(self, order):
        assert self._answer(False, order) == ""

    @pytest.mark.parametrize("order", ["define_first", "attach_first"])
    def test_true_enables_the_group_under_an_application_that_does_not(self, order):
        answer = self._answer(True, order, app_handles=False)

        assert '"message": "leaf"' in answer

    def test_false_also_protects_a_group_nested_in_the_protected_group(self):
        from pyclifer.core.decorators import group

        @app_group(output_format_default="json")
        def app():
            """App"""

        @group(handle_response=False)
        def sub():
            """Sub"""

        @group()
        def nested():
            """Nested"""

        @nested.command()
        def leaf():
            """Leaf"""
            return Response(success=True, message="leaf")

        sub.add_command(nested)
        app.add_command(sub)

        assert invoke(app, ["sub", "nested", "leaf"]).output.strip() == ""

    def test_an_application_given_none_handles_responses_like_the_default(self):
        @app_group(output_format_default="json", handle_response=None)
        def app():
            """App"""

        @app.command()
        def hello():
            """Hello"""
            return Response(success=True, message="hello")

        assert invoke(app, ["hello"]).json["message"] == "hello"
