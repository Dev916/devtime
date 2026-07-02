import json
import os as _os
import subprocess
from datetime import datetime, timedelta, timezone, date

import devtime


def _utc(y, mo, d, h, mi):
    return datetime(y, mo, d, h, mi, tzinfo=timezone.utc)


# --- Task 1: path attribution ---
def test_rel_to_dev_maps_subdir():
    assert devtime.rel_to_dev("/dev/dev916/gnn", dev_root="/dev") == "dev916/gnn"

def test_rel_to_dev_worktree_still_under_child():
    assert devtime.rel_to_dev("/dev/dev916/gnn/.worktrees/x", dev_root="/dev") == "dev916/gnn/.worktrees/x"

def test_rel_to_dev_outside_returns_none():
    assert devtime.rel_to_dev("/etc/passwd", dev_root="/dev") is None

def test_rel_to_dev_none_input():
    assert devtime.rel_to_dev(None, dev_root="/dev") is None

def test_match_project_longest_prefix():
    mapping = [
        {"match": "dev916", "project_id": 1, "task_id": 1, "label": "org"},
        {"match": "dev916/gnn", "project_id": 2, "task_id": 2, "label": "gnn"},
    ]
    assert devtime.match_project("dev916/gnn/apps/x", mapping)["label"] == "gnn"
    assert devtime.match_project("dev916/other", mapping)["label"] == "org"

def test_match_project_no_partial_segment():
    mapping = [{"match": "dev9", "project_id": 1, "task_id": 1, "label": "x"}]
    assert devtime.match_project("dev916/gnn", mapping) is None

def test_match_project_none_when_unmapped():
    assert devtime.match_project("coinbase-pro-bot", []) is None


# --- Task 2: estimation core ---
def test_cluster_splits_on_gap():
    ts = [_utc(2026,7,1,9,0), _utc(2026,7,1,9,20), _utc(2026,7,1,10,30)]
    w = devtime.cluster_windows(ts, gap_minutes=30, pad_minutes=0)
    assert len(w) == 2
    assert w[0] == (_utc(2026,7,1,9,0), _utc(2026,7,1,9,20))
    assert w[1] == (_utc(2026,7,1,10,30), _utc(2026,7,1,10,30))

def test_cluster_pads_each_side():
    ts = [_utc(2026,7,1,9,0), _utc(2026,7,1,9,20)]
    w = devtime.cluster_windows(ts, gap_minutes=30, pad_minutes=5)
    assert w[0] == (_utc(2026,7,1,8,55), _utc(2026,7,1,9,25))

def test_cluster_empty():
    assert devtime.cluster_windows([]) == []

def test_windows_hours_sums():
    w = [(_utc(2026,7,1,9,0), _utc(2026,7,1,10,0)), (_utc(2026,7,1,11,0), _utc(2026,7,1,11,30))]
    assert devtime.windows_hours(w) == 1.5

def test_round_hours_quarter():
    assert devtime.round_hours(0.1667, 0.25) == 0.25
    assert devtime.round_hours(1.30, 0.25) == 1.25
    assert devtime.round_hours(1.40, 0.25) == 1.5

def test_local_day_converts_from_utc():
    d = devtime.local_day(_utc(2026,7,1,2,0))
    assert d.year == 2026


# --- Task 3: config + session-log reader ---
def test_load_mapping_missing_returns_empty(tmp_path):
    assert devtime.load_mapping(str(tmp_path / "nope.json")) == []

def test_load_mapping_reads_json(tmp_path):
    p = tmp_path / "m.json"
    p.write_text('[{"match":"revenium","project_id":1,"task_id":2,"label":"Revenium"}]')
    m = devtime.load_mapping(str(p))
    assert m[0]["label"] == "Revenium"

def test_iter_session_events_filters_by_day(tmp_path):
    proj = tmp_path / "-Users-x-dev-revenium"
    proj.mkdir()
    lines = [
        {"timestamp": "2026-07-01T15:00:00.000Z", "cwd": "/Users/x/dev/revenium", "gitBranch": "main"},
        {"timestamp": "2020-01-01T00:00:00.000Z", "cwd": "/Users/x/dev/revenium", "gitBranch": "old"},
        {"type": "no-timestamp", "cwd": "/Users/x/dev/revenium"},
    ]
    (proj / "s.jsonl").write_text("\n".join(json.dumps(l) for l in lines))
    got = list(devtime.iter_session_events(date(2026,7,1), date(2026,7,1), projects_dir=str(tmp_path)))
    assert len(got) == 1
    ts, cwd, branch = got[0]
    assert cwd == "/Users/x/dev/revenium" and branch == "main"


# --- Task 4: git reader ---
def test_git_commits_reads_range(tmp_path):
    repo = tmp_path / "r"; repo.mkdir()
    env = {**_os.environ,
           "GIT_AUTHOR_DATE": "2026-07-01T12:00:00", "GIT_COMMITTER_DATE": "2026-07-01T12:00:00",
           "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    subprocess.run(["git","init","-q"], cwd=repo, check=True)
    (repo/"a.txt").write_text("x")
    subprocess.run(["git","add","-A"], cwd=repo, check=True)
    subprocess.run(["git","commit","-q","-m","hello devtime"], cwd=repo, env=env, check=True)
    since = datetime(2026,6,30,tzinfo=timezone.utc); until = datetime(2026,7,2,tzinfo=timezone.utc)
    got = devtime.git_commits(str(repo), since, until)
    assert any(subj == "hello devtime" for _, subj in got)

def test_git_commits_non_repo_returns_empty(tmp_path):
    assert devtime.git_commits(str(tmp_path / "nope"), None, None) == []


# --- Task 5: orchestration ---
def test_build_proposals_groups_and_estimates():
    mapping = [{"match":"revenium","project_id":10,"task_id":20,"label":"Revenium"},
               {"match":"dev916/gnn","project_id":11,"task_id":21,"label":"gnn"}]
    events = [
        (_utc(2026,7,1,16,0), "/Users/x/dev/revenium", "main"),
        (_utc(2026,7,1,16,20), "/Users/x/dev/revenium/sub", "main"),
        (_utc(2026,7,1,16,0), "/Users/x/dev/coinbase-pro-bot", None),
        (_utc(2026,7,1,16,0), "/Users/x/dev/dev916/gnn/apps", "feat"),
    ]
    props, unmapped = devtime.build_proposals(
        mapping, date(2026,7,1), date(2026,7,1),
        events=events, commits_fn=lambda *a: [], dev_root="/Users/x/dev")
    labels = {p["label"]: p for p in props}
    assert "Revenium" in labels and "gnn" in labels
    assert labels["Revenium"]["project_id"] == 10 and labels["Revenium"]["task_id"] == 20
    assert labels["Revenium"]["hours"] >= 0.5
    assert unmapped.get("coinbase-pro-bot") == 1

def test_build_proposals_merges_commit_subjects():
    mapping = [{"match":"revenium","project_id":10,"task_id":20,"label":"Revenium"}]
    events = [(_utc(2026,7,1,16,0), "/Users/x/dev/revenium", "main")]
    commits = lambda folder, s, u: [(_utc(2026,7,1,16,10), "fix bug")] if folder.endswith("revenium") else []
    props, _ = devtime.build_proposals(
        mapping, date(2026,7,1), date(2026,7,1),
        events=events, commits_fn=commits, dev_root="/Users/x/dev")
    assert props[0]["commit_count"] == 1
    assert "fix bug" in props[0]["sample_subjects"]
