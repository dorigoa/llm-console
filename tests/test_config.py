import os

import pytest
import yaml
from pydantic import ValidationError

from app.config import Config, ForwardSpec, load_config
from app.jobs import port_free_command, wait_ready_command
from conftest import REPO_CONFIG


def minimal(**tab_overrides):
    tab = {"id": "linux", "label": "Linux", "host": "pc", "sections": []}
    tab.update(tab_overrides)
    return {"hosts": {"pc": {"address": "10.0.0.1", "user": "u"}}, "tabs": [tab]}


def test_repo_config_loads():
    config = load_config(REPO_CONFIG)
    linux = config.tab("linux")
    strata = linux.section("strata")
    # hy4 (another model, another script) is commented out in config.yaml: no Run for it.
    assert list(strata.variants) == ["iq4", "q4", "q5", "q6", "q8", "qwen4_q4", "qwen4_q6", "qwen4_q8"]
    # run-strata.sh gets --host (the tab's host address, {host} replaced at load),
    # --context (the choice id) and --port (the section's port, replaced at load).
    assert strata.variants["iq4"].command == (
        "~/Strata/run-strata.sh --model iq4_xs-v31 --host 192.168.1.200 --context {context} --port 8000")
    assert strata.variants["iq4"].label == "UD-IQ4_XS-v31"
    assert strata.default_variant is None
    assert strata.stop == "~/Strata/stop.sh"
    assert strata.stop_before_run
    assert strata.variants["q8"].model == "Qwen3.8-Flash-Next Q8_0"
    # KV cache size: the id is what the scripts get as --context (1M is the exception).
    context = strata.options["context"]
    assert context.kind == "radio" and context.default == "256k"
    assert list(context.choices) == ["128k", "256k", "512k", "768k", "1m"]
    assert [c.value for c in context.choices.values()] == ["128k", "256k", "512k", "768k", "1M"]
    assert context.choices["1m"].label == "1M"
    assert strata.command("q4", strata.choose({})) == (
        "~/Strata/run-strata.sh --model q4_k_xl --host 192.168.1.200 --context 256k --port 8000")
    assert strata.command("q8", strata.choose({"context": "128k"})) == (
        "~/Strata/run-strata.sh --model q8_k_xl --host 192.168.1.200 --context 128k --port 8000")
    assert strata.command("qwen4_q6", strata.choose({"context": "1m"}, "qwen4_q6")) == (
        "~/Strata/run-strata.sh --model qwen4-q6 --host 192.168.1.200 --context 1M --port 8000")
    assert strata.description == "Models: Qwen3.8-Flash-Next · Qwen4-35B-A3B"
    assert strata.ready.url == "http://192.168.1.200:8000/v1/models" and strata.ready.process is None
    llama = linux.section("llama-server")
    assert list(llama.variants) == [
        "qwen-q8", "qwen-q4", "qwen4_q8", "qwen4_q6", "gemma-q8", "gemma-q4"]
    # Grouped by family in the Run dialog, in this order.
    assert [v.family for v in llama.variants.values()] == [
        "Qwen3.8-27B", "Qwen3.8-27B", "Qwen4-35B-A3B", "Qwen4-35B-A3B",
        "Gemma-4-31B", "Gemma-4-31B"]
    assert llama.default_variant == "qwen-q8"
    # One script for every model: run-model.sh -model-family <family> [-quant-model].
    tail = " -port 8000 -host 192.168.1.200 -ctx {context}{kv8}{mtp}"
    assert {v: c.command for v, c in llama.variants.items()} == {
        # Qwen4 adds -batch 512 (run-model.sh's own default would be smaller).
        "qwen4_q8": "cd ~/Llama && ./run-model.sh -model-family qwen4 -port 8000 -host 192.168.1.200 -batch 512 -ctx {context}{kv8}{mtp}",
        "qwen4_q6": "cd ~/Llama && ./run-model.sh -model-family qwen4 -quant-model -port 8000 -host 192.168.1.200 -batch 512 -ctx {context}{kv8}{mtp}",
        "qwen-q8": "cd ~/Llama && ./run-model.sh -model-family qwen3 -split tensor" + tail,
        "qwen-q4": "cd ~/Llama && ./run-model.sh -model-family qwen3 -quant-model -split tensor" + tail,
        "gemma-q8": "cd ~/Llama && ./run-model.sh -model-family gemma -split tensor" + tail,
        "gemma-q4": "cd ~/Llama && ./run-model.sh -model-family gemma -quant-model -split tensor" + tail,
    }
    assert llama.variants["gemma-q4"].model == "Gemma-4-31B-it QAT UD-Q4_K_XL"
    # No batch option: run-model.sh keeps its own (-ub 512).
    assert list(llama.options) == ["context", "kv8", "mtp"]
    context = llama.options["context"]
    assert context.kind == "radio" and context.default == "256k"
    assert [c.value for c in context.choices.values()] == [
        "32768", "65536", "131072", "262144", "786432", "1048576"]
    assert context.choices["1024k"].label == "1M"
    # Qwen4 only: 768k and no MTP by default.
    for variant in ("qwen4_q8", "qwen4_q6"):
        assert llama.choose({}, variant) == {"context": "768k", "kv8": "off", "mtp": "on"}
    assert all(not llama.variants[v].defaults for v in llama.variants if not v.startswith("qwen4"))
    assert llama.command("qwen4_q6", llama.choose({}, "qwen4_q6")) == (
        "cd ~/Llama && ./run-model.sh -model-family qwen4 -quant-model -port 8000 -host 192.168.1.200 "
        "-ctx 786432 -no-mtp")
    kv8, mtp = llama.options["kv8"], llama.options["mtp"]
    assert kv8.kind == "checkbox" and kv8.default is None and kv8.choices["on"].value == " -kv8"
    assert mtp.kind == "checkbox" and mtp.choices["on"].value == " -no-mtp"
    # Default Run: 256k of context, the usual KV cache, speculative decoding on.
    assert llama.command("qwen-q8", llama.choose({})) == (
        "cd ~/Llama && ./run-model.sh -model-family qwen3 -split tensor -port 8000 -host 192.168.1.200 -ctx 262144")
    assert llama.command("gemma-q4", llama.choose({"context": "256k", "kv8": "on", "mtp": "on"})) == (
        "cd ~/Llama && ./run-model.sh -model-family gemma -quant-model -split tensor -port 8000 -host 192.168.1.200 "
        "-ctx 262144 -kv8 -no-mtp")
    assert llama.stop.startswith("killall ") and llama.stop_before_run
    assert llama.ready.port == 8000 and llama.ready.process == "llama-server"
    assert llama.running == "pgrep -x llama-server >/dev/null"
    assert llama.exclusive_with == ["strata"] and strata.exclusive_with == ["llama-server"]
    assert strata.running == ("out=$(~/.local/bin/strata launch --status 2>/dev/null) || exit 2; "
                              "printf '%s\\n' \"$out\" | grep -qE ': (starting|ready) at '")
    assert config.ssh.identity == os.path.expanduser("~/.ssh/id_ecdsa")
    assert config.ssh.known_hosts == "/run/host-ssh/known_hosts"


def test_repo_config_mac_tab():
    config = load_config(REPO_CONFIG)
    mac = config.tab("mac")
    assert config.hosts[mac.host].address == "192.168.1.101"
    turbo, mac_llama, splash = mac.sections
    assert [s.id for s in mac.sections] == ["turbofieldfare", "llama-server", "splash"]
    assert list(turbo.variants) == ["gemma-q8", "gemma-q4", "qwen36-q4"]
    assert turbo.default_variant == "gemma-q8"
    context = turbo.options["context"]
    assert list(context.choices) == ["256k", "128k", "64k"] and context.default == "256k"
    assert [c.value for c in context.choices.values()] == ["262144", "131072", "65536"]
    # The default Run: Gemma 8 bit with 256k of context.
    assert turbo.command("gemma-q8", turbo.choose({})) == (
        "~/ai-start-scripts/turboff/run-turboff.sh -model gemma4-8bit -ctx 262144"
        " -host 192.168.1.101 -port 8000")
    assert turbo.command("qwen36-q4", {"context": "64k"}).startswith(
        "~/ai-start-scripts/turboff/run-turboff.sh -model qwen36 -ctx 65536 ")
    assert turbo.stop == "~/ai-start-scripts/turboff/stop.sh" and turbo.stop_before_run
    # Llama.cpp: run-qwen4-llama-mac.sh serves in the foreground, so the Run command
    # nohups it into run.log and waits for /v1/models itself.
    assert list(mac_llama.variants) == ["qwen4-q4"] and mac_llama.default_variant == "qwen4-q4"
    assert not mac_llama.options
    assert "nohup ./run-qwen4-llama-mac.sh >run.log 2>&1 & pid=$!" in mac_llama.command("qwen4-q4", {})
    assert mac_llama.stop == "~/ai-start-scripts/llama/stop.sh" and mac_llama.stop_before_run
    # The three Mac engines share port 8000 and exclude each other.
    assert turbo.exclusive_with == ["llama-server", "splash"]
    assert mac_llama.exclusive_with == ["turbofieldfare", "splash"]
    assert splash.exclusive_with == ["turbofieldfare", "llama-server"]
    for section in (turbo, mac_llama):
        # No ready.process on macOS (no ss): the scripts check the port and the process.
        assert section.ready.url == "http://192.168.1.101:8000/v1/models" and section.ready.process is None
        assert section.running.startswith("pgrep -f '[")


def test_repo_config_splash_section():
    config = load_config(REPO_CONFIG)
    mac = config.tab("mac")
    splash = mac.section("splash")
    assert splash.label == "Splash" and splash.description == "Models: Qwen4-35B-A3B"
    assert list(splash.variants) == ["qwen4-q4"] and splash.default_variant == "qwen4-q4"
    assert splash.variants["qwen4-q4"].model == "Qwen4-35B-A3B UD-Q4_K_XL"
    assert not splash.options and splash.ready is None
    # splash serve runs in the foreground (unlike the other Mac scripts): the Run
    # command nohups run-qwen4.sh into a log, then waits for /v1/models itself,
    # failing with the tail of the log as soon as the script exits.
    command = splash.command("qwen4-q4", {})
    assert command.startswith(
        "nohup ~/ai-start-scripts/splash/run-qwen4.sh --port 8000 --host 192.168.1.101 "
        ">~/ai-start-scripts/splash/run.log 2>&1 & pid=$!;")
    assert "curl -fs -o /dev/null --max-time 5 http://192.168.1.101:8000/v1/models" in command
    assert command.endswith('tail -n 20 ~/ai-start-scripts/splash/run.log >&2; exit 1')
    assert splash.stop == "~/ai-start-scripts/splash/stop.sh" and splash.stop_before_run
    assert splash.running == "pgrep -f '[C]ellar/splash/' >/dev/null"
    assert splash.metrics.kind == "splash" and splash.metrics.url == "http://192.168.1.101:8000"
    # The three Mac engines share port 8000 and exclude each other.
    assert splash.exclusive_with == ["turbofieldfare", "llama-server"]
    for other in (mac.section("turbofieldfare"), mac.section("llama-server")):
        assert "splash" in other.exclusive_with


def test_repo_config_metrics():
    config = load_config(REPO_CONFIG)
    found = {(t.id, s.id): (s.metrics.kind, s.metrics.url) for t in config.tabs for s in t.sections}
    assert found == {
        ("linux", "llama-server"): ("llama-server", "http://192.168.1.200:8000"),
        ("linux", "strata"): ("strata", "http://192.168.1.200:8000"),
        ("mac", "turbofieldfare"): ("turbofieldfare", "http://192.168.1.101:8000"),
        ("mac", "llama-server"): ("llama-server", "http://192.168.1.101:8000"),
        ("mac", "splash"): ("splash", "http://192.168.1.101:8000"),
    }


@pytest.mark.parametrize(("metrics", "ok"), [
    ({"kind": "strata", "url": "http://h:8000/"}, True),
    ({"kind": "vllm", "url": "http://h:8000"}, False),
    ({"kind": "strata", "url": "ftp://h"}, False),
    ({"kind": "strata"}, False),
])
def test_metrics_config(metrics, ok):
    data = minimal(sections=[{"id": "s", "label": "S", "metrics": metrics}])
    if ok:
        assert Config.model_validate(data).tabs[0].sections[0].metrics.url == "http://h:8000"
    else:
        with pytest.raises(ValidationError):
            Config.model_validate(data)


def with_options(command="run -ctx {context}", **option):
    context = {"legend": "Context", "choices": {"big": "262144", "small": {"value": 65536, "label": "64k"}},
               "default": "big"} | option
    return minimal(sections=[{"id": "s", "label": "S", "variants": {"a": command}, "options": {"context": context}}])


def test_options():
    section = Config.model_validate(with_options()).tabs[0].sections[0]
    choices = section.options["context"].choices
    assert (choices["big"].value, choices["big"].label) == ("262144", None)
    assert (choices["small"].value, choices["small"].label) == ("65536", "64k")
    assert section.choose({}) == {"context": "big"}
    assert section.choose({"context": "small"}) == {"context": "small"}
    assert section.command("a", {"context": "small"}) == "run -ctx 65536"


@pytest.mark.parametrize(("requested", "match"), [
    ({"context": "huge"}, "Unknown Context choice: huge"),
    ({"ctx": "big"}, "Unknown option: ctx"),
    ({"context": "big; rm -rf ~"}, "Unknown Context choice"),
])
def test_choose_refuses(requested, match):
    section = Config.model_validate(with_options()).tabs[0].sections[0]
    with pytest.raises(ValueError, match=match):
        section.choose(requested)


def with_variant_defaults(defaults):
    data = with_options(default=None)
    section = data["tabs"][0]["sections"][0]
    section["variants"] = {"a": "run -ctx {context}{mtp}",
                           "b": {"command": "run -ctx {context}{mtp}", "defaults": defaults}}
    section["options"]["mtp"] = {"legend": "MTP", "kind": "checkbox", "default": "on",
                                 "choices": {"on": " -no-mtp"}}
    return data


def test_variant_defaults():
    section = Config.model_validate(with_variant_defaults({"context": "small", "mtp": "off"})).tabs[0].sections[0]
    # a: the options' defaults (the context has none: it must be chosen).
    with pytest.raises(ValueError, match="Choose a value for Context"):
        section.choose({}, "a")
    assert section.choose({"context": "big"}, "a") == {"context": "big", "mtp": "on"}
    # b: its own, which a Run can still override.
    assert section.defaults("b") == {"context": "small", "mtp": "off"}
    assert section.choose({}, "b") == {"context": "small", "mtp": "off"}
    assert section.command("b", section.choose({}, "b")) == "run -ctx 65536"
    assert section.choose({"context": "big", "mtp": "on"}, "b") == {"context": "big", "mtp": "on"}


@pytest.mark.parametrize("defaults", [{"ctx": "big"}, {"context": "huge"}, {"context": "off"}, {"mtp": "yes"}])
def test_variant_defaults_must_be_choices(defaults):
    with pytest.raises(ValidationError):
        Config.model_validate(with_variant_defaults(defaults))


def test_option_without_default_must_be_chosen():
    section = Config.model_validate(with_options(default=None)).tabs[0].sections[0]
    with pytest.raises(ValueError, match="Choose a value for Context"):
        section.choose({})
    assert section.choose({"context": "small"}) == {"context": "small"}


def with_checkbox(command="run{flag}", **option):
    flag = {"kind": "checkbox", "legend": "Flag", "choices": {"on": " -flag"}} | option
    return minimal(sections=[{"id": "s", "label": "S", "variants": {"a": command}, "options": {"flag": flag}}])


def test_checkbox_option():
    section = Config.model_validate(with_checkbox()).tabs[0].sections[0]
    # Off unless asked: the placeholder becomes nothing, and "off" is a valid value.
    assert section.choose({}) == {"flag": "off"}
    assert section.command("a", section.choose({})) == "run"
    assert section.choose({"flag": "off"}) == {"flag": "off"}
    assert section.command("a", section.choose({"flag": "on"})) == "run -flag"
    assert section.command("a", {"flag": "on"}) == "run -flag"
    # Checked by default, and "off" overrides it.
    checked = Config.model_validate(with_checkbox(default="on")).tabs[0].sections[0]
    assert checked.choose({}) == {"flag": "on"}
    assert checked.choose({"flag": "off"}) == {"flag": "off"}


@pytest.mark.parametrize(("requested", "match"), [
    ({"flag": "yes"}, "Unknown Flag choice: yes"),
    ({"flag": "on; rm -rf ~"}, "Unknown Flag choice"),
])
def test_checkbox_refuses(requested, match):
    section = Config.model_validate(with_checkbox()).tabs[0].sections[0]
    with pytest.raises(ValueError, match=match):
        section.choose(requested)


@pytest.mark.parametrize("option", [
    {"choices": {"on": " -a", "off": " -b"}},   # a checkbox is one choice
    {"default": "off"},                          # "off" is a state, not a choice
    {"default": "no"},
])
def test_bad_checkbox(option):
    with pytest.raises(ValidationError, match="choice"):
        Config.model_validate(with_checkbox(**option))


def test_shell_braces_are_not_placeholders():
    command = 'run -ctx {context} -home ${HOME} {a,b} { x; }; for i in {1..3}; do :; done'
    section = Config.model_validate(with_options(command)).tabs[0].sections[0]
    assert section.command("a", {"context": "big"}) == command.replace("{context}", "262144")


@pytest.mark.parametrize(("command", "option", "match"), [
    ("run -ctx {ctx}", {}, "no option ctx"),
    ("run", {}, r"does not use \{context\}"),
    ("run -ctx {context}", {"default": "medium"}, "default 'medium' is not a choice"),
    ("run -ctx {context}", {"choices": {}}, "has no choices"),
    ("run -ctx {context}", {"choices": {"Big": "1"}}, "choices"),
])
def test_bad_options(command, option, match):
    with pytest.raises(ValidationError, match=match):
        Config.model_validate(with_options(command, **option))


def with_port(port=9100, command="serve -port {port} -ctx {context}", **section_overrides):
    """A section whose command and URLs all name the port as {port}."""
    section = {"id": "s", "label": "S", "port": port,
               "variants": {"a": command},
               "options": {"context": {"legend": "Context", "choices": {"big": "262144"},
                                       "default": "big"}},
               "ready": {"url": "http://h:{port}/v1/models", "process": "serve"},
               "metrics": {"kind": "llama-server", "url": "http://h:{port}"}}
    section.update(section_overrides)
    return minimal(sections=[section])


def test_section_port_replaces_it_everywhere():
    section = Config.model_validate(with_port()).tabs[0].sections[0]
    assert section.port == 9100
    # {port} is gone before the options are checked: the command gets the number.
    assert section.variants["a"].command == "serve -port 9100 -ctx {context}"
    assert section.command("a", section.choose({})) == "serve -port 9100 -ctx 262144"
    # The app scrapes the very port the command starts the engine on.
    assert section.ready.url == "http://h:9100/v1/models" and section.ready.port == 9100
    assert section.metrics.url == "http://h:9100"
    assert section.endpoint == "h:9100"
    assert "sport = :9100" in port_free_command(section.ready)
    assert "Ready: http://h:9100/v1/models" in wait_ready_command(section.ready)


def test_port_also_in_stop_and_running():
    data = with_port(stop="kill $(lsof -ti :{port})", running="lsof -ti :{port} >/dev/null")
    section = Config.model_validate(data).tabs[0].sections[0]
    assert section.stop == "kill $(lsof -ti :9100)"
    assert section.running == "lsof -ti :9100 >/dev/null"


def test_section_port_without_a_port_flag():
    # Allowed: a script with the port fixed inside, which no command line can move.
    # Nothing is refused here, but the app still scrapes the port of the section.
    section = Config.model_validate(with_port(command="launch --context {context}")).tabs[0].sections[0]
    assert section.ready.port == 9100


@pytest.mark.parametrize(("extra", "match"), [
    ({"port": None}, r"\{port\} with no port in the section: the command of variant 'a'"),
    ({"ready": {"url": "http://h:8000/v1/models"}}, r"ready\.url must use \{port\}"),
    ({"metrics": {"kind": "llama-server", "url": "http://h:8000"}}, r"metrics\.url must use \{port\}"),
])
def test_port_must_be_used_where_it_is_needed(extra, match):
    data = with_port()
    section = data["tabs"][0]["sections"][0]
    section.update(extra)
    with pytest.raises(ValidationError, match=match):
        Config.model_validate(data)


@pytest.mark.parametrize("command", ["serve -port 8000 -ctx {context}", "serve --port=8000 -ctx {context}",
                                     "serve --http-port 8000 -ctx {context}"])
def test_command_cannot_set_a_port_of_its_own(command):
    with pytest.raises(ValidationError, match="sets port 8000 instead of"):
        Config.model_validate(with_port(command=command))


@pytest.mark.parametrize("port", [0, 65536, -1])
def test_port_is_a_port(port):
    with pytest.raises(ValidationError):
        Config.model_validate(with_port(port=port))


def test_repo_config_port_is_one_edit(tmp_path):
    """The port of a section: changing it moves both the command and what the app checks."""
    raw = yaml.safe_load(REPO_CONFIG.read_text(encoding="utf-8"))
    assert raw["tabs"][0]["sections"][0]["id"] == "llama-server"
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    before = load_config(path).tab("linux").section("llama-server")
    assert before.port == 8000

    # The two sections of the linux tab share the engine's port, and the host is
    # forwarded: one number for the commands, what the app scrapes and the socat.
    for section in raw["tabs"][0]["sections"]:
        section["port"] = 9100
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    config = load_config(path)
    llama = config.tab("linux").section("llama-server")
    assert llama.command("qwen-q8", llama.choose({})).startswith(
        "cd ~/Llama && ./run-model.sh -model-family qwen3 -split tensor -port 9100 -host 192.168.1.200")
    assert llama.ready.url == "http://192.168.1.200:9100/v1/models" and llama.ready.port == 9100
    assert llama.metrics.url == "http://192.168.1.200:9100"
    assert llama.endpoint == "192.168.1.200:9100"
    assert {f.host: f.target for f in config.forwards()} == {
        "pc": "192.168.1.200:9100",     # the socat of gateway/ now forwards to the new port
        "mac": "192.168.1.101:8080",    # untouched: its own sections' port
    }


def with_forward(listen=8080, https=8443, **section_overrides):
    """The minimal config, with its one host published on the tailnet through this node."""
    section = {"id": "s", "label": "S", "port": 8000, "variants": {"a": "serve -port {port}"}}
    section.update(section_overrides)
    data = minimal(sections=[section])
    data["hosts"]["pc"]["forward"] = {"listen": listen, "https": https}
    return data


def test_repo_config_forwards():
    """What gateway/install.sh writes its units from, for the repo config."""
    assert load_config(REPO_CONFIG).forwards() == [
        ForwardSpec("pc", "192.168.1.200:8000", 8080, 8443),
        ForwardSpec("mac", "192.168.1.101:8080", 9080, 9443),
    ]


def test_host_without_forward_is_reachable_only_on_its_lan():
    config = Config.model_validate(minimal(sections=[
        {"id": "s", "label": "S", "port": 8000, "variants": {"a": "serve -port {port}"}}]))
    assert config.hosts["pc"].forward is None and config.forwards() == []


def test_forward_target_follows_the_port_of_the_sections():
    """The port is written once: the same edit moves the command and the forwarder."""
    data = with_forward()
    data["tabs"][0]["sections"][0]["port"] = 9100
    assert Config.model_validate(data).forwards() == [ForwardSpec("pc", "10.0.0.1:9100", 8080, 8443)]


@pytest.mark.parametrize("forward", [
    {},                                # neither port: nothing to write
    {"listen": 8080},                  # serve needs to know its https port too
    {"https": 8443},
    {"listen": 80, "https": 8443},     # a user service does not take a well-known port
    {"listen": 8080, "https": 65536},
])
def test_forward_needs_two_ports(forward):
    data = with_forward()
    data["hosts"]["pc"]["forward"] = forward
    with pytest.raises(ValidationError):
        Config.model_validate(data)


def test_forward_needs_a_port_to_forward_to():
    # The address of the host is not enough: socat forwards to ip:port, and that port
    # is the one of the sections.
    data = minimal(sections=[{"id": "s", "label": "S", "variants": {"a": "serve"}}])
    data["hosts"]["pc"]["forward"] = {"listen": 8080, "https": 8443}
    with pytest.raises(ValidationError, match="forward needs a section with a port"):
        Config.model_validate(data)


def test_the_sections_of_a_forwarded_host_share_one_port():
    # One forwarder, one target: two sections on two ports cannot both be published
    # through it (they do share it when they share the engine, as the two on a PC do).
    data = with_forward()
    data["tabs"][0]["sections"].append(
        {"id": "other", "label": "Other", "port": 9000, "variants": {"a": "serve -port {port}"}})
    with pytest.raises(ValidationError, match="its sections use different ports"):
        Config.model_validate(data)


@pytest.mark.parametrize(("forward", "match"), [
    ({"listen": 8080, "https": 9443}, "both use listen 8080"),
    ({"listen": 9080, "https": 8443}, "both use https 8443"),
])
def test_forward_ports_are_used_once(forward, match):
    # Two socat cannot listen on the same port, and one serve port cannot answer for
    # two hosts.
    data = with_forward()
    data["hosts"]["mac"] = {"address": "10.0.0.2", "user": "u", "forward": forward}
    data["tabs"].append({"id": "m", "label": "M", "host": "mac", "sections": [
        {"id": "s2", "label": "S2", "port": 8000, "variants": {"a": "serve -port {port}"}}]})
    with pytest.raises(ValidationError, match=match):
        Config.model_validate(data)


def test_env_var_selects_config(tmp_path, monkeypatch):
    path = tmp_path / "c.yaml"
    path.write_text("hosts: {pc: {address: 1.2.3.4, user: x}}\ntabs: []\n")
    monkeypatch.setenv("LLM_CONSOLE_CONFIG", str(path))
    assert load_config().hosts["pc"].address == "1.2.3.4"


def test_unknown_host():
    with pytest.raises(ValidationError, match="unknown host"):
        Config.model_validate(minimal(host="mac"))


def test_duplicate_sections():
    section = {"id": "s", "label": "S"}
    with pytest.raises(ValidationError, match="duplicate section"):
        Config.model_validate(minimal(sections=[section, section]))


def test_stop_before_run_needs_stop():
    section = {"id": "s", "label": "S", "variants": {"a": "x"}, "stop_before_run": True}
    with pytest.raises(ValidationError, match="stop_before_run"):
        Config.model_validate(minimal(sections=[section]))


def test_null_variants_and_sections_are_empty():
    config = Config.model_validate(minimal(sections=[{"id": "s", "label": "S", "variants": None}]))
    assert config.tabs[0].sections[0].variants == {}
    assert Config.model_validate(minimal(sections=None)).tabs[0].sections == []


@pytest.mark.parametrize("bad_id", ["Q4", "q 4", "-q4", "q4;x", ""])
def test_variant_ids_are_restricted(bad_id):
    section = {"id": "s", "label": "S", "variants": {bad_id: "x"}}
    with pytest.raises(ValidationError):
        Config.model_validate(minimal(sections=[section]))


def test_unknown_keys_are_rejected():
    with pytest.raises(ValidationError):
        Config.model_validate(minimal(sections=[{"id": "s", "label": "S", "comand": "x"}]))


def test_variant_with_label():
    section = {"id": "s", "label": "S", "variants": {"a": "x", "b": {"command": "y", "label": "B"}}}
    variants = Config.model_validate(minimal(sections=[section])).tabs[0].sections[0].variants
    assert (variants["a"].command, variants["a"].label) == ("x", None)
    assert (variants["b"].command, variants["b"].label) == ("y", "B")


def test_default_variant_must_exist():
    section = {"id": "s", "label": "S", "variants": {"a": "x"}, "default_variant": "b"}
    with pytest.raises(ValidationError, match="default_variant"):
        Config.model_validate(minimal(sections=[section]))


@pytest.mark.parametrize(("url", "port"), [("http://h:8000/health", 8000), ("http://h/health", 80),
                                           ("https://h/", 443)])
def test_ready_port(url, port):
    section = {"id": "s", "label": "S", "ready": {"url": url, "process": "llama-server"}}
    assert Config.model_validate(minimal(sections=[section])).tabs[0].sections[0].ready.port == port


@pytest.mark.parametrize(("extra", "endpoint"), [
    ({"metrics": {"kind": "strata", "url": "http://10.0.0.1:8000"},
      "ready": {"url": "http://10.0.0.1:9000/health"}}, "10.0.0.1:8000"),
    ({"ready": {"url": "http://10.0.0.1/health"}}, "10.0.0.1:80"),
    ({"metrics": {"kind": "splash", "url": "https://[fd00::1]"}}, "[fd00::1]:443"),
    ({}, None),
])
def test_endpoint(extra, endpoint):
    section = {"id": "s", "label": "S", **extra}
    assert Config.model_validate(minimal(sections=[section])).tabs[0].sections[0].endpoint == endpoint


@pytest.mark.parametrize("ready", [{"url": "ftp://h/x", "process": "p"},
                                   {"url": "http:///x", "process": "p"},
                                   {"url": "http://h/", "process": "a b"},
                                   {"url": "http://h/", "process": "p;rm"},
                                   {"url": "http://h/", "process": "a" * 16}])
def test_bad_ready(ready):
    with pytest.raises(ValidationError):
        Config.model_validate(minimal(sections=[{"id": "s", "label": "S", "ready": ready}]))


def exclusive(a_extra=None, b_extra=None):
    a = {"id": "a", "label": "A", "running": "check-a"} | (a_extra or {})
    b = {"id": "b", "label": "B", "running": "check-b"} | (b_extra or {})
    return minimal(sections=[a, b])


def test_exclusive_with():
    config = Config.model_validate(exclusive({"exclusive_with": ["b"]}, {"exclusive_with": ["a"]}))
    assert config.tabs[0].section("a").exclusive_with == ["b"]


@pytest.mark.parametrize(("a_extra", "b_extra", "match"), [
    ({"exclusive_with": ["c"]}, None, "not another section"),
    ({"exclusive_with": ["a"]}, None, "not another section"),
    ({"exclusive_with": ["b"]}, {"running": None}, "needs a running command"),
])
def test_bad_exclusive_with(a_extra, b_extra, match):
    with pytest.raises(ValidationError, match=match):
        Config.model_validate(exclusive(a_extra, b_extra))
