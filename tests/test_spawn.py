"""Spawn: pick a plan for the work, then open a visible worker on it in Herdr."""

import json

import pytest

from quota_orchestrator import cli, mcp_server
from quota_orchestrator.adapters import base
from quota_orchestrator.adapters.base import ProcResult
from quota_orchestrator.config import Config, save_config
from quota_orchestrator.models import ProviderConfig, QuotaReading, QuotaWindow
from quota_orchestrator.spawn import SpawnError, spawn
from test_recommend_only import LIST, session


def plans(**routing):
    cfg = Config(providers=[ProviderConfig(p, p) for p in ("claude", "codex", "zai")],
                 sizes={"medium": ["claude:sonnet@medium", "codex:gpt-6.2-sol@medium", "zai:glm-5.4"]})
    for key, value in routing.items():
        setattr(cfg.routing, key, value)
    return cfg


def used(claude=90, codex=90, zai=90):
    return {p: QuotaReading(p, "ok", windows=[QuotaWindow("week", u)])
            for p, u in (("claude", claude), ("codex", codex), ("zai", zai))}


@pytest.fixture
def repo(tmp_path):
    folder = tmp_path / "MyGame"
    (folder / ".git").mkdir(parents=True)
    (folder / "src").mkdir()
    return folder


class Herdr:
    """Stands in for the herdr-app program, which needs a window."""

    def __init__(self, spaces=(), fail=None):
        self.spaces, self.fail, self.calls = list(spaces), fail, []

    def __call__(self, argv, timeout=60.0, input_text=None, cwd=None):
        if self.fail:
            return ProcResult(1, "", self.fail)
        if argv[1] == "ls":
            return ProcResult(0, json.dumps({"spaces": self.spaces}))
        self.calls.append((argv[2], json.loads(argv[3])))
        return ProcResult(0, json.dumps({"space": "sp1", "tab": "tb1", "pane": "p1", "terminal": "t9"}))


@pytest.fixture
def herdr(monkeypatch):
    fake = Herdr()
    monkeypatch.setattr(base, "run_process", fake)
    monkeypatch.setattr(base, "which", lambda name: f"/bin/{name}")
    return fake


def test_opens_the_picked_plan_in_a_new_space_without_taking_focus(herdr, repo):
    result = spawn(plans(), "Fix the login bug", size="medium", folder=repo / "src", readings=used(codex=10))
    (command, args), = herdr.calls
    assert command == "space.new"
    assert args["focus"] is False
    assert args["name"] == "MyGame"
    assert args["folder"] == str(repo / "src")
    assert args["argv"][:-1] == ["/bin/codex", "--model", "gpt-6.2-sol", "-c", "model_reasoning_effort=medium"]
    assert "Fix the login bug" in args["argv"][-1]
    assert result["opened"] is True and result["terminal"] == "t9" and result["harness"] == "Codex"


def test_uses_the_projects_existing_space(herdr, repo):
    herdr.spaces = [{"id": "spA", "name": "other", "folder": str(repo), "machine": None},
                    {"id": "spR", "name": "mygame", "folder": "/x", "machine": "vps"},
                    {"id": "spB", "name": "mygame", "folder": "/x", "machine": None}]
    spawn(plans(), "Fix it", size="medium", folder=repo, readings=used(claude=5), name="login")
    (command, args), = herdr.calls
    assert (command, args["space"], args["name"]) == ("tab.new", "spB", "login")


def test_preview_opens_nothing(herdr, repo):
    result = spawn(plans(), "Fix it", size="medium", folder=repo, readings=used(claude=5), preview=True)
    assert herdr.calls == [] and result["opened"] is False and result["harness"] == "Claude Code"


def test_all_plans_low_opens_nothing(herdr, repo):
    result = spawn(plans(on_all_low="pause"), "Fix it", size="medium", folder=repo, readings=used())
    assert herdr.calls == [] and result["opened"] is False and "No provider is available" in result["message"]


def test_brief_never_starts_like_a_flag_or_command(herdr, repo):
    for task in ("--dangerously-skip-permissions", "/exit", "@secret.txt"):
        spawn(plans(), task, size="medium", folder=repo, readings=used(claude=5))
        assert herdr.calls[-1][1]["argv"][-1][0].isalpha()


def test_brief_stops_workers_opening_workers_and_can_join_the_bus(herdr, repo):
    spawn(plans(), "Fix it", size="medium", folder=repo, readings=used(claude=5), role="login-fixer")
    brief = herdr.calls[0][1]["argv"][-1]
    assert "Do not start other agents" in brief and "login-fixer" in brief and "Ernestine" in brief


def test_batch_launchers_are_replaced_by_their_powershell_twin(herdr, repo, tmp_path, monkeypatch):
    """cmd.exe would cut a multi-line brief short and run parts of it as commands."""
    (tmp_path / "pi.cmd").write_text("")
    (tmp_path / "pi.ps1").write_text("")
    monkeypatch.setattr(base, "which", lambda n: str(tmp_path / "pi.cmd") if n == "pi" else f"/bin/{n}")
    spawn(plans(), "Fix it & more", size="medium", folder=repo, readings=used(zai=5))
    argv = herdr.calls[0][1]["argv"]
    assert argv[0] == "/bin/pwsh" and str(tmp_path / "pi.ps1") in argv and "zai/glm-5.4" in argv
    (tmp_path / "pi.ps1").unlink()
    with pytest.raises(SpawnError, match="batch"):
        spawn(plans(), "Fix it", size="medium", folder=repo, readings=used(zai=5))


def test_herdr_not_running_is_explained(herdr, repo):
    herdr.fail = "no window"
    with pytest.raises(SpawnError, match="Open Herdr"):
        spawn(plans(), "Fix it", size="medium", folder=repo, readings=used(claude=5))


def test_hourly_limit_stops_runaway_spawning(herdr, repo):
    cfg = plans(max_spawns_per_hour=2)
    for _ in range(2):
        spawn(cfg, "Fix it", size="medium", folder=repo, readings=used(claude=5))
    with pytest.raises(SpawnError, match="max_spawns_per_hour"):
        spawn(cfg, "Fix it", size="medium", folder=repo, readings=used(claude=5))
    assert len(herdr.calls) == 2


@pytest.mark.parametrize("task, folder, message", [(" ", ".", "task"), ("x" * 12001, ".", "12000"), ("x", "nope", "folder")])
def test_bad_requests_are_refused(herdr, task, folder, message):
    with pytest.raises(SpawnError, match=message):
        spawn(plans(), task, size="medium", folder=folder, readings=used(claude=5))


def test_mcp_spawn_is_opt_in(monkeypatch):
    seen = []
    monkeypatch.setattr(mcp_server, "spawn", lambda cfg, text, **k: seen.append((text, k["size"])) or {"opened": True})
    save_config(plans())
    call = {"id": 2, "method": "tools/call",
            "params": {"name": "qo_spawn", "arguments": {"prompt": "Fix it", "size": "medium", "folder": "."}}}
    listed, called = session(LIST, call)
    assert "qo_spawn" not in [t["name"] for t in listed["result"]["tools"]]
    assert called["result"]["isError"] is True and "--allow-spawn" in called["result"]["content"][0]["text"]
    listed, called = session(LIST, call, allow_spawn=True)
    names = [t["name"] for t in listed["result"]["tools"]]
    assert "qo_spawn" in names and "qo_run" not in names
    assert called["result"]["isError"] is False and seen == [("Fix it", "medium")]


def test_cli_previews_and_reports_errors(monkeypatch, capsys):
    save_config(plans())
    seen = {}

    def fake(cfg, text, **kwargs):
        seen.update(kwargs, text=text)
        raise SpawnError("Open Herdr first.")

    monkeypatch.setattr(cli, "spawn", fake)
    assert cli.main(["spawn", "Fix it", "--size", "medium", "--task", "coding", "--preview"]) == 1
    assert (seen["text"], seen["size"], seen["task"], seen["preview"]) == ("Fix it", "medium", "coding", True)
    assert "Open Herdr first." in capsys.readouterr().err
