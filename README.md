# devtime

A [Claude Code](https://claude.com/claude-code) skill that estimates how much
time you spent per client project over the last *N* days — by reconstructing
work windows from **Claude Code session-log timestamps** and **git commits** —
and logs it to **Harvest** (via the Harvest MCP), after you approve.

## How it works

1. **Attribute** — every Claude session event carries a `cwd`; devtime maps it to
   a Harvest project via a longest-prefix **mapping** you control. Unmapped
   folders (personal/scratch) are skipped.
2. **Estimate** — it unions session-event timestamps with git commit times per
   project/day, clusters them into work windows (splitting on gaps), pads each
   window, and rounds. Defaults: `gap=30m`, `pad=5m`, `round=0.25h`.
3. **Propose & confirm** — it shows a table of proposed entries; it dedups against
   Harvest (skipping days already logged by devtime, warning on other overlaps),
   and logs **only what you approve**.

Deterministic computation lives in `skills/devtime/devtime.py` (stdlib only,
unit-tested). The Harvest reads/writes are driven by `skills/devtime/SKILL.md`
through the Harvest MCP.

## Install

```sh
git clone https://github.com/Dev916/devtime.git
cp -R devtime/skills/devtime ~/.claude/skills/
```

Then create your mapping from the example:

```sh
mkdir -p ~/.config/devtime
cp ~/.claude/skills/devtime/mapping.example.json ~/.config/devtime/mapping.json
# edit: set match (path under ~/dev), project_id, task_id, label per project
```

Find `project_id`/`task_id` via the Harvest MCP (`list_projects`,
`list_project_assignments` with `assignment_type: tasks`) — the skill's setup step
walks you through it.

## Usage

Run the skill (it drives the whole flow, including Harvest logging), or run the
computation directly for a dry preview:

```sh
python3 ~/.claude/skills/devtime/devtime.py --days 3            # human table
python3 ~/.claude/skills/devtime/devtime.py --days 3 --json     # machine JSON
# knobs: --end YYYY-MM-DD --gap-minutes 30 --pad-minutes 5 --round-to 0.25
```

`--days` counts inclusively ending on `--end` (default today).

## Requirements

- Python **3.11+** (standard library only)
- `git`
- Harvest MCP (for the logging step)
- Claude Code session logs at `~/.claude/projects/*/*.jsonl`

## Behavior notes

- **Idempotent** — entries are noted with `[auto:devtime]`; re-runs skip
  already-logged days.
- **Confirm-gated** — nothing is written to Harvest without explicit approval.
- **Local time** — session timestamps (UTC) are bucketed to your local day.
- Your real project mapping lives in `~/.config/devtime/mapping.json`, outside
  this repo.

## Development

```sh
cd skills/devtime && python3 -m pytest test_devtime.py -v
```

See `docs/superpowers/specs/` and `docs/superpowers/plans/` for the design and
implementation plan.

## License

MIT — see [LICENSE](LICENSE).
