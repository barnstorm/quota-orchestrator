"""Task sizes: one table says which model and effort each plan uses per size."""

import json

import pytest

from quota_orchestrator import cli
from quota_orchestrator.config import Config, ConfigError, config_from_dict, save_config
from quota_orchestrator.models import ProviderConfig, QuotaReading, QuotaWindow
from quota_orchestrator.router import route

SIZES = {
    "small": ["zai:glm-5.3-flash", "codex:gpt-6-luna@low"],
    "large": ["claude:opus@high", "codex:gpt-6.1-terra@high"],
}


def plans(**sizes):
    return Config(providers=[ProviderConfig("claude", "claude"), ProviderConfig("codex", "codex"),
                             ProviderConfig("zai", "zai", api_key_env="ZAI_API_KEY")],
                  sizes=sizes or SIZES)


def used(**percent):
    return {pid: QuotaReading(pid, "ok", windows=[QuotaWindow("week", p)]) for pid, p in percent.items()}


def test_size_picks_the_listed_plan_with_most_quota_left():
    d = route(plans(), used(claude=1, codex=60, zai=20), size="small")
    assert (d.provider_id, d.model, d.effort) == ("zai", "glm-5.3-flash", None)
    assert d.fallbacks == ["codex"]


def test_size_skips_an_exhausted_plan():
    d = route(plans(), used(claude=1, codex=60, zai=100), size="small")
    assert (d.provider_id, d.model, d.effort) == ("codex", "gpt-6-luna", "low")


def test_size_never_uses_a_plan_that_is_not_listed_for_it():
    d = route(plans(), used(claude=1, codex=95, zai=100), size="small")
    assert d.action == "pause"
    assert {c.provider_id: c.reason for c in d.candidates}["claude"] == "not_listed"


def test_same_plan_uses_a_different_model_per_size():
    readings = used(claude=99, codex=10, zai=99)
    assert route(plans(), readings, size="large").model == "gpt-6.1-terra"
    assert route(plans(), readings, size="small").model == "gpt-6-luna"


def test_size_that_is_not_configured_is_an_error():
    with pytest.raises(ValueError, match="medium"):
        route(plans(), used(claude=1, codex=1, zai=1), size="medium")


@pytest.mark.parametrize("readings, harness, launch", [
    (used(claude=1, codex=90, zai=1), "Claude Code", ["claude", "--model", "opus", "--effort", "high"]),
    (used(claude=90, codex=1, zai=1), "Codex",
     ["codex", "--model", "gpt-6.1-terra", "-c", "model_reasoning_effort=high"]),
])
def test_decision_says_which_harness_to_open_and_how(readings, harness, launch):
    d = route(plans(), readings, size="large")
    assert (d.harness, d.launch) == (harness, launch)


def test_glm_opens_in_pi():
    d = route(plans(small=["zai:glm-5.3-flash@low"]), used(claude=1, codex=1, zai=1), size="small")
    assert d.harness == "Pi"
    assert d.launch == ["pi", "--model", "zai/glm-5.3-flash", "--thinking", "low"]


def test_routing_without_a_size_is_unchanged():
    d = route(plans(), used(claude=1, codex=60, zai=20), task="coding")
    assert d.provider_id == "claude" and d.size is None


@pytest.mark.parametrize("sizes, message", [
    ({"huge": ["claude:opus"]}, "huge"),
    ({"small": ["nope:model"]}, "nope"),
    ({"small": ["claude"]}, "model"),
    ({"small": ["claude:haiku", "claude:opus"]}, "twice"),
    ({"small": "claude:haiku"}, "list"),
])
def test_bad_sizes_are_rejected(sizes, message):
    with pytest.raises(ConfigError, match=message):
        config_from_dict({"providers": [{"id": "claude", "type": "claude"}], "sizes": sizes})


def test_sizes_survive_saving():
    cfg = plans()
    assert config_from_dict(cfg.to_dict()).sizes == SIZES


def test_cli_route_by_size(monkeypatch, capsys):
    save_config(plans())
    monkeypatch.setattr(cli, "collect_readings", lambda *a, **k: used(claude=1, codex=60, zai=100))
    assert cli.main(["route", "--size", "small", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert (out["size"], out["provider_id"], out["harness"]) == ("small", "codex", "Codex")
    assert cli.main(["route", "--size", "small"]) == 0
    assert "codex --model gpt-6-luna -c model_reasoning_effort=low" in capsys.readouterr().out
