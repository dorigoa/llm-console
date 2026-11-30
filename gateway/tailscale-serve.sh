#!/usr/bin/env bash
# Publishes on the tailnet, as https, what this node already serves on loopback:
# the web app and one port per host with `forward` in config.yaml (gateway/
# install.sh starts the socat that answers on each of them). Called by
# gateway/install.sh --tailscale.
#
# It takes only its own ports: `tailscale serve reset` would erase the rules of
# anything else on this node, so the ports it owns are written to a file of its own
# (~/.config/llm-console/serve.ports) and only those are set and removed. A port is
# rewritten every time (serve is idempotent per port, and this is how a changed
# config.yaml reaches the tailnet).
#
# Needs sudo the first time and whenever a rule changes: tailscale serve talks to
# the tailscaled of the machine. Read-only commands run as the user.
#
# Usage: gateway/tailscale-serve.sh    (WEB_HTTPS=<port> to move the web app, default 443)
set -euo pipefail
cd "$(dirname "$0")"
. ./forwards.sh

web_https=${WEB_HTTPS:-443}
state="${XDG_CONFIG_HOME:-$HOME/.config}/llm-console/serve.ports"

fail() { echo "tailscale-serve.sh: $*" >&2; exit 1; }

command -v tailscale >/dev/null || fail "needs tailscale: https://tailscale.com/kb"
tailscale status >/dev/null 2>&1 || fail "tailscale is not up on this node"

# The loopback address and port of the web app, from the PublishPort of the Quadlet
# unit (127.0.0.1:80:8080 -> 127.0.0.1 and 80): serve must point at those, not at
# the container port. Same parsing as container/install.sh.
publish=$(awk -F= '$1 == "PublishPort" { print $2; exit }' ../container/llm-console.container)
[[ -n $publish ]] || fail "no PublishPort in ../container/llm-console.container"
web_addr=${publish%%:*}
rest=${publish#*:}
web_port=${rest%%:*}

forwards=$(read_forwards) || exit 1

# Two rules on the same https port would silently undo each other.
while read -r host target listen https; do
    [[ -n $host ]] || continue
    [[ $https == "$web_https" ]] && \
        fail "the forward of $host and the web app both want :$web_https (WEB_HTTPS, or the https of that host)"
done <<<"$forwards"

run() { if [[ $EUID == 0 ]]; then "$@"; else sudo "$@"; fi; }

wanted=("$web_https")
while read -r host target listen https; do
    [[ -n $host ]] && wanted+=("$https")
done <<<"$forwards"

# Ports this script owned and no longer does: a removed `forward`, or a changed
# https. Left alone they would keep answering, with a valid certificate, pointing
# at a socat nobody stops.
if [[ -f $state ]]; then
    for port in $(cat "$state"); do
        [[ " ${wanted[*]} " == *" $port "* ]] || run tailscale serve remove "$port"
    done
fi

run tailscale serve --bg --https="$web_https" "http://$web_addr:$web_port"
while read -r host target listen https; do
    [[ -n $host ]] || continue
    run tailscale serve --bg --https="$https" "http://127.0.0.1:$listen"
done <<<"$forwards"

mkdir -p "$(dirname "$state")"
printf '%s\n' "${wanted[@]}" >"$state"

# What the ports answer now, and the address the certificates are valid for.
node=$(tailscale fqdn 2>/dev/null || hostname)
echo "On the tailnet, at https://$node:"
echo "  :$web_https -> http://$web_addr:$web_port   (the web app)"
while read -r host target listen https; do
    [[ -n $host ]] && echo "  :$https -> http://127.0.0.1:$listen   ($target)"
done <<<"$forwards"
tailscale serve status
