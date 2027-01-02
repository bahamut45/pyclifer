"""Custom table definitions for the Users app."""

from __future__ import annotations

from pyclifer import CliTable, CliTableColumn, Response


class UserTable(CliTable):
    """Table of users, with the titles of the tasks assigned to each one."""

    fields = {
        "username": CliTableColumn(header="Username"),
        "email": CliTableColumn(header="Email"),
        "role": CliTableColumn(header="Role"),
        # relation.field: data["tasks"] is a list of dicts, the cell joins their titles.
        "tasks.title": CliTableColumn(header="Tasks"),
    }

    def __init__(self, response: Response, title: str):
        """Build the table from the users of a command response.

        Args:
            response: The response carrying one OperationResult per user under
                data["results"].
            title: Title shown above the table.
        """
        rows = [result.data for result in response.data["results"]]
        super().__init__(fields=self.fields, rows=rows, table_style={"title": title})
