"""Per-model hints: what each model is good for, and an optional fit score per type of work."""

import pytest

from quota_orchestrator.config import Config, ConfigError, config_from_dict
from quota_orchestrator.models import ProviderConfig, QuotaReading, QuotaWindow
from quota_orchestrator.router import route

SIZES = {"medium": ["claude:sonnet@medium", "codex:gpt-6.1-terra@medium"], "large": ["claude:opus@high"]}
MODELS = {
    "claude:sonnet": {"hint": "Everyday work", "fit": {"writing": 9, "coding": 2}},
    "codex:gpt-6.1-terra": {"hint": "Long coding tasks", "fit": {"writing": 1, "coding": 9}},
}


def plans(models=MODELS):
    return Config(providers=[ProviderConfig("claude", "claude"), ProviderConfig("codex", "codex")],
                  sizes=SIZES, models=models)


def even():
    return {p: QuotaReading(p, "ok", windows=[QuotaWindow("week", 20)]) for p in ("claude", "codex")}


@pytest.mark.parametrize("task, winner", [("writing", "claude"), ("coding", "codex")])
def test_type_of_work_decides_between_plans_with_similar_quota(task, winner):
    assert route(plans(), even(), task=task, size="medium").provider_id == winner


def test_quota_still_beats_a_better_fit_when_the_gap_is_large():
    readings = {**even(), "codex": QuotaReading("codex", "ok", windows=[QuotaWindow("week", 75)])}
    assert route(plans(), readings, task="coding", size="medium").provider_id == "claude"


def test_every_listed_candidate_shows_its_model_and_hint():
    d = route(plans(), even(), task="coding", size="medium")
    assert {c.provider_id: (c.model, c.hint) for c in d.candidates} == {
        "claude": ("sonnet", "Everyday work"), "codex": ("gpt-6.1-terra", "Long coding tasks")}
    assert d.hint == "Long coding tasks"


def test_a_model_without_a_hint_still_routes():
    assert route(plans(models={}), even(), size="medium").hint is None


@pytest.mark.parametrize("models, message", [
    ({"nope:sonnet": {"hint": "x"}}, "nope"),
    ({"claude:sonnet": {"hnt": "x"}}, "hnt"),
    ({"claude:sonnet": {"fit": {"cooking": 3}}}, "cooking"),
    ({"claude:sonnet": {"fit": {"coding": "high"}}}, "0 to 10"),
    ({"claude:sonnet": {"fit": {"coding": 50}}}, "0 to 10"),
])
def test_bad_hints_are_rejected(models, message):
    with pytest.raises(ConfigError, match=message):
        config_from_dict({"providers": [{"id": "claude", "type": "claude"}], "models": models})


def test_hints_survive_saving():
    assert config_from_dict(plans().to_dict()).models == MODELS


def test_model_scores_replace_the_built_in_provider_scores():
    """Otherwise a plan with no built-in scores, such as z.ai, would always be marked down."""
    models = {"claude:sonnet": {"fit": {}}, "codex:gpt-6.1-terra": {"fit": {}}}
    d = route(plans(models), even(), task="coding", size="medium")
    assert {c.task_fit_bonus for c in d.candidates} == {0.0}
