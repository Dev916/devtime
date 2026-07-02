# devtime — Design

**Date:** 2026-07-01
**Status:** Approved (design); pending implementation plan.

## Summary

A Claude Code skill that estimates how much time was spent per client project
over the last *N* days (default 3, ending today) by reconstructing work windows
from Claude Code **session-log timestamps** and **git commits**, then logs that
time to the correct **Harvest** project/task via the Harvest MCP — after explicit
user confirmation.

Deterministic computation lives in a Python helper (`devtime.py`); the
side-effecting Harvest writes are agent-driven (MCP), gated behind a confirmation
step.

## Goals

- Reconstruct per-project, per-day work windows from real activity timestamps.
- Attribute each window to a Harvest project/task via a user-controlled mapping.
- Produce a reviewable proposal, then log approved entries to Harvest.
- Be idempotent: safe to re-run without double-logging.

## Non-goals (YAGNI)

- Editing or deleting existing Harvest entries.
- Tracking work outside `~/dev`.
- Live timers (uses hours-based `log_time`).
- Guessing the Harvest project without a mapping entry.

## Data sources

**Claude session logs:** `~/.claude/projects/<encoded>/*.jsonl`. Each line is a
JSON event; relevant fields (verified present):
- `timestamp` — ISO-8601 UTC (e.g. `2026-06-30T02:58:07.088Z`)
- `cwd` — exact working directory (e.g. `/Users/<you>/dev/<org>/<project>`, incl. worktree paths like `…/<project>/.worktrees/<name>`)
- `gitBranch` — branch active at that event

**Git:** for each mapped folder that is a git repo, commit **author dates** and
**subjects** in range (`git log --since --until --all --pretty`). Commits add
timestamps to the window union and provide subjects/branches for the entry notes.

## Project attribution

For each event, take `cwd`, make it relative to `~/dev`, and find the
**longest-prefix match** among mapping `match` keys. Worktree/subdir paths resolve
to their mapped ancestor. Events whose `cwd` matches no mapping entry are
**skipped** and surfaced as "unmapped active folders" so the user can add them.

## Mapping config

**Location:** `~/.config/devtime/mapping.json` (user data; not in the skill).

**Schema:**
```json
[
  { "match": "revenium",     "project_id": 48433560, "task_id": 0, "label": "Revenium" },
  { "match": "dev916/gnn",   "project_id": 47331435, "task_id": 0, "label": "ghostnn.ai" },
  { "match": "dev916/fenzi", "project_id": 43214004, "task_id": 0, "label": "FDSA" }
]
```
- `match` — path relative to `~/dev`, matched by longest prefix against event `cwd`.
- `project_id` / `task_id` — Harvest ids; `task_id` must be a task assigned to the project.
- `label` — human name for the proposal table and notes.

**Setup step** (run when mapping is missing or unmapped active folders exist):
list Harvest projects (`list_projects`) and their tasks
(`list_project_assignments` with `assignment_type: tasks`), let the user pick the
project + task for each active folder, and append entries to the mapping. This is
how `task_id` values are resolved — not a placeholder, a defined setup output.

## Estimation algorithm

Per **(project, local calendar day)**:
1. Collect all event timestamps (session events + git commit author-times) for
   that project on that day. Convert UTC → **local time** for day bucketing.
2. Sort; **cluster** into windows, starting a new window whenever the gap between
   consecutive events exceeds **`gap_minutes`** (default 30).
3. **Pad** each window by **`pad_minutes`** (default 5) on each side.
4. Window hours = padded span; a single-event window = `2 × pad_minutes`.
5. Sum window hours for the day; **round** to nearest **`round_to`** hours
   (default 0.25).

All three knobs (`gap_minutes`, `pad_minutes`, `round_to`) are configurable via
flags/config; defaults above.

## Proposed-entries output (`devtime.py`)

Prints a human table and a JSON array. Each proposed entry:
```json
{
  "date": "2026-07-01", "label": "Revenium",
  "project_id": 48433560, "task_id": 12345, "hours": 2.25,
  "windows": [["09:12","10:48"], ["14:03","14:55"]],
  "branches": ["main","feat/x"], "commit_count": 4,
  "sample_subjects": ["fix auth cookie", "add slack skill"]
}
```
Plus `unmapped_active` — folders with activity in range but no mapping entry.

## Workflow (SKILL.md, agent-driven)

1. **Mapping check** — if `~/.config/devtime/mapping.json` is missing, or
   `devtime.py` reports unmapped active folders, run the **setup step** and save.
2. **Compute** — run `devtime.py --days N` (default 3, `--end` optional).
3. **Dedup** — `list_time_entries(from, to)`; for each proposed `(project_id,
   date)`, skip if an existing entry's notes contain the `[auto:devtime]` marker;
   **warn** (do not auto-skip) on other pre-existing entries for the same
   project/day (possible manual overlap).
4. **Confirm** — show the proposal table (with dedup flags + unmapped list).
   **Log nothing without explicit user approval.**
5. **Log** — for each approved row: `log_time(project_id, task_id, hours,
   spent_at=date, notes)` where
   `notes = "[auto:devtime] <label>: <commit_count> commits on <branches>; <subjects>"`.
6. **Report** — summarize what was logged (and what was skipped and why).

## Idempotency & safety

- The `[auto:devtime]` notes marker makes re-runs safe: already-auto-logged
  `(project, date)` pairs are skipped in step 3.
- Nothing is written to Harvest without explicit per-run confirmation.
- Account `approval_required = true`: entries land pending approval (expected).
- Account `time_rounding` is disabled, so the skill applies its own `round_to`.

## Components

```
~/dev/devtime/                     # project home (this repo)
  docs/superpowers/specs/…         # this design + later the plan
  skills/devtime/
    SKILL.md                       # workflow
    devtime.py                     # deterministic compute
~/.config/devtime/mapping.json     # user mapping (created at setup; lives outside any repo)
~/.claude/skills/devtime/          # installed copy
```

## Testing / validation

- `devtime.py` on the real last-3-days logs → sanity-check windows/hours against
  known activity (e.g., today's Slack-skills work under `Tinkering` should be
  unmapped/skipped; `revenium` should show plausible hours).
- Dry-run proposal reviewed before any `log_time` call.
- Re-run after logging → confirms dedup skips everything (idempotent).
- Verify a logged entry via `list_time_entries` matches the proposal.

## Resolved decisions

- Mapping: config file, longest-prefix, unmapped skipped. ✅
- Estimation: gap-cluster (>30m) + 5m pad + round 0.25h. ✅
- Confirm-before-log: always. ✅
- Attribution: exact via `cwd` (+ `gitBranch` for notes). ✅
