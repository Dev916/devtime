---
name: devtime
description: Use when logging or backfilling time to Harvest for recent development work — estimating hours per client project from Claude Code session activity and git commits over the last N days and creating the Harvest time entries.
---

# devtime

## Overview
Estimate per-project work time from Claude session logs + git commits and log it
to Harvest. Deterministic compute is in `devtime.py`; this workflow adds the
Harvest reads/writes (via MCP) and a mandatory confirmation gate.

## Steps

1. **Ensure mapping.** Read `~/.config/devtime/mapping.json`. If missing, copy
   `~/.claude/skills/devtime/mapping.example.json` there. Each entry maps a
   `~/dev`-relative path prefix → Harvest `project_id` + `task_id` + `label`
   (longest-prefix match on each event's `cwd`).

2. **Compute proposals.**
   `python3 ~/.claude/skills/devtime/devtime.py --days 3 --json`
   Parse the JSON: `proposals[]` and `unmapped_active{}`.

3. **Resolve gaps in the mapping (setup).** For any `unmapped_active` folder the
   user wants billed, or any mapped entry with `task_id: 0`:
   - `list_projects` (find the project id), then
   - `list_project_assignments` with `assignment_type: "tasks"` (find a task id).
   - Append/fix the entry in `~/.config/devtime/mapping.json`, then re-run step 2.

4. **Dedup against Harvest.** `list_time_entries` from=start to=end. For each
   proposal `(project_id, date)`: if an existing entry's `notes` contains
   `[auto:devtime]`, mark it ALREADY-LOGGED (skip). If a different entry exists
   for the same project+date, mark it OVERLAP-WARN (show it, don't auto-skip).

5. **Confirm.** Show a table: date, label, hours, windows, branches, commit
   count, and dedup flags. **Do not log anything until the user explicitly
   approves.** Honor edits (e.g. "drop Tinkering", "make Revenium 3h").

6. **Log approved rows.** For each: `log_time(project_id, task_id, hours,
   spent_at=date, notes="[auto:devtime] <label>: <commit_count> commits on
   <branches>; <sample_subjects>")`.

7. **Report.** Summarize logged vs skipped (with reasons). Offer to save any new
   mappings discovered in step 3.

## Notes
- `--days N` / `--end YYYY-MM-DD` set the window (default: 3 days ending today).
- Estimation knobs: `--gap-minutes 30 --pad-minutes 5 --round-to 0.25`.
- Idempotent: the `[auto:devtime]` marker means re-runs skip already-logged days.
- Account has `approval_required=true`; entries land pending approval (expected).
- `task_id` must be a task assigned to that project or `log_time` errors.
- Unmapped folders are intentionally skipped — that's the filter for personal/scratch work.
