# shellcheck shell=bash
# Shared by install.sh and tailscale-serve.sh: the forwarders of config.yaml.

# One line per host with `forward`: "<host> <target ip:port> <listen> <https>".
# The app itself reads config.yaml, so this repeats no parsing and needs no python
# and no PyYAML outside the container; the image is the one container/install.sh
# built, and the config.yaml mounted is the one the units mount (yours, not the
# copy baked into the image).
read_forwards() {
    local image=localhost/llm-console:latest
    podman image exists "$image" \
        || { echo "forwards.sh: no $image image: run container/install.sh first" >&2; return 1; }
    podman run --rm --quiet --entrypoint python \
        -v "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)/config.yaml:/app/config.yaml:ro" \
        "$image" -c '
from app.config import load_config
for f in load_config().forwards():
    print(f.host, f.target, f.listen, f.https)'
}
