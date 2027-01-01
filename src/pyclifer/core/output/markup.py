"""Write the text of an application with Rich without losing parts of it.

Rich reads square brackets as markup and :words: as emoji codes. Messages and values carry both
as plain text (a package extra, a path, a MAC address), so only the tags and codes that can only
have been written on purpose are read.
"""

from __future__ import annotations

import re

from rich.console import Console
from rich.default_styles import DEFAULT_STYLES
from rich.emoji import Emoji
from rich.markup import RE_TAGS
from rich.style import Style
from rich.text import Text

# A code no letter, digit or colon touches: the one in 00:ab:cd is part of the address.
_EMOJI_CODE = re.compile(r"(?<![\w:]):[^\s:]+:(?![\w:])")


def _has_nothing_to_read(text: object) -> bool:
    """Tell whether Rich shows a value as it is: not a str, or without a tag nor a code."""
    return not isinstance(text, str) or ("[" not in text and ":" not in text)


def _is_style(tag: str) -> bool:
    """Tell whether Rich knows how to draw a tag."""
    name, _, parameters = tag.partition("=")
    definition = f"{name} {parameters}" if parameters else name
    if definition in DEFAULT_STYLES:
        return True
    try:
        Style.parse(definition)
    except Exception:  # noqa: BLE001  # Rich raises several types for what it cannot parse
        return False
    return True


def _escape_unknown_tags(text: str) -> str:
    """Escape the brackets that name no style, and the closing tags that close none."""
    opened: list[str] = []
    parts: list[str] = []
    done = 0
    for match in RE_TAGS.finditer(text):
        backslashes, tag = match.group(2), match.group(3)
        if len(backslashes) % 2:
            continue  # already escaped by the application
        if tag.startswith("/"):
            closed = Style.normalize(tag[1:].strip()) if tag[1:].strip() else None
            is_markup = bool(opened) and (closed is None or closed in opened)
            if is_markup:
                opened.pop(-1 if closed is None else opened.index(closed))
        else:
            is_markup = _is_style(tag)
            if is_markup:
                opened.append(Style.normalize(tag.partition("=")[0]))
        if not is_markup:
            bracket = match.start(1) + len(backslashes)
            parts.append(text[done:bracket] + "\\")
            done = bracket
    parts.append(text[done:])
    return "".join(parts)


def to_markup(text: str) -> str:
    """Give the markup that shows a text of the application.

    The result must be rendered with emoji codes turned off, the intended ones being already
    replaced.

    Args:
        text: A message or a value.

    Returns:
        The markup, where a bracket is a tag only when it names a style, and with the emoji codes
        that stand alone replaced by their emoji.
    """
    return _escape_unknown_tags(_EMOJI_CODE.sub(lambda code: Emoji.replace(code[0]), text))


def to_renderable(text: str, style: str = "") -> str | Text:
    """Give what to hand to Rich to show a text of the application.

    Args:
        text: A message or a value.
        style: Style of the whole text.

    Returns:
        The text itself when Rich has nothing to read in it, else a Text.
    """
    if not style and _has_nothing_to_read(text):
        return text
    return Text.from_markup(to_markup(text), style=style, emoji=False)


def to_printable(text: str, console: Console) -> str | Text:
    """Give what to print for a text of the application, highlighted as a printed str is.

    A value that is not a str, such as a renderable returned by an overridden text(), is left
    as it is.

    Args:
        text: A message.
        console: The console that prints it.

    Returns:
        The text itself when Rich has nothing to read in it, else a highlighted Text.
    """
    if _has_nothing_to_read(text):
        return text
    return console.render_str(to_markup(text), emoji=False)
