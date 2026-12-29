"""z.ai GLM Coding Plan quota. Payload shape recorded from the live service."""

import json

from quota_orchestrator.adapters import base, build_adapter
from quota_orchestrator.models import ProviderConfig

LIVE = {"code": 200, "msg": "Operation successful", "success": True, "data": {"level": "max", "limits": [
    {"type": "TOKENS_LIMIT", "unit": 3, "number": 5, "percentage": 0},
    {"type": "TOKENS_LIMIT", "unit": 6, "number": 1, "percentage": 100, "nextResetTime": 1798596060998},
    {"type": "TIME_LIMIT", "unit": 5, "number": 1, "usage": 4000, "currentValue": 3, "percentage": 1,
     "nextResetTime": 1800583260998},
]}}


def read(monkeypatch, status, body, key="k" * 20):
    calls = []

    def fake(url, headers=None, **kwargs):
        calls.append((url, headers))
        return status, body if isinstance(body, str) else json.dumps(body)

    monkeypatch.setattr(base, "http_request", fake)
    if key:
        monkeypatch.setenv("ZAI_API_KEY", key)
    else:
        monkeypatch.delenv("ZAI_API_KEY", raising=False)
    return build_adapter(ProviderConfig("zai", "zai")).read_quota(), calls


def test_reads_five_hour_and_weekly_windows(monkeypatch):
    reading, calls = read(monkeypatch, 200, LIVE)
    assert reading.status == "ok"
    assert [(w.key, w.used_percent) for w in reading.windows] == [("5h", 0.0), ("weekly", 100.0)]
    assert reading.tightest().resets_at.startswith("2026-12-30T02:01:00")
    assert calls[0][0] == "https://api.z.ai/api/monitor/usage/quota/limit"


def test_web_tool_allowance_does_not_block_models(monkeypatch):
    body = json.loads(json.dumps(LIVE))
    body["data"]["limits"][1]["percentage"] = 10
    body["data"]["limits"][2]["percentage"] = 100
    reading, _ = read(monkeypatch, 200, body)
    assert reading.tightest().used_percent == 10.0


def test_missing_key_is_reported_without_a_request(monkeypatch):
    reading, calls = read(monkeypatch, 200, LIVE, key=None)
    assert reading.status == "error" and "ZAI_API_KEY" in reading.error and calls == []


def test_failures_never_look_like_free_quota(monkeypatch):
    for status, body in [(401, "denied"), (0, "URLError"), (200, "not json"), (200, {"data": {"limits": []}}),
                         (200, {"code": 1001, "success": False, "msg": "bad token"}), (200, {"data": None})]:
        reading, _ = read(monkeypatch, status, body)
        assert reading.status in ("error", "unknown") and reading.windows == []


def test_error_does_not_echo_the_key(monkeypatch):
    reading, _ = read(monkeypatch, 401, "bad key " + "s" * 24, key="s" * 24)
    assert "s" * 24 not in json.dumps(reading.to_dict())
