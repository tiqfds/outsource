"""Starts outsource the way an AI app does and checks the tools it offers."""

import sys
import unittest
from pathlib import Path

from mcp import Client, StdioServerParameters
from mcp_types import ElicitResult

OUTSOURCE = Path(sys.executable).with_name("outsource")
JOB = {"project": "https://github.com/your-name/bakery-website", "task": "Add a contact page."}


def start_outsource(**options):
    return Client(StdioServerParameters(command=str(OUTSOURCE)), read_timeout_seconds=30, **options)


class Server(unittest.IsolatedAsyncioTestCase):
    async def test_offers_exactly_the_four_tools(self):
        async with start_outsource() as client:
            tools = (await client.list_tools()).tools
            instructions = client.instructions or ""
        self.assertEqual(
            {tool.name for tool in tools},
            {"outsource_to_cursor", "message_cursor", "stop_cursor", "cursor_progress"},
        )
        for tool in tools:
            self.assertTrue(tool.description, f"{tool.name} has no description")
            self.assertTrue(tool.title, f"{tool.name} has no title")
            self.assertIsNotNone(tool.annotations, f"{tool.name} has no annotations")
        by_name = {tool.name: tool for tool in tools}
        self.assertTrue(by_name["outsource_to_cursor"].annotations.open_world_hint)
        self.assertFalse(by_name["outsource_to_cursor"].annotations.read_only_hint)
        self.assertTrue(by_name["cursor_progress"].annotations.read_only_hint)
        self.assertTrue(by_name["stop_cursor"].annotations.destructive_hint)
        self.assertIn("question box", instructions)

    async def test_the_question_box_works_in_the_real_program(self):
        # Only ever answer no here: this runs with the real folder, so a yes could send a real job.
        async def say_no(context, box):
            return ElicitResult(action="decline")

        async with start_outsource(elicitation_callback=say_no) as client:
            result = await client.call_tool("outsource_to_cursor", JOB)
        self.assertTrue(result.is_error)
        self.assertIn("didn't say yes", result.content[0].text)


if __name__ == "__main__":
    unittest.main()
