<p align="center">
  <img src="web/icon.svg" width="72" height="72" alt="">
</p>
<h1 align="center">Agent Manager</h1>
<p align="center">
  Every Claude Code, Codex, Gemini CLI and agy session, on every machine.<br>
  Self-hosted. Over Tailscale. No cloud, no account.
</p>
<p align="center">
  <a href="https://openvibes.github.io/agent-manager/">Website</a> ·
  <a href="https://github.com/OpenVibes/agent-manager/releases/latest">Download</a> ·
  <a href="#install-a-server">Install a server</a>
</p>

![The dashboard: seven agents grouped by project folder, two of them working](site/assets/shots/dashboard.png)

You start Claude Code in one project, Codex in another, a one-shot run over SSH, and an editor session you forgot about. Agent Manager puts them in one list per machine:

- **Grouped by project folder**, newest first, with per-agent filters and search (folder, PID, tmux name, app).
- **Working or idle**: CPU of the agent and its child processes over the last seconds.
- **Where it lives**: Terminal, VS Code, Antigravity, the Claude app, an SSH login or a tmux session. One-shot runs (`claude -p`, `codex exec`) are tagged.
- **Sandboxed** sessions (running in their own mount namespace, such as bubblewrap) are tagged.
- **Start** Claude Code, Codex, Gemini CLI or agy in a folder, in a new tmux session; **attach** to it from anywhere; **stop** it when you're done.
- **Account keys** per server: viewers can look, operators can start and stop.

It recognises `claude`, `codex`, `gemini` and `agy` (Antigravity CLI), including npm launchers, the Claude desktop app's sessions and editor integrations. It reads process metadata only: which program, which folder, how long, how much CPU and memory. It never reads prompts, arguments or files.

## Apps

| | |
|---|---|
| **Mac app** | `Agent-Manager-mac.dmg` from [Releases](https://github.com/OpenVibes/agent-manager/releases/latest). macOS 14+, Apple silicon and Intel. Shows **This Mac** with no setup, plus any servers you add. Ad-hoc signed, not notarised: right-click → Open the first time. |
| **Android app** | `Agent-Manager-android.apk` from [Releases](https://github.com/OpenVibes/agent-manager/releases/latest). Add a server's Tailscale address, sign in with a key. |
| **Browser** | Open `http://<server tailscale ip>:8840` on any device in your tailnet. |

<p align="center"><img src="site/assets/shots/phone.png" width="300" alt="The dashboard on a phone"></p>

**Mac app:** **Add server…** saves a server's address, a name and (optionally) its key, so you sign in once. Control-click a server to forget its key or remove it. ⌘R reconnects. In **This Mac**, **New session** opens the agent in Terminal in the folder you pick, and **Open folder** shows a session's folder in Finder.

**Keyboard** (all clients): `/` search, `n` new session, `r` refresh.

## Install a server

A server is any Linux machine with Python 3.8+, tmux, systemd user services and [Tailscale](https://tailscale.com). There is nothing to `pip install`.

From a clone of this repo on your Mac or Linux machine:

```sh
AGENT_MANAGER_HOST=my-server ./install-on-server.command   # or double-click it in Finder
```

It copies `server/` and `web/` over SSH into `~/.local/share/agent-manager/`, enables the `agent-manager` user service, checks the dashboard answers, and prints the server address and a first **operator** key. Save that key; it is shown once. Re-running the installer updates the code and keeps your accounts.

To install by hand on the server itself: `bash server/install.sh`. Logs: `journalctl --user -u agent-manager`.

The service listens **only on the server's Tailscale IPv4 address** (port 8840) and refuses to start without one. Use your firewall to keep it that way. The agent CLIs it can launch must be on the PATH the installer sees and signed in under that user. The service stops when that user's systemd instance stops: turn on lingering (`loginctl enable-linger`) if it should run without a login.

### Accounts

Keys are per server and stored as SHA-256 digests. Create, rotate or revoke them on the server:

```sh
python3 ~/.local/share/agent-manager/server/manager.py account phone --role viewer     # prints a new key once
python3 ~/.local/share/agent-manager/server/manager.py account laptop --role operator  # same name again = rotate
python3 ~/.local/share/agent-manager/server/manager.py revoke phone
```

Viewers see the list. Operators can also start an agent in a new tmux session (in `~/Desktop` by default, or any folder inside the service user's home) and stop sessions that Agent Manager started. Sessions it didn't start are never stopped from the dashboard. Restarting or updating the service leaves the sessions it launched running (`KillMode=process`).

Browsers keep the key in local storage when **Remember on this device** is on (the default), otherwise only for the tab. The Mac app keeps keys in `~/Library/Application Support/Agent Manager/keys.json` (mode 600).

## Try it without a server

```sh
python3 server/manager.py demo     # http://127.0.0.1:8841, key: demo
```

The real dashboard with made-up sessions that switch between working and idle. Starting and stopping only change the demo's in-memory list. Every screenshot here comes from it.

## How it works

```
 Mac app ──── This Mac: ps + lsof, no service, no port
    │
    ├── http://100.x.y.z:8840 ──▶ server/manager.py (user service, Tailscale address only)
 Phone app                         ├─ discovery.py reads /proc: exe, cwd, tty, CPU, memory, mount namespace
 Browser                           └─ tmux list-panes: which session a terminal belongs to
```

- **Working** means the agent and its child processes used more than 5% CPU in the last refresh; the dashboard keeps it for 20 seconds so it doesn't flicker. It's a hint: an agent waiting on a slow model reply can read as idle.
- An idle CLI waiting for your input still counts as running. A closed one disappears on the next refresh (every 7 seconds while the page is visible).
- Wrappers and renamed binaries that don't look like one of the four CLIs are not shown.

## Development

```
server/   manager.py (HTTP API, accounts, tmux), discovery.py (process scan, Linux and macOS), demo.py, install.sh, tests
web/      the dashboard: index.html, style.css, app.js, no build step (served by the server, bundled in the Mac app)
macos/    App.swift (SwiftUI + WKWebView), build.sh, make-icon.py
mobile/   Flutter app (server list + the server's dashboard in a WebView)
site/     the website (GitHub Pages), no build step
```

- Tests: `python3 -m unittest discover -s server -v` (Python 3.8+, any OS).
- Mac app: `macos/build.sh` writes a universal `dist/Agent Manager.app`; `macos/build.sh --dmg` adds `dist/AgentManager-<version>.dmg`. Needs the Xcode command-line tools. `python3 macos/make-icon.py` redraws the icon (Pillow).
- Layout check without screen recording: `open -n -W --env AGENTMANAGER_SNAPSHOT=/tmp/x.png --env AGENTMANAGER_SNAPSHOT_SIZE=1300x860 --env AGENTMANAGER_SNAPSHOT_SERVER=http://127.0.0.1:8841/ --env AGENTMANAGER_SNAPSHOT_TOKEN=demo "dist/Agent Manager.app"` with the demo running. Launch it through `open`: started directly from a shell it gets no window.
- Android: from `mobile/`, `flutter build apk --release`. Release builds need your own key in `mobile/android/keystore/` (`key.properties` with `storeFile`, `storePassword`, `keyAlias`, `keyPassword`); they never fall back to the debug key.

## License

MIT. Not affiliated with Anthropic, OpenAI or Google; Claude Code, Codex, Gemini and Antigravity are their owners' trademarks.
