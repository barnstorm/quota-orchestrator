"""z.ai GLM Coding Plan (quota over HTTP, used through Pi).

The quota address is the one z.ai's own ``glm-plan-usage`` plugin calls. It is not
described in their docs, so an unexpected reply is reported as unknown, never as free quota.
"""

from __future__ import annotations

import json
import os
from datetime import datetime
from typing import Any, Optional

from ..models import QuotaReading, QuotaWindow, iso, parse_time, utcnow
from . import base
from .base import ProviderAdapter, clamp_percent

USAGE_URL = "https://api.z.ai/api/monitor/usage/quota/limit"
DEFAULT_KEY_ENV = "ZAI_API_KEY"
SOURCE = "zai-usage"
WINDOW_UNITS = {3: "h", 6: "weekly"}


def _window_key(item: dict[str, Any]) -> str:
    unit, number = item.get("unit"), item.get("number")
    if unit == 6 and number == 1:
        return "weekly"
    return f"{number}{WINDOW_UNITS.get(unit, f'-unit{unit}')}"


def parse_zai_quota(body: Any, provider_id: str = "zai", now: Optional[datetime] = None) -> QuotaReading:
    """Parse the quota reply. TIME_LIMIT rows cover z.ai's web tools, not models, so they are ignored."""
    data = body.get("data") if isinstance(body, dict) else None
    limits = data.get("limits") if isinstance(data, dict) else None
    windows = []
    for item in limits if isinstance(limits, list) else []:
        if not isinstance(item, dict) or item.get("type") != "TOKENS_LIMIT":
            continue
        used = item.get("percentage")
        if isinstance(used, bool) or not isinstance(used, (int, float)):
            continue
        key = _window_key(item)
        windows.append(QuotaWindow(key=key, used_percent=round(clamp_percent(used), 2),
                                   resets_at=iso(parse_time(item.get("nextResetTime"))), label=key))
    if not windows:
        return QuotaReading(provider_id, "unknown", source=SOURCE,
                            notes=["z.ai returned no model quota windows."])
    return QuotaReading(provider_id, "ok", windows=windows, updated_at=iso(now or utcnow()), source=SOURCE)


class ZaiAdapter(ProviderAdapter):
    binaries = ("pi",)
    harness = "Pi"

    def read_quota(self, now: Optional[datetime] = None) -> QuotaReading:
        env = self.config.api_key_env or DEFAULT_KEY_ENV
        key = os.environ.get(env)
        if not key:
            return self.missing_reading(f"environment variable {env} is not set")
        status, text = base.http_request(USAGE_URL, headers={"Authorization": key, "Accept-Language": "en-US,en"})
        if status != 200:
            return self.missing_reading(f"z.ai usage request failed (HTTP {status})")
        try:
            body = json.loads(text)
        except ValueError:
            return self.missing_reading("z.ai usage reply was not JSON")
        return parse_zai_quota(body, self.id, now)

    def build_command(self, prompt: str, model: Optional[str] = None,
                      workdir: Optional[str] = None) -> Optional[list[str]]:
        # Recommend only: Pi is a .cmd launcher on Windows, where cmd.exe would reinterpret the prompt.
        return None

    def launch_command(self, model: Optional[str] = None, effort: Optional[str] = None) -> list[str]:
        argv = ["pi"]
        if model:
            argv += ["--model", f"zai/{model}"]
        if effort:
            argv += ["--thinking", effort]
        return argv
