"""Tests for the Users app tables."""

from __future__ import annotations

from rich.console import Console

from pyclifer import OperationResult, Response
from pyclifer.apps.demo.apps.users.tables import UserTable


class TestUserTable:
    def test_a_user_without_task_has_a_row(self):
        data = {"username": "bob", "email": "bob@example.com", "role": "member", "tasks": []}
        response = Response.from_results([OperationResult.ok("bob", data=data)])
        console = Console(width=100)
        with console.capture() as screen:
            console.print(UserTable(response, title="Users"))
        assert "Users" in screen.get()
        assert "bob@example.com" in screen.get()
