#!/usr/bin/env bash
# On the node running llm-console (the gateway), Linux with systemd: writes and
# starts one socat forwarder per host with `forward` in config.yaml, as the user
# unit socat-fwd@<host>, so that the tailnet reaches the engines through this node
# (gateway/socat-fwd@.service, and gateway/tailscale-serve.sh for the https port).
# Run it again after a change to config.yaml: the numbers come from there, and a
# host that no longer has `forward` is stopped and removed here too.
#
# No sudo: these are user units, and their ports are above 1023. container/install.sh
# runs this at the end of a deploy. Add --tailscale to publish the same ports on the
# tailnet, which is a separate step because tailscale serve needs sudo.
#
# Usage: gateway/install.sh [--tailscale]
set -euo pipefail
cd "$(dirname "$0")"
. ./forwards.sh

conf="${XDG_CONFIG_HOME:-$HOME/.config}/llm-console/forwards"
unit_dir="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
template=socat-fwd@.service

fail() { echo "install.sh: $*" >&2; exit 1; }

# Exit 0 if something listens on exactly addr:port.
listening() { ss -ltnH "sport = :$2" | awk '{print $4}' | grep -qxF "$1:$2"; }

command -v podman >/dev/null || fail "needs podman (to read config.yaml with the app's own code)"
command -v socat >/dev/null || fail "needs socat: sudo apt install socat"
command -v ss >/dev/null || fail "needs ss (iproute2)"

forwards=$(read_forwards) || exit 1

# The forwarders of the retired ai-console gateway: the same socat, but as system
# units holding the same ports. Removing them needs sudo, so they are reported.
if old=$(systemctl list-unit-files --no-legend --no-pager 'socat-fwd@*' 2>/dev/null | awk '{print $1}' |
            tr '\n' ' ') && [[ -n ${old// /} ]]; then
    fail "the ai-console forwarders are still installed as system units: $old
they hold the same ports. Once, as root:
  sudo systemctl disable --now $old
  sudo rm -f /etc/systemd/system/$template
  sudo rm -rf /etc/ai-console
then run this script again"
fi

mkdir -p "$conf" "$unit_dir"
install -m 644 "$template" "$unit_dir/$template"
systemctl --user daemon-reload

wanted=()
while read -r host target listen https; do
    [[ -n $host ]] || continue
    wanted+=("$host")
    instance="socat-fwd@$host.service"
    file=$conf/$host.env

    # Restarted only if the target or the port changed: a deploy must not cut a
    # request someone on the tailnet is waiting for.
    tmp=$(mktemp)
    {
        echo "# Written by gateway/install.sh from the $host host of config.yaml: change it there."
        echo "# socat-fwd@$host.service listens on 127.0.0.1:$listen and forwards to $target."
        echo "TARGET=$target"
        echo "LISTEN_PORT=$listen"
    } >"$tmp"
    if [[ -f $file ]] && cmp -s "$tmp" "$file"; then
        changed=0
    else
        install -m 644 "$tmp" "$file"
        changed=1
    fi
    rm -f "$tmp"

    # The port must be free, unless this very instance holds it: what this catches is
    # something else listening there, which would leave the host unreachable.
    if [[ $changed == 1 ]] && ! systemctl --user is-active --quiet "$instance" \
        && listening 127.0.0.1 "$listen"; then
        fail "127.0.0.1:$listen (the forward of $host) is already in use: free it first"
    fi
    systemctl --user enable --quiet "$instance"
    if [[ $changed == 1 ]] || ! systemctl --user is-active --quiet "$instance"; then
        systemctl --user restart "$instance"   # starts it, or restarts it with the new .env
    fi
done <<<"$forwards"

# Forwarders this config no longer asks for.
for file in "$conf"/*.env; do
    [[ -f $file ]] || continue
    host=$(basename "$file" .env)
    [[ " ${wanted[*]:-} " == *" $host "* ]] && continue
    echo "Removing the forward for $host (no forward in config.yaml)"
    systemctl --user disable --now "socat-fwd@$host.service" || true
    rm -f "$file"
done

systemctl --user --no-pager list-units 'socat-fwd@*'
if [[ -n $forwards ]]; then
    echo "The engines are reachable on this node:"
    while read -r host target listen https; do
        [[ -n $host ]] && echo "  http://127.0.0.1:$listen -> $target"
    done <<<"$forwards"
    echo "On the tailnet: gateway/install.sh --tailscale"
else
    echo "No host in config.yaml has forward: nothing to publish."
fi

if [[ ${1:-} == --tailscale ]]; then
    ./tailscale-serve.sh
fi
