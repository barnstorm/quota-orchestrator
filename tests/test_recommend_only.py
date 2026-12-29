"""Agents get recommendations; running other agents is opt-in. Plus Windows output handling."""

import io
import json
import sys

from quota_orchestrator import cli, mcp_server
from quota_orchestrator.adapters import base, build_adapter
from quota_orchestrator.models import ProviderConfig


def session(*messages, **kwargs):
    out = io.StringIO()
    mcp_server.serve(io.StringIO("".join(json.dumps({"jsonrpc": "2.0", **m}) + "\n" for m in messages)), out, **kwargs)
    return [json.loads(line) for line in out.getvalue().splitlines()]


LIST = {"id": 1, "method": "tools/list"}
RUN = {"id": 2, "method": "tools/call", "params": {"name": "qo_run", "arguments": {"prompt": "hi"}}}


def test_run_tool_is_hidden_and_refused_by_default(monkeypatch):
    ran = []
    monkeypatch.setattr(mcp_server, "run_task", lambda *a, **k: ran.append(1))
    listed, called = session(LIST, RUN)
    assert "qo_run" not in [t["name"] for t in listed["result"]["tools"]]
    assert called["result"]["isError"] is True and "--allow-run" in called["result"]["content"][0]["text"]
    assert ran == []


def test_run_tool_is_available_when_allowed():
    listed, = session(LIST, allow_run=True)
    assert "qo_run" in [t["name"] for t in listed["result"]["tools"]]


def test_cli_passes_allow_run(monkeypatch):
    seen = []
    monkeypatch.setattr(mcp_server, "serve", lambda **k: seen.append(k))
    cli.main(["mcp"])
    cli.main(["mcp", "--allow-run"])
    assert seen == [{"allow_run": False, "allow_spawn": False}, {"allow_run": True, "allow_spawn": False}]


def test_route_tool_accepts_a_size():
    listed, = session(LIST)
    route_tool = next(t for t in listed["result"]["tools"] if t["name"] == "qo_route")
    assert route_tool["inputSchema"]["properties"]["size"]["enum"] == ["small", "medium", "large"]


def test_process_output_is_read_as_utf8():
    code = "import sys; sys.stdout.buffer.write('caf\\u00e9 \\u2713 '.encode() + b'\\x81\\n')"
    proc = base.run_process([sys.executable, "-c", code])
    assert proc.returncode == 0 and proc.stdout.startswith("caf\u00e9 \u2713 ")


def test_claude_probe_skips_hooks_servers_and_saved_sessions(monkeypatch):
    seen = {}

    def fake(argv, **kwargs):
        seen.update(argv=argv, **kwargs)
        return base.ProcResult(0, "", "")

    monkeypatch.setattr(base, "which", lambda name: name)
    monkeypatch.setattr(base, "run_process", fake)
    build_adapter(ProviderConfig("claude", "claude")).read_quota()
    argv = seen["argv"]
    assert {"--no-session-persistence", "--strict-mcp-config"} <= set(argv)
    assert argv[argv.index("--setting-sources") + 1] == "" and argv[argv.index("--tools") + 1] == ""


def test_route_tool_explains_how_to_judge_size():
    """The tool is the only guidance an agent gets, so each size has to be explained there."""
    listed, = session(LIST)
    route_tool = next(t for t in listed["result"]["tools"] if t["name"] == "qo_route")
    guidance = route_tool["inputSchema"]["properties"]["size"]["description"]
    assert all(f"{size}:" in guidance for size in ("small", "medium", "large"))
    assert "user" in route_tool["description"]
