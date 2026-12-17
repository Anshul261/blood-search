"""Slash-command definitions and parsing, independent of the desktop toolkit."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Command:
    token: str
    description: str
    completion: str


COMMANDS = (
    Command("/name", "Search filenames only", "/name "),
    Command("/path", "Search anywhere in a full path", "/path "),
    Command("/refresh", "Refresh the filename index now", "/refresh"),
    Command("/folders", "Choose which folders to index", "/folders"),
    Command("/auto", "Turn scheduled refresh on or off", "/auto "),
    Command("/help", "Show all commands", "/help"),
)

AUTO_COMMANDS = (
    Command("/auto on", "Refresh every 5 minutes while logged in", "/auto on"),
    Command("/auto off", "Stop scheduled refresh", "/auto off"),
)


def parse_input(text):
    if text.startswith("//"):
        return "path", text[1:]
    if not text.startswith("/"):
        return "path", text
    head, separator, argument = text.partition(" ")
    if head in ("/name", "/path") and separator and argument:
        return head[1:], argument
    return "command", text


def matching_commands(text):
    choices = AUTO_COMMANDS if text.startswith("/auto ") else COMMANDS
    prefix = text.rstrip()
    return [command for command in choices if command.token.startswith(prefix)]
