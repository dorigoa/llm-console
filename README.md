# llm-console

A small web app that starts and stops LLM inference engines on remote hosts over ssh.

The page has one tab per host and one card per engine. Each card has a green **Run** and a red
**Stop** button:
- **Run** opens a dialog to pick a model or quantization, runs the matching script on the host, and
  reports when the model's API answers.
- **Stop** runs the engine's stop command.
- A **live line** says what the engine is doing now, updated every 3 seconds: off, idle, prefill or
  generating, with the tokens per second and, with MTP, the share of drafted tokens accepted. While
  the engine is idle, a second line sums up the last request: its average prefill and generation
  speeds, the context it filled and its MTP acceptance.
- The card's header shows the address and port the engine serves on.

The Linux tab drives llama-server and Strata on a PC; the Mac tab drives TurboFieldfare, llama-server
and splash on a Mac Studio. In the example config they serve:

- **Linux · Llama.cpp:** Qwen3.8-27B (UD-Q8_K_XL, UD-Q4_K_XL), Qwen4-35B-A3B (UD-Q8_K_XL, UD-Q6_K_XL),
  Gemma-4-31B-it (UD-Q8_K_XL, QAT UD-Q4_K_XL) — with context size, KV8 and MTP options.
- **Linux · Strata:** Qwen3.8-Flash-Next (UD-IQ4_XS-v31, UD-Q4_K_XL … UD-Q8_K_XL),
  Qwen4-35B-A3B (q4, q6, q8).
- **Mac · TurboFieldfare:** Gemma-4-26B-A4B-it (8 bit, QAT 4 bit), Qwen3.6-35B-A3B (4 bit) — with a
  context option.
- **Mac · Llama.cpp:** Qwen4-35B-A3B (UD-IQ4_XS, split GGUF, MTP embedded).
- **Mac · Splash:** Qwen4-35B-A3B (UD-Q4_K_XL).

`config.yaml` remains the only source of truth: this list only saves opening it.

It runs in a rootless podman container on a small Linux box (the author's is a Raspberry Pi) and listens
on `127.0.0.1:80`. Two optional front doors make it reachable:
- **Tailscale:** `tailscale serve` publishes it on the tailnet over HTTPS.
- **Home LAN:** a socat forwarder publishes it on the box's LAN address, for devices that are not on the
  tailnet.

The same `tailscale serve` can publish the *engines* too, through the box, for a tailnet device that does
not reach an engine on its own LAN address: [Reaching the engines from the tailnet](#reaching-the-engines-from-the-tailnet).

> **No authentication.** Anyone who can open the page can start and stop the engines. Expose it only on
> networks you trust (loopback, tailnet, home LAN).

Design notes and decisions (in Italian): [PLAN.md](PLAN.md).

## How it works

- [`config.yaml`](config.yaml) is the only source of commands. The browser sends tab, section, variant and
  option ids only, never a command or a value that goes into one.
- Every Run or Stop is a job: one or more `ssh user@host '<command>'` calls made from the container, with
  the key mounted from the host. The page polls the job and shows its output.
- A Run can stop the engine first, so switching model is one click. It can also refuse to start while an
  engine that uses the same GPUs is on. It succeeds only once the model's API (`/v1/models`) answers.
- Every 3 seconds the app reads each engine's own endpoints over HTTP, not ssh, for the live lines.
  An engine counts as on when it answers the way that kind of engine does. Engines that share a port
  tell each other apart that way: llama-server and Strata on the PC, and the Mac engines on port 8000.
  See [Live metrics](#live-metrics).
- At startup the app also scans engines that are already running. Sections with
  `status` recover their exact variant and options from that command; a section
  with one variant and no options can use `running` instead. Recovered engines get
  the same “is ready to serve requests” label as a completed Run. The scan is
  read-only and does not create or stop a remote job.

## Install on Linux from scratch

These steps were tested on Debian 13 (trixie) with podman 5.4. Any distribution with systemd and
podman 4.4 or later (for Quadlet units) should work, with its own package names. Run every command as
the user that will run the service, not as root, except where `sudo` is shown.

### 1. Packages

```bash
sudo apt install podman passt uidmap socat git curl iproute2
```

- `passt` provides `pasta`, the network that rootless podman 5 uses.
- `socat` runs the LAN forwarder and, if any host has `forward`, the engine forwarders
  ([`gateway/`](gateway)).

### 2. Let a non-root user bind port 80

Rootless podman runs as your user, and Linux reserves the ports below 1024 to root. The container
publishes `127.0.0.1:80`, and the LAN forwarder listens on port 80 of the LAN address. Lower the limit to
80, now and at every boot:

```bash
echo 'net.ipv4.ip_unprivileged_port_start=80' | sudo tee /etc/sysctl.d/50-llm-console.conf
```
```bash
sudo sysctl --system
```

Check it: `cat /proc/sys/net/ipv4/ip_unprivileged_port_start` must print `80`. `install.sh` refuses to
go on otherwise.

This lets every local user bind ports 80 to 1023. If you would rather keep the default, use ports above
1023 instead:
- `PublishPort=` in [`container/llm-console.container`](container/llm-console.container), for example
  `127.0.0.1:8081:8080`;
- `APP_ADDRESS` and `LAN_PORT` in [`container/lan.env`](container/lan.env);
- the target of `tailscale serve` (step 9).

### 3. Start the services at boot

They are systemd *user* services. Without lingering they would start only when you log in:

```bash
sudo loginctl enable-linger "$USER"
```

### 4. ssh key and host keys

The container runs every command as `ssh <user>@<host>`. It uses `~/.ssh/id_ecdsa`, which the unit
mounts read-only, and checks host keys against `~/.ssh/known_hosts` with `StrictHostKeyChecking=yes`.

Create the key, unless you already have `~/.ssh/id_ecdsa`:

```bash
ssh-keygen -t ecdsa -f ~/.ssh/id_ecdsa -N ''
```

Then do the following for every host in `config.yaml` (user and address as written there):

1. Authorize the key on the host:
   ```bash
   ssh-copy-id -i ~/.ssh/id_ecdsa.pub user@192.168.1.200
   ```
2. Record the host's key in `~/.ssh/known_hosts`, after checking the fingerprint it prints:
   ```bash
   ssh -o ControlPath=none -o StrictHostKeyChecking=accept-new -i ~/.ssh/id_ecdsa user@192.168.1.200 true
   ```

Keep `-o ControlPath=none`. If your `~/.ssh/config` multiplexes connections (`ControlMaster`), ssh reuses
an open connection, skips the host-key exchange and never adds the key.

To use another key file, edit the two `Volume=…id_ecdsa…` lines in `container/llm-console.container` and
`ssh.identity` in `config.yaml`.

### 5. Get the code

```bash
git clone https://github.com/dorigoa/llm-console.git ~/llm-console
```

It must be `~/llm-console`: the units read `config.yaml` and `container/lan.env` from there.

### 6. Configure

- **[`config.yaml`](config.yaml):** hosts (address, user, and for one host optionally `forward`), tabs,
  sections, and the commands that Run and Stop execute; see [Configuration](#configuration). The file in
  the repository is the author's setup: use it as an example.
- **[`container/lan.env`](container/lan.env):** `LAN_ADDRESS` is this machine's address on your LAN,
  as shown by `ip -4 addr`; `LAN_PORT` is the port the LAN uses. `install.sh` refuses an address the
  machine does not have.

Both files are tracked by git. Your edits stay local, and updates keep them; see
[Update](#update-when-the-code-on-github-changes).

### 7. What the remote hosts need

- The public key in `~/.ssh/authorized_keys` of the configured user (step 4).
- The scripts and commands named in `config.yaml`.
- For the llama-server checks in the example config: `curl`, `ss` (iproute2), `pgrep` (procps) and
  `killall` (psmisc). The startup status checks in the example config also use `ps`, `awk` and `jq`.
- For Strata: `~/.local/bin/strata`.
- On the Mac of the example config:
  - `~/ai-start-scripts/turboff/run-turboff.sh` and `stop.sh`, `~/ai-start-scripts/llama/run-qwen4-llama-mac.sh`
    and `stop.sh`, `~/ai-start-scripts/splash/run-qwen4.sh` (Splash has no stop script: its Stop kills the
    wrapper and the engine with `pkill`/`killall`). A run script starts the server and checks the port;
    each stop script waits until its server has exited.
  - `TurboFieldfareServer` in `~/.local/bin`, built from
    [dorigoa/turbo-fieldfare-fork](https://github.com/dorigoa/turbo-fieldfare-fork) for the live line's
    `running_*` gauges.

### 8. Install and start

```bash
~/llm-console/container/install.sh
```

It does the following:
- it checks the prerequisites: podman and socat, the port limit, free ports, the LAN address, the
  checkout path, the ssh key and `known_hosts`;
- it warns if lingering is off;
- it builds the image, which takes a few minutes the first time;
- it installs the Quadlet unit and the LAN forwarder unit;
- it starts both and waits for them to answer:

```
llm-console 145bc0f is up: http://127.0.0.1:80
llm-console is up on the LAN: http://192.168.1.40:80
```

From now on both start at boot. The LAN forwarder (`llm-console-lan.service`) starts and stops with the
web app. Open `http://<LAN_ADDRESS>/` from the LAN; the footer shows the installed version (`git describe`).

- last, it runs [`gateway/install.sh`](gateway/install.sh), which installs the forwarders of the hosts with
  `forward` in `config.yaml` ([Reaching the engines from the tailnet](#reaching-the-engines-from-the-tailnet))
  and needs no root.

### 9. Optional: Tailscale

```bash
~/llm-console/gateway/install.sh --tailscale
```

It asks for your password, because `tailscale serve` changes the serving rules of the machine, and it then
publishes the web page at `https://<machine>.<tailnet>.ts.net`, for tailnet devices only, together with the
engines of every host with `forward`. `tailscale serve status` lists the ports it owns; without a
`--tailscale` the script leaves them alone, which is why `container/install.sh` runs it that way.

The one command for the web page alone, if you would rather not use the script:

```bash
sudo tailscale serve --bg --https=443 http://127.0.0.1:80
```

## Reaching the engines from the tailnet

An engine listens on its own host's LAN address, `192.168.1.200:8000`, which a tailnet device does not
always reach: a laptop on the road is not on the home LAN. A host with `forward` is therefore published
*through this box*, which does reach it:

```yaml
hosts:
  pc:  { address: 192.168.1.200, user: alvise, forward: { listen: 8080, https: 8443 } }
```

- [`gateway/socat-fwd@pc.service`](gateway/socat-fwd@.service), a user unit like the LAN forwarder, listens
  on `127.0.0.1:8080` and forwards to `192.168.1.200:` *the port of that host's sections*, so the port of
  the engines stays written once in `config.yaml`.
- `tailscale serve` publishes that port as `https://<machine>.<tailnet>.ts.net:8443`, with a certificate
  for that name. The engine answers there: `…:8443/v1/models`.

[`gateway/install.sh`](gateway/install.sh) writes both from `config.yaml`, and prints what it did:

```
The engines are reachable on this node:
  http://127.0.0.1:8080 -> 192.168.1.200:8000
  http://127.0.0.1:9080 -> 192.168.1.101:8000
```

Run it again after a change to `config.yaml`: a host whose `forward` disappears is stopped and removed, and
`--tailscale` removes the serve port that went with it. Two things it insists on, because a forwarder
forwards to exactly one `ip:port`: all the sections of a forwarded host must name the same `port`, and the
`listen` and `https` of the hosts must differ.

The console itself always uses the host's LAN address, for its checks and its metrics: nothing in the app
goes through these forwarders, they are only for the devices on the tailnet. And as with the page, they have
**no authentication**: anyone on the tailnet who reaches the port can use the engine.

## Update when the code on GitHub changes

```bash
cd ~/llm-console
```
```bash
git pull --autostash
```
```bash
container/install.sh
```

`install.sh` does the following:
- it rebuilds the image, though only the layers that changed;
- it reinstalls the units;
- it restarts the web app and the LAN forwarder;
- it reruns `gateway/install.sh`, so the engine forwarders follow `config.yaml`. The `tailscale serve`
  rules of step 9 stay as they are until you run that script with `--tailscale`.

The page is down for a few seconds, and a Run or Stop in progress is cut off, because jobs live in
memory: check that no card shows one before updating. Afterwards the footer shows the new version.

- **Local edits:** `--autostash` puts your local changes to `config.yaml` or `lan.env` back after the
  pull. If the same lines changed upstream, git says "Applying autostash resulted in conflicts" and
  your version stays in the stash. To finish:
  1. edit the file to keep the right lines, removing the `<<<<<<<`, `=======` and `>>>>>>>` markers;
  2. run `git reset -q`, which leaves your edit as a local change;
  3. run `git stash drop`.
- **Only your `config.yaml` changed:** no rebuild is needed. Run `systemctl --user restart llm-console`,
  since the file is mounted into the container.
- **A copy without `.git`** (copied by `deploy.sh`, see [Development](#development)): turn it into a
  clone once, keeping the files:

  ```bash
  cd ~/llm-console
  ```
  ```bash
  git init -b main && git remote add origin https://github.com/dorigoa/llm-console.git
  ```
  ```bash
  git fetch origin && git reset origin/main && git branch --set-upstream-to=origin/main main
  ```
  ```bash
  git status
  ```

  `git status` lists the files that differ from GitHub, such as your `config.yaml`. From then on, update
  as above.

## Configuration

`config.yaml` holds the hosts, the tabs and their sections. A section with no `variants` has no Run, and
one with no `stop` has no Stop: the page shows them with the buttons disabled. A section can have these
fields:

| Field | Meaning |
|---|---|
| `variants` | Variant id → remote command, or `{command, label, model, defaults}`, in the order of the radio buttons. `label` is the radio text; `model` names the model in the status line ("Strata is launching *model*…", then "*model* is ready to serve requests"). `defaults` (option id → choice id, `"off"` for an unchecked checkbox) replaces the options' own defaults for this variant: a Run that does not name a choice gets it, and choosing the variant in the dialog selects it (options that neither variant has a default of its own for keep what was chosen). Example: Qwen4 in llama-server, `{context: 768k, mtp: "on"}`. |
| `stop` | Remote command run by Stop. |
| `description` | One line under the card title and in the Run dialog, e.g. the models served. |
| `variants_legend` | Legend over the radio buttons (default "Quantization"). |
| `default_variant` | Radio button selected when the dialog opens. |
| `options` | More radio groups or checkboxes in the Run dialog, after the variants: option id → `{kind, legend, description, default, choices}`, where `choices` maps a choice id to its value, or to `{value, label}`. The chosen value replaces `{option id}` in the variant's command, and every variant must use every option. Example: the context size of TurboFieldfare, `-ctx {context}`. A checkbox (`kind: checkbox`, one choice) is an optional flag: checked, its value replaces the placeholder; unchecked, the placeholder is left empty and the page sends `"off"` (which can override a checked `default`). Example: llama-server's `-no-mtp`. |
| `port` | The TCP port the engine listens on, written once for the section, e.g. `port: 8000`. Write `{port}` in the variant commands and in the `ready` and `metrics` URLs (and in `stop` or `running` if they need it) instead of the number: the app replaces it when it reads `config.yaml`, so what a Run starts and the port the app scrapes to check that the engine is up cannot disagree. When `port` is set, `ready.url` and `metrics.url` must use `{port}`, as must a command that sets a port (`-port 8000` becomes `-port {port}`). Changing a port is one edit: what a Run starts, what the app scrapes and the [forwarder](#reaching-the-engines-from-the-tailnet) of that host all move with it. |
| `stop_before_run` | Run first runs `stop`; its exit code is ignored. |
| `run_timeout`, `stop_timeout` | Seconds before a step is killed. |
| `ready: {url, process, timeout}` | A Run succeeds only once `url` answers 2xx (e.g. `/v1/models`). See below for `process`. |
| `running` | Remote command telling whether the engine is on: exit 0 = on, 1 = off, anything else = cannot tell. |
| `status` | Optional read-only command used at startup to recover a running engine. Exit 0 means running and stdout must be one JSON object, `{"variant": "<id>", "options": {"<option>": "<choice>"}}`; exit 1 means off, anything else means unknown. Return every option, including `"off"` for an unchecked checkbox. The app validates the ids against this file before showing the recovered label. |
| `exclusive_with: [id, …]` | Sections of the same tab that cannot be on together with this one; each needs `running`. While one of them is on, or has a job running, Run is refused and the page says to stop it first. |
| `metrics: {kind, url}` | The card's live line. `kind` is `llama-server`, `strata`, `turbofieldfare` or `splash`; `url` is the engine's root, e.g. `http://192.168.1.200:8000`. See [Live metrics](#live-metrics). The card's header shows its host and port (or those of `ready`'s `url`, without `metrics`). |

`process` in `ready` is optional. It is for a script that starts the server in the background and returns
at once, such as `run-qwen3.8-27b.sh`. With `process`:
- before the Run, the port of `url` must be free;
- after the Run, `process` must also be listening on that port, and the Run fails as soon as it dies.

These checks use `ss` and `pgrep -x`, so `process` needs a Linux host. macOS has no `ss`. On the Mac,
leave `process` out and let the run script do the checks and the waiting, as `run-turboff.sh` does.

Hosts, tabs and the ssh settings are at the top of the file; the comments there explain them. A host can
also have `forward: {listen, https}`, which publishes its engines to the tailnet through this box:
[Reaching the engines from the tailnet](#reaching-the-engines-from-the-tailnet).

## Live metrics

Every 3 seconds the app asks every engine with `metrics`, all at once, with a 2.5-second timeout. The
page reads the latest answers from `/api/metrics`. What each kind of engine gives:

| `kind` | Reads | Phase and speed while it runs | Last request (shown while idle) |
|---|---|---|---|
| `llama-server` | `/slots` and `/metrics` (`--metrics`) | From `/slots`: prefill (prompt tokens read so far, no total) or generating (tokens so far). Prefill speed is the average since the phase began; generation speed is over the last 3 s. The `/metrics` counters move only when a prefill or a request ends, so they cannot give these. | The `/metrics` counters move when a request ends: what they moved by is that request's prefill and generation tokens and seconds (the engine's own timings) and its MTP drafts (`spec_decode_num_accepted_tokens_total` / `…_draft_tokens_total`). The context is `n_prompt_tokens` of the idle slot that ran it, of the slot's `n_ctx`. After the console restarts, the counters hold only the sum of the requests so far: speeds and acceptance come back with the next request. |
| `strata` | `/metrics` in JSON (what Strata's Monitor shows) | Reading (prompt read of total, average speed) or generating (speed, tokens so far) | The newest of its `requests`, read as Strata's own `timings` are: prompt tokens read over `prompt_ms`, `decode_tok_s`, prompt + output tokens of `max_context`, drafts accepted / offered |
| `turbofieldfare` | `/metrics` | The `turbofieldfare_running_*` gauges of [dorigoa/turbo-fieldfare-fork](https://github.com/dorigoa/turbo-fieldfare-fork): phase, prompt progress, tokens so far, speeds. An older build says only busy or idle. | The `turbofieldfare_last_*` gauges (a speed stays from an earlier request when the last did no work in that phase) and `context_max_tokens`; no MTP |
| `splash` | `/metrics` in the Prometheus text format | `splash_scheduler_prefilling` / `splash_scheduler_decoding` give the phase; a live speed is the difference of the tokens counter between two polls, as the average since the poll that first saw the phase | The `splash_requests_*` counters move when a request ends: what they moved by since the previous completion is that request's prefill and generation tokens and seconds (the engine's own timings) and its MTP acceptance (drafts accepted of the ones drafted) |

The prefill speed counts only the prompt tokens the engine computed, not those it took from a cache.
While the engine runs the next request, the line keeps the last one's MTP acceptance.

An engine that does not answer, or answers like another kind, is shown as off; the reason is in the
tooltip. In dry-run the live lines still read the real engines; `LLM_CONSOLE_METRICS=0` turns them off.

## Development

On any machine with [uv](https://docs.astral.sh/uv/):

```bash
uv sync
```
```bash
uv run pytest
```
```bash
LLM_CONSOLE_DRY_RUN=1 uv run uvicorn --factory app.main:create_app --port 8765 --reload
```

In dry-run (`LLM_CONSOLE_DRY_RUN=1`) nothing is executed. Each job shows the ssh command it would run and
lasts `LLM_CONSOLE_DRY_RUN_DELAY` seconds (default 3), and every engine counts as off.

After changing the dependencies in `pyproject.toml`, regenerate the image's requirements:

```bash
uv export --no-dev --no-hashes --no-header --no-emit-project -o requirements.txt
```

To try a change on the server before committing it, `./deploy.sh [host]` (default `raspy`) copies the
working tree to `host:~/llm-console` with rsync and runs `container/install.sh` there. The version then
ends in `-dirty` when there are uncommitted changes. `container/build.sh` alone builds the image with
`container` on macOS, or with podman or docker.

## API

| Method | Path | |
|---|---|---|
| GET | `/api/config` | Tabs and sections, without commands; `endpoint` is the `host:port` an engine serves on (the port the section's `port` puts in its URLs). |
| POST | `/api/sections/{tab}/{section}/run` | Body `{"variant": "q4"}`, or with options `{"variant": "gemma-q8", "options": {"context": "128k"}}` (an option left out takes its default) → 202 `{job_id}`. 400 for an unknown variant, option or choice. 409 if a job is running, or if a section in `exclusive_with` is on (`conflicts`); 502 if that cannot be checked. |
| GET | `/api/sections/{tab}/{section}/conflicts` | `{conflicts: [{id, label, reason: on/busy}]}`: what would refuse a Run now. |
| POST | `/api/sections/{tab}/{section}/stop` | → 202 `{job_id}`; 409 if a job is running. |
| GET | `/api/jobs/{id}` | State, exit code, last 200 lines of output. |
| GET | `/api/sections/{tab}/{section}/job` | The section's last job. |
| GET | `/api/metrics` | `{interval, sections: {"tab/section": {state, prefill_tok_s, gen_tok_s, prompt_done, prompt_total, generated, last, note, age_s}}}`: the last reading of each engine. `last` is `null` or `{prefill_tok_s, gen_tok_s, context, max_context, acceptance}`: the last finished request. `state` is `off`, `loading`, `unloaded`, `idle`, `busy`, `prefill`, `generating`, `serving` or `unknown`. |
| GET | `/healthz` | `ok` |

POSTs need the header `X-LLM-Console: 1` (CSRF protection), for example:

```bash
curl -X POST -H 'X-LLM-Console: 1' -H 'Content-Type: application/json' -d '{"variant":"q4"}' http://127.0.0.1/api/sections/linux/strata/run
```

## Logs and troubleshooting

```bash
journalctl --user-unit llm-console -f
```
```bash
journalctl --user-unit llm-console-lan -f
```
```bash
journalctl --user-unit socat-fwd@pc -f
```
```bash
systemctl --user status llm-console llm-console-lan 'socat-fwd@*'
```
```bash
podman exec -it llm-console sh
```

The first line shows the web app log: every job, the commands it runs and their exit codes. The second
shows the LAN forwarder log, the third one engine forwarder (one per host with `forward`, named after it),
the fourth the state of the services, and the last opens a shell in the container. What `tailscale serve`
is publishing: `tailscale serve status`.

## Uninstall

```bash
systemctl --user stop llm-console 'socat-fwd@*'
```
```bash
rm ~/.config/containers/systemd/llm-console.container ~/.config/systemd/user/llm-console-lan.service
```
```bash
rm -r ~/.config/systemd/user/socat-fwd@.service ~/.config/llm-console
```
```bash
systemctl --user daemon-reload && podman rmi localhost/llm-console:latest
```

For every port `gateway/tailscale-serve.sh` had published, once (`~/.config/llm-console/serve.ports` lists
them before you delete it):
```bash
sudo tailscale serve remove 443
```

If nothing else needs the lower port limit, also remove `/etc/sysctl.d/50-llm-console.conf`; the
default (1024) comes back at the next boot.
