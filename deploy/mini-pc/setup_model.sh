#!/usr/bin/env bash
# Sets up the model server on the mini PC. Run with sudo:
#   sudo bash setup_model.sh <folder with Ollama's bin/ and lib/> <models folder> <the Pi's Tailscale address>
# Safe to run again. It copies the program and the models, so the source folders can go afterwards.
set -euo pipefail
[ $# = 3 ] || { echo "Usage: sudo bash setup_model.sh OLLAMA_FOLDER MODELS_FOLDER PI_ADDRESS"; exit 1; }
app=$(realpath "$1"); models=$(realpath "$2"); pi=$3
[ "$(id -u)" = 0 ] || { echo "Run it with sudo."; exit 1; }
[ -x "$app/bin/ollama" ] && [ -d "$models/manifests" ] || { echo "Ollama or the models aren't there."; exit 1; }
[[ $pi =~ ^100(\.[0-9]{1,3}){3}$ ]] || { echo "The Pi's address should look like 100.x.y.z"; exit 1; }
here=$(tailscale ip -4 | head -1)
cd "$(dirname "$0")"

systemctl stop nba-feed-model 2>/dev/null || true
install -d -m 755 /opt/nba-feed-model /etc/systemd/system/nba-feed-model.service.d
cp -r "$app/." /opt/nba-feed-model/
chown -R root:root /opt/nba-feed-model
echo "OLLAMA_HOST=$here:11434" > /etc/nba-feed-model.env
# Ollama has no password, so only this machine and the Pi may connect.
printf '[Service]\nIPAddressDeny=any\nIPAddressAllow=localhost %s %s\n' "$here" "$pi" \
  > /etc/systemd/system/nba-feed-model.service.d/who-may-connect.conf
install -m 644 nba-feed-model.service /etc/systemd/system/
systemctl daemon-reload

# /var/lib/nba-feed-model is a link systemd makes to this private folder, and it sets the owner.
install -d -m 700 /var/lib/private
install -d -m 755 /var/lib/private/nba-feed-model
cp -r "$models" /var/lib/private/nba-feed-model/
systemctl enable nba-feed-model
systemctl start nba-feed-model
for _ in $(seq 20); do
  curl -sf "http://$here:11434/api/tags" > /dev/null && break
  sleep 1
done
systemctl is-active nba-feed-model
echo "Models:"
curl -sf "http://$here:11434/api/tags" | grep -o '"name":"[^"]*"'
