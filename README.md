# outsource

MCP server that lets your AI assistant outsource tasks to other agents. Example: Let Claude Code hand off tasks involving coding work in a session you can watch, and get the results back.

> **Status:** in design. Nothing to install yet; the PyPI package only reserves the name.

## Why

AI tools are good at different things: one plans well, another writes code well. Today you pass work between them by hand, copying tasks and results back and forth. outsource lets your assistant hand the task over itself and read back what was done.

## What it does

- **Hands off a task, where you can see it.** Your assistant sends the task to another AI agent (Cursor's coding agent first), and a session opens in your browser so you can watch it work.
- **Brings back proof.** You get the agent's summary plus the real list of changed files (`git diff`), not just its word for it.
- **Keeps you safe.** Every run can be undone with one command, secret files are never saved into git, and only one agent works on a project at a time.

It doesn't plan, review or merge. Your assistant plans and reviews; you decide what to keep.

## How it works

```
 Your AI assistant (Claude Code, Claude desktop, ...)
                     │
                     │  hands off a task
                     ▼
 outsource
   1. checks no other agent is working here, and no secret files
   2. saves a checkpoint, so the run can be undone
                     │
                     ▼
 A new browser tab opens with a Cursor session
   you watch the agent work, live, and can message it
                     │
                     ▼
 Back to your assistant:
   the agent's summary · the files that changed · how to undo it
```

Don't need to watch? The same task can run in the background instead, with no tab, and the results come back the same way.

outsource is an MCP server. MCP (Model Context Protocol) is the standard way AI apps such as Claude Code and the Claude desktop app call outside tools. It runs on your computer, next to your code.

## Install

Coming with the first release:

```bash
claude mcp add --scope user outsource -- uvx outsource
```

Planned for macOS, Linux and Windows (through WSL), with Python 3.11 or newer.
