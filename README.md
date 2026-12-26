# outsource

**Let your AI assistants work with each other.**

outsource lets your AI assistant hand a coding job to Cursor, so you don't have to copy messages between them. It's for people who already use both.

## Why it exists

Claude is good at planning, and Cursor is good at coding, but they can't talk to each other. Today a person carries every message between them: copy the plan into Cursor, wait, then copy the result back.

outsource does the carrying. You tell Claude to outsource a job, and Cursor gets it.

## What it does and doesn't do

- Hands a coding job from Claude to Cursor, after you say yes in a question box.
- Opens Cursor's page in your browser so you can watch, or gives Claude the link if you turn the tab off.
- Lets you add to a job that's already been sent.
- Asks Cursor to open a pull request when it finishes, unless you say not to. A pull request is a proposed change you can look at before it joins the project. Your project changes only if you merge it.
- Shows you how a job is going, without interrupting Cursor.
- Stops a job when you ask, and saves Cursor's unfinished work so Claude can finish it if you want.
- Planning stays with your assistant, and merging stays with you.

## How it works

```text
YOU        "Outsource this job to Cursor: ..."
  |
CLAUDE     asks outsource to hand the job over
  |
OUTSOURCE  shows you the project and the job, then starts a Cursor session
  |
CURSOR     works on its own computers, on a separate branch
  |
YOU        look at the changes, then merge them or leave them out
```

outsource is an MCP server: a small program that gives an AI app extra tools. Claude, or another app that can use MCP servers, starts `outsource`. That program lives in `src/outsource`. `server.py` offers the tools, `cursor.py` talks to Cursor, `saved.py` saves a stopped job's work, `setup.py` runs setup, and `config.py` reads your key and settings.

Your key and settings stay in a folder called `.outsource` in your home folder, outside every project. Cursor works on a separate branch: a copy of the project where the job can change files. A session is one Cursor job you can watch.

## Quick start

You need:

- [Claude Code](https://code.claude.com/docs/en/setup), the version of Claude that works on code. outsource asks before it sends a job, and Claude Code can show that question box.
- [Git](https://git-scm.com/downloads), which downloads outsource.
- [uv](https://docs.astral.sh/uv/getting-started/installation/), which installs outsource. It also gets Python 3.11 or newer if you don't have it.
- A Cursor key: a private code that lets outsource start work on your Cursor account. You can create one on [Cursor's API keys page](https://grok.com/dashboard/api-keys).

### 1. Install outsource

Run these in a terminal:

```text
uv tool install git+https://github.com/tiqfds/outsource
uv tool update-shell
```

The first command ends with `Installed 1 executable: outsource`. The second lets your terminal find it. Close the terminal and open a new one before you go on.

### 2. Add your Cursor key

```text
outsource setup
```

The first time, you should see something like this:

```text
Welcome to outsource.

I've made a folder for your key and settings:
   <your home folder>/.outsource

Do you want to add your Cursor key now? (yes / no)
```

Say yes and the key file opens. Paste your key after `CURSOR_API_KEY=` and save, then press Enter in the terminal. Never put your key in a chat or a project.

Setup prints `You're ready.`, where your settings file is, and how long a stopped job's progress is kept. Then it asks one last question:

```text
Do you want to open your settings now? (yes / no)
```

Say yes to change them straight away, or no to keep the starting values.

### 3. Connect it to Claude

```text
claude mcp add --scope user outsource -- outsource
claude mcp list
```

`--scope user` makes outsource available in all your projects. The list should show `outsource` with `Connected` next to it. If Claude Code was already open, start a new session so it can find outsource.

Next, [let Cursor open your project](#let-cursor-open-your-project). Then you can [outsource a job](#outsource-a-job).

## Using it

### Let Cursor open your project

Cursor works on its own computers, so it needs your permission to open your project on GitHub. You do this once for each project.

1. Open [Cursor's integrations page](https://grok.com/dashboard/integrations).
2. Next to GitHub, click **Connect**, or **Manage** if it's already connected.
3. Choose **Selected repositories** and pick the projects you want Cursor to work on.

To take the permission away, click **Disconnect** on the same page.

Example: after you connect GitHub and pick `bakery-website`, Cursor can open that project when you outsource a job.

### Outsource a job

Tell Claude what you want done and give it the link to your project:

> Outsource this job to Cursor: change some code for me in `<link to your project>`

A box shows you the project and the job. Nothing goes to Cursor unless you say yes. If the job isn't right, say no and tell Claude what to change. If you think of something small later, [add it to the job](#add-to-a-job).

Want Cursor to ask you before it does something, such as deleting files? Say so when you give Claude the job.

Then Cursor's page opens so you can watch. When Cursor finishes, it opens a pull request, and your project only changes if you merge it.

If the connection drops, outsource doesn't send the job again, so you never pay for it twice. It gives you a link to check whether Cursor got it.

### Skip a pull request

Don't want a pull request? Say so when you give Claude the job. The work waits on its own branch.

> Outsource this job to Cursor: add a contact page in `https://github.com/your-name/bakery-website`. Don't open a pull request for this one.

To be asked every time, change the `pull_request` setting to `"ask"`. Then the question box asks whether to open a pull request, and it starts on yes.

### Add to a job

Want to add something? Say it to Claude. It goes to the job you already sent, without another box. If you have several jobs and it isn't clear which one you mean, Claude asks.

> Tell Cursor to make the title bigger.

### Check on a job

Ask Claude how it's going. outsource looks at what Cursor has done so far. It doesn't message Cursor, so checking doesn't slow the job down.

> How is Cursor doing with the bakery website?

You get something like this:

```text
Cursor has been working for 4 minutes.
Its to-do list:
- [done] Build home page
- [now] Build contact page with form
- [to do] Check the pages in the browser
The last thing it did: edited contact.html
Watch it here: <link to the job>
```

The time is Cursor's total working time on the job, over every round. If Cursor has opened a pull request, you get that link too, including one from an earlier round. You decide whether something is wrong: Claude is told not to take over the job unless you say yes.

Cursor only keeps the details for a while (about 24 hours). After that you still see whether the job finished, and its link.

### Stop a job

Tell Claude to stop it.

> Stop Cursor on the bakery website.

outsource tells Cursor to stop, checks that it did, and shows you how far it got. Your main project doesn't change.

Cursor's unfinished code often hasn't reached GitHub yet, so outsource saves Cursor's progress on your computer: the files it edited, and notes on what it did. It's in `.outsource/stopped` in your home folder. Files that Cursor made by running commands aren't included. If a file can't be saved, outsource names it. If the progress can't be saved, outsource tells you.

**Saved progress is kept for 7 days.** After that, outsource deletes it the next time you stop a job. Copy anything you want to keep.

Claude then asks whether you want it to finish the job:

- **Yes:** Claude is told to continue from Cursor's work on a separate branch and open a pull request, so you can check it before you merge.
- **No:** nothing else happens. If you want Cursor to carry on later, add a message to the same job.

### Change your settings

Run `outsource setup` again and say yes when it asks about your settings. It keeps the key and settings you already have.

You can also open the file yourself. It's `settings.toml` in the `.outsource` folder:

- **Windows:** `C:\Users\<your name>\.outsource\settings.toml`
- **Mac:** `/Users/<your name>/.outsource/settings.toml`
- **Linux:** `/home/<your name>/.outsource/settings.toml`

Example: to get a link from Claude instead of a browser tab, set `open_tab = false` in that file and save.

### Update or remove outsource

To get the newest version:

```text
uv tool upgrade outsource
```

To remove it, disconnect it from Claude first:

```text
claude mcp remove --scope user outsource
uv tool uninstall outsource
```

Your key, settings and saved progress stay in the `.outsource` folder in your home folder. Delete that folder if you don't want them anymore.

## Reference

### Settings

| Setting | Starts as | What it does |
| --- | --- | --- |
| `open_tab` | `true` | Opens Cursor's session in your browser when a job starts. With `false`, Claude gives you a link instead. |
| `model` | `"default"` | The AI model Cursor uses. With `"default"`, Cursor chooses. |
| `pull_request` | `"automatic"` | Whether Cursor opens a pull request when it's done. With `"automatic"`, always. With `"ask"`, you choose in the question box before each job. |

What you say about a pull request for one job beats the setting for that job only. A setting left out of the file keeps its starting value.

### Tests

From a copy of this repo, with uv installed:

```text
uv sync --locked
uv run --no-sync python -m unittest discover -s tests -v
```

You should see the tests run and finish with `OK`. The same commands run in CI on Ubuntu, macOS, and Windows, with Python 3.11.

The privacy tests, which plant fake leaks and check that the checker finds them:

```text
python -m unittest discover -s tests/privacy -v
```

To scan the files git tracks:

```text
python scripts/privacy_check.py tracked
```

To time the tools against a pretend Cursor on this computer:

```text
uv run --no-sync python scripts/measure_tools.py
```

### Folder layout

```text
src/outsource/     the MCP server, setup, settings, and the Cursor client
tests/             server, setup, and settings tests
tests/privacy/     planted-leak tests for the privacy checker
hooks/             git hooks that block commits with personal data
scripts/           the privacy checker, and a timer for the tools
.github/workflows/ CI for the tests and the privacy scans
```

### Contributing

Install the privacy hooks once in this repo:

```text
git config core.hooksPath hooks
```

They need Python 3.9 or newer. Run the tests above before you open a pull request.

### License

outsource is source available under the [Functional Source License (FSL-1.1-MIT)](LICENSE.md). In plain words:

- It's free to use, including at work. You can read the code, change it and share it.
- You can't use it to make a competing commercial product or service.
- Each version becomes available under the MIT license, which has very few limits, two years after it comes out.

The license file is what counts if this summary leaves something out.

**Curious?** [Open an issue](https://github.com/tiqfds/outsource/issues) and ask.
