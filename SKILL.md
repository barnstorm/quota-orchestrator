---
name: quota-orchestrator
description: Recommend which plan, model, effort and harness should take a piece of work, from live subscription quota, using the `qo` CLI or MCP server. Use before starting or delegating sizeable work, when a provider hits a rate limit, or when asked which model to use or how much quota is left.
---

# Picking a model, plan and harness with `qo`

`qo` recommends a plan. When the user wants a worker, it can also open one in Herdr.

## Workflow
1. **Judge the size** of the work, not its importance:
   - `small`: one clear change, a lookup, a rename, a summary, simple tests.
   - `medium`: a normal feature, a bug that needs investigation, a document.
   - `large`: many files, architecture, subtle or long-running work.
2. **Judge the type**: `coding`, `writing`, `research`, `reasoning` or `general`.
3. **Ask**: `qo route --size <size> --task <type> --json` (MCP: `qo_route`).
   - `action: "run"`: tell the user the `harness`, `model`, `effort` and `explanation`. `launch` opens it.
   - `action: "pause"`: every listed plan is low. Report `explanation` and `resume_at`; do not retry.
4. Each entry in `candidates` has a `hint` on what that model is good for. If a hint fits the work clearly
   better than the pick, say so and let the user choose.

`qo status --json` (MCP: `qo_status`) shows the quota left on every plan.

## Opening a worker
Only when the user asked for a worker or agreed to one:
1. Judge size and type as above, then write a complete brief. The worker has not seen this conversation. Give the
   goal, the files it may touch, how to check the work, and who to report to.
2. `qo spawn - --size <size> --task <type> --folder <project> --name <short-name>` with the brief on stdin
   (MCP: `qo_spawn`). Add `--preview` to see the pick first, and `--role <name>` to have it join the Ernestine bus.
3. Tell the user the harness, model and tab. `opened: true` means the tab exists, not that work began: the worker
   may be waiting for the user to trust the folder. Never answer that prompt for them.
4. `hc read <terminal>` shows its screen. If you are a worker yourself, do not open more.

## Rules
- The recommendation is advice. Do not switch model or harness, or hand work over, without the user's say.
- If you are already on the recommended model, just carry on.
- If the size is unclear, choose the smaller one and say what would make it bigger.
- Never put API keys in prompts, config or commands. `qo` reads them from environment variables by name.
- `unknown` or `error` quota means the plan was skipped, not that it is free.
