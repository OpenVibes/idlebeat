#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
for tool in python3 tmux tailscale systemctl; do command -v "$tool" >/dev/null; done
dest="$HOME/.local/share/agent-manager"
mkdir -p "$dest/server" "$dest/web" "$HOME/.config/systemd/user"
install -m 644 server/manager.py server/discovery.py "$dest/server/"
install -m 644 web/* "$dest/web/"
cat > "$HOME/.config/systemd/user/agent-manager.service" <<UNIT
[Unit]
Description=Agent Manager on Tailscale
After=network-online.target
[Service]
ExecStart=/usr/bin/env python3 "%h/.local/share/agent-manager/server/manager.py" serve
Environment="PATH=$PATH"
Restart=on-failure
# Agents launched from the dashboard run in tmux, which lives in this unit's cgroup: only stop the
# manager itself on restart, never the sessions it started.
KillMode=process
RestartSec=10
UMask=0077
[Install]
WantedBy=default.target
UNIT
systemctl --user daemon-reload
systemctl --user enable agent-manager.service
systemctl --user restart agent-manager.service
systemctl --user is-active agent-manager.service
python3 - <<'CHECK'
import subprocess
import time
import urllib.request

ip = subprocess.check_output(["tailscale", "ip", "-4"], text=True).strip()
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
for attempt in range(10):
    try:
        with opener.open(f"http://{ip}:8840/", timeout=2) as response:
            if b"<title>Agent Manager</title>" in response.read(8192):
                break
    except OSError:
        pass
    time.sleep(1)
else:
    raise SystemExit("Dashboard startup failed. Inspect journalctl --user -u agent-manager.service")
CHECK
