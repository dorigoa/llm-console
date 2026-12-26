"""config.yaml: the hosts, the tabs, their sections and the commands each one runs.

It is the only place commands come from: the API only receives tab, section and
variant ids and looks them up here.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Annotated, Literal, NamedTuple
from urllib.parse import urlsplit

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config.yaml"

Ident = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_-]*$")]

# {option-id} in a variant command: replaced by the value of the chosen option.
# Not ${...} (a shell variable), and no spaces or commas ({ a; b; }, {a,b} are shell).
PLACEHOLDER = re.compile(r"(?<!\$)\{([a-z0-9][a-z0-9_-]*)\}")

# State of an unchecked checkbox option: the API accepts it and the job records it;
# in the command its placeholder becomes empty.
OFF = "off"

# {port} in a variant command or in a ready or metrics URL: replaced at load with
# the section's port, so that the command a Run starts and the port the app checks
# (its own scraping, and the generated ss and curl checks) can never disagree.
PORT = "{port}"

# {host} in a variant command or in a ready or metrics URL: replaced at load with
# the address of the host of the tab (hosts.<id>.address), same idea as {port}:
# the address is written once, in the host, and never hardcoded in a command.
HOST = "{host}"

# A flag setting a port on its own (-port 8000, --port=8000, --http-port 8000):
# group 2 is what follows it, which must be {port} in a section that has one.
PORT_FLAG = re.compile(r"(?<![\w-])--?(?:[A-Za-z]+[-_])?port(=| +)(\S+)")


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SSHSettings(_Model):
    binary: str = "ssh"
    # Private key and known_hosts as seen by the app (in the container: what
    # entrypoint.sh and the Quadlet unit put there). None = ssh's own defaults.
    identity: str | None = None
    known_hosts: str | None = None
    connect_timeout: int = Field(default=10, ge=1)
    # Prepended to PATH in the remote shell: a non-interactive ssh session does
    # not read ~/.profile, so ~/.local/bin is missing there.
    remote_path_prefix: str | None = "$HOME/.local/bin"

    @field_validator("identity", "known_hosts")
    @classmethod
    def _expand_user(cls, value: str | None) -> str | None:
        return os.path.expanduser(value) if value else value


class Forward(_Model):
    """The forwarder the node running this app opens for this host: see gateway/.

    The engines answer on their host's LAN address, which a tailnet device does
    not always reach; through this node it does: socat listens on
    127.0.0.1:<listen>, and `tailscale serve` publishes that as https on
    :<https>. gateway/install.sh writes both from here, and forwards to the port
    of the host's sections, which is why all of them must share one.
    """

    # Port of 127.0.0.1 on this node, where socat listens. Above 1023: these are
    # user services, and the well-known ports are not theirs to take. There is no
    # sensible guess for either port, so both are written.
    listen: int = Field(ge=1024, le=65535)
    # The port tailscale serve listens on for the tailnet, pointing at `listen`.
    https: int = Field(ge=1024, le=65535)


class ForwardSpec(NamedTuple):
    """One forwarder as gateway/install.sh writes it: socat-fwd@<host>."""

    # Host id, the instance name: socat-fwd@<host>.service, <host>.env.
    host: str
    # ip:port the engines of that host answer on (the host's address, the sections' port).
    target: str
    listen: int
    https: int


class Host(_Model):
    address: str
    user: str
    # None = no forwarder: this host's engines are only reachable on its LAN address.
    forward: Forward | None = None


class Variant(_Model):
    command: str
    # Text of the radio button; None = the variant id.
    label: str | None = None
    # The model this variant serves, for the status line ("Strata is launching
    # <model>…", "<model> is ready to serve requests"); None = the label.
    model: str | None = None
    # Model family the variant belongs to: the Run dialog groups the variants by
    # family, under a titled band, in the order of first appearance; None = the
    # variant has no family, and a section where none has one renders as before.
    family: str | None = None
    # Option id -> choice id ("off" for an unchecked checkbox): the defaults of
    # this variant where they differ from the option's own default, e.g. a model
    # that wants a larger context and no MTP.
    defaults: dict[Ident, Ident] = Field(default_factory=dict)


class Choice(_Model):
    # Replaces {<option id>} in the variant commands (trusted: it comes from here).
    value: str
    # Text of the radio button; None = the choice id.
    label: str | None = None

    @field_validator("value", mode="before")
    @classmethod
    def _number_is_text(cls, value):
        # value: 262144 in YAML is an int.
        return str(value) if isinstance(value, int) and not isinstance(value, bool) else value


class Option(_Model):
    """One more group of radio buttons in the Run dialog, e.g. the context size.

    The browser sends only the id of the chosen choice; its value replaces
    {<option id>} in the command of the variant being run.

    A checkbox (kind: checkbox) has exactly one choice: when checked the choice's
    value replaces the placeholder, when unchecked ("off") the placeholder
    becomes empty, e.g. an optional flag (-kv8, -no-mtp).
    """

    legend: str
    # One line under the legend.
    description: str | None = None
    # "radio" (the default): a group of radio buttons. "checkbox": one checkbox.
    kind: Literal["radio", "checkbox"] = "radio"
    # Choice id -> value (or {value, label}), in the order of the radio buttons.
    choices: dict[Ident, Choice]
    # Selected when the dialog opens (the checkbox checked), and used when a Run
    # does not name a choice; None = none (a Run must then name one; a checkbox
    # is off).
    default: Ident | None = None

    @field_validator("choices", mode="before")
    @classmethod
    def _plain_values(cls, value):
        if isinstance(value, dict):
            return {k: v if isinstance(v, dict) else {"value": v} for k, v in value.items()}
        return value

    @model_validator(mode="after")
    def _check_choices(self) -> Option:
        if not self.choices:
            raise ValueError(f"option {self.legend!r} has no choices")
        if self.kind == "checkbox" and len(self.choices) != 1:
            raise ValueError(f"checkbox option {self.legend!r} must have exactly one choice")
        if self.default is not None and self.default not in self.choices:
            raise ValueError(f"option {self.legend!r}: default {self.default!r} is not a choice")
        return self


def _http_url(value: str) -> str:
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError(f"not an http(s) URL: {value!r}")
    return value


def _host_port(url: str) -> tuple[str, int]:
    parts = urlsplit(url)
    return parts.hostname, parts.port or (443 if parts.scheme == "https" else 80)


class Metrics(_Model):
    """The live line of the card: the app polls the engine every few seconds.

    `kind` says what the engine at `url` answers and how to read it (see
    app/metrics.py): llama-server (/slots and /metrics), strata (/metrics in
    JSON), turbofieldfare (/metrics), splash (/metrics in the Prometheus text
    format, splash_* gauges and counters). Engines that share a port tell each
    other apart by those answers.
    """

    kind: Literal["llama-server", "strata", "turbofieldfare", "splash"]
    # The engine's root, e.g. http://192.168.1.200:8000 (no path).
    url: str

    @field_validator("url")
    @classmethod
    def _root_url(cls, value: str) -> str:
        return _http_url(value).rstrip("/")


class Ready(_Model):
    """When a Run is done: after the command, wait until `url` answers 2xx.

    With `process`, for a command that starts the server in the background and
    returns at once: before the command the port of `url` must be free (after the
    stop, if any); after it `process` must also be running and listening on that
    port, and the Run fails as soon as it is no longer running.
    """

    url: str
    # Process name, as pgrep -x and ss -p show it (at most 15 characters).
    process: Annotated[str, Field(pattern=r"^[A-Za-z0-9._-]{1,15}$")] | None = None
    timeout: float = Field(default=600, gt=0)

    @field_validator("url")
    @classmethod
    def _http_url(cls, value: str) -> str:
        return _http_url(value)

    @property
    def port(self) -> int:
        return _host_port(self.url)[1]


class Section(_Model):
    id: Ident
    label: str
    # One line under the card title and in the Run dialog (e.g. the models it serves).
    description: str | None = None
    # Legend over the radio buttons of the Run dialog.
    variants_legend: str = "Quantization"
    # Variant id -> remote command (or {command, label}), in the order of the
    # dialog's radio buttons.
    variants: dict[Ident, Variant] = Field(default_factory=dict)
    # Radio button selected when the dialog opens; None = none.
    default_variant: Ident | None = None
    # More radio groups or checkboxes in the Run dialog (option id -> Option),
    # after the variants; every variant command must contain {<option id>}.
    options: dict[Ident, Option] = Field(default_factory=dict)
    # TCP port the engine of this section listens on. Write {port} in the variant
    # commands, in the `ready` and `metrics` URLs (and in `stop`, `running` or
    # `status` if they need it) instead of the number: it is replaced here, once, at load.
    # The ready and metrics URLs must use it, so the app scrapes the very port the
    # command starts the engine on (see _substitute_port).
    port: int | None = Field(default=None, ge=1, le=65535)
    stop: str | None = None
    # Run first runs `stop` (its exit code is ignored), then the variant: switching
    # model is one click, with no --restart in the scripts.
    stop_before_run: bool = False
    run_timeout: float = Field(default=900, gt=0)
    stop_timeout: float = Field(default=120, gt=0)
    ready: Ready | None = None
    # Remote command telling whether this engine is on: exit 0 = on, 1 = off,
    # anything else = could not tell. Needed when another section lists this one
    # in exclusive_with.
    running: str | None = None
    # Optional command used at startup to recover a running engine. Exit 0 means
    # running and stdout is one JSON object: {"variant": id, "options": {id: choice}}.
    # Exit 1 means off; anything else means that the status cannot be determined.
    # The options must be complete, including "off" for an unchecked checkbox.
    status: str | None = None
    # Sections of the same tab that cannot be on together with this one (same GPUs,
    # same port): Run is refused, and the page says to stop them first, while one
    # of them is on or has an operation in progress.
    exclusive_with: list[Ident] = Field(default_factory=list)
    # The card's live line (idle, prefill, generating, tok/s, MTP acceptance);
    # None = no live line.
    metrics: Metrics | None = None
    # Path to the engine's log file (can be a glob pattern for timestamped logs).
    # When set, the Output dialog shows a live stream of this file via SSE.
    log_file: str | None = None

    @field_validator("variants", mode="before")
    @classmethod
    def _plain_commands(cls, value):
        if value is None:
            return {}
        if isinstance(value, dict):
            return {k: {"command": v} if isinstance(v, str) else v for k, v in value.items()}
        return value

    @model_validator(mode="after")
    def _substitute_port(self) -> Section:
        """{port} in the commands and the URLs: the port of the section, replaced here.

        The port is written once, in the section, so that the command a Run starts
        and the port the app scrapes (and the ss and curl checks it generates from
        `ready`) cannot disagree. First validator of the section: the one after it
        checks the {option} placeholders, and must not see {port} any more.
        """
        # (text, what to call it in an error), every place {port} may appear.
        texts = [(t, f"the {name} command") for t, name in
                 [(self.stop, "stop"), (self.running, "running"), (self.status, "status")] if t]
        texts += [(v.command, f"the command of variant {variant_id!r}")
                  for variant_id, v in self.variants.items()]
        scraped = []
        if self.ready:
            scraped.append((self.ready.url, "ready.url"))
        if self.metrics:
            scraped.append((self.metrics.url, "metrics.url"))
        texts += scraped

        if self.port is None:
            if used := [name for text, name in texts if PORT in text]:
                raise ValueError(f"section {self.id!r}: {PORT} with no port in the section: "
                                 f"{', '.join(used)}")
            return self

        # The URLs the app polls are what makes the point: a number of their own
        # would make it scrape a port no command starts anything on.
        if stale := [name for url, name in scraped if PORT not in url]:
            raise ValueError(f"section {self.id!r}: {' and '.join(stale)} must use {PORT} "
                             f"(the port of the section is {self.port})")
        for variant_id, variant in self.variants.items():
            for match in PORT_FLAG.finditer(variant.command):
                if match.group(2) != PORT:
                    raise ValueError(f"section {self.id!r}, variant {variant_id!r}: the command sets "
                                     f"port {match.group(2)} instead of {PORT} "
                                     f"(the port of the section is {self.port})")

        value = str(self.port)
        for name in ("stop", "running", "status"):
            text = getattr(self, name)
            if text and PORT in text:
                setattr(self, name, text.replace(PORT, value))
        for variant in self.variants.values():
            variant.command = variant.command.replace(PORT, value)
        # Validated again as URLs, which they only become now.
        if self.ready:
            self.ready.url = _http_url(self.ready.url.replace(PORT, value))
        if self.metrics:
            self.metrics.url = _http_url(self.metrics.url.replace(PORT, value)).rstrip("/")
        return self

    @model_validator(mode="after")
    def _default_variant_exists(self) -> Section:
        if self.default_variant is not None and self.default_variant not in self.variants:
            raise ValueError(f"section {self.id!r}: default_variant {self.default_variant!r} is not a variant")
        return self

    @model_validator(mode="after")
    def _stop_before_run_needs_stop(self) -> Section:
        if self.stop_before_run and not self.stop:
            raise ValueError(f"section {self.id!r}: stop_before_run needs a stop command")
        return self

    @model_validator(mode="after")
    def _placeholders_match_options(self) -> Section:
        # A choice that changes nothing, or a {typo} sent to the shell, is a config error.
        # {host} is no option: the Config validator replaces it with the address of
        # the host of the tab (it cannot know it here: the section does not).
        for variant_id, variant in self.variants.items():
            used = set(PLACEHOLDER.findall(variant.command)) - {"host"}
            if unknown := used - set(self.options):
                raise ValueError(f"section {self.id!r}, variant {variant_id!r}: "
                                 f"no option {', '.join(sorted(unknown))}")
            if missing := set(self.options) - used:
                raise ValueError(f"section {self.id!r}, variant {variant_id!r}: the command does "
                                 f"not use {', '.join('{' + m + '}' for m in sorted(missing))}")
        return self

    @model_validator(mode="after")
    def _variant_defaults_are_choices(self) -> Section:
        for variant_id, variant in self.variants.items():
            for option_id, choice in variant.defaults.items():
                option = self.options.get(option_id)
                if option is None:
                    raise ValueError(f"section {self.id!r}, variant {variant_id!r}: "
                                     f"default for unknown option {option_id!r}")
                if choice not in option.choices and not (option.kind == "checkbox" and choice == OFF):
                    raise ValueError(f"section {self.id!r}, variant {variant_id!r}: default "
                                     f"{choice!r} is not a choice of {option_id!r}")
        return self

    def defaults(self, variant_id: str | None = None) -> dict[str, str | None]:
        """Option id -> default choice id: the variant's, else the option's."""
        own = self.variants[variant_id].defaults if variant_id in self.variants else {}
        return {option_id: own.get(option_id, option.default)
                for option_id, option in self.options.items()}

    def choose(self, requested: dict[str, str], variant_id: str | None = None) -> dict[str, str]:
        """Option id -> choice id for a Run: the requested ones, else the defaults
        (those of the variant being run, where it has its own).

        A checkbox is "off" when unchecked, omitted, or left to a missing default.
        ValueError for an unknown option or choice, or a radio option with no
        choice and no default.
        """
        if unknown := set(requested) - set(self.options):
            raise ValueError(f"Unknown option: {', '.join(sorted(unknown))}")
        defaults = self.defaults(variant_id)
        chosen = {}
        for option_id, option in self.options.items():
            if option.kind == "checkbox":
                on = next(iter(option.choices))
                value = requested.get(option_id, defaults[option_id])
                if value not in (None, OFF, on):
                    raise ValueError(f"Unknown {option.legend} choice: {value}")
                chosen[option_id] = on if value == on else OFF
                continue
            choice = requested.get(option_id, defaults[option_id])
            if choice is None:
                raise ValueError(f"Choose a value for {option.legend}")
            if choice not in option.choices:
                raise ValueError(f"Unknown {option.legend} choice: {choice}")
            chosen[option_id] = choice
        return chosen

    def command(self, variant_id: str, chosen: dict[str, str]) -> str:
        """The variant's command with {<option id>} replaced by the chosen values.

        An unchecked checkbox replaces its placeholder with nothing.
        """
        values = {}
        for option_id, choice in chosen.items():
            option = self.options[option_id]
            values[option_id] = ("" if option.kind == "checkbox" and choice == OFF
                                 else option.choices[choice].value)
        return PLACEHOLDER.sub(lambda m: values[m.group(1)], self.variants[variant_id].command)

    @property
    def can_run(self) -> bool:
        return bool(self.variants)

    @property
    def can_stop(self) -> bool:
        return bool(self.stop)

    @property
    def endpoint(self) -> str | None:
        """host:port the engine serves on: the metrics URL's, else the ready URL's."""
        url = self.metrics.url if self.metrics else self.ready.url if self.ready else None
        if url is None:
            return None
        host, port = _host_port(url)
        return f"[{host}]:{port}" if ":" in host else f"{host}:{port}"

    @property
    def base_url(self) -> str | None:
        """The engine's root URL (scheme://host:port): /v1/models and
        /v1/chat/completions live under it. The metrics URL's, else the ready URL's."""
        if self.metrics:
            return self.metrics.url
        if self.ready:
            parts = urlsplit(self.ready.url)
            return f"{parts.scheme}://{parts.netloc}"
        return None


class Tab(_Model):
    id: Ident
    label: str
    host: str
    sections: list[Section] = Field(default_factory=list)

    @field_validator("sections", mode="before")
    @classmethod
    def _none_is_empty(cls, value):
        return [] if value is None else value

    def section(self, section_id: str) -> Section | None:
        return next((s for s in self.sections if s.id == section_id), None)


class Config(_Model):
    ssh: SSHSettings = Field(default_factory=SSHSettings)
    hosts: dict[Ident, Host]
    tabs: list[Tab]

    @model_validator(mode="after")
    def _check_references(self) -> Config:
        tab_ids = [t.id for t in self.tabs]
        if len(tab_ids) != len(set(tab_ids)):
            raise ValueError(f"duplicate tab ids: {tab_ids}")
        for tab in self.tabs:
            if tab.host not in self.hosts:
                raise ValueError(f"tab {tab.id!r}: unknown host {tab.host!r}")
            section_ids = [s.id for s in tab.sections]
            if len(section_ids) != len(set(section_ids)):
                raise ValueError(f"tab {tab.id!r}: duplicate section ids: {section_ids}")
            for section in tab.sections:
                for other_id in section.exclusive_with:
                    other = tab.section(other_id)
                    if other is None or other is section:
                        raise ValueError(f"section {section.id!r}: exclusive_with {other_id!r} "
                                         f"is not another section of tab {tab.id!r}")
                    if not other.running:
                        raise ValueError(f"section {section.id!r}: exclusive_with {other_id!r} "
                                         f"needs a running command in {other_id!r}")
        return self

    @model_validator(mode="after")
    def _substitute_host(self) -> Config:
        """{host} in the commands and the URLs: the address of the host of the tab.

        Same idea as {port} in the section, one level up (the address belongs to
        the host, not to the section, and the section cannot reach it while it is
        being validated). The URLs are validated again as http(s) URLs after the
        substitution, as in Section._substitute_port.
        """
        for tab in self.tabs:
            address = self.hosts[tab.host].address
            for section in tab.sections:
                for name in ("stop", "running", "status"):
                    text = getattr(section, name)
                    if text and HOST in text:
                        setattr(section, name, text.replace(HOST, address))
                for variant in section.variants.values():
                    variant.command = variant.command.replace(HOST, address)
                if section.ready and HOST in section.ready.url:
                    section.ready.url = _http_url(section.ready.url.replace(HOST, address))
                if section.metrics and HOST in section.metrics.url:
                    section.metrics.url = _http_url(section.metrics.url.replace(HOST, address)).rstrip("/")
        return self

    @model_validator(mode="after")
    def _forwards_are_consistent(self) -> Config:
        """A host with `forward`: one forwarder, so one port, and two ports of its own.

        The forwarder is socat, which forwards to one address: the sections of the
        host must therefore agree on their port (they do when they share the engine,
        as the two on a PC do, and when two engines cannot be on at once).
        """
        taken: dict[tuple[str, int], str] = {}
        for host_id, host in self.hosts.items():
            if host.forward is None:
                continue
            ports = {s.port for tab in self.tabs if tab.host == host_id
                     for s in tab.sections if s.port}
            if not ports:
                raise ValueError(f"host {host_id!r}: forward needs a section with a port")
            if len(ports) > 1:
                raise ValueError(f"host {host_id!r}: its sections use different ports "
                                 f"({', '.join(str(p) for p in sorted(ports))}), and a forwarder "
                                 f"forwards to one")
            for field in ("listen", "https"):
                value = getattr(host.forward, field)
                if other := taken.get((field, value)):
                    raise ValueError(f"hosts {other!r} and {host_id!r}: both use {field} {value}")
                taken[(field, value)] = host_id
        return self

    def forwards(self) -> list[ForwardSpec]:
        """The hosts with `forward`: what gateway/install.sh writes its units from."""
        specs = []
        for host_id, host in self.hosts.items():
            if host.forward is None:
                continue
            # Validated: all the sections of the host that name a port name the same one.
            port = next(s.port for tab in self.tabs if tab.host == host_id
                        for s in tab.sections if s.port)
            specs.append(ForwardSpec(host_id, f"{host.address}:{port}",
                                     host.forward.listen, host.forward.https))
        return specs

    def tab(self, tab_id: str) -> Tab | None:
        return next((t for t in self.tabs if t.id == tab_id), None)


def load_config(path: str | os.PathLike | None = None) -> Config:
    """Reads and validates the config: LLM_CONSOLE_CONFIG, else config.yaml in the checkout."""
    path = Path(path or os.environ.get("LLM_CONSOLE_CONFIG") or DEFAULT_CONFIG_PATH)
    with path.open(encoding="utf-8") as f:
        data = yaml.safe_load(f)
    return Config.model_validate(data)
