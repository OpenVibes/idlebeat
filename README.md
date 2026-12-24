<p align="center">
  <img src="web/icon.svg" width="72" height="72" alt="">
</p>
<h1 align="center">Idlebeat</h1>
<p align="center">
  The heartbeat of every coding agent, on every machine.<br>
  Every Claude Code, Codex, Gemini CLI, Antigravity and OpenCode session, running or long finished, from your phone.<br>
  Self-hosted. Over Tailscale. No cloud, no account.
</p>
<p align="center">
  <a href="https://idlebeat.servewell.site/">Website</a> ·
  <a href="https://github.com/OpenVibes/idlebeat/releases/latest">Download</a> ·
  <a href="#install-a-server">Install a server</a>
</p>
<p align="center">
  <a href="https://github.com/OpenVibes/idlebeat/releases/latest/download/Idlebeat_demo.mp4">Watch the 62-second launch film (MP4)</a>
</p>

![The dashboard: eight agents grouped by project folder, each with its model and how full its context is](site/assets/shots/dashboard.png)

You start Claude Code in one project, Codex in another, a one-shot run over SSH, and an editor session you forgot about. Idlebeat puts them in one list per machine:

- **Grouped by project folder**, newest first, with per-agent filters and search (folder, PID, tmux name, app).
- **Working or idle**: CPU of the agent and its child processes over the last seconds.
- **Where it lives**: Terminal, VS Code, Antigravity, the Claude app, an SSH login or a tmux session. One-shot runs (`claude -p`, `codex exec`) are tagged.
- **Sandboxed** sessions (running in their own mount namespace, such as bubblewrap) are tagged.
- **Your last prompt** under every session, so you know which one is which.
- **Start** any agent in a folder, with the model and effort you pick and a first prompt, in a new tmux session; **attach** to it from anywhere; **stop** it when you're done.
- **Earlier sessions**: every conversation your agents have kept, newest first, with search. Read one, reopen it, or carry on in another agent.
- **Context**: how full each session's context window is. **Compact** it in place, or have any agent write a brief that a new session (of any agent) carries on from.
- **Model and effort**: switch either in a running session; the conversation stays.
- **Any agent CLI**: OpenCode is built in, and you can add others (Qwen Code, Copilot CLI, Aider, your own…) from the app.
- **Chat** with a session: open it to read your prompts and its replies (tool steps folded), send the next prompt, or watch its terminal and press keys.
- **Hierarchy**: which agent works for which, across computers, as a chart with every agent's state, model, account and usage limit. Managers can keep it themselves [through MCP](#hierarchy).
- **Subagents**: see what a Claude Code session handed off, which are still running, and read each one's own conversation.
- **Files from your agents**: an MCP server on each machine lets agents send you a file, a folder or a note; it shows up in the app's inbox.
- **Continue anywhere**: when a session hits its usage limit, fork it in the same CLI with the full conversation, or hand it over to another CLI. **Export** any session as Markdown.
- **Account keys** per server: viewers can look, operators can also chat, start and stop, agent keys can only send files and keep the hierarchy.

It recognises `claude`, `codex`, `gemini`, `agy` (Antigravity CLI) and `opencode`, including npm launchers, the Claude desktop app's sessions and editor integrations, plus the CLIs you add yourself.

![The Hierarchy tab: a manager, its leads and their workers as a tree, and one agent's details with its account and limits](site/assets/shots/hierarchy-agent.png)

<p align="center">
  <img src="site/assets/shots/chat.png" width="49%" alt="A session open beside the list: prompts, replies and a message box">
  <img src="site/assets/shots/history.png" width="49%" alt="Earlier sessions: every conversation the agents on this server have kept">
</p>
<p align="center">
  <img src="site/assets/shots/compact.png" width="49%" alt="Compacting a session: one agent writes a brief, another carries on from it">
  <img src="site/assets/shots/handoff.png" width="49%" alt="Continuing a Codex session that hit its usage limit in Claude Code">
</p>

## Apps

| | |
|---|---|
| **Mac app** | `Idlebeat-mac.dmg` from [Releases](https://github.com/OpenVibes/idlebeat/releases/latest). macOS 14+, Apple silicon and Intel. Shows **This Mac** with no setup, plus any servers you add. Ad-hoc signed, not notarised: right-click → Open the first time. |
| **Android app** | `Idlebeat-android.apk` from [Releases](https://github.com/OpenVibes/idlebeat/releases/latest). Native (Kotlin + Jetpack Compose, 3 MB, Android 10+): every server's sessions, running and earlier, the hierarchy, chat, models, compaction, terminal, subagents, files, and **notifications** when an agent finishes, needs you, hits a limit or sends a file. Reply right from the notification. |
| **Browser** | Open `http://<server tailscale ip>:8840` on any device in your tailnet. |

<p align="center">
  <img src="site/assets/shots/android-board.png" width="24%" alt="The Android app: agents on a server, grouped by folder">
  <img src="site/assets/shots/android-hierarchy.png" width="24%" alt="The hierarchy on the phone: a manager, its leads and their workers">
  <img src="site/assets/shots/android-chat.png" width="24%" alt="A chat with a Claude Code session on the phone">
  <img src="site/assets/shots/android-history.png" width="24%" alt="Earlier sessions on the phone">
</p>
<p align="center">
  <img src="site/assets/shots/android-model.png" width="24%" alt="Changing a session's model and effort on the phone">
  <img src="site/assets/shots/android-compact.png" width="24%" alt="Compacting a session on the phone">
  <img src="site/assets/shots/android-handoff.png" width="24%" alt="Continuing a session in another agent on the phone">
  <img src="site/assets/shots/android-notification.png" width="24%" alt="Notifications: an agent needs you, one finished, one hit its usage limit, a file arrived">
</p>

**Mac app:** **Add server…** saves a server's address, a name and (optionally) its key, so you sign in once. Control-click a server to forget its key or remove it. ⌘R reconnects. In **This Mac**, **New session** opens the agent in Terminal in the folder you pick, and **Open folder** shows a session's folder in Finder. Click a session there to read its chat, subagents and export it; sessions on the Mac run in Terminal or an editor, so they're read-only, and **Continue** opens the new session in Terminal. Earlier sessions on the Mac are listed too.

**Android app:** add a server with its Tailscale address and a key, or open a pairing link (below). Keys are stored encrypted with Android's Keystore. Tap a session for its chat; long lists group by folder, filter by agent and search. **Settings** picks which notifications you get and how quickly (below).

**Keyboard** (all clients): `/` search, `n` new session, `t` hierarchy, `r` refresh, `Esc` close a panel.

## Sessions

Click a session (operator key) to open it.

- **Chat** reads the CLI's own files on that machine: Claude Code's `~/.claude/projects`, Codex's `~/.codex/sessions`, Gemini CLI's saved chats, Antigravity's and OpenCode's databases. Prompts you typed while the agent was busy are marked *sent while busy*.
- **Sending** works for sessions in tmux (the ones Idlebeat starts, or any you start in tmux yourself): the text is pasted into the pane and Enter is pressed. The **Terminal** tab shows the pane and has keys for menus (Esc, arrows, Enter, Tab, Ctrl-C). Sessions in a plain terminal or an editor are read-only.
- **Subagents** lists the Claude Code subagents of a session, with their task, model, and whether they're still running; open one to read its conversation. *Ask to stop* sends the parent a prompt; subagents can't be killed from outside.
- **Export** downloads the conversation as Markdown (the Mac app saves it to Downloads).

### Earlier sessions

The **Earlier** tab lists every conversation the CLIs on that server still have on disk, with its folder, model and how full its context got. Search looks at titles, prompts, folders and models; one-shot runs (`claude -p`, `codex exec`) are hidden until you ask for them. Open one to read it, then **Continue**:

- **Reopen it** in the same CLI, where it left off (`claude --resume`, `codex resume`, `opencode --session`…). A running session can be **forked** instead where the CLI allows it (Claude Code, Codex, OpenCode).
- **Hand it over** to any other agent: Idlebeat writes the conversation to `.idlebeat/handoff-*.md` in the project (with a `.gitignore` of its own) and starts the new agent with a prompt to read it and carry on. When a session shows a usage-limit message, a banner offers this.

### Context and compaction

Each session shows how much of its model's context window it is using, read from the CLI's own records. **Compact** frees it up, in one of two ways:

- **In place**: the CLI's own command (`/compact`, or `/compress` in Gemini CLI), typed into the session.
- **Into a new session**: an agent of your choice, on the model you choose, reads the whole conversation and writes a short brief (goal, decisions, state, problems, next steps). A new session, in any agent, starts from that brief with an almost empty window. It runs as a job on the server, so you can close the app; the old session can be stopped once the new one is up.

### Model and effort

Pick both when you start or continue a session, or tap the model in an open one. The lists come from the CLIs themselves (what your account may use), and **Default** leaves the CLI's own setting alone. Switching in a running session reopens the same conversation with the new model; the CLI's usual default stays as it is.

### Agents, and adding your own

**Agents** (the sliders icon) lists the CLIs on that server and their models. To add another, pick a preset (Qwen Code, GitHub Copilot CLI, Aider, Cursor CLI, Goose, Crush) or describe your own: a name, a command, and, if it has them, how it takes a model, an effort, a first prompt and a compact command. Idlebeat then starts it, shows its terminal, types into it, and hands its work over. It can't read that CLI's own files, so its history is what its terminal showed.

Adding a CLI means running a command as the service's user, so on a server that doesn't sandbox its agents it is off until you allow it there:

```sh
python3 ~/.local/share/idlebeat/server/manager.py custom-agents on
```

### Notifications

Each server keeps a short feed of what changed, `GET /api/events`: a session **finished** its turn, **needs you** (Claude Code asks for permission or an answer), hit its **usage limit**, sent a **file** or a **note**, **started** or **ended**. A thread in the service scans every 5 seconds. Claude Code says itself when it is busy or waiting, so a turn that started and ended between two scans still counts; the other CLIs are judged by CPU. The feed lives in memory, and viewer keys get it without the text.

The Android app reads it in the background about every 15 minutes (Android decides the exact time), or every 15 seconds with **Live watch** on (an ongoing notification shows "2 working, 1 needs you, 4 idle"). Nothing goes through Google or any push service: the phone asks your server directly over Tailscale. **Reply** on a "finished" or "needs you" notification types your answer into the session, like the chat does.

### Hierarchy

When agents start other agents, the **Hierarchy** tab shows who works for whom, across computers. Every agent carries its state (working, needs you, idle, done, failed, down, out of limit, offline, no word), its model, the computer and app it runs in, the account it is signed in with, and how much of that account's usage limit is left. Tap one for its details, open its conversation, or change who it reports to.

The **chart** draws every agent as the mark of the company behind its model, with its team below it: the ring is its state, the small glass what is left of its limit, and dots run down the lines to whoever is working. **List** shows the same tree as cards with everything written out.

Links come from three places:

- **By itself:** a session started from another session's shell, Claude Code's subagents, and sessions the Claude desktop app started from another one.
- **From the agents:** a manager puts its whole team in the tree with Idlebeat's [MCP](#files-from-your-agents-mcp) tools and keeps it true itself, from any computer. See below.
- **From your scripts:** the `crew` command on the server. A `--job` that disappears without saying it is done shows up as **down**, and your phone hears about it.

```sh
M=~/.local/share/idlebeat/server/manager.py
python3 $M crew whoami                                     # the link of the agent that runs this, e.g. claude:<session id>
python3 $M crew add tmux:map --boss claude:<session id> --name "Orbit map" --role Worker --task "Pan and zoom" --job
python3 $M crew note tmux:map "Panning works, labels next"
python3 $M crew done tmux:map --exit $?
python3 $M crew list                                       # the tree, as text
python3 $M crew name Tower                                 # what this computer is called
```

**A tree the agents keep.** The server's MCP instructions tell every agent that hands out work to show its team first, so a manager does this by itself:

| Tool | What it does |
| --- | --- |
| `build_hierarchy` | puts the manager and everyone it starts in the tree, at any depth, in one call; again to add people. A lead uses the id its boss gave it to build its own team below |
| `update_agents` | state, progress, model, account, limit, or a new boss, for one or many agents |
| `check_in` | "still at it", for itself or for the whole team, and when the next word is due |
| `agent_done`, `remove_agents` | finished or failed; out of the tree |
| `list_agents`, `link_agent` | the tree as text; one agent of this server below another |

The tree lives on the server, so nothing has to be open on the computer the agents run on. An agent the server can see (its own sessions, or a Mac that reports) is shown as it is seen. For the others their word counts for 30 minutes, or for as long as they said; then they show as **no word**, and after three times that long (at least an hour) as **down**. These tools change what the tree shows, never the agents: they can't start or stop anybody. Who you put an agent below in the app stays as you chose.

**Your Mac in the same tree:** control-click a server in the Mac app and choose **Show this Mac in its hierarchy**. While the app is open it then sends that server, every 10 seconds, the Mac's running agents with their titles, tasks, folders, accounts and limits. It is off until you turn it on, and nothing is sent to anyone else. Agents that keep their own tree don't need it.

**Limits** are what the CLIs last wrote to their own files (Claude Code and Codex); Antigravity is asked every 15 minutes while one of its sessions runs. For live limits, and for the other CLIs, connect [Juice](https://github.com/OpenVibes/juice) with a key that can only read. Only operators see the hierarchy.

### Pairing a phone

```sh
python3 ~/.local/share/idlebeat/server/manager.py account phone --role operator --link
```

prints a key and an `idlebeat://add?server=…&key=…` link. Turn the link into a QR code (any QR tool) and scan it with the phone's camera: the app opens with the server filled in and asks you to confirm.

### Files from your agents (MCP)

Each server also speaks MCP (streamable HTTP) at `http://<server>:8840/mcp`, with `send_file` (a file, or a folder as a zip, up to 200 MB), `send_note`, and the [hierarchy](#hierarchy) tools. What agents send appears in the app's inbox, with a download link that is signed and expires after 15 minutes. **Request a file** in a chat asks the agent to use it.

Register it with every CLI on the server in one go:

```sh
python3 ~/.local/share/idlebeat/server/manager.py mcp-setup
```

It creates an **agent** key (it can send files and notes and use the hierarchy tools, nothing else) and adds the `idlebeat` MCP server to Claude Code, Gemini CLI and agy (`mcp add -s user`), Codex (`~/.codex/config.toml`) and OpenCode. Running it again rotates the key. Sessions started before that need a restart to see the tools.

For agents on a computer without the service, like your Mac, make a key on the server and give it to the same command there. Files are still sent from the server's own disk, so what these agents get out of it is the hierarchy and notes:

```sh
ssh my-server 'python3 ~/.local/share/idlebeat/server/manager.py account mac --role agent' |
  python3 server/manager.py mcp-setup --server http://<server>:8840
```

Agents can only send files from inside the service user's home, never from hidden top-level folders (`~/.ssh`, `~/.config`…). If the server sandboxes agents with an allow list in `~/.config/agent-jail/allow`, only `~/Desktop` and the folders listed there are allowed. Received files are kept in `~/.local/state/idlebeat/inbox/` until you delete them.

## Install a server

A server is any Linux machine with Python 3.9+, tmux, systemd user services and [Tailscale](https://tailscale.com). There is nothing to `pip install`.

From a clone of this repo on your Mac or Linux machine:

```sh
IDLEBEAT_HOST=my-server ./install-on-server.command   # or double-click it in Finder
```

It copies `server/` and `web/` over SSH into `~/.local/share/idlebeat/`, enables the `idlebeat` user service, checks the dashboard answers, and prints the server address and a first **operator** key. Save that key; it is shown once. Re-running the installer updates the code and keeps your accounts.

To install by hand on the server itself: `bash server/install.sh`. Logs: `journalctl --user -u idlebeat`.

The service listens **only on the server's Tailscale IPv4 address** (port 8840) and refuses to start without one. Use your firewall to keep it that way. The agent CLIs it can launch must be on the PATH the installer sees and signed in under that user. The service stops when that user's systemd instance stops: turn on lingering (`loginctl enable-linger`) if it should run without a login.

### Accounts

Keys are per server and stored as SHA-256 digests. Create, rotate or revoke them on the server:

```sh
python3 ~/.local/share/idlebeat/server/manager.py account phone --role viewer     # prints a new key once
python3 ~/.local/share/idlebeat/server/manager.py account laptop --role operator  # same name again = rotate
python3 ~/.local/share/idlebeat/server/manager.py account bot --role agent        # MCP only: files, notes, hierarchy
python3 ~/.local/share/idlebeat/server/manager.py revoke phone
```

Viewers see the list (without prompts). Operators also see prompts, chats and earlier sessions, can send prompts, switch models, compact, add agent CLIs, start an agent in a new tmux session (in `~/Desktop` by default, or any folder inside the service user's home) and stop sessions that Idlebeat started. Sessions it didn't start are never stopped from the dashboard. Restarting or updating the service leaves the sessions it launched running (`KillMode=process`).

Browsers keep the key in local storage when **Remember on this device** is on (the default), otherwise only for the tab. The Mac app keeps keys in `~/Library/Application Support/Idlebeat/keys.json` (mode 600).

## Try it without a server

```sh
python3 server/manager.py demo     # http://127.0.0.1:8841, key: demo
```

The real dashboard with made-up sessions that switch between working and idle, made-up chats, earlier sessions, subagents and inbox files. Starting, stopping and sending only change the demo's in-memory state (a sent prompt gets a made-up reply). Every screenshot here comes from it.

## How it works

```
 Mac app ──── This Mac: ps + lsof, no service, no port
    │
    ├── http://100.x.y.z:8840 ──▶ server/manager.py (user service, Tailscale address only)
 Phone app                         ├─ discovery.py reads /proc: exe, cwd, tty, CPU, memory, mount namespace
 Browser                           ├─ agents/: one adapter per CLI (its history, models, context, commands)
                                   ├─ launch.py, terminal.py: tmux; prompts are pasted into the pane
                                   ├─ compact.py: an agent writes the brief a new session starts from
 Agent CLIs ── POST /mcp ────────▶ ├─ inbox.py: files and notes from send_file / send_note
                                   ├─ crew.py, limits.py: who started whom, on every computer (GET /api/crew)
                                   ├─ team.py: the part of the hierarchy that agents keep themselves
                                   └─ events.py: what changed, for notifications (GET /api/events)
```

- **Working** means the agent and its child processes used more than 5% CPU in the last refresh; the dashboard keeps it for 20 seconds so it doesn't flicker. It's a hint: an agent waiting on a slow model reply can read as idle.
- An idle CLI waiting for your input still counts as running. A closed one disappears on the next refresh (every 7 seconds while the page is visible).
- Wrappers and renamed binaries that don't look like one of the CLIs it knows, or one you added, are not shown.

## Development

```
server/   Python standard library only
          manager.py       the service and its command line
          api.py           the HTTP API: who may do what
          agents/          one file per CLI (claude, codex, gemini, agy, opencode), custom.py for the ones you add
          discovery.py     which agents are running (Linux and macOS)
          sessions.py      a running process matched to its conversation; history.py: the ones that ended
          conversation.py  reading, export, hand-over; transcript.py: the pieces the CLIs' logs share
          launch.py        starting, reopening, switching; compact.py: compaction; terminal.py: tmux
          crew.py, limits.py, share.py, team.py       the hierarchy, usage limits, a Mac's report, the agents' own tools for it
          inbox.py, events.py, state.py, places.py    files from agents, notifications, storage, folders
          local.py         the same for the Mac app's This Mac view, without a service
          demo.py, install.sh, test_*.py
web/      the dashboard: plain HTML, CSS and JS, no build step (served by the server, bundled in the Mac app)
macos/    App.swift (SwiftUI + WKWebView), build.sh, make-icon.py
android/  the Android app: Kotlin + Jetpack Compose, no WebView (Logic.kt has the unit-tested parts)
site/     the website (GitHub Pages), no build step
```

- A new built-in CLI is one file in `server/agents/`: a subclass of `Agent` (`base.py`) that says how to find its conversations, read them and start it.
- Tests: `python3 -m unittest discover -s server -v` (Python 3.9+, any OS).
- Mac app: `macos/build.sh` writes a universal `dist/Idlebeat.app`; `macos/build.sh --dmg` adds `dist/Idlebeat-<version>.dmg`. Needs the Xcode command-line tools. `python3 macos/make-icon.py` redraws the icon (Pillow).
- Layout check without screen recording: `open -n -W --env IDLEBEAT_SNAPSHOT=/tmp/x.png --env IDLEBEAT_SNAPSHOT_SIZE=1300x860 --env IDLEBEAT_SNAPSHOT_SERVER=http://127.0.0.1:8841/ --env IDLEBEAT_SNAPSHOT_TOKEN=demo "dist/Idlebeat.app"` with the demo running. Launch it through `open`: started directly from a shell it gets no window.
- Android: `android/build.sh test|debug|release` (JDK 17+ and the Android SDK; `release` writes `android/dist/Idlebeat-<version>.apk`). Release builds need your own key in `android/keystore/` (`key.properties` with `storeFile`, `storePassword`, `keyAlias`, `keyPassword`); they never fall back to the debug key.
- Android layout checks: debug builds accept any server address and take test extras, for example `adb shell am start -n dev.openvibes.idlebeat/.MainActivity --es test_server http://10.0.2.2:8841 --es test_key demo --es test_open chat:41207` (also `board`, `past`, `terminal:<pid>`, `subs:<pid>`, `carry-on:<pid>`, `switch:<pid>`, `compact:<pid>`, `inbox`, `agents`, `agent-form`, `settings`, `new`, `servers`, `add`). `IDLEBEAT_DEMO_EVENTS=0` stops the demo's made-up notifications (default: one every 20 s).

## License

MIT. Not affiliated with Anthropic, OpenAI, Google or OpenCode; Claude Code, Codex, Gemini, Antigravity and OpenCode are their owners' trademarks. The marks in the chart are from [Lobe Icons](https://github.com/lobehub/lobe-icons) (MIT).
