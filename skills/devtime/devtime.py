"""devtime — estimate per-project time from Claude session logs + git, for Harvest.

Deterministic computation only. Reads ~/.claude/projects/*/*.jsonl and git; emits
proposed Harvest entries as JSON. Logging to Harvest is done by the SKILL.md
workflow via MCP, not here. Standard library only.
"""
import argparse
import glob
import json
import os
import subprocess
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta

DEV_ROOT = os.path.normpath(os.path.expanduser("~/dev"))
CLAUDE_PROJECTS = os.path.expanduser("~/.claude/projects")
DEFAULT_GAP_MIN = 30
DEFAULT_PAD_MIN = 5
DEFAULT_ROUND = 0.25


# --- path attribution ---
def rel_to_dev(cwd, dev_root=DEV_ROOT):
    """Path of cwd relative to dev_root; '' if equal, None if outside."""
    if not cwd:
        return None
    p = os.path.normpath(os.path.expanduser(cwd))
    root = os.path.normpath(dev_root)
    if p == root:
        return ""
    prefix = root + os.sep
    return p[len(prefix):] if p.startswith(prefix) else None


def match_project(rel, mapping):
    """Longest segment-prefix match of rel against mapping[*]['match']."""
    if rel is None:
        return None
    segs = rel.split(os.sep) if rel else []
    best, best_len = None, -1
    for m in mapping:
        msegs = [s for s in m["match"].strip("/").split("/") if s]
        if segs[:len(msegs)] == msegs and len(msegs) > best_len:
            best, best_len = m, len(msegs)
    return best


# --- estimation core ---
def cluster_windows(timestamps, gap_minutes=DEFAULT_GAP_MIN, pad_minutes=DEFAULT_PAD_MIN):
    ts = sorted(timestamps)
    if not ts:
        return []
    gap = timedelta(minutes=gap_minutes)
    pad = timedelta(minutes=pad_minutes)
    clusters = [[ts[0], ts[0]]]
    for t in ts[1:]:
        if t - clusters[-1][1] > gap:
            clusters.append([t, t])
        else:
            clusters[-1][1] = t
    return [(c[0] - pad, c[1] + pad) for c in clusters]


def windows_hours(windows):
    return sum((e - s).total_seconds() for s, e in windows) / 3600.0


def round_hours(h, round_to=DEFAULT_ROUND):
    if round_to <= 0:
        return h
    return round(round(h / round_to) * round_to, 4)


def local_day(ts):
    return ts.astimezone().date()


# --- config + session-log reader ---
def load_mapping(path):
    try:
        with open(os.path.expanduser(path)) as f:
            return json.load(f)
    except FileNotFoundError:
        return []


def _parse_ts(s):
    try:
        return datetime.fromisoformat(s)
    except (ValueError, TypeError):
        return None


def iter_session_events(start_date, end_date, projects_dir=CLAUDE_PROJECTS):
    """Yield (ts_utc, cwd, gitBranch) for events whose local day is in range."""
    for path in glob.glob(os.path.join(projects_dir, "*", "*.jsonl")):
        try:
            with open(path, errors="replace") as f:
                for line in f:
                    if '"timestamp"' not in line or '"cwd"' not in line:
                        continue
                    try:
                        d = json.loads(line)
                    except ValueError:
                        continue
                    ts = _parse_ts(d.get("timestamp"))
                    cwd = d.get("cwd")
                    if not ts or not cwd:
                        continue
                    if start_date <= ts.astimezone().date() <= end_date:
                        yield ts, cwd, d.get("gitBranch")
        except OSError:
            continue


# --- git reader ---
def git_commits(folder, since_dt, until_dt):
    if not folder or not os.path.isdir(folder):
        return []
    cmd = ["git", "-C", folder, "log", "--all", "--no-merges", "--pretty=%aI%x1f%s"]
    if since_dt is not None:
        cmd.append("--since=" + since_dt.isoformat())
    if until_dt is not None:
        cmd.append("--until=" + until_dt.isoformat())
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return []
    res = []
    for line in out.stdout.splitlines():
        if "\x1f" not in line:
            continue
        iso, subj = line.split("\x1f", 1)
        dt = _parse_ts(iso)
        if dt:
            res.append((dt, subj))
    return res


# --- orchestration + CLI ---
def build_proposals(mapping, start_date, end_date,
                    gap_minutes=DEFAULT_GAP_MIN, pad_minutes=DEFAULT_PAD_MIN,
                    round_to=DEFAULT_ROUND, events=None, commits_fn=git_commits,
                    dev_root=DEV_ROOT):
    if events is None:
        events = iter_session_events(start_date, end_date)
    buckets = defaultdict(lambda: {"ts": [], "branches": set(), "subjects": [], "commits": 0})
    unmapped = defaultdict(int)

    for ts, cwd, branch in events:
        rel = rel_to_dev(cwd, dev_root)
        if rel is None:
            continue
        m = match_project(rel, mapping)
        if not m:
            unmapped[rel.split(os.sep)[0] if rel else "(dev root)"] += 1
            continue
        key = (m["project_id"], m["task_id"], m["label"], ts.astimezone().date())
        b = buckets[key]
        b["ts"].append(ts)
        if branch:
            b["branches"].add(branch)

    since_dt = datetime.combine(start_date, datetime.min.time()).astimezone()
    until_dt = datetime.combine(end_date, datetime.max.time()).astimezone()
    for m in mapping:
        folder = os.path.join(dev_root, m["match"])
        for dt, subj in commits_fn(folder, since_dt, until_dt):
            day = dt.astimezone().date()
            if not (start_date <= day <= end_date):
                continue
            b = buckets[(m["project_id"], m["task_id"], m["label"], day)]
            b["ts"].append(dt)
            b["subjects"].append(subj)
            b["commits"] += 1

    proposals = []
    for (pid, tid, label, day), b in sorted(buckets.items(), key=lambda kv: (kv[0][2], kv[0][3])):
        windows = cluster_windows(b["ts"], gap_minutes, pad_minutes)
        hours = round_hours(windows_hours(windows), round_to)
        if hours <= 0:
            continue
        proposals.append({
            "date": day.isoformat(),
            "label": label,
            "project_id": pid,
            "task_id": tid,
            "hours": hours,
            "windows": [[s.astimezone().strftime("%H:%M"), e.astimezone().strftime("%H:%M")] for s, e in windows],
            "branches": sorted(b["branches"]),
            "commit_count": b["commits"],
            "sample_subjects": b["subjects"][:5],
        })
    return proposals, dict(unmapped)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Estimate per-project time for Harvest from Claude logs + git.")
    ap.add_argument("--days", type=int, default=3)
    ap.add_argument("--end", help="YYYY-MM-DD (default: today, local)")
    ap.add_argument("--gap-minutes", type=int, default=DEFAULT_GAP_MIN)
    ap.add_argument("--pad-minutes", type=int, default=DEFAULT_PAD_MIN)
    ap.add_argument("--round-to", type=float, default=DEFAULT_ROUND)
    ap.add_argument("--mapping", default=os.path.expanduser("~/.config/devtime/mapping.json"))
    ap.add_argument("--json", action="store_true", help="emit JSON only (for the skill workflow)")
    a = ap.parse_args(argv)

    end = date.fromisoformat(a.end) if a.end else datetime.now().astimezone().date()
    start = end - timedelta(days=a.days - 1)
    mapping = load_mapping(a.mapping)
    proposals, unmapped = build_proposals(mapping, start, end,
                                          a.gap_minutes, a.pad_minutes, a.round_to)
    out = {"start": start.isoformat(), "end": end.isoformat(),
           "proposals": proposals, "unmapped_active": unmapped}
    if a.json:
        print(json.dumps(out, indent=2))
        return 0
    print(f"devtime {start} .. {end}  (gap={a.gap_minutes}m pad={a.pad_minutes}m round={a.round_to}h)")
    if not proposals:
        print("  (no mapped activity)")
    for p in proposals:
        print(f"  {p['date']}  {p['label']:<16} {p['hours']:>5.2f}h  "
              f"[{p['commit_count']} commits; {', '.join(p['branches']) or '-'}]")
    if unmapped:
        print("Unmapped active folders (add to mapping to include):")
        for k, n in sorted(unmapped.items(), key=lambda kv: -kv[1]):
            print(f"  {k}  ({n} events)")
    print("\n--- JSON ---")
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
