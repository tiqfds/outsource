#!/usr/bin/env python3
"""Measure how long the outsource tools take against a pretend Cursor.

This script never talks to the real Cursor API. It starts the same kind of
local pretend server the tests use, then times each tool.

Usage, from a copy of this repo:

    uv run --no-sync python scripts/measure_tools.py
"""

from __future__ import annotations

import asyncio
import json
import socketserver
import statistics
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from unittest import mock

from mcp import Client
from mcp_types import ElicitResult

from outsource import cursor, server

JOB = {"project": "https://github.com/your-name/bakery-website", "task": "Add a contact page."}
YES = ElicitResult(action="accept", content={})
MADE_UP_KEY = "made-up-key"
RUNS = 11
DELAY_S = 0.200


class PretendCursor(BaseHTTPRequestHandler):
    """Answers at once, or after a fixed delay, and never leaves this computer."""

    def do_POST(self):
        delay = getattr(self.server, "delay", 0.0)
        if delay:
            time.sleep(delay)
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.jobs.append({"path": self.path, "body": body})
        self.send_response(201)
        self.end_headers()
        self.wfile.write(json.dumps({"agent": {}, "run": {}}).encode())

    def do_GET(self):
        job_id = "bc-00000000-0000-0000-0000-000000000001"
        runs = f"/v1/agents/{job_id}/runs"
        started = "2026-01-01T08:00:00+00:00"
        item = {"id": "run-0", "status": "FINISHED", "createdAt": started, "durationMs": 1000, "git": {"branches": []}}
        if self.path == runs:
            page = {"items": [item]}
        elif self.path == f"{runs}/run-0":
            page = {**item, "result": "Done."}
        elif self.path == f"{runs}/run-0/stream":
            page = b"id: 1\nevent: done\ndata: {}\n\n"
        else:
            self.send_response(404)
            self.end_headers()
            self.wfile.write(b'{"error":{"code":"agent_not_found","message":"No"}}')
            return
        self.send_response(200)
        self.end_headers()
        self.wfile.write(page if isinstance(page, bytes) else json.dumps(page).encode())

    def log_message(self, *_):
        pass


def summarize(name, samples):
    ordered = sorted(samples)
    p90_index = min(len(ordered) - 1, max(0, int(round(0.9 * (len(ordered) - 1)))))
    return {
        "name": name,
        "n": len(samples),
        "median_ms": round(statistics.median(samples) * 1000, 3),
        "min_ms": round(min(samples) * 1000, 3),
        "max_ms": round(max(samples) * 1000, 3),
        "p90_ms": round(ordered[p90_index] * 1000, 3),
    }


async def run_suite(delay: float):
    temporary = tempfile.TemporaryDirectory()
    folder = Path(temporary.name) / ".outsource"
    folder.mkdir()
    (folder / ".env").write_text(f"CURSOR_API_KEY={MADE_UP_KEY}", encoding="utf-8")
    (folder / "settings.toml").write_text("open_tab = false\n", encoding="utf-8")

    httpd = socketserver.TCPServer(("127.0.0.1", 0), PretendCursor)
    httpd.jobs = []
    httpd.delay = delay
    threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()

    patches = [
        mock.patch.object(server.webbrowser, "open", return_value=True),
        mock.patch.object(server.setup, "open_file"),
        mock.patch.object(server, "FOLDER", folder),
        mock.patch.object(cursor, "API", f"http://127.0.0.1:{httpd.server_address[1]}/v1"),
    ]
    for patcher in patches:
        patcher.start()

    async def answer_box(context, box):
        return YES

    samples = {name: [] for name in ("outsource_to_cursor", "message_cursor", "stop_cursor", "cursor_progress")}
    try:
        async with Client(server.server, elicitation_callback=answer_box, mode="auto") as client:
            await client.call_tool("outsource_to_cursor", JOB)
            job_link = "https://cursor.com/agents/bc-00000000-0000-0000-0000-000000000001"
            await client.call_tool("message_cursor", {"job": job_link, "message": "Make the title bigger."})

            for _ in range(RUNS):
                start = time.perf_counter()
                result = await client.call_tool("outsource_to_cursor", JOB)
                samples["outsource_to_cursor"].append(time.perf_counter() - start)
                if result.is_error:
                    raise RuntimeError(result.content[0].text)
                start = time.perf_counter()
                result = await client.call_tool(
                    "message_cursor", {"job": job_link, "message": "Make the title bigger."}
                )
                samples["message_cursor"].append(time.perf_counter() - start)
                if result.is_error:
                    raise RuntimeError(result.content[0].text)

                start = time.perf_counter()
                result = await client.call_tool("cursor_progress", {"job": job_link})
                samples["cursor_progress"].append(time.perf_counter() - start)
                if result.is_error:
                    raise RuntimeError(result.content[0].text)

                start = time.perf_counter()
                result = await client.call_tool("stop_cursor", {"job": job_link})
                samples["stop_cursor"].append(time.perf_counter() - start)
                if result.is_error:
                    raise RuntimeError(result.content[0].text)
    finally:
        for patcher in patches:
            patcher.stop()
        httpd.shutdown()
        httpd.server_close()
        temporary.cleanup()

    return {
        "delay_s": delay,
        "jobs_seen": len(httpd.jobs),
        "summaries": [summarize(name, values) for name, values in samples.items()],
    }


async def main():
    report = {
        "instant": await run_suite(0.0),
        "delayed_200ms": await run_suite(DELAY_S),
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
