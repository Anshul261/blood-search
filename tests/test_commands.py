from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "reference/python"))
from commands import COMMANDS, matching_commands, parse_input


class CommandTests(unittest.TestCase):
    def test_search_modes_preserve_literal_queries(self):
        for text, expected in (
            ("invoice [1].txt", ("path", "invoice [1].txt")),
            ("/name invoice [1].txt", ("name", "invoice [1].txt")),
            ("/path /mnt/archive/a b", ("path", "/mnt/archive/a b")),
            ("//mnt/archive", ("path", "/mnt/archive")),
            ("/name /secret", ("name", "/secret")),
        ):
            self.assertEqual(parse_input(text), expected)

    def test_prefix_completion_and_auto_choices(self):
        self.assertEqual(matching_commands("/"), list(COMMANDS))
        self.assertEqual([command.token for command in matching_commands("/re")], ["/refresh"])
        self.assertEqual([command.token for command in matching_commands("/auto ")],
                         ["/auto on", "/auto off"])
        self.assertEqual([command.token for command in matching_commands("/auto on")], ["/auto on"])

    def test_unknown_commands_and_extra_arguments_never_dispatch(self):
        for text in ("/exec rm", "/refresh now", "/folders /etc", "/auto on; echo hi"):
            self.assertEqual(parse_input(text)[0], "command")
            self.assertEqual(matching_commands(text), [])

    def test_search_commands_without_query_stay_in_palette(self):
        for text in ("/name", "/name ", "/path "):
            self.assertEqual(parse_input(text)[0], "command")
            self.assertEqual(len(matching_commands(text)), 1)
