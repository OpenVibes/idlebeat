#!/bin/bash
# Installs (or updates) the Idlebeat service on a Linux server over SSH.
# Double-click in Finder, or run:  IDLEBEAT_HOST=<ssh host> ./install-on-server.command
set -euo pipefail
cd "$(dirname "$0")"
host="${IDLEBEAT_HOST:-}"
if [ -z "$host" ]; then
  read -r -p "SSH host of the server (an alias from ~/.ssh/config or user@address): " host
fi
[ -n "$host" ] || { echo "No host given."; exit 1; }
ssh "$host" 'mkdir -p ~/Desktop/idlebeat'
rsync -az --exclude __pycache__ server web "$host:Desktop/idlebeat/"
ssh "$host" 'bash ~/Desktop/idlebeat/server/install.sh'
echo "First operator account (printed once; re-running keeps existing keys):"
ssh "$host" 'python3 ~/.local/share/idlebeat/server/manager.py account desktop --if-new --role operator && printf "Server: http://%s:8840\n" "$(tailscale ip -4)"'
if [ -t 0 ]; then read -r -p 'Press Return to close.' _; fi
