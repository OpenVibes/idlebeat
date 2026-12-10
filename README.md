<p align="center">
  <img src="web/icon.svg" width="72" height="72" alt="">
</p>
<h1 align="center">Idlebeat</h1>
<p align="center">
  The heartbeat of every coding agent, on every machine.<br>
  Every Claude Code, Codex, Gemini CLI and agy session: working or idle, and where it runs.<br>
  Self-hosted. Over Tailscale. No cloud, no account.
</p>
<p align="center">
  <a href="https://openvibes.github.io/idlebeat/">Website</a> ·
  <a href="https://github.com/OpenVibes/idlebeat/releases/latest">Download</a> ·
  <a href="#install-a-server">Install a server</a>
</p>

![The dashboard: seven agents grouped by project folder, two of them working](site/assets/shots/dashboard.png)

You start Claude Code in one project, Codex in another, a one-shot run over SSH, and an editor session you forgot about. Idlebeat puts them in one list per machine:

- **Grouped by project folder**, newest first, with per-agent filters and search (folder, PID, tmux name, app).
- **Working or idle**: CPU of the agent and its child processes over the last seconds.
- **Where it lives**: Terminal, VS Code, Antigravity, the Claude app, an SSH login or a tmux session. One-shot runs (`claude -p`, `codex exec`) are tagged.
- **Sandboxed** sessions (running in their own mount namespace, such as bubblewrap) are tagged.
- **Your last prompt** under every session, so you know which one is which.
- **Start** Claude Code, Codex, Gemini CLI or agy in a folder, with a first prompt, in a new tmux session; **attach** to it from anywhere; **stop** it when you're done.
- **Chat** with a session: open it to read your prompts and its replies (tool steps folded), send the next prompt, or watch its terminal and press keys.
- **Subagents**: see what a Claude Code session handed off, which are still running, and read each one's own conversation.
- **Files from your agents**: an MCP server on each machine lets agents send you a file, a folder or a note; it shows up in the app's inbox.
- **Continue elsewhere**: when a session hits its usage limit, fork it in the same CLI with the full conversation, or hand it over to another CLI. **Export** any session as Markdown.
- **Account keys** per server: viewers can look, operators can also chat, start and stop, agent keys can only send files.

It recognises `claude`, `codex`, `gemini` and `agy` (Antigravity CLI), including npm launchers, the Claude desktop app's sessions and editor integrations.

<p align="center">
  <img src="site/assets/shots/chat.png" width="49%" alt="A session open beside the list: prompts, replies and a message box">
  <img src="site/assets/shots/handoff.png" width="49%" alt="Continue elsewhere: a Codex session at its usage limit handed over to Claude Code">
</p>

## Apps

| | |
|---|---|
| **Mac app** | `Idlebeat-mac.dmg` from [Releases](https://github.com/OpenVibes/idlebeat/releases/latest). macOS 14+, Apple silicon and Intel. Shows **This Mac** with no setup, plus any servers you add. Ad-hoc signed, not notarised: right-click → Open the first time. |
| **Android app** | `Idlebeat-android.apk` from [Releases](https://github.com/OpenVibes/idlebeat/releases/latest). Native (Kotlin + Jetpack Compose, 3 MB, Android 10+): every server's sessions, chat, terminal, subagents, files, and **notifications** when an agent finishes, needs you, hits a limit or sends a file. Reply right from the notification. |
| **Browser** | Open `http://<server tailscale ip>:8840` on any device in your tailnet. |

<p align="center">
  <img src="site/assets/shots/android-board.png" width="24%" alt="The Android app: agents on a server, grouped by folder">
  <img src="site/assets/shots/android-chat.png" width="24%" alt="A chat with a Claude Code session on the phone">
  <img src="site/assets/shots/android-notification.png" width="24%" alt="Notifications: an agent needs you, one finished, one hit its usage limit, a file arrived">
  <img src="site/assets/shots/android-handoff.png" width="24%" alt="Continue elsewhere on the phone">
</p>

**Mac app:** **Add server…** saves a server's address, a name and (optionally) its key, so you sign in once. Control-click a server to forget its key or remove it. ⌘R reconnects. In **This Mac**, **New session** opens the agent in Terminal in the folder you pick, and **Open folder** shows a session's folder in Finder. Click a session there to read its chat, subagents and export it; sessions on the Mac run in Terminal or an editor, so they're read-only, and **Continue elsewhere** opens the new session in Terminal.

**Android app:** add a server with its Tailscale address and a key, or open a pairing link (below). Keys are stored encrypted with Android's Keystore. Tap a session for its chat; long lists group by folder, filter by agent and search. **Settings** picks which notifications you get and how quickly (below).

**Keyboard** (all clients): `/` search, `n` new session, `r` refresh, `Esc` close a panel.

## Sessions: chat, subagents, files, handoffs

Click a session (operator key) to open it.

- **Chat** reads the CLI's own transcript on that machine: Claude Code's `~/.claude/projects`, Codex's rollout file, Gemini CLI's saved chat. agy only stores your prompts, so only those show. Prompts you typed while the agent was busy are marked *sent while busy*.
- **Sending** works for sessions in tmux (the ones Idlebeat starts, or any you start in tmux yourself): the text is pasted into the pane and Enter is pressed. The **Terminal** tab shows the pane and has keys for menus (Esc, arrows, Enter, Tab, Ctrl-C). Sessions in a plain terminal or an editor are read-only.
- **Subagents** lists the Claude Code subagents of a session, with their task, model, and whether they're still running; open one to read its conversation. *Ask to stop* sends the parent a prompt; subagents can't be killed from outside.
- **Export** downloads the conversation as Markdown (the Mac app saves it to Downloads).
- **Continue elsewhere** starts a new tmux session in the same folder. *Fork* (Claude Code and Codex, same CLI) resumes a copy of the session with the full conversation (`claude --resume … --fork-session`, `codex fork`). *Hand over* writes the conversation to `.idlebeat/handoff-*.md` in the project (with a `.gitignore` of its own) and starts any CLI with a prompt to read it and carry on. When a session shows a usage-limit message, a banner offers this.

### Notifications

Each server keeps a short feed of what changed, `GET /api/events`: a session **finished** its turn, **needs you** (Claude Code asks for permission or an answer), hit its **usage limit**, sent a **file** or a **note**, **started** or **ended**. A thread in the service scans every 5 seconds. Claude Code says itself when it is busy or waiting, so a turn that started and ended between two scans still counts; the other CLIs are judged by CPU. The feed lives in memory, and viewer keys get it without the text.

The Android app reads it in the background about every 15 minutes (Android decides the exact time), or every 15 seconds with **Live watch** on (an ongoing notification shows "2 working, 1 needs you, 4 idle"). Nothing goes through Google or any push service: the phone asks your server directly over Tailscale. **Reply** on a "finished" or "needs you" notification types your answer into the session, like the chat does.

### Pairing a phone

```sh
python3 ~/.local/share/idlebeat/server/manager.py account phone --role operator --link
```

prints a key and an `idlebeat://add?server=…&key=…` link. Turn the link into a QR code (any QR tool) and scan it with the phone's camera: the app opens with the server filled in and asks you to confirm.

### Files from your agents (MCP)

Each server also speaks MCP (streamable HTTP) at `http://<server>:8840/mcp`, with two tools: `send_file` (a file, or a folder as a zip, up to 200 MB) and `send_note`. What agents send appears in the app's inbox, with a download link that is signed and expires after 15 minutes. **Request a file** in a chat asks the agent to use it.

Register it with every CLI on the server in one go:

```sh
python3 ~/.local/share/idlebeat/server/manager.py mcp-setup
```

It creates an **agent** key (it can only send files and notes, nothing else) and adds the `idlebeat` MCP server to Claude Code, Gemini CLI and agy (`mcp add -s user`) and Codex (`~/.codex/config.toml`). Running it again rotates the key. Sessions started before that need a restart to see the tools.

Agents can only send files from inside the service user's home, never from hidden top-level folders (`~/.ssh`, `~/.config`…). If the server sandboxes agents with an allow list in `~/.config/agent-jail/allow`, only `~/Desktop` and the folders listed there are allowed. Received files are kept in `~/.local/state/idlebeat/inbox/` until you delete them.

## Install a server

A server is any Linux machine with Python 3.8+, tmux, systemd user services and [Tailscale](https://tailscale.com). There is nothing to `pip install`.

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
python3 ~/.local/share/idlebeat/server/manager.py account bot --role agent        # MCP only: send files and notes
python3 ~/.local/share/idlebeat/server/manager.py revoke phone
```

Viewers see the list (without prompts). Operators also see prompts and chats, can send prompts, and can start an agent in a new tmux session (in `~/Desktop` by default, or any folder inside the service user's home) and stop sessions that Idlebeat started. Sessions it didn't start are never stopped from the dashboard. Restarting or updating the service leaves the sessions it launched running (`KillMode=process`).

Browsers keep the key in local storage when **Remember on this device** is on (the default), otherwise only for the tab. The Mac app keeps keys in `~/Library/Application Support/Idlebeat/keys.json` (mode 600).

## Try it without a server

```sh
python3 server/manager.py demo     # http://127.0.0.1:8841, key: demo
```

The real dashboard with made-up sessions that switch between working and idle, made-up chats, subagents and inbox files. Starting, stopping and sending only change the demo's in-memory state (a sent prompt gets a made-up reply). Every screenshot here comes from it.

## How it works

```
 Mac app ──── This Mac: ps + lsof, no service, no port
    │
    ├── http://100.x.y.z:8840 ──▶ server/manager.py (user service, Tailscale address only)
 Phone app                         ├─ discovery.py reads /proc: exe, cwd, tty, CPU, memory, mount namespace
 Browser                           ├─ tmux: which pane a session is in; prompts are pasted into it
                                   ├─ conversation.py reads each CLI's own transcript files
 Agent CLIs ── POST /mcp ────────▶ ├─ inbox: files and notes from send_file / send_note
                                   └─ events.py: what changed, for notifications (GET /api/events)
```

- **Working** means the agent and its child processes used more than 5% CPU in the last refresh; the dashboard keeps it for 20 seconds so it doesn't flicker. It's a hint: an agent waiting on a slow model reply can read as idle.
- An idle CLI waiting for your input still counts as running. A closed one disappears on the next refresh (every 7 seconds while the page is visible).
- Wrappers and renamed binaries that don't look like one of the four CLIs are not shown.

## Development

```
server/   manager.py (HTTP API, accounts, tmux, MCP, inbox), discovery.py (process scan, Linux and macOS),
          conversation.py (transcripts, export, handoff), demo.py, install.sh, tests
web/      the dashboard: index.html, style.css, app.js, no build step (served by the server, bundled in the Mac app)
macos/    App.swift (SwiftUI + WKWebView), build.sh, make-icon.py
android/  the Android app: Kotlin + Jetpack Compose, no WebView (Logic.kt has the unit-tested parts)
site/     the website (GitHub Pages), no build step
```

- Tests: `python3 -m unittest discover -s server -v` (Python 3.8+, any OS).
- Mac app: `macos/build.sh` writes a universal `dist/Idlebeat.app`; `macos/build.sh --dmg` adds `dist/Idlebeat-<version>.dmg`. Needs the Xcode command-line tools. `python3 macos/make-icon.py` redraws the icon (Pillow).
- Layout check without screen recording: `open -n -W --env IDLEBEAT_SNAPSHOT=/tmp/x.png --env IDLEBEAT_SNAPSHOT_SIZE=1300x860 --env IDLEBEAT_SNAPSHOT_SERVER=http://127.0.0.1:8841/ --env IDLEBEAT_SNAPSHOT_TOKEN=demo "dist/Idlebeat.app"` with the demo running. Launch it through `open`: started directly from a shell it gets no window.
- Android: `android/build.sh test|debug|release` (JDK 17+ and the Android SDK; `release` writes `android/dist/Idlebeat-<version>.apk`). Release builds need your own key in `android/keystore/` (`key.properties` with `storeFile`, `storePassword`, `keyAlias`, `keyPassword`); they never fall back to the debug key.
- Android layout checks: debug builds accept any server address and take test extras, for example `adb shell am start -n dev.openvibes.idlebeat/.MainActivity --es test_server http://10.0.2.2:8841 --es test_key demo --es test_open chat:41207` (also `board`, `terminal:<pid>`, `subs:<pid>`, `inbox`, `settings`, `new`, `handoff:<pid>`, `servers`, `add`). `IDLEBEAT_DEMO_EVENTS=0` stops the demo's made-up notifications (default: one every 20 s).

## License

MIT. Not affiliated with Anthropic, OpenAI or Google; Claude Code, Codex, Gemini and Antigravity are their owners' trademarks.
