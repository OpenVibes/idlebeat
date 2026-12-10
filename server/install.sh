#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
for tool in python3 tmux tailscale systemctl; do command -v "$tool" >/dev/null; done
dest="$HOME/.local/share/idlebeat"
# Up to 0.2.x this was "Agent Manager": stop and remove the old unit (KillMode=process, so the tmux
# sessions it started keep running). manager.py moves its state folder on first start.
old="$HOME/.config/systemd/user/agent-manager.service"
if [ -f "$old" ]; then
  systemctl --user disable --now agent-manager.service || true
  rm -f "$old"
  rm -rf "$HOME/.local/share/agent-manager"
fi
mkdir -p "$dest/server/agents" "$dest/web" "$HOME/.config/systemd/user"
for f in server/*.py server/agents/*.py; do case "$f" in */test_*) ;; *) install -m 644 "$f" "$dest/$f" ;; esac; done
install -m 644 web/* "$dest/web/"
cat > "$HOME/.config/systemd/user/idlebeat.service" <<UNIT
[Unit]
Description=Idlebeat on Tailscale
After=network-online.target
[Service]
ExecStart=/usr/bin/env python3 "%h/.local/share/idlebeat/server/manager.py" serve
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
systemctl --user enable idlebeat.service
systemctl --user restart idlebeat.service
systemctl --user is-active idlebeat.service
python3 - <<'CHECK'
import subprocess
import time
import urllib.request

ip = subprocess.check_output(["tailscale", "ip", "-4"], text=True).strip()
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
for attempt in range(10):
    try:
        with opener.open(f"http://{ip}:8840/", timeout=2) as response:
            if b"<title>Idlebeat</title>" in response.read(8192):
                break
    except OSError:
        pass
    time.sleep(1)
else:
    raise SystemExit("Dashboard startup failed. Inspect journalctl --user -u idlebeat.service")
CHECK
