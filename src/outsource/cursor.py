"""Hands jobs and messages to Cursor's cloud agents.

The API: https://docs.grok.com/build/agents-window/cloud-agent/api/endpoints
"""

import json
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from uuid import uuid4

import httpx2

API = "https://api.cursor.com/v1"
JOBS_PAGE = "https://cursor.com/agents"
JOB_ID = re.compile(r"bc-[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")

# A running job never stops sending news, so we have to stop listening at some point.
LISTEN_SECONDS = 10
START_SECONDS = 10  # Cursor can take a few seconds to start a recording
QUIET_SECONDS = 3
SAVE_SECONDS = 30  # a stopped job's record has an end, so we can wait longer for all of it
STOP_CHECKS = 5  # how many times to check that a job stopped, a second apart

ACTIVE = {"CREATING", "RUNNING", "WAITING_FOR_BACKGROUND_WORK"}
INNER_STEPS = {"get_mcp_tools", "todo_write"}  # Cursor's housekeeping, which says nothing about the job

ACCESS_GUIDE = """\
Cursor couldn't open this project. Nothing was started.

Check that the link is right. If the project is private, let Cursor in:
1. Open https://grok.com/dashboard/integrations
2. Next to GitHub, click Connect (or Manage).
3. Choose "Selected repositories" and pick this project.
4. Then ask for the job again."""

_client_lock = threading.Lock()
_client: httpx2.Client | None = None


class CursorError(Exception):
    """Cursor didn't take it, or we can't tell. The message is for the user and never contains the key."""


class KeyRejected(CursorError):
    """Cursor doesn't accept the user's key."""


@dataclass
class Activity:
    """What Cursor has said and done so far."""

    todos: list[tuple[str, str]] = field(default_factory=list)  # each item and its status, such as "COMPLETED"
    last_step: str = ""
    last_said: str = ""


@dataclass
class Work:
    """Everything we can recover of a job that wasn't finished."""

    activity: Activity = field(default_factory=Activity)
    files: dict[str, str] = field(default_factory=dict)  # each file Cursor edited, as it last left it
    unreadable: list[str] = field(default_factory=list)  # files it edited, but without the text
    steps: list[str] = field(default_factory=list)
    complete: bool = True


@dataclass
class Progress:
    """How a job is going."""

    link: str
    status: str
    seconds: float | None  # None when Cursor didn't give a usable time
    pull_requests: list[str]
    branches: list[str]  # Cursor names these early, so a name doesn't mean the code is on GitHub
    activity: Activity | None  # None if Cursor doesn't have it anymore, or we couldn't read it
    final_words: str | None  # Cursor's last message, once it has stopped


def start_job(key: str, model: str, project: str, job: str, open_pr: bool) -> str:
    """Give Cursor a job and return the link to it."""
    # Choosing the id ourselves means we know the job's link even if Cursor's reply never arrives.
    job_id = f"bc-{uuid4()}"
    link = f"{JOBS_PAGE}/{job_id}"
    body = {"agentId": job_id, "prompt": {"text": job}, "repos": [{"url": project}], "autoCreatePR": open_pr}
    if model != "default":
        body["model"] = {"id": model}

    reply = _send(key, "/agents", body, "job", link)
    if reply.is_success:
        return link
    code, said = _problem(reply, key)
    if code == "repository_access":
        raise CursorError(ACCESS_GUIDE)
    raise CursorError(f"Cursor didn't take the job. It said: {said}")


def send_message(key: str, job: str, message: str) -> str:
    """Add a message to a job that's already been sent, and return the link to that job."""
    job_id = _job_id(job)
    link = f"{JOBS_PAGE}/{job_id}"
    path = f"/agents/{job_id}/runs"
    body = {"prompt": {"text": message}}

    # "steer" reaches Cursor while it works, or waits its turn. Without it, Cursor refuses messages while it's busy.
    reply = _send(key, path, body | {"delivery": "steer"}, "message", link)
    code, said = _problem(reply, key)
    if code == "feature_unavailable":  # not on every account, and nothing was delivered
        reply = _send(key, path, body, "message", link)
        code, said = _problem(reply, key)
    if reply.is_success:
        return link
    if code == "agent_busy":
        raise CursorError("Cursor is still busy with this job, so it didn't take the message. Try again when it's done.")
    if code == "agent_not_found":
        raise CursorError(f"Cursor can't find this job: {link}. Nothing was sent.")
    raise CursorError(f"Cursor didn't take the message. It said: {said}")


def look_at_job(key: str, job: str) -> Progress:
    """See how a job is going. Only reads: Cursor isn't interrupted and gets no extra work."""
    job_id = _job_id(job)
    link = f"{JOBS_PAGE}/{job_id}"
    runs = f"/agents/{job_id}/runs"
    rounds = _rounds(key, runs, link)  # each message can start a new round of work; newest first
    if not rounds:
        raise CursorError(f"Cursor hasn't started this job yet. You can look at it here: {link}")
    for run in rounds:
        activity = _read_activity(key, f"{runs}/{run['id']}/stream")
        # Right after a job is stopped, Cursor adds a round where nothing happens and calls it finished.
        if run["status"] in ACTIVE or activity is None or activity.last_step or activity.last_said:
            break
    else:
        run = rounds[0]
    return _report(key, job_id, run, activity, rounds)


def stop_job(key: str, job: str) -> tuple[bool, Progress]:
    """Make Cursor stop, and check that it did. Returns whether this stopped it, and how far it got."""
    job_id = _job_id(job)
    link = f"{JOBS_PAGE}/{job_id}"
    runs = f"/agents/{job_id}/runs"
    rounds = _rounds(key, runs, link)
    working = [run for run in rounds if run["status"] in ACTIVE]
    if not working:
        return False, look_at_job(key, job)

    run_path = f"{runs}/{working[0]['id']}"
    said = ""
    try:
        reply = _http().post(f"{API}{run_path}/cancel", headers=_headers(key), timeout=30)
        if not reply.is_success:
            said = f" It said: {_problem(reply, key)[1]}"
    except httpx2.TransportError:
        pass  # it may have stopped anyway, so look
    for _ in range(STOP_CHECKS):
        try:
            run = _get(key, run_path, link)
        except CursorError:
            break
        if not isinstance(run.get("status"), str):
            break  # we can't tell whether it stopped
        if run["status"] not in ACTIVE:
            # Report on this round, not the newest: Cursor adds an empty one right after a stop.
            rounds = [{**item, **run} if item.get("id") == run.get("id") else item for item in rounds]
            progress = _report(key, job_id, run, _read_activity(key, f"{run_path}/stream"), rounds)
            return run["status"] == "CANCELLED", progress
        time.sleep(1)
    raise CursorError(f"We couldn't confirm that Cursor stopped.{said} Check here, and stop it there if it's working: {link}")


def _report(key: str, job_id: str, run: dict, activity: Activity | None, rounds: list) -> Progress:
    """Put together what we know about the job, using this round for status and the last message."""
    link = f"{JOBS_PAGE}/{job_id}"
    final_words = None
    if run["status"] not in ACTIVE:
        try:
            result = _get(key, f"/agents/{job_id}/runs/{run['id']}", link).get("result")  # kept after the activity is gone
        except CursorError:
            result = None  # the stop is already confirmed, so a missing last message must not hide it
        final_words = _plain(result) if isinstance(result, str) else None
    git = run.get("git")
    branches = git.get("branches") if isinstance(git, dict) else None
    branches = branches if isinstance(branches, list) else []
    names = []
    for branch in branches:
        if not isinstance(branch, dict) or not branch.get("branch"):
            continue
        name = f"{branch['branch']} in {branch['repoUrl']}" if branch.get("repoUrl") else branch["branch"]
        names.append(_plain(str(name)))
    return Progress(link, run["status"], _job_seconds(rounds, run), _pull_requests(rounds), names, activity, final_words)


def _job_seconds(rounds: list, chosen: dict) -> float | None:
    """Total usable time over the job. Empty rounds newer than the one we report are left out."""
    times = []
    reached = False
    for item in rounds:
        if not isinstance(item, dict):
            continue
        if item.get("id") == chosen.get("id"):
            reached = True
            item = chosen  # after a stop, this round has the time Cursor just recorded
        elif not reached:
            continue  # Cursor adds an empty round right after a stop
        seconds = _seconds(item)
        if seconds is not None:
            times.append(seconds)
    if not reached:
        return _seconds(chosen)
    return sum(times) if times else None


def _pull_requests(rounds: list) -> list[str]:
    """Pull request links from every round, oldest first, without repeats."""
    links = []
    for run in reversed(rounds):
        git = run.get("git") if isinstance(run, dict) else None
        branches = git.get("branches") if isinstance(git, dict) else None
        if not isinstance(branches, list):
            continue
        for branch in branches:
            url = branch.get("prUrl") if isinstance(branch, dict) else None
            if isinstance(url, str) and url:
                url = _plain(url)
                if url not in links:
                    links.append(url)
    return links


def _seconds(run: dict) -> float | None:
    """How long this round took, or None if Cursor didn't give a usable time."""
    duration = run.get("durationMs")
    if isinstance(duration, (int, float)) and not isinstance(duration, bool):
        return duration / 1000
    if run.get("status") not in ACTIVE:
        return None  # an ended job without a duration must not get a made-up time
    created = run.get("createdAt")
    if not isinstance(created, str):
        return None
    try:
        started = datetime.fromisoformat(created)
    except ValueError:
        return None
    if started.tzinfo is None:
        return None
    return (datetime.now(timezone.utc) - started).total_seconds()


def _rounds(key: str, runs: str, link: str) -> list:
    """The rounds of work on a job, newest first."""
    page = _get(key, runs, link)
    items = page.get("items") if isinstance(page, dict) else None
    if not isinstance(items, list) or not all(isinstance(run, dict) and "id" in run and "status" in run for run in items):
        raise CursorError(f"Cursor's list of work on this job can't be read. You can look at it here: {link}")
    return items


def unfinished_work(key: str, job: str) -> Work:
    """Collect what Cursor made and did, over every round of work on this job."""
    job_id = _job_id(job)
    runs = f"/agents/{job_id}/runs"
    work = Work()
    for run in reversed(_rounds(key, runs, f"{JOBS_PAGE}/{job_id}")):  # oldest first, so newer files win
        if _read_activity(key, f"{runs}/{run['id']}/stream", work, SAVE_SECONDS) is None:
            work.complete = False
    return work


def _keep_step(work: Work, step: dict) -> None:
    """Add a finished step to the work: the file it left behind, and a line about what happened."""
    name = step.get("name", "")
    if step.get("status") != "completed" or name in INNER_STEPS:
        return
    details, result = step.get("args"), step.get("result")
    details = details if isinstance(details, dict) else {}
    result = result if isinstance(result, dict) else {}
    success = result.get("success")
    success = success if isinstance(success, dict) else {}

    path = _in_project(details.get("path") or success.get("path") or "")
    if name == "edit_file" and path and "error" not in result:
        if isinstance(success.get("afterFullFileContent"), str):
            work.files[path] = _plain(success["afterFullFileContent"])
        elif path not in work.unreadable:
            work.unreadable.append(path)

    line = f"- {name}: {_shorten(str(details.get('command') or path or json.dumps(details)), 500)}"
    if "error" in result:
        line += f"\n  - Error: {_shorten(json.dumps(result['error']), 1000)}"
    elif success.get("stdout"):
        line += f"\n  - Printed: {_shorten(str(success['stdout']), 500)}"
    work.steps.append(line)


def _in_project(path: str) -> str:
    """A file's place in the project, without the folder names on Cursor's computer."""
    return _plain(re.sub(r"^/agent/repos/[^/]+/", "", str(path)))


def _job_id(job: str) -> str:
    """The job's id, from its link."""
    found = JOB_ID.search(job)
    if not found:
        raise CursorError(f"That isn't a link to a Cursor job: {job}. Nothing was sent. The links are at {JOBS_PAGE}")
    return found[0]


def _http() -> httpx2.Client:
    """One HTTP client for the life of the process, so each call does not start from scratch."""
    global _client
    with _client_lock:
        if _client is None:
            _client = httpx2.Client(timeout=60)
        return _client


def _headers(key: str) -> dict[str, str]:
    if not (key.isascii() and key.isprintable()):  # can't be sent, and the error would show the key
        raise KeyRejected("Your Cursor key has a character that keys don't have. Nothing was sent to Cursor.")
    return {"Authorization": f"Bearer {key}"}


def _get(key: str, path: str, link: str) -> dict:
    """Read something from Cursor."""
    try:
        reply = _http().get(f"{API}{path}", headers=_headers(key), timeout=30)
    except httpx2.TransportError:
        raise CursorError(f"Couldn't reach Cursor to check the job. You can look at it here: {link}") from None
    if reply.is_success:
        data = _json_object(reply)
        if data is None:
            raise CursorError(f"Cursor's reply can't be read. You can look at it here: {link}")
        return data
    if reply.status_code == 401:
        raise KeyRejected("Cursor didn't accept your key, so it didn't show the job.")
    code, said = _problem(reply, key)
    if code == "agent_not_found":
        raise CursorError(f"Cursor can't find this job: {link}")
    raise CursorError(f"Cursor didn't show the job. It said: {said}\nYou can look at it here: {link}")


def _read_activity(key: str, path: str, work: Work | None = None, seconds: float = LISTEN_SECONDS) -> Activity | None:
    """Replay what Cursor said and did in one round, from its start until now. With `work`, also keep the results."""
    activity = work.activity if work else Activity()
    said_is_over = True
    event = ""
    stop_at = time.monotonic() + seconds
    while True:
        started = False
        retry_in = None
        try:
            # Wait longer for the recording to start than for a later silence.
            wait = httpx2.Timeout(START_SECONDS, connect=START_SECONDS)
            with _http().stream("GET", f"{API}{path}", headers=_headers(key), timeout=wait) as reply:
                started = True
                reply.request.extensions.setdefault("timeout", {})["read"] = QUIET_SECONDS
                if reply.status_code == 429:
                    retry_in = _retry_after(reply)
                    if retry_in is None:
                        activity.last_said = _plain(activity.last_said)
                        return None
                elif not reply.is_success:
                    activity.last_said = _plain(activity.last_said)
                    return None
                else:
                    for line in reply.iter_lines():
                        name, _, value = line.partition(":")
                        if name == "event":
                            event = value.strip()
                        elif name == "data" and event in {"assistant", "tool_call"}:
                            data = _event_data(value)
                            if data is None:
                                if work:
                                    work.complete = False
                                continue
                            if event == "assistant":  # arrives a few letters at a time
                                text = data.get("text", "")
                                if not isinstance(text, str):
                                    if work:
                                        work.complete = False
                                    continue
                                activity.last_said = text if said_is_over else activity.last_said + text
                                said_is_over = False
                            else:
                                said_is_over = True
                                _add_step(activity, data)
                                if work:
                                    _keep_step(work, data)
                        if event == "done" or time.monotonic() > stop_at:
                            break
        except httpx2.ReadTimeout:
            if not started:
                activity.last_said = _plain(activity.last_said)
                return None  # the recording never started, so we can't tell what happened
            # quiet for a while: we have everything so far
        except httpx2.TransportError:
            activity.last_said = _plain(activity.last_said)
            return None
        if retry_in is None:
            break
        left = stop_at - time.monotonic()
        if retry_in > left:
            activity.last_said = _plain(activity.last_said)
            return None  # waiting would go past the time this read is allowed
        time.sleep(retry_in)
    if work and event != "done":
        work.complete = False
    activity.last_said = _plain(activity.last_said)  # join split emoji, then replace a leftover half
    return activity


def _retry_after(reply: httpx2.Response) -> float | None:
    """Seconds Cursor asked us to wait, or None if it didn't say."""
    try:
        wait = float(reply.headers.get("Retry-After", ""))
    except ValueError:
        return None
    return wait if wait >= 0 else None


def _event_data(value: str) -> dict | None:
    """One recording event, or None if it isn't a JSON object."""
    try:
        data = json.loads(value)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _add_step(activity: Activity, step: dict) -> None:
    """Remember a step if it's Cursor's to-do list, or something a person would recognize as work."""
    name = step.get("name", "")
    if name == "todo_write":
        try:
            todos = step["result"]["success"]["todos"]
            activity.todos = [
                (_plain(todo["content"]), todo["status"].removeprefix("TODO_STATUS_")) for todo in todos
            ]
        except (KeyError, TypeError, AttributeError):
            pass  # not finished writing it, or Cursor changed its shape, which its docs don't describe
    if name in INNER_STEPS or not name:
        return
    details = step.get("args")
    details = details if isinstance(details, dict) else {}
    path = _in_project(details.get("path", ""))
    if name == "edit_file" and path:
        activity.last_step = f"edited {path}"
    elif name == "read_file" and path:
        activity.last_step = f"read {path}"
    elif name == "run_terminal_cmd" and details.get("command"):
        activity.last_step = f"ran a command: {_shorten(details['command'], 100)}"
    elif name == "task":
        activity.last_step = "gave part of the work to a helper"
    elif step.get("status") == "completed" or details:
        activity.last_step = f"used its {name} tool"
    activity.last_step = _plain(activity.last_step)


def _plain(value: object) -> str:
    """Turn Cursor's value into text. Join a split emoji, and replace a leftover half."""
    text = value if isinstance(value, str) else str(value)
    return text.encode("utf-16", "surrogatepass").decode("utf-16", "replace")


def one_line(value: object) -> str:
    """Cursor's value, safe to put in a reply: broken characters replaced, and kept on one line."""
    return " ".join(_plain(value).split())


def _shorten(text: object, limit: int) -> str:
    text = one_line(text)
    return text if len(text) <= limit else f"{text[:limit]}..."


def _send(key: str, path: str, body: dict, what: str, link: str) -> httpx2.Response:
    """Send something to Cursor once. Never tries again by itself, so the user can't pay for the same work twice."""
    try:
        reply = _http().post(f"{API}{path}", headers=_headers(key), json=body, timeout=60)
    except (httpx2.ConnectError, httpx2.ConnectTimeout):
        raise CursorError("Couldn't reach Cursor. Nothing was sent. Check your internet connection.") from None
    except httpx2.TransportError:
        raise CursorError(_unsure("We lost the connection", what, link)) from None
    if reply.is_server_error:
        raise CursorError(_unsure("Cursor had a problem", what, link))
    if reply.status_code == 401:
        raise KeyRejected(f"Cursor didn't accept your key, so it didn't take the {what}.")
    if reply.is_success and _json_object(reply) is None:
        raise CursorError(_unsure("Cursor's reply couldn't be read", what, link))
    return reply


def _json_object(reply: httpx2.Response) -> dict | None:
    """The reply body if it is a JSON object, or None if it isn't Cursor's data."""
    try:
        data = reply.json()
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _unsure(what_happened: str, what: str, link: str) -> str:
    return (
        f"{what_happened}, so we don't know if Cursor got your {what}. Don't send it again yet.\n"
        f"Check here first: {link}\n"
        f"If that page doesn't show the job, look for it in {JOBS_PAGE}"
    )


def _problem(reply: httpx2.Response, key: str) -> tuple[str, str]:
    """The code and message in Cursor's error, or just the status if the reply isn't in the expected shape."""
    try:
        error = reply.json()["error"]
        code = error["code"] if isinstance(error.get("code"), str) else ""
        message = error.get("message")
        said = _without_key(message, key) if isinstance(message, str) else f"error {reply.status_code}"
        return code, said
    except (ValueError, KeyError, TypeError, AttributeError):
        return "", f"error {reply.status_code}"


def _without_key(text: str, key: str) -> str:
    """Cursor's words, with the key taken out if Cursor repeated it."""
    return text.replace(key, "[hidden]") if key else text
