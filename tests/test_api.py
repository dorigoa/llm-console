import asyncio

import httpx
import pytest

from app.main import CSRF_HEADER, create_app
from conftest import REPO_CONFIG, wait_done

pytestmark = pytest.mark.anyio

STRATA = "/api/sections/linux/strata"
LLAMA = "/api/sections/linux/llama-server"
TURBO = "/api/sections/mac/turbofieldfare"
MLX = "/api/sections/mac/mlx-vlm"
# The variant commands as the Run above builds them: the default KV cache (256k),
# the address of the host of the tab ({host} replaced at load) and the port (8000).
SCRIPTS = {
    "iq4": "~/Strata/run-strata.sh --model iq4_xs-v31 --host 192.168.1.200 --context 256k --port 8000",
    "q4": "~/Strata/run-strata.sh --model q4_k_xl --host 192.168.1.200 --context 256k --port 8000",
    "q5": "~/Strata/run-strata.sh --model q5_k_xl --host 192.168.1.200 --context 256k --port 8000",
    "q6": "~/Strata/run-strata.sh --model q6_k_xl --host 192.168.1.200 --context 256k --port 8000",
    "q8": "~/Strata/run-strata.sh --model q8_k_xl --host 192.168.1.200 --context 256k --port 8000",
    "qwen4_q4": "~/Strata/run-strata.sh --model qwen4-q4 --host 192.168.1.200 --context 256k --port 8000",
    "qwen4_q6": "~/Strata/run-strata.sh --model qwen4-q6 --host 192.168.1.200 --context 256k --port 8000",
    "qwen4_q8": "~/Strata/run-strata.sh --model qwen4-q8 --host 192.168.1.200 --context 256k --port 8000",
}


async def test_healthz(client):
    r = await client.get("/healthz")
    assert r.status_code == 200
    assert r.text == "ok"


async def test_index_is_served(client):
    r = await client.get("/")
    assert r.status_code == 200
    assert "llm-console" in r.text


@pytest.mark.parametrize("path", ["/", "/app.js", "/style.css", "/api/config"])
async def test_browsers_revalidate(client, path):
    r = await client.get(path)
    assert r.headers["cache-control"] == "no-cache"


async def test_config_view(client):
    r = await client.get("/api/config")
    data = r.json()
    assert data["dry_run"] is False
    assert [t["id"] for t in data["tabs"]] == ["linux", "mac"]
    linux, mac = data["tabs"]
    assert linux["label"] == "Linux"
    assert linux["host"]["address"] == "192.168.1.200"
    llama, strata = linux["sections"]
    # Grouped by family in the Run dialog: Qwen3.8-27B, Qwen4-35B-A3B, Gemma-4-31B.
    assert [v["id"] for v in llama["variants"]] == [
        "qwen-q8", "qwen-q4", "qwen4_q8", "qwen4_q6", "gemma-q8", "gemma-q4"]
    assert [v.get("family") for v in llama["variants"]] == [
        "Qwen3.8-27B"] * 2 + ["Qwen4-35B-A3B"] * 2 + ["Gemma-4-31B"] * 2
    # Only a variant with defaults of its own sends them (the Qwen4 ones).
    assert llama["variants"][2]["defaults"] == {"context": "768k", "mtp": "off"}
    assert "defaults" not in llama["variants"][0]
    assert llama["variants"][0] == {"id": "qwen-q8", "label": "Qwen3.8-27B · 8 bit (UD-Q8_K_XL)",
                                    "model": "Qwen3.8-27B UD-Q8_K_XL", "family": "Qwen3.8-27B"}
    assert llama["default_variant"] == "qwen-q8"
    assert llama["description"] == "Models: Qwen3.8-27B, Gemma-4-31B-it, Qwen4-35B-A3B"
    assert llama["variants_legend"] == "Model"
    assert llama["can_run"] and llama["can_stop"]
    assert [v["id"] for v in strata["variants"]] == [
        "iq4", "q4", "q5", "q6", "q8", "qwen4_q4", "qwen4_q6", "qwen4_q8"]
    assert strata["variants"][1] == {"id": "q4", "label": "q4 · UD-Q4_K_XL",
                                     "model": "Qwen3.8-Flash-Next UD-Q4_K_XL",
                                     "family": "Qwen3.8-Flash-Next"}
    assert strata["variants"][-1] == {"id": "qwen4_q8", "label": "Qwen4-35B-A3B · q8",
                                      "model": "Qwen4-35B-A3B q8",
                                      "family": "Qwen4-35B-A3B"}
    # The families, in the order of first appearance: the dialog groups by them.
    assert [v.get("family") for v in strata["variants"]] == [
        "Qwen3.8-Flash-Next"] * 5 + ["Qwen4-35B-A3B"] * 3
    # No variant of the mac sections names a family: they render as before.
    assert all("family" not in v for s in mac["sections"] for v in s["variants"])
    assert strata["description"] == (
        "Models: Qwen3.8-Flash-Next (various quants), Qwen4-35B-A3B (q4/q6/q8)")
    assert strata["variants_legend"] == "Quantization"
    assert strata["default_variant"] is None
    assert strata["can_run"] and strata["can_stop"]
    assert llama["options"] == [
        {"id": "context", "legend": "Context",
         "description": "Lower if model load fails for exhausted memory (lower means less GPU memory).",
         "kind": "radio", "default": "256k",
         "choices": [{"id": "32k", "label": "32k"}, {"id": "64k", "label": "64k"},
                     {"id": "128k", "label": "128k"}, {"id": "256k", "label": "256k"},
                     {"id": "768k", "label": "768k"}, {"id": "1024k", "label": "1M"}]},
        {"id": "kv8", "legend": "KV cache",
         "description": "8 bit KV cache: for large prompt uses less memory; a small quality loss.",
         "kind": "checkbox", "default": None,
         "choices": [{"id": "on", "label": "8 bit"}]},
        {"id": "mtp", "legend": "MTP",
         "description": "Disable it to turn off speculative decoding.",
         "kind": "checkbox", "default": None,
         "choices": [{"id": "on", "label": "off"}]},
    ] and strata["options"] == [{
        "id": "context", "legend": "KV cache",
        "description": "Size of the KV cache in tokens: --context of the scripts; "
                       "larger uses more memory for long prompts.",
        "kind": "radio", "default": "256k",
        "choices": [{"id": "128k", "label": "128k"}, {"id": "256k", "label": "256k"},
                    {"id": "512k", "label": "512k"}, {"id": "768k", "label": "768k"},
                    {"id": "1m", "label": "1M"}],
    }]
    assert mac["label"] == "Mac"
    assert mac["host"]["address"] == "192.168.1.101"
    turbo, mlx = mac["sections"]
    assert [v["id"] for v in turbo["variants"]] == ["gemma-q8", "gemma-q4", "qwen36-q4"]
    assert turbo["default_variant"] == "gemma-q8"
    assert turbo["options"] == [{
        "id": "context", "legend": "Context",
        "description": "Lower it when the Mac is short of memory (many apps open).",
        "kind": "radio", "default": "256k",
        "choices": [{"id": "256k", "label": "256k"}, {"id": "128k", "label": "128k"},
                    {"id": "64k", "label": "64k"}],
    }]
    assert mlx["label"] == "MLX" and [v["id"] for v in mlx["variants"]] == ["gemma-q4", "qwen-q4"]
    assert mlx["default_variant"] == "qwen-q4"
    assert mlx["options"] == []
    assert turbo["exclusive_with"] == ["mlx-vlm"] and mlx["exclusive_with"] == ["turbofieldfare"]
    # Commands, and the option values that go into them, never leave the server.
    assert ".sh" not in r.text and "~/" not in r.text and "killall" not in r.text
    assert "pgrep" not in r.text and "jq" not in r.text and "262144" not in r.text
    assert llama["exclusive_with"] == ["strata"] and strata["exclusive_with"] == ["llama-server"]


@pytest.mark.parametrize("variant", list(SCRIPTS))
async def test_run_stops_then_runs_the_variant_script(client, fake_runner, variant):
    r = await client.post(f"{STRATA}/run", json={"variant": variant})
    assert r.status_code == 202
    job = await wait_done(client, r.json()["job_id"])

    assert job["state"] == "succeeded"
    assert job["exit_code"] == 0
    assert job["action"] == "run" and job["variant"] == variant
    assert job["host"] == "alvise@192.168.1.200"
    commands = fake_runner.remote_commands
    assert len(commands) == 3
    assert commands[0].endswith("; ~/Strata/stop.sh")
    assert commands[1].endswith(f"; {SCRIPTS[variant]}")
    assert "curl -fs -o /dev/null --max-time 5 http://192.168.1.200:8000/v1/models" in commands[2]
    assert "pgrep" not in commands[2]  # no process to watch: strata launch waits by itself
    assert all(argv[-2] == "alvise@192.168.1.200" for argv, _ in fake_runner.calls)
    assert [timeout for _, timeout in fake_runner.calls] == [120, 900, 120]
    assert f"$ {SCRIPTS[variant]}" in job["output_tail"]
    assert "[waiting for http://192.168.1.200:8000/v1/models to answer]" in job["output_tail"]


async def test_stop_runs_stop_script(client, fake_runner):
    r = await client.post(f"{STRATA}/stop")
    assert r.status_code == 202
    job = await wait_done(client, r.json()["job_id"])
    assert job["state"] == "succeeded"
    assert job["action"] == "stop" and job["variant"] is None
    assert len(fake_runner.calls) == 1
    assert fake_runner.remote_commands[0].endswith("; ~/Strata/stop.sh")


async def test_second_request_while_running_is_409(client, fake_runner):
    fake_runner.gate = asyncio.Event()
    first = await client.post(f"{STRATA}/run", json={"variant": "q4"})
    assert first.status_code == 202
    job_id = first.json()["job_id"]

    again = await client.post(f"{STRATA}/run", json={"variant": "q8"})
    assert again.status_code == 409
    assert again.json()["detail"]["job"]["id"] == job_id
    assert (await client.post(f"{STRATA}/stop")).status_code == 409

    fake_runner.gate.set()
    assert (await wait_done(client, job_id))["state"] == "succeeded"
    assert len(fake_runner.calls) == 3  # stop, q4, ready: the refused requests ran nothing
    assert (await client.post(f"{STRATA}/stop")).status_code == 202


async def test_unknown_variant_is_400(client, fake_runner):
    r = await client.post(f"{STRATA}/run", json={"variant": "q3"})
    assert r.status_code == 400
    assert fake_runner.calls == []


async def test_command_in_body_is_not_accepted(client, fake_runner):
    r = await client.post(f"{STRATA}/run", json={"variant": "~/Strata/stop.sh; rm -rf ~"})
    assert r.status_code == 400
    assert fake_runner.calls == []


@pytest.mark.parametrize(("options", "context"), [({}, "262144"), ({"context": "128k"}, "131072"),
                                                  ({"context": "64k"}, "65536")])
async def test_turbofieldfare_run_with_context(client, fake_runner, options, context):
    r = await client.post(f"{TURBO}/run", json={"variant": "gemma-q8", "options": options})
    assert r.status_code == 202
    job = await wait_done(client, r.json()["job_id"])
    assert job["state"] == "succeeded"
    assert job["host"] == "alvise@192.168.1.101"
    assert job["options"] == {"context": options.get("context", "256k")}
    commands = fake_runner.remote_commands
    assert len(commands) == 3  # stop, script, ready: no port check (the script does it)
    assert commands[0].endswith("; ~/TurboFF/stop.sh")
    assert commands[1].endswith(
        f"; ~/TurboFF/run-turboff.sh -model gemma4-8bit -ctx {context} -host 192.168.1.101 -port 8080")
    assert "curl -fs -o /dev/null --max-time 5 http://192.168.1.101:8080/v1/models" in commands[2]
    assert [timeout for _, timeout in fake_runner.calls] == [60, 360, 60]
    # Before the run: is mlx_vlm.server on?
    assert len(fake_runner.probes) == 1 and "pgrep -f '[/]mlx_vlm[.]server( |$)'" in fake_runner.probes[0]


async def test_mlx_run(client, fake_runner):
    r = await client.post(f"{MLX}/run", json={"variant": "qwen-q4"})
    assert r.status_code == 202
    job = await wait_done(client, r.json()["job_id"])
    assert job["state"] == "succeeded" and job["options"] == {}
    assert fake_runner.remote_commands[1].endswith(
        "; ~/MLX/run-mlx.sh -model mlx-community/Qwen3.8-27B-4bit"
        " -draft-model mlx-community/Qwen3.8-27B-MTP-4bit -host 192.168.1.101 -port 8080")


@pytest.mark.parametrize("options", [{"context": "32k"}, {"ctx": "64k"}, {"context": "64k; rm -rf ~"},
                                     {"context": "65536"}])
async def test_unknown_option_is_400(client, fake_runner, options):
    r = await client.post(f"{TURBO}/run", json={"variant": "gemma-q8", "options": options})
    assert r.status_code == 400
    assert fake_runner.calls == [] and fake_runner.probes == []


async def test_options_of_a_section_without_options_are_400(client, fake_runner):
    r = await client.post(f"{STRATA}/run", json={"variant": "q4", "options": {"context": "64k"}})
    assert r.status_code == 400
    assert fake_runner.calls == []


@pytest.mark.parametrize(("path", "variant", "on", "other"), [
    (MLX, "qwen-q4", "TurboFieldfareServer", {"id": "turbofieldfare", "label": "TurboFieldfare", "reason": "on"}),
    (TURBO, "gemma-q4", "mlx_vlm", {"id": "mlx-vlm", "label": "MLX", "reason": "on"}),
])
async def test_mac_engines_exclude_each_other(client, fake_runner, path, variant, on, other):
    fake_runner.probe_codes[on] = 0
    r = await client.post(f"{path}/run", json={"variant": variant})
    assert r.status_code == 409
    assert r.json()["detail"]["conflicts"] == [other]
    assert fake_runner.calls == []


@pytest.mark.parametrize("path", ["/api/sections/linux/nope/run", "/api/sections/nope/strata/run",
                                  "/api/sections/mac/strata/run"])
async def test_unknown_section_is_404(client, fake_runner, path):
    r = await client.post(path, json={"variant": "q4"})
    assert r.status_code == 404
    assert fake_runner.calls == []


async def test_unconfigured_section_is_400(tmp_path, fake_runner):
    path = tmp_path / "c.yaml"
    path.write_text("hosts: {pc: {address: 10.0.0.1, user: u}}\n"
                    "tabs: [{id: linux, label: L, host: pc, sections: [{id: s, label: S}]}]\n")
    app = create_app(path, runner=fake_runner)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test",
                                 headers={CSRF_HEADER: "1"}) as client:
        assert (await client.post("/api/sections/linux/s/run", json={"variant": "q4"})).status_code == 400
        assert (await client.post("/api/sections/linux/s/stop")).status_code == 400
    assert fake_runner.calls == []


async def test_post_without_csrf_header_is_403(client, fake_runner):
    headers = {CSRF_HEADER: ""}
    assert (await client.post(f"{STRATA}/run", json={"variant": "q4"}, headers=headers)).status_code == 403
    assert (await client.post(f"{STRATA}/stop", headers=headers)).status_code == 403
    assert fake_runner.calls == []


async def test_failed_run(client, fake_runner):
    fake_runner.exit_codes["q8_k_xl"] = 1
    r = await client.post(f"{STRATA}/run", json={"variant": "q8"})
    job = await wait_done(client, r.json()["job_id"])
    assert job["state"] == "failed"
    assert job["exit_code"] == 1


async def test_stop_failure_before_run_is_ignored(client, fake_runner):
    fake_runner.exit_codes["stop.sh"] = 1
    r = await client.post(f"{STRATA}/run", json={"variant": "q4"})
    job = await wait_done(client, r.json()["job_id"])
    assert job["state"] == "succeeded"
    assert len(fake_runner.calls) == 3
    assert "[exit 1, ignored]" in job["output_tail"]


async def test_stop_failure_fails_stop_job(client, fake_runner):
    fake_runner.exit_codes["stop.sh"] = 2
    r = await client.post(f"{STRATA}/stop")
    job = await wait_done(client, r.json()["job_id"])
    assert job["state"] == "failed"
    assert job["exit_code"] == 2


async def test_timeout(client, fake_runner):
    fake_runner.exit_codes["q5_k_xl"] = None
    r = await client.post(f"{STRATA}/run", json={"variant": "q5"})
    job = await wait_done(client, r.json()["job_id"])
    assert job["state"] == "timeout"
    assert job["exit_code"] is None
    assert "timed out after 900 s" in job["output_tail"]


async def test_runner_error_fails_job(client, fake_runner):
    fake_runner.raises["stop.sh"] = FileNotFoundError("ssh")
    r = await client.post(f"{STRATA}/stop")
    job = await wait_done(client, r.json()["job_id"])
    assert job["state"] == "failed"
    assert "[error:" in job["output_tail"]
    # The section is free again.
    assert (await client.post(f"{STRATA}/stop")).status_code == 202


async def test_last_job_of_section(client):
    assert (await client.get(f"{STRATA}/job")).json() == {"job": None}
    r = await client.post(f"{STRATA}/run", json={"variant": "iq4"})
    job_id = r.json()["job_id"]
    await wait_done(client, job_id)
    last = (await client.get(f"{STRATA}/job")).json()["job"]
    assert last["id"] == job_id
    assert (await client.get("/api/sections/linux/nope/job")).status_code == 404


async def test_unknown_job_is_404(client):
    assert (await client.get("/api/jobs/doesnotexist")).status_code == 404


# Qwen4 has its own defaults: 768k of context and MTP off.
QWEN4 = ({"context": "768k", "mtp": "on"}, "-ctx 786432 -no-mtp")


@pytest.mark.parametrize(("variant", "script"), [
    ("qwen4_q8", "./run-model.sh -model-family qwen4 -port 8000 -host 192.168.1.200"),
    ("qwen4_q6", "./run-model.sh -model-family qwen4 -quant-model -port 8000 -host 192.168.1.200"),
    ("qwen-q8", "./run-model.sh -model-family qwen3 -split tensor -port 8000 -host 192.168.1.200"),
    ("qwen-q4", "./run-model.sh -model-family qwen3 -quant-model -split tensor -port 8000 -host 192.168.1.200"),
    ("gemma-q8", "./run-model.sh -model-family gemma -split tensor -port 8000 -host 192.168.1.200"),
    ("gemma-q4", "./run-model.sh -model-family gemma -quant-model -split tensor -port 8000 -host 192.168.1.200"),
])
async def test_llama_run_checks_port_runs_then_waits_ready(client, fake_runner, variant, script):
    r = await client.post(f"{LLAMA}/run", json={"variant": variant})
    job = await wait_done(client, r.json()["job_id"])
    assert job["state"] == "succeeded"
    own, tail = QWEN4 if variant.startswith("qwen4") else ({}, "-ctx 262144")
    # The defaults: the section's, and the variant's own where it has them.
    assert job["options"] == {"context": "256k", "kv8": "off", "mtp": "off", **own}
    stop, port_free, run, ready = fake_runner.remote_commands
    assert stop.endswith("; killall -q -w llama-server || true")
    assert "ss -ltnpH 'sport = :8000'" in port_free
    assert run.endswith(f"; cd ~/Llama && {script} {tail}")
    assert "pgrep -x llama-server" in ready and "http://192.168.1.200:8000/v1/models" in ready
    assert [timeout for _, timeout in fake_runner.calls] == [60, 30, 60, 600]
    out = job["output_tail"]
    assert "[checking that port 8000 is free]" in out
    assert "[waiting for http://192.168.1.200:8000/v1/models to answer]" in out
    assert "$ while" not in out and "$ busy=" not in out  # generated scripts: shown by label


@pytest.mark.parametrize(("options", "tail"), [
    ({"context": "128k"}, "-ctx 131072"),
    ({"kv8": "on"}, "-ctx 262144 -kv8"),
    ({"mtp": "on"}, "-ctx 262144 -no-mtp"),
    ({"context": "64k", "kv8": "on", "mtp": "on"}, "-ctx 65536 -kv8 -no-mtp"),
])
async def test_llama_run_with_options(client, fake_runner, options, tail):
    r = await client.post(f"{LLAMA}/run", json={"variant": "gemma-q4", "options": options})
    assert r.status_code == 202
    job = await wait_done(client, r.json()["job_id"])
    assert job["state"] == "succeeded"
    assert job["options"] == {**{"context": "256k", "kv8": "off", "mtp": "off"}, **options}
    run = fake_runner.remote_commands[2]
    assert run.endswith(
        f"; cd ~/Llama && ./run-model.sh -model-family gemma -quant-model -split tensor -port 8000 -host 192.168.1.200 {tail}")
    assert "  " not in run  # the unchecked flags add nothing: no double spaces


@pytest.mark.parametrize(("options", "tail"), [
    ({"mtp": "off"}, "-ctx 786432"),          # MTP back on
    ({"context": "1024k"}, "-ctx 1048576 -no-mtp"),
    ({"kv8": "on"}, "-ctx 786432 -kv8 -no-mtp"),
])
async def test_qwen4_run_overrides_its_defaults(client, fake_runner, options, tail):
    r = await client.post(f"{LLAMA}/run", json={"variant": "qwen4_q8", "options": options})
    job = await wait_done(client, r.json()["job_id"])
    assert job["state"] == "succeeded"
    assert fake_runner.remote_commands[2].endswith(
        f"; cd ~/Llama && ./run-model.sh -model-family qwen4 -port 8000 -host 192.168.1.200 {tail}")


@pytest.mark.parametrize("options", [{"context": "33k"}, {"kv8": "yes"},
                                     {"kv8": "on; rm -rf ~"}, {"mtp": "no"}, {"batch": "512"}])
async def test_llama_bad_option_is_400(client, fake_runner, options):
    r = await client.post(f"{LLAMA}/run", json={"variant": "qwen-q8", "options": options})
    assert r.status_code == 400
    assert fake_runner.calls == []


async def test_llama_busy_port_stops_the_run(client, fake_runner):
    fake_runner.exit_codes["ss -ltnpH 'sport = :8000'); if"] = 1
    r = await client.post(f"{LLAMA}/run", json={"variant": "qwen-q8"})
    job = await wait_done(client, r.json()["job_id"])
    assert job["state"] == "failed"
    assert len(fake_runner.calls) == 2  # stop + port check: run-model.sh never ran


async def test_llama_dying_server_fails_the_run(client, fake_runner):
    fake_runner.exit_codes["pgrep -x llama-server"] = 1
    r = await client.post(f"{LLAMA}/run", json={"variant": "qwen-q4"})
    job = await wait_done(client, r.json()["job_id"])
    assert job["state"] == "failed" and job["exit_code"] == 1
    assert len(fake_runner.calls) == 4


STRATA_ON = "strata launch --status"  # the `running` command of Strata
LLAMA_ON = "pgrep -x llama-server"


@pytest.mark.parametrize(("path", "variant", "on", "other"), [
    (LLAMA, "qwen-q8", STRATA_ON, {"id": "strata", "label": "Strata", "reason": "on"}),
    (STRATA, "q4", LLAMA_ON, {"id": "llama-server", "label": "llama-server", "reason": "on"}),
])
async def test_run_refused_while_the_other_engine_is_on(client, fake_runner, path, variant, on, other):
    fake_runner.probe_codes[on] = 0
    r = await client.post(f"{path}/run", json={"variant": variant})
    assert r.status_code == 409
    detail = r.json()["detail"]
    assert detail["conflicts"] == [other]
    assert detail["message"].startswith(f"Stop {other['label']} before starting ")
    assert fake_runner.calls == []  # nothing ran: not even the stop before the run
    assert len(fake_runner.probes) == 1 and on in fake_runner.probes[0]
    assert (await client.get(f"{path}/job")).json() == {"job": None}

    conflicts = (await client.get(f"{path}/conflicts")).json()
    assert conflicts == {"conflicts": [other]}


async def test_run_checks_the_other_engine_first(client, fake_runner):
    r = await client.post(f"{LLAMA}/run", json={"variant": "qwen-q8"})
    assert r.status_code == 202
    assert len(fake_runner.probes) == 1
    assert fake_runner.probes[0].endswith("; out=$(~/.local/bin/strata launch --status 2>/dev/null) || exit 2; "
                                          "printf '%s\\n' \"$out\" | grep -qE ': (starting|ready) at '")
    assert (await client.get(f"{LLAMA}/conflicts")).json() == {"conflicts": []}


async def test_run_refused_while_the_other_section_has_a_job(client, fake_runner):
    fake_runner.gate = asyncio.Event()
    first = await client.post(f"{STRATA}/run", json={"variant": "q8"})
    assert first.status_code == 202
    probes = len(fake_runner.probes)

    r = await client.post(f"{LLAMA}/run", json={"variant": "qwen-q8"})
    assert r.status_code == 409
    assert r.json()["detail"]["conflicts"] == [{"id": "strata", "label": "Strata", "reason": "busy"}]
    assert len(fake_runner.probes) == probes  # a running job is enough: no ssh check
    # Stop is never refused.
    assert (await client.post(f"{LLAMA}/stop")).status_code == 202
    fake_runner.gate.set()
    await wait_done(client, first.json()["job_id"])


async def test_concurrent_runs_of_exclusive_sections(client, fake_runner):
    fake_runner.gate = asyncio.Event()
    a, b = await asyncio.gather(client.post(f"{LLAMA}/run", json={"variant": "qwen-q8"}),
                                client.post(f"{STRATA}/run", json={"variant": "q8"}))
    assert sorted([a.status_code, b.status_code]) == [202, 409]
    fake_runner.gate.set()


@pytest.mark.parametrize("code", [255, 5, None])
async def test_failed_check_refuses_the_run(client, fake_runner, code):
    fake_runner.probe_codes[STRATA_ON] = code
    r = await client.post(f"{LLAMA}/run", json={"variant": "qwen-q8"})
    assert r.status_code == 502
    detail = r.json()["detail"]
    assert detail["message"].startswith("Cannot tell whether Strata is on")
    assert ("timeout" if code is None else f"exit {code}") in detail["message"]
    assert fake_runner.calls == []
    assert (await client.get(f"{LLAMA}/conflicts")).status_code == 502


async def test_version(tmp_path, monkeypatch, fake_runner):
    import app.main as main

    async def version():
        app = create_app(REPO_CONFIG, runner=fake_runner)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            return (await c.get("/api/config")).json()["version"]

    monkeypatch.delenv("LLM_CONSOLE_VERSION", raising=False)
    monkeypatch.setattr(main, "VERSION_FILE", tmp_path / "VERSION")
    assert await version() == "dev"
    (tmp_path / "VERSION").write_text("ce7e711\n")
    assert await version() == "ce7e711"
    monkeypatch.setenv("LLM_CONSOLE_VERSION", "from-env")
    assert await version() == "from-env"
