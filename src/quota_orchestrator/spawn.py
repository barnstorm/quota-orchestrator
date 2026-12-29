"""Open a visible worker in Herdr on the plan, model and effort that ``route`` picks.

The worker is an ordinary interactive session in a named tab: the user can watch it, steer it and
answer its prompts. Nothing here changes permission modes or answers a trust prompt.
"""

from __future__ import annotations

import json
import re
from datetime import timedelta
from pathlib import Path
from typing import Any, Iterable, Optional, Union

from .adapters import base
from .config import Config, state_dir
from .ledger import Ledger
from .models import QuotaReading, iso, parse_time, utcnow
from .router import collect_readings, route

MAX_TASK_CHARS = 12000  # Windows command lines stop at about 32,000 characters


class SpawnError(ValueError):
    """The worker was not opened; the message says why and what to do."""


def build_brief(task: str, role: Optional[str] = None) -> str:
    """The worker's first message. It starts with a word, so no harness reads it as a flag or command."""
    lines = ["You are a worker opened to do the task below. Do not start other agents or workers."]
    if role:
        lines.append(f"First join the Ernestine bus with act=register, role={role}, following the agent-bus skill. "
                     "Report your result there if the task names someone to report to.")
    return "\n".join(lines) + f"\n\nTask:\n{task.strip()}"


def native_argv(argv: list[str]) -> list[str]:
    """Resolve the program, avoiding .cmd launchers: cmd.exe cuts multi-line text and interprets it."""
    path = base.which(argv[0])
    if not path:
        raise SpawnError(f"`{argv[0]}` was not found on PATH.")
    if Path(path).suffix.lower() not in (".cmd", ".bat"):
        return [path, *argv[1:]]
    script = Path(path).with_suffix(".ps1")
    shell = base.which("pwsh") or base.which("powershell")
    if not script.is_file() or not shell:
        raise SpawnError(f"`{argv[0]}` is a batch file, which cannot carry a task safely: {path}")
    return [shell, "-NoLogo", "-NoProfile", "-File", str(script), *argv[1:]]


def project_name(folder: Path) -> str:
    for candidate in (folder, *folder.parents):
        if (candidate / ".git").exists():
            return candidate.name
    return folder.name


def worker_name(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:32].rstrip("-") or "worker"


def herdr(*args: str) -> Any:
    program = base.which("herdr-app")
    proc = base.run_process([program, *args], timeout=20) if program else None
    try:
        data = json.loads(proc.stdout) if proc else None
    except ValueError:
        data = None
    if isinstance(data, dict) and data.get("error"):
        raise SpawnError(f"Herdr refused: {data['error']}")
    if proc is None or proc.returncode != 0 or not isinstance(data, dict):
        raise SpawnError("Herdr did not answer. Open Herdr, check whether the worker is there, then try again.")
    return data


class SpawnLog:
    """Workers opened from here, without their task text."""

    def __init__(self) -> None:
        self.path = state_dir() / "spawns.jsonl"

    def recent(self) -> int:
        if not self.path.is_file():
            return 0
        since, count = utcnow() - timedelta(hours=1), 0
        for line in self.path.read_text(encoding="utf-8").splitlines():
            try:
                ts = parse_time(json.loads(line).get("ts"))
            except (ValueError, AttributeError):
                continue
            count += bool(ts and ts >= since)
        return count

    def add(self, entry: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"ts": iso(utcnow()), **entry}) + "\n")


def spawn(config: Config, text: str, *, size: str, task: str = "general", folder: Union[str, Path] = ".",
          name: Optional[str] = None, role: Optional[str] = None, only: Optional[Iterable[str]] = None,
          preview: bool = False, fresh: bool = False,
          readings: Optional[dict[str, QuotaReading]] = None) -> dict[str, Any]:
    """Pick a plan for ``text`` and open a worker on it. ``preview`` only reports the pick."""
    if not text.strip():
        raise SpawnError("Give the worker a task.")
    if len(text) > MAX_TASK_CHARS:
        raise SpawnError(f"The task is over {MAX_TASK_CHARS} characters. Put it in a file and name the file instead.")
    path = Path(folder).expanduser().resolve()
    if not path.is_dir():
        raise SpawnError(f"No such folder: {path}")

    ledger = Ledger()
    decision = route(config, readings if readings is not None else collect_readings(config, fresh=fresh),
                     ledger, task, only=only, size=size)
    result: dict[str, Any] = {
        "opened": False, "message": decision.explanation, "provider_id": decision.provider_id,
        "harness": decision.harness, "model": decision.model, "effort": decision.effort, "hint": decision.hint,
        "name": worker_name(name or text), "project": project_name(path), "folder": str(path),
        "resume_at": decision.resume_at}
    if decision.action != "run" or preview:
        return result
    if not decision.launch:
        raise SpawnError(f"qo does not know how to open '{decision.provider_id}'.")

    log, limit = SpawnLog(), config.routing.max_spawns_per_hour
    if log.recent() >= limit:
        raise SpawnError(f"{limit} workers were opened in the last hour, which is the limit "
                         "(routing.max_spawns_per_hour). Ask the user before raising it.")
    argv = native_argv(decision.launch) + [build_brief(text, role)]
    request = {"folder": str(path), "argv": argv, "focus": False}
    space = next((s for s in herdr("ls").get("spaces", [])
                  if not s.get("machine") and str(s.get("name")).lower() == result["project"].lower()), None)
    if space:
        opened = herdr("do", "tab.new", json.dumps({**request, "space": space["id"], "name": result["name"]}))
    else:
        opened = herdr("do", "space.new", json.dumps({**request, "name": result["project"], "tab": result["name"]}))

    result.update(opened=True, terminal=opened.get("terminal"), tab=opened.get("tab"))
    result["message"] += (f" Opened '{result['name']}' in Herdr's {result['project']} space. It may be waiting there "
                          "for the user to trust the folder or approve something.")
    log.add({k: result[k] for k in ("provider_id", "model", "name", "terminal", "folder")})
    ledger.record(decision.provider_id or "", decision.kind or "subscription", model=decision.model, task=task)
    return result
